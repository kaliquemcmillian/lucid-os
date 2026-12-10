//go:build windows

// Lucid Transfer, Windows side: checks this PC for Lucid, then copies your stuff onto a USB or
// external drive so Lucid can bring it all in after it's installed. Copies only: nothing on this
// PC is moved, changed or deleted. Wi-Fi passwords are locked with a code only you see.
package main

import (
	"bufio"
	"crypto/aes"
	"crypto/cipher"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"encoding/json"
	"encoding/xml"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math/big"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
	"unsafe"

	webview2 "github.com/jchv/go-webview2"
	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

var (
	kernel32         = windows.NewLazySystemDLL("kernel32.dll")
	procMemStatus    = kernel32.NewProc("GlobalMemoryStatusEx")
	procGetDriveType = kernel32.NewProc("GetDriveTypeW")
)

const packName = "Lucid Transfer"

// ------------------------------------------------------------------ helpers

func hidden(name string, args ...string) *exec.Cmd {
	c := exec.Command(name, args...)
	c.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	return c
}

func powershell(script string) string {
	out, _ := hidden("powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script).Output()
	return strings.TrimSpace(string(out))
}

func ramGB() float64 {
	type memStatus struct {
		Length, MemoryLoad                       uint32
		TotalPhys, AvailPhys, TotalPage, AvailPage uint64
		TotalVirtual, AvailVirtual, AvailExtended  uint64
	}
	m := memStatus{Length: 64}
	procMemStatus.Call(uintptr(unsafe.Pointer(&m)))
	return float64(m.TotalPhys) / (1 << 30)
}

func folderSize(root string, stop *atomic.Bool) (int64, int) {
	var total int64
	n := 0
	filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if stop != nil && stop.Load() {
			return filepath.SkipAll
		}
		if err != nil {
			return nil
		}
		if d.Type()&fs.ModeSymlink != 0 {
			if d.IsDir() {
				return filepath.SkipDir
			}
			return nil
		}
		if !d.IsDir() {
			if info, e := d.Info(); e == nil {
				total += info.Size()
				n++
			}
		}
		return nil
	})
	return total, n
}

// ------------------------------------------------------------------ the check

type checkItem struct {
	State string `json:"state"` // ok | warn | bad
	Title string `json:"title"`
	Text  string `json:"text"`
}

func (a *app) check() []checkItem {
	var out []checkItem
	add := func(state, title, text string) { out = append(out, checkItem{state, title, text}) }

	if runtime.GOARCH == "amd64" {
		add("ok", "64-bit processor", "Lucid runs on it.")
	} else {
		add("bad", "Processor", "Lucid needs a 64-bit Intel or AMD processor.")
	}
	ram := ramGB()
	switch {
	case ram >= 7:
		add("ok", fmt.Sprintf("%.0f GB memory", ram), "Plenty for Lucid.")
	case ram >= 3.5:
		add("warn", fmt.Sprintf("%.0f GB memory", ram), "Lucid runs, but keep heavy apps to a few at a time.")
	default:
		add("bad", fmt.Sprintf("%.1f GB memory", ram), "Lucid needs at least 4 GB to run smoothly.")
	}

	hw := powershell(`$g=(Get-CimInstance Win32_VideoController | Select -Expand Name) -join '|';` +
		`$w=(Get-CimInstance Win32_NetworkAdapter -Filter "PhysicalAdapter=True" | ? {$_.Name -match 'Wi-?Fi|Wireless|WLAN|802\.11'} | Select -Expand Name) -join '|';` +
		`$b=(New-Object -ComObject Shell.Application).NameSpace($env:SystemDrive).Self.ExtendedProperty('System.Volume.BitLockerProtection');` +
		`"$g` + "`n" + `$w` + "`n" + `$b"`)
	lines := strings.Split(hw+"\n\n\n", "\n")
	gpu, wifi, bl := strings.TrimSpace(lines[0]), strings.TrimSpace(lines[1]), strings.TrimSpace(lines[2])
	gl := strings.ToLower(gpu)
	switch {
	case gpu == "":
		add("ok", "Graphics", "Lucid sets up your graphics on its own.")
	case strings.Contains(gl, "nvidia"):
		add("warn", strings.ReplaceAll(gpu, "|", " + "), "Lucid installs the NVIDIA driver the first time it starts. Have internet ready.")
	default:
		add("ok", strings.ReplaceAll(gpu, "|", " + "), "Works with Lucid right away.")
	}
	wl := strings.ToLower(wifi)
	switch {
	case wifi == "":
		add("ok", "Network", "No Wi-Fi card found. A network cable works right away.")
	case strings.Contains(wl, "broadcom"):
		add("warn", wifi, "This Wi-Fi card needs one download after Lucid is installed. Use a network cable or your phone's USB internet the first time.")
	default:
		add("ok", strings.Split(wifi, "|")[0], "Wi-Fi works with Lucid right away.")
	}
	if bl == "1" || bl == "3" || bl == "5" {
		add("warn", "BitLocker is on", "If you keep Windows next to Lucid, save your BitLocker recovery key first: aka.ms/myrecoverykey.")
	}
	if strings.Contains(strings.ToLower(powershell(`(Get-CimInstance Win32_ComputerSystem).Manufacturer`)), "apple") {
		add("warn", "Apple computer", "Some Mac Wi-Fi and keyboards need extra drivers on Linux.")
	}
	return out
}

// ------------------------------------------------------------------ what can be brought

type folderItem struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Path  string `json:"path"`
	Size  int64  `json:"size"`
	Files int    `json:"files"`
}

type gameItem struct {
	AppID string `json:"appid"`
	Name  string `json:"name"`
	Dir   string `json:"dir"`   // folder name under steamapps/common
	Lib   string `json:"-"`     // steamapps folder it lives in
	Size  int64  `json:"size"`
}

type appItem struct {
	Name      string `json:"name"`
	Publisher string `json:"publisher,omitempty"`
	Version   string `json:"version,omitempty"`
}

type driveItem struct {
	Letter string `json:"letter"`
	Label  string `json:"label"`
	Free   int64  `json:"free"`
	FS     string `json:"fs"`
	Kind   string `json:"kind"` // usb | inside
}

type inventory struct {
	Folders   []folderItem `json:"folders"`
	Games     []gameItem   `json:"games"`
	Apps      []appItem    `json:"apps"`
	Browsers  []string     `json:"browsers"`
	Wallpaper string       `json:"wallpaper"`
	Wifi      []string     `json:"wifi"`
	Drives    []driveItem  `json:"drives"`
	Clone     cloneEstimate `json:"clone"`
}

var knownFolders = []struct {
	id   string
	name string
	kf   *windows.KNOWNFOLDERID
}{
	{"Desktop", "Desktop", windows.FOLDERID_Desktop},
	{"Documents", "Documents", windows.FOLDERID_Documents},
	{"Downloads", "Downloads", windows.FOLDERID_Downloads},
	{"Pictures", "Pictures", windows.FOLDERID_Pictures},
	{"Music", "Music", windows.FOLDERID_Music},
	{"Videos", "Videos", windows.FOLDERID_Videos},
}

func (a *app) inventory() inventory {
	inv := inventory{Browsers: []string{}, Wifi: []string{}}
	for _, k := range knownFolders {
		p, err := windows.KnownFolderPath(k.kf, 0)
		if err != nil || p == "" {
			continue
		}
		size, n := folderSize(p, nil)
		inv.Folders = append(inv.Folders, folderItem{k.id, k.name, p, size, n})
	}
	inv.Apps, inv.Browsers = installedApps()
	inv.Games = steamGames()
	inv.Wallpaper = wallpaperPath()
	inv.Wifi = wifiNames()
	inv.Drives = drives()
	inv.Clone = estimateClone(inv)
	return inv
}

var skipApp = regexp.MustCompile(`(?i)(update for|hotfix|security update|redistributable|visual c\+\+|\.net (framework|runtime|desktop)|windows sdk|driver|runtime|webview2|microsoft edge update|vs_|language pack|kb\d{6})`)

func installedApps() ([]appItem, []string) {
	seen := map[string]bool{}
	var apps []appItem
	roots := []struct {
		k    registry.Key
		path string
	}{
		{registry.LOCAL_MACHINE, `SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall`},
		{registry.LOCAL_MACHINE, `SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall`},
		{registry.CURRENT_USER, `SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall`},
	}
	for _, r := range roots {
		k, err := registry.OpenKey(r.k, r.path, registry.ENUMERATE_SUB_KEYS|registry.READ)
		if err != nil {
			continue
		}
		names, _ := k.ReadSubKeyNames(-1)
		k.Close()
		for _, n := range names {
			sk, err := registry.OpenKey(r.k, r.path+`\`+n, registry.READ)
			if err != nil {
				continue
			}
			name, _, _ := sk.GetStringValue("DisplayName")
			pub, _, _ := sk.GetStringValue("Publisher")
			ver, _, _ := sk.GetStringValue("DisplayVersion")
			sys, _, _ := sk.GetIntegerValue("SystemComponent")
			parent, _, _ := sk.GetStringValue("ParentKeyName")
			sk.Close()
			name = strings.TrimSpace(name)
			if name == "" || sys == 1 || parent != "" || skipApp.MatchString(name) || seen[strings.ToLower(name)] {
				continue
			}
			seen[strings.ToLower(name)] = true
			apps = append(apps, appItem{name, pub, ver})
		}
	}
	sort.Slice(apps, func(i, j int) bool { return strings.ToLower(apps[i].Name) < strings.ToLower(apps[j].Name) })
	browsers := []string{}
	for _, b := range []string{"Google Chrome", "Microsoft Edge", "Mozilla Firefox", "Brave", "Opera", "Vivaldi"} {
		for _, ap := range apps {
			if strings.HasPrefix(ap.Name, b) {
				browsers = append(browsers, b)
				break
			}
		}
	}
	if len(browsers) == 0 || browsers[0] != "Microsoft Edge" {
		// Edge is built into Windows even when it isn't listed.
		has := false
		for _, b := range browsers {
			has = has || b == "Microsoft Edge"
		}
		if !has {
			browsers = append(browsers, "Microsoft Edge")
		}
	}
	return apps, browsers
}

var vdfKV = regexp.MustCompile(`"([^"]+)"\s+"([^"]*)"`)

func steamGames() []gameItem {
	var games []gameItem
	k, err := registry.OpenKey(registry.CURRENT_USER, `Software\Valve\Steam`, registry.READ)
	if err != nil {
		return games
	}
	sp, _, _ := k.GetStringValue("SteamPath")
	k.Close()
	if sp == "" {
		return games
	}
	libs := []string{filepath.Join(filepath.FromSlash(sp), "steamapps")}
	if b, err := os.ReadFile(filepath.Join(libs[0], "libraryfolders.vdf")); err == nil {
		for _, m := range vdfKV.FindAllStringSubmatch(string(b), -1) {
			if m[1] == "path" {
				p := filepath.Join(strings.ReplaceAll(m[2], `\\`, `\`), "steamapps")
				if !strings.EqualFold(p, libs[0]) {
					libs = append(libs, p)
				}
			}
		}
	}
	for _, lib := range libs {
		files, _ := filepath.Glob(filepath.Join(lib, "appmanifest_*.acf"))
		for _, f := range files {
			b, err := os.ReadFile(f)
			if err != nil {
				continue
			}
			g := gameItem{Lib: lib}
			for _, m := range vdfKV.FindAllStringSubmatch(string(b), -1) {
				switch m[1] {
				case "appid":
					if g.AppID == "" {
						g.AppID = m[2]
					}
				case "name":
					if g.Name == "" {
						g.Name = m[2]
					}
				case "installdir":
					if g.Dir == "" {
						g.Dir = m[2]
					}
				case "SizeOnDisk":
					g.Size, _ = strconv.ParseInt(m[2], 10, 64)
				}
			}
			if g.AppID == "" || g.Dir == "" || g.AppID == "228980" || strings.Contains(g.Name, "Redistributable") {
				continue
			}
			if _, err := os.Stat(filepath.Join(lib, "common", g.Dir)); err != nil {
				continue
			}
			games = append(games, g)
		}
	}
	sort.Slice(games, func(i, j int) bool { return games[i].Name < games[j].Name })
	return games
}

func wallpaperPath() string {
	t := filepath.Join(os.Getenv("APPDATA"), `Microsoft\Windows\Themes\TranscodedWallpaper`)
	if st, err := os.Stat(t); err == nil && st.Size() > 0 {
		return t
	}
	if k, err := registry.OpenKey(registry.CURRENT_USER, `Control Panel\Desktop`, registry.READ); err == nil {
		defer k.Close()
		if p, _, _ := k.GetStringValue("WallPaper"); p != "" {
			if _, err := os.Stat(p); err == nil {
				return p
			}
		}
	}
	return ""
}

func wifiNames() []string {
	out, _ := hidden("netsh", "wlan", "show", "profiles").Output()
	names := []string{}
	sc := bufio.NewScanner(strings.NewReader(string(out)))
	for sc.Scan() {
		l := sc.Text()
		if i := strings.Index(l, ":"); i > 0 && strings.Contains(strings.ToLower(l[:i]), "profile") && strings.TrimSpace(l[i+1:]) != "" {
			names = append(names, strings.TrimSpace(l[i+1:]))
		}
	}
	return names
}

func drives() []driveItem {
	var out []driveItem
	sysDrive := strings.ToUpper(os.Getenv("SystemDrive"))
	mask, _ := windows.GetLogicalDrives()
	for i := 0; i < 26; i++ {
		if mask&(1<<uint(i)) == 0 {
			continue
		}
		letter := string(rune('A'+i)) + ":"
		if strings.EqualFold(letter, sysDrive) {
			continue
		}
		root, _ := windows.UTF16PtrFromString(letter + `\`)
		t, _, _ := procGetDriveType.Call(uintptr(unsafe.Pointer(root)))
		if t != 2 && t != 3 { // removable or fixed
			continue
		}
		var free, total, totalFree uint64
		if windows.GetDiskFreeSpaceEx(root, &free, &total, &totalFree) != nil {
			continue
		}
		label := make([]uint16, 261)
		fsName := make([]uint16, 261)
		windows.GetVolumeInformation(root, &label[0], 261, nil, nil, nil, &fsName[0], 261)
		kind := "inside"
		if t == 2 || isUSB(letter) {
			kind = "usb"
		}
		out = append(out, driveItem{letter, windows.UTF16ToString(label), int64(free), windows.UTF16ToString(fsName), kind})
	}
	return out
}

func isUSB(letter string) bool {
	r := powershell(fmt.Sprintf(`(Get-Partition -DriveLetter %s -EA SilentlyContinue | Get-Disk -EA SilentlyContinue).BusType`, letter[:1]))
	return strings.EqualFold(r, "USB")
}

// ------------------------------------------------------------------ Wi-Fi (locked with a code)

type wifiNet struct {
	SSID string `json:"ssid"`
	Key  string `json:"key"`
	Auth string `json:"auth"`
}

type wlanProfile struct {
	Name string `xml:"name"`
	SSID struct {
		Name string `xml:"SSID>name"`
	} `xml:"SSIDConfig"`
	Security struct {
		Auth string `xml:"authEncryption>authentication"`
		Key  string `xml:"sharedKey>keyMaterial"`
	} `xml:"MSM>security"`
}

// Reading saved Wi-Fi passwords needs Windows' permission, so Windows asks once.
func exportWifi() ([]wifiNet, error) {
	dir, err := os.MkdirTemp("", "lucid-wifi-")
	if err != nil {
		return nil, err
	}
	defer os.RemoveAll(dir) // the plain-text export never stays on this PC
	ps := fmt.Sprintf(`Start-Process netsh -ArgumentList 'wlan export profile key=clear folder="%s"' -Verb RunAs -Wait -WindowStyle Hidden`, dir)
	if out := powershell(ps + `; 'done'`); !strings.Contains(out, "done") {
		return nil, errors.New("Windows didn't give permission to read the Wi-Fi passwords")
	}
	files, _ := filepath.Glob(filepath.Join(dir, "*.xml"))
	var nets []wifiNet
	for _, f := range files {
		b, err := os.ReadFile(f)
		os.Remove(f)
		if err != nil {
			continue
		}
		var p wlanProfile
		if xml.Unmarshal(b, &p) != nil {
			continue
		}
		ssid := p.SSID.Name
		if ssid == "" {
			ssid = p.Name
		}
		if ssid == "" {
			continue
		}
		nets = append(nets, wifiNet{ssid, p.Security.Key, p.Security.Auth})
	}
	if len(nets) == 0 {
		return nil, errors.New("Windows didn't give permission to read the Wi-Fi passwords")
	}
	return nets, nil
}

const codeChars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789" // no 0/O or 1/I mix-ups

func newCode() string {
	b := make([]byte, 0, 9)
	for i := 0; i < 8; i++ {
		n, _ := rand.Int(rand.Reader, big.NewInt(int64(len(codeChars))))
		b = append(b, codeChars[n.Int64()])
		if i == 3 {
			b = append(b, '-')
		}
	}
	return string(b)
}

// File: "LUCIDWIFI1" | salt(16) | nonce(12) | AES-256-GCM(json). Key = PBKDF2-SHA256(code, salt, 300000).
func sealWifi(nets []wifiNet, code string) ([]byte, error) {
	plain, _ := json.Marshal(nets)
	salt := make([]byte, 16)
	nonce := make([]byte, 12)
	rand.Read(salt)
	rand.Read(nonce)
	key, err := pbkdf2.Key(sha256.New, strings.ToUpper(strings.ReplaceAll(code, "-", "")), salt, 300000, 32)
	if err != nil {
		return nil, err
	}
	blk, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	g, err := cipher.NewGCM(blk)
	if err != nil {
		return nil, err
	}
	out := append([]byte("LUCIDWIFI1"), salt...)
	out = append(out, nonce...)
	return g.Seal(out, nonce, plain, []byte("LUCIDWIFI1")), nil
}

// ------------------------------------------------------------------ packing

type packRequest struct {
	Drive     string   `json:"drive"`
	Folders   []string `json:"folders"`
	Games     []string `json:"games"`
	Wifi      bool     `json:"wifi"`
	Wallpaper bool     `json:"wallpaper"`
	Clone     bool     `json:"clone"`
}

type packManifest struct {
	Version   int               `json:"version"`
	Made      string            `json:"made"`
	Computer  string            `json:"computer"`
	User      string            `json:"user"`
	Folders   map[string]string `json:"folders"`
	Wallpaper string            `json:"wallpaper,omitempty"`
	Wifi      string            `json:"wifi,omitempty"`
	WifiCount int               `json:"wifi_count,omitempty"`
	Apps      []appItem         `json:"apps"`
	Browsers  []string          `json:"browsers"`
	Games     []gameItem        `json:"games"`
	Clone     string            `json:"clone,omitempty"`
	Skipped   []string          `json:"skipped,omitempty"`
}

func (a *app) pack(req packRequest) {
	defer func() {
		a.mu.Lock()
		a.running = false
		a.mu.Unlock()
	}()
	fail := func(msg string) { a.emit(map[string]interface{}{"type": "terror", "message": msg}) }
	inv := a.inventory()
	dest := filepath.Join(req.Drive+`\`, packName)
	if err := os.MkdirAll(dest, 0755); err != nil {
		fail("Can't write to " + req.Drive + ". Is it locked or full?")
		return
	}
	fat := false
	for _, d := range inv.Drives {
		if d.Letter == req.Drive && strings.HasPrefix(strings.ToUpper(d.FS), "FAT") {
			fat = true
		}
	}

	host, _ := os.Hostname()
	man := packManifest{Version: 1, Made: time.Now().Format("2006-01-02 15:04"), Computer: host,
		User: os.Getenv("USERNAME"), Folders: map[string]string{}, Apps: inv.Apps, Browsers: inv.Browsers, Games: []gameItem{}}

	type job struct{ src, dst string }
	var jobs []job
	var total int64
	want := map[string]bool{}
	for _, f := range req.Folders {
		want[f] = true
	}
	for _, f := range inv.Folders {
		if want[f.ID] {
			jobs = append(jobs, job{f.Path, filepath.Join(dest, "files", f.ID)})
			man.Folders[f.ID] = "files/" + f.ID
			total += f.Size
		}
	}
	wantG := map[string]bool{}
	for _, g := range req.Games {
		wantG[g] = true
	}
	for _, g := range inv.Games {
		if wantG[g.AppID] {
			jobs = append(jobs, job{filepath.Join(g.Lib, "common", g.Dir), filepath.Join(dest, "steam", "common", g.Dir)})
			os.MkdirAll(filepath.Join(dest, "steam"), 0755)
			copyFile(filepath.Join(g.Lib, "appmanifest_"+g.AppID+".acf"), filepath.Join(dest, "steam", "appmanifest_"+g.AppID+".acf"))
			man.Games = append(man.Games, g)
			total += g.Size
		}
	}
	var free, t1, t2 uint64
	root, _ := windows.UTF16PtrFromString(req.Drive + `\`)
	windows.GetDiskFreeSpaceEx(root, &free, &t1, &t2)
	if req.Clone {
		if fat {
			fail("A Windows clone can't go on this drive's format (FAT32). Use an exFAT or NTFS drive.")
			return
		}
		total += inv.Clone.Need
	}
	if uint64(total) > free {
		fail(fmt.Sprintf("That's %.1f GB, but %s only has %.1f GB free. Pick less, or use a bigger drive.", gbf(total), req.Drive, gbf(int64(free))))
		return
	}

	if req.Wifi {
		a.emit(map[string]interface{}{"type": "tprogress", "phase": "Wi-Fi", "file": "Windows asks permission to read your Wi-Fi passwords"})
		nets, err := exportWifi()
		if err != nil {
			man.Skipped = append(man.Skipped, "Wi-Fi: "+err.Error())
		} else {
			code := newCode()
			sealed, err := sealWifi(nets, code)
			if err == nil && os.WriteFile(filepath.Join(dest, "wifi.lucid"), sealed, 0600) == nil {
				man.Wifi = "wifi.lucid"
				man.WifiCount = len(nets)
				a.emit(map[string]interface{}{"type": "tcode", "code": code})
			}
		}
	}
	if req.Wallpaper && inv.Wallpaper != "" {
		if copyFile(inv.Wallpaper, filepath.Join(dest, "wallpaper.jpg")) == nil {
			man.Wallpaper = "wallpaper.jpg"
		}
	}

	var done int64
	sp := &speed{start: time.Now()}
	buf := make([]byte, 4<<20)
	for _, j := range jobs {
		filepath.WalkDir(j.src, func(p string, d fs.DirEntry, err error) error {
			if a.cancel.Load() {
				return filepath.SkipAll
			}
			if err != nil {
				man.Skipped = append(man.Skipped, p)
				return nil
			}
			if d.Type()&fs.ModeSymlink != 0 || d.Type()&fs.ModeIrregular != 0 {
				if d.IsDir() {
					return filepath.SkipDir
				}
				return nil
			}
			rel, _ := filepath.Rel(j.src, p)
			out := filepath.Join(j.dst, rel)
			if d.IsDir() {
				os.MkdirAll(out, 0755)
				return nil
			}
			info, err := d.Info()
			if err != nil {
				return nil
			}
			if fat && info.Size() >= 4<<30 {
				man.Skipped = append(man.Skipped, p+" (too big for this drive's format)")
				return nil
			}
			// Already copied on an earlier run? Skip it, so packing can pick up where it stopped.
			if st, err := os.Stat(out); err == nil && st.Size() == info.Size() && !st.ModTime().Before(info.ModTime().Add(-2*time.Second)) {
				done += info.Size()
				return nil
			}
			a.emit(map[string]interface{}{"type": "tfile", "file": rel})
			if err := copyWith(p, out, info, buf, func(n int64) {
				done += n
				a.progressT(done, total, sp)
			}); err != nil {
				if a.cancel.Load() {
					return filepath.SkipAll
				}
				man.Skipped = append(man.Skipped, p)
			}
			return nil
		})
		if a.cancel.Load() {
			a.emit(map[string]interface{}{"type": "tcancelled"})
			return
		}
	}
	if req.Clone {
		a.emit(map[string]interface{}{"type": "tprogress", "phase": "Your Windows", "file": "Windows asks permission to make the clone"})
		cerr := ""
		err := a.runCloneElevated(dest, func(m map[string]interface{}) {
			switch m["type"] {
			case "cprogress":
				ev := map[string]interface{}{"type": "tprogress", "phase": m["phase"], "clone": true}
				if p, ok := m["pct"]; ok {
					ev["pct"] = p
				}
				if f, ok := m["file"]; ok {
					ev["file"] = f
				}
				a.emit(ev)
			case "cerror":
				cerr, _ = m["message"].(string)
			}
		})
		if a.cancel.Load() {
			a.emit(map[string]interface{}{"type": "tcancelled"})
			return
		}
		if err == nil {
			man.Clone = "windows.vhdx"
		} else {
			if cerr == "" {
				cerr = err.Error()
			}
			man.Skipped = append(man.Skipped, "Your Windows clone: "+cerr)
			a.emit(map[string]interface{}{"type": "tclonefail", "message": cerr})
		}
	}
	b, _ := json.MarshalIndent(man, "", "  ")
	if err := os.WriteFile(filepath.Join(dest, "transfer.json"), b, 0644); err != nil {
		fail("Couldn't finish writing to the drive. Is it full?")
		return
	}
	os.WriteFile(filepath.Join(dest, "READ ME.txt"), []byte(
		"This is your Lucid Transfer pack.\r\n\r\n"+
			"After Lucid OS is installed, plug this drive in. Lucid's Welcome screen (or Settings > Lucid Transfer)\r\n"+
			"brings in your files, Wi-Fi, wallpaper and Steam games, and shows how to get your programs back.\r\n\r\n"+
			"Nothing was removed from your Windows PC. Wi-Fi passwords are locked with the code you were shown.\r\n"), 0644)
	a.emit(map[string]interface{}{"type": "tdone", "path": dest, "skipped": len(man.Skipped), "size": done})
}

func gbf(n int64) float64 { return float64(n) / 1e9 }

func (a *app) progressT(done, total int64, sp *speed) {
	now := time.Now()
	if done < total && now.Sub(sp.last) < 250*time.Millisecond {
		return
	}
	sp.last = now
	el := now.Sub(sp.start).Seconds()
	var bps float64
	if el > 1 {
		bps = float64(done) / el
	}
	eta := -1
	if bps > 0 && total > done {
		eta = int(float64(total-done) / bps)
	}
	a.emit(map[string]interface{}{"type": "tprogress", "phase": "Copying", "done": done, "total": total, "speed": bps, "eta": eta})
}

func copyFile(src, dst string) error {
	info, err := os.Stat(src)
	if err != nil {
		return err
	}
	os.MkdirAll(filepath.Dir(dst), 0755)
	return copyWith(src, dst, info, make([]byte, 1<<20), func(int64) {})
}

var errCancel = errors.New("cancelled")

func copyWith(src, dst string, info fs.FileInfo, buf []byte, step func(int64)) error {
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	os.MkdirAll(filepath.Dir(dst), 0755)
	tmp := dst + ".lucidpart"
	out, err := os.Create(tmp)
	if err != nil {
		return err
	}
	for {
		if theApp != nil && theApp.cancel.Load() {
			out.Close()
			os.Remove(tmp)
			return errCancel
		}
		n, rerr := in.Read(buf)
		if n > 0 {
			if _, werr := out.Write(buf[:n]); werr != nil {
				out.Close()
				os.Remove(tmp)
				return werr
			}
			step(int64(n))
		}
		if rerr == io.EOF {
			break
		}
		if rerr != nil {
			out.Close()
			os.Remove(tmp)
			return rerr
		}
	}
	if err := out.Close(); err != nil {
		os.Remove(tmp)
		return err
	}
	os.Remove(dst)
	if err := os.Rename(tmp, dst); err != nil {
		return err
	}
	os.Chtimes(dst, info.ModTime(), info.ModTime())
	return nil
}

var theApp *app

func (a *app) bindTransfer() {
	theApp = a
	a.w.Bind("tCheck", func() []checkItem { return a.check() })
	a.w.Bind("tInventory", func() inventory { return a.inventory() })
	a.w.Bind("tPack", func(req packRequest) error {
		a.mu.Lock()
		defer a.mu.Unlock()
		if a.running {
			return nil
		}
		a.running = true
		a.cancel.Store(false)
		go a.pack(req)
		return nil
	})
	a.w.Bind("tOpen", func(p string) { shellOpen("explorer.exe", `"`+p+`"`) })
	a.w.Bind("tBig", func(big bool) {
		dpi := uintptr(96)
		if procDpi.Find() == nil {
			if d, _, _ := procDpi.Call(); d > 0 {
				dpi = d
			}
		}
		w, h := 560, 600
		if big {
			w, h = 640, 720
		}
		a.w.Dispatch(func() { a.w.SetSize(w*int(dpi)/96, h*int(dpi)/96, webview2.HintFixed) })
	})
}
