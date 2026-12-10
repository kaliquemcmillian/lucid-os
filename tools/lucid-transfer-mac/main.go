// Lucid Transfer for Mac: packs your stuff onto a USB or external drive so Lucid can bring it in,
// and gets a slim Time Machine backup ready so Lucid's Mac box (Intel Macs) can bring back your apps
// and settings with Apple's own Migration Assistant.
//
// It opens in your web browser, but nothing goes on the internet: the page is served from this Mac
// only (127.0.0.1) and is locked with a random key. Copies only; nothing on this Mac is moved or deleted.
package main

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"math/big"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
)

//go:embed ui/index.html
var page string

const packName = "Lucid Transfer"

var (
	home, _  = os.UserHomeDir()
	token    string
	events   = make(chan map[string]interface{}, 256)
	running  atomic.Bool
	cancel   atomic.Bool
	lastSeen atomic.Int64
	tmMu     sync.Mutex
	tmExcl   []string // folders we asked Time Machine to skip (put back after the backup)
)

func sh(name string, args ...string) string {
	out, _ := exec.Command(name, args...).Output()
	return strings.TrimSpace(string(out))
}

func emit(m map[string]interface{}) {
	select {
	case events <- m:
	default:
	}
}

// ------------------------------------------------------------------ the check

type checkItem struct {
	State string `json:"state"`
	Title string `json:"title"`
	Text  string `json:"text"`
}

type checkResult struct {
	Items     []checkItem `json:"items"`
	Intel     bool        `json:"intel"`
	CanLucid  bool        `json:"can_lucid"`
	Model     string      `json:"model"`
}

func check() checkResult {
	r := checkResult{}
	add := func(s, t, x string) { r.Items = append(r.Items, checkItem{s, t, x}) }
	arch := sh("uname", "-m")
	r.Model = sh("sysctl", "-n", "hw.model")
	brand := sh("sysctl", "-n", "machdep.cpu.brand_string")
	r.Intel = arch == "x86_64" && sh("sysctl", "-n", "sysctl.proc_translated") != "1"
	if !r.Intel {
		add("bad", "Apple chip ("+brand+")", "Lucid can't be installed on Macs with Apple's own chips. You can still pack your stuff here and bring it to a PC running Lucid.")
	} else {
		r.CanLucid = true
		add("ok", "Intel processor", "Lucid can be installed on this Mac.")
		if strings.Contains(sh("system_profiler", "SPiBridgeDataType"), "T2") {
			add("warn", "Apple T2 security chip", "On this Mac the keyboard, trackpad, speakers and webcam go through Apple's T2 chip. Linux needs extra support for them, and some only partly work right now. Keep a USB keyboard and mouse handy.")
		}
		add("warn", "Wi-Fi", "Mac Wi-Fi usually needs one download after Lucid is installed. Use a network cable or your phone's USB internet the first time.")
	}
	mem, _ := strconv.ParseFloat(sh("sysctl", "-n", "hw.memsize"), 64)
	gb := mem / (1 << 30)
	switch {
	case gb >= 16:
		add("ok", fmt.Sprintf("%.0f GB memory", gb), "Enough to run Lucid, plus a Mac and Windows box at the same time.")
	case gb >= 8:
		add("warn", fmt.Sprintf("%.0f GB memory", gb), "Lucid runs well. Run one box (Mac or Windows) at a time.")
	default:
		add("bad", fmt.Sprintf("%.0f GB memory", gb), "Lucid runs, but the Mac and Windows boxes need more memory.")
	}
	if strings.Contains(sh("fdesetup", "status"), "On") {
		add("warn", "FileVault is on", "That's fine for packing. Your Time Machine backup can be locked with a password too.")
	}
	return r
}

// ------------------------------------------------------------------ inventory

type folderItem struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Path  string `json:"path"`
	Size  int64  `json:"size"`
	Files int    `json:"files"`
}

type driveItem struct {
	Path  string `json:"path"`
	Name  string `json:"name"`
	Free  int64  `json:"free"`
	FS    string `json:"fs"`
}

type inventory struct {
	Folders   []folderItem        `json:"folders"`
	Apps      []map[string]string `json:"apps"`
	Browsers  []string            `json:"browsers"`
	Wifi      []string            `json:"wifi"`
	Wallpaper string              `json:"wallpaper"`
	Drives    []driveItem         `json:"drives"`
}

var macFolders = [][2]string{{"Desktop", "Desktop"}, {"Documents", "Documents"}, {"Downloads", "Downloads"},
	{"Pictures", "Pictures"}, {"Music", "Music"}, {"Videos", "Movies"}}

func folderSize(root string) (int64, int) {
	var t int64
	n := 0
	filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.Type()&fs.ModeSymlink != 0 {
			return nil
		}
		// Photos and Music libraries are packages; their files still count.
		if !d.IsDir() {
			if i, e := d.Info(); e == nil {
				t += i.Size()
				n++
			}
		}
		return nil
	})
	return t, n
}

func getInventory() inventory {
	inv := inventory{Apps: []map[string]string{}, Browsers: []string{}, Wifi: []string{}}
	for _, f := range macFolders {
		p := filepath.Join(home, f[1])
		if st, err := os.Stat(p); err == nil && st.IsDir() {
			s, n := folderSize(p)
			name := f[1]
			inv.Folders = append(inv.Folders, folderItem{f[0], name, p, s, n})
		}
	}
	seen := map[string]bool{}
	for _, dir := range []string{"/Applications", filepath.Join(home, "Applications"), "/Applications/Utilities"} {
		ents, _ := os.ReadDir(dir)
		for _, e := range ents {
			if strings.HasSuffix(e.Name(), ".app") {
				n := strings.TrimSuffix(e.Name(), ".app")
				if !seen[n] {
					seen[n] = true
					inv.Apps = append(inv.Apps, map[string]string{"name": n})
				}
			}
		}
	}
	sort.Slice(inv.Apps, func(i, j int) bool { return strings.ToLower(inv.Apps[i]["name"]) < strings.ToLower(inv.Apps[j]["name"]) })
	for _, b := range []string{"Safari", "Google Chrome", "Firefox", "Microsoft Edge", "Brave Browser", "Opera", "Vivaldi"} {
		if seen[b] {
			inv.Browsers = append(inv.Browsers, b)
		}
	}
	dev := wifiDevice()
	if dev != "" {
		out := sh("networksetup", "-listpreferredwirelessnetworks", dev)
		for i, l := range strings.Split(out, "\n") {
			if i > 0 && strings.TrimSpace(l) != "" {
				inv.Wifi = append(inv.Wifi, strings.TrimSpace(l))
			}
		}
	}
	inv.Wallpaper = sh("osascript", "-e", `tell application "System Events" to get picture of current desktop`)
	if _, err := os.Stat(inv.Wallpaper); err != nil {
		inv.Wallpaper = ""
	}
	inv.Drives = drives()
	return inv
}

func wifiDevice() string {
	out := sh("networksetup", "-listallhardwareports")
	lines := strings.Split(out, "\n")
	for i, l := range lines {
		if strings.Contains(l, "Wi-Fi") || strings.Contains(l, "AirPort") {
			if i+1 < len(lines) && strings.HasPrefix(lines[i+1], "Device:") {
				return strings.TrimSpace(strings.TrimPrefix(lines[i+1], "Device:"))
			}
		}
	}
	return ""
}

func drives() []driveItem {
	var out []driveItem
	ents, _ := os.ReadDir("/Volumes")
	root, _ := os.Stat("/")
	for _, e := range ents {
		p := filepath.Join("/Volumes", e.Name())
		st, err := os.Stat(p)
		if err != nil || !st.IsDir() || os.SameFile(st, root) {
			continue
		}
		var s syscall.Statfs_t
		if syscall.Statfs(p, &s) != nil {
			continue
		}
		fsName := fstype(s)
		if strings.Contains(e.Name(), "Recovery") || fsName == "" || fsName == "autofs" || fsName == "devfs" {
			continue
		}
		out = append(out, driveItem{p, e.Name(), int64(s.Bavail) * int64(s.Bsize), fsName})
	}
	return out
}

func fstype(s syscall.Statfs_t) string {
	b := make([]byte, 0, 16)
	for _, c := range s.Fstypename {
		if c == 0 {
			break
		}
		b = append(b, byte(c))
	}
	return string(b)
}

// ------------------------------------------------------------------ Wi-Fi (locked with a code)

type wifiNet struct {
	SSID string `json:"ssid"`
	Key  string `json:"key"`
	Auth string `json:"auth"`
}

const codeChars = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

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
	blk, _ := aes.NewCipher(key)
	g, _ := cipher.NewGCM(blk)
	out := append([]byte("LUCIDWIFI1"), salt...)
	out = append(out, nonce...)
	return g.Seal(out, nonce, plain, []byte("LUCIDWIFI1")), nil
}

// macOS asks for permission for each saved network's password (that's the keychain keeping them safe).
func readWifi(names []string) []wifiNet {
	var nets []wifiNet
	for _, n := range names {
		pw, err := exec.Command("security", "find-generic-password", "-D", "AirPort network password", "-a", n, "-w").Output()
		if err != nil {
			continue
		}
		auth := "WPA2PSK"
		if len(strings.TrimSpace(string(pw))) == 0 {
			auth = "open"
		}
		nets = append(nets, wifiNet{n, strings.TrimSpace(string(pw)), auth})
	}
	return nets
}

// ------------------------------------------------------------------ packing

type packRequest struct {
	Drive     string   `json:"drive"`
	Folders   []string `json:"folders"`
	Wifi      []string `json:"wifi"`
	Wallpaper bool     `json:"wallpaper"`
}

func pack(req packRequest) {
	defer running.Store(false)
	fail := func(m string) { emit(map[string]interface{}{"type": "terror", "message": m}) }
	inv := getInventory()
	dest := filepath.Join(req.Drive, packName)
	if err := os.MkdirAll(dest, 0755); err != nil {
		fail("Can't write to that drive. Is it locked or full?")
		return
	}
	fat := false
	for _, d := range inv.Drives {
		if d.Path == req.Drive && strings.HasPrefix(strings.ToLower(d.FS), "msdos") {
			fat = true
		}
	}
	host := sh("scutil", "--get", "ComputerName")
	man := map[string]interface{}{"version": 1, "from": "Mac", "made": time.Now().Format("2006-01-02 15:04"), "computer": host,
		"user": os.Getenv("USER"), "apps": inv.Apps, "browsers": inv.Browsers, "games": []interface{}{}}
	folders := map[string]string{}
	var skipped []string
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
			folders[f.ID] = "files/" + f.ID
			total += f.Size
		}
	}
	man["folders"] = folders
	var s syscall.Statfs_t
	syscall.Statfs(req.Drive, &s)
	if total > int64(s.Bavail)*int64(s.Bsize) {
		fail(fmt.Sprintf("That's %.1f GB, but the drive only has %.1f GB free. Pick less, or use a bigger drive.", float64(total)/1e9, float64(int64(s.Bavail)*int64(s.Bsize))/1e9))
		return
	}
	if len(req.Wifi) > 0 {
		emit(map[string]interface{}{"type": "tprogress", "phase": "Wi-Fi", "file": "Your Mac asks permission for each Wi-Fi password"})
		nets := readWifi(req.Wifi)
		if len(nets) > 0 {
			code := newCode()
			if b, err := sealWifi(nets, code); err == nil && os.WriteFile(filepath.Join(dest, "wifi.lucid"), b, 0600) == nil {
				man["wifi"] = "wifi.lucid"
				man["wifi_count"] = len(nets)
				emit(map[string]interface{}{"type": "tcode", "code": code})
			}
		}
	}
	if req.Wallpaper && inv.Wallpaper != "" {
		out := filepath.Join(dest, "wallpaper"+strings.ToLower(filepath.Ext(inv.Wallpaper)))
		if exec.Command("sips", "-s", "format", "jpeg", inv.Wallpaper, "--out", filepath.Join(dest, "wallpaper.jpg")).Run() == nil {
			man["wallpaper"] = "wallpaper.jpg"
		} else if copyFile(inv.Wallpaper, out) == nil {
			man["wallpaper"] = filepath.Base(out)
		}
	}
	var done int64
	start := time.Now()
	last := time.Time{}
	buf := make([]byte, 4<<20)
	for _, j := range jobs {
		filepath.WalkDir(j.src, func(p string, d fs.DirEntry, err error) error {
			if cancel.Load() {
				return filepath.SkipAll
			}
			if err != nil {
				skipped = append(skipped, p)
				return nil
			}
			if d.Type()&fs.ModeSymlink != 0 {
				return nil
			}
			name := d.Name()
			if name == ".DS_Store" || name == ".localized" || strings.HasPrefix(name, "._") {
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
				skipped = append(skipped, p+" (too big for this drive's format)")
				return nil
			}
			if st, err := os.Stat(out); err == nil && st.Size() == info.Size() {
				done += info.Size()
				return nil
			}
			emit(map[string]interface{}{"type": "tfile", "file": rel})
			if err := copyWith(p, out, info, buf, func(n int64) {
				done += n
				if time.Since(last) > 250*time.Millisecond {
					last = time.Now()
					el := time.Since(start).Seconds()
					bps := float64(done) / el
					eta := -1
					if bps > 0 && total > done {
						eta = int(float64(total-done) / bps)
					}
					emit(map[string]interface{}{"type": "tprogress", "phase": "Copying", "done": done, "total": total, "speed": bps, "eta": eta})
				}
			}); err != nil && !cancel.Load() {
				skipped = append(skipped, p)
			}
			return nil
		})
		if cancel.Load() {
			emit(map[string]interface{}{"type": "tcancelled"})
			return
		}
	}
	if len(skipped) > 0 {
		man["skipped"] = skipped
	}
	b, _ := json.MarshalIndent(man, "", "  ")
	if err := os.WriteFile(filepath.Join(dest, "transfer.json"), b, 0644); err != nil {
		fail("Couldn't finish writing to the drive. Is it full?")
		return
	}
	os.WriteFile(filepath.Join(dest, "READ ME.txt"), []byte("This is your Lucid Transfer pack.\n\nAfter Lucid OS is installed, plug this drive in. "+
		"Lucid's Welcome screen (or Settings > Lucid Transfer) brings in your files, Wi-Fi and wallpaper, and shows how to get your apps back.\n\n"+
		"Nothing was removed from your Mac. Wi-Fi passwords are locked with the code you were shown.\n"), 0644)
	emit(map[string]interface{}{"type": "tdone", "path": dest, "skipped": len(skipped), "size": done})
}

func copyFile(src, dst string) error {
	info, err := os.Stat(src)
	if err != nil {
		return err
	}
	return copyWith(src, dst, info, make([]byte, 1<<20), func(int64) {})
}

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
		if cancel.Load() {
			out.Close()
			os.Remove(tmp)
			return errors.New("cancelled")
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
	out.Close()
	os.Remove(dst)
	if err := os.Rename(tmp, dst); err != nil {
		return err
	}
	os.Chtimes(dst, info.ModTime(), info.ModTime())
	return nil
}

// ------------------------------------------------------------------ "Bring my Mac": a slim Time Machine backup

// Your personal folders are left out of this one backup (they go to Lucid itself), then put back
// in Time Machine's list when it's done, so your normal backups don't change.
func tmStart() error {
	tmMu.Lock()
	defer tmMu.Unlock()
	tmExcl = nil
	for _, f := range macFolders {
		p := filepath.Join(home, f[1])
		if _, err := os.Stat(p); err != nil {
			continue
		}
		if strings.Contains(sh("tmutil", "isexcluded", p), "[Excluded]") {
			continue // you already skip it; leave it as it is
		}
		if exec.Command("tmutil", "addexclusion", p).Run() == nil {
			tmExcl = append(tmExcl, p)
		}
	}
	writeTmNote()
	if out, err := exec.Command("tmutil", "startbackup", "--auto").CombinedOutput(); err != nil {
		tmRestore()
		if strings.Contains(string(out), "destination") || strings.Contains(string(out), "No destinations") {
			return errors.New("no Time Machine drive is set up yet")
		}
		return errors.New(strings.TrimSpace(string(out)))
	}
	return nil
}

func tmRestore() {
	for _, p := range tmExcl {
		exec.Command("tmutil", "removeexclusion", p).Run()
	}
	tmExcl = nil
	os.Remove(tmNotePath())
}

func tmNotePath() string { return filepath.Join(home, "Library", "Application Support", "Lucid Transfer", "time-machine-skips.json") }

// If the app is closed mid-backup, the next start puts your folders back in Time Machine's list.
func writeTmNote() {
	os.MkdirAll(filepath.Dir(tmNotePath()), 0755)
	b, _ := json.Marshal(tmExcl)
	os.WriteFile(tmNotePath(), b, 0644)
}

func tmRecover() {
	b, err := os.ReadFile(tmNotePath())
	if err != nil {
		return
	}
	json.Unmarshal(b, &tmExcl)
	if !strings.Contains(sh("tmutil", "status"), "Running = 1") {
		tmRestore()
	}
}

func tmStatus() map[string]interface{} {
	out := sh("tmutil", "status")
	m := map[string]interface{}{"running": strings.Contains(out, "Running = 1")}
	if r := regexp.MustCompile(`Percent = "?([0-9.]+)"?`).FindStringSubmatch(out); r != nil {
		p, _ := strconv.ParseFloat(r[1], 64)
		if p <= 1 {
			p *= 100
		}
		m["pct"] = p
	}
	if r := regexp.MustCompile(`BackupPhase = (\w+)`).FindStringSubmatch(out); r != nil {
		m["phase"] = r[1]
	}
	dest := sh("tmutil", "destinationinfo")
	m["has_dest"] = strings.Contains(dest, "Name")
	if !m["running"].(bool) && len(tmExcl) > 0 {
		tmMu.Lock()
		tmRestore()
		tmMu.Unlock()
		m["finished"] = true
	}
	return m
}

// ------------------------------------------------------------------ the web page (this Mac only)

func authed(h http.HandlerFunc) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Query().Get("k") != token && r.Header.Get("X-Key") != token {
			http.Error(w, "no", 403)
			return
		}
		lastSeen.Store(time.Now().Unix())
		h(w, r)
	}
}

func jsonOut(w http.ResponseWriter, v interface{}) {
	w.Header().Set("Content-Type", "application/json")
	json.NewEncoder(w).Encode(v)
}

func main() {
	tmRecover()
	b := make([]byte, 16)
	rand.Read(b)
	token = hex.EncodeToString(b)
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		fmt.Println("can't start:", err)
		os.Exit(1)
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/", authed(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		io.WriteString(w, strings.Replace(page, "__KEY__", token, 1))
	}))
	mux.HandleFunc("/api/check", authed(func(w http.ResponseWriter, r *http.Request) { jsonOut(w, check()) }))
	mux.HandleFunc("/api/inventory", authed(func(w http.ResponseWriter, r *http.Request) { jsonOut(w, getInventory()) }))
	mux.HandleFunc("/api/pack", authed(func(w http.ResponseWriter, r *http.Request) {
		var req packRequest
		if r.Method != "POST" || json.NewDecoder(r.Body).Decode(&req) != nil {
			http.Error(w, "bad", 400)
			return
		}
		if running.CompareAndSwap(false, true) {
			cancel.Store(false)
			go pack(req)
		}
		jsonOut(w, true)
	}))
	mux.HandleFunc("/api/cancel", authed(func(w http.ResponseWriter, r *http.Request) { cancel.Store(true); jsonOut(w, true) }))
	mux.HandleFunc("/api/events", authed(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		w.Header().Set("Cache-Control", "no-store")
		fl, _ := w.(http.Flusher)
		for {
			select {
			case m := <-events:
				b, _ := json.Marshal(m)
				fmt.Fprintf(w, "data: %s\n\n", b)
				if fl != nil {
					fl.Flush()
				}
			case <-time.After(15 * time.Second):
				io.WriteString(w, ": ping\n\n")
				if fl != nil {
					fl.Flush()
				}
				lastSeen.Store(time.Now().Unix())
			case <-r.Context().Done():
				return
			}
		}
	}))
	mux.HandleFunc("/api/tm/start", authed(func(w http.ResponseWriter, r *http.Request) {
		if err := tmStart(); err != nil {
			jsonOut(w, map[string]interface{}{"ok": false, "message": err.Error()})
			return
		}
		jsonOut(w, map[string]interface{}{"ok": true})
	}))
	mux.HandleFunc("/api/tm/status", authed(func(w http.ResponseWriter, r *http.Request) { jsonOut(w, tmStatus()) }))
	mux.HandleFunc("/api/tm/settings", authed(func(w http.ResponseWriter, r *http.Request) {
		exec.Command("open", "x-apple.systempreferences:com.apple.Time-Machine-Settings.extension").Run()
		jsonOut(w, true)
	}))
	mux.HandleFunc("/api/open", authed(func(w http.ResponseWriter, r *http.Request) {
		p := r.URL.Query().Get("p")
		if strings.HasPrefix(p, "/Volumes/") {
			exec.Command("open", p).Run()
		}
		jsonOut(w, true)
	}))
	mux.HandleFunc("/api/quit", authed(func(w http.ResponseWriter, r *http.Request) {
		jsonOut(w, true)
		go func() {
			time.Sleep(300 * time.Millisecond)
			tmMu.Lock()
			if !strings.Contains(sh("tmutil", "status"), "Running = 1") {
				tmRestore()
			}
			tmMu.Unlock()
			os.Exit(0)
		}()
	}))
	url := fmt.Sprintf("http://%s/?k=%s", ln.Addr().String(), token)
	lastSeen.Store(time.Now().Unix())
	go func() {
		// Closes on its own if the page has been closed for a while and nothing is running.
		for range time.Tick(time.Minute) {
			if !running.Load() && len(tmExcl) == 0 && time.Now().Unix()-lastSeen.Load() > 20*60 {
				os.Exit(0)
			}
		}
	}()
	exec.Command("open", url).Start()
	srv := &http.Server{Handler: mux, ReadHeaderTimeout: 10 * time.Second}
	srv.Serve(ln)
}
