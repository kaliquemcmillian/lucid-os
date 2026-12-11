// Lucid Transfer for Linux: packs everything from another Linux (Mint, Ubuntu, Pop!_OS, Debian, Fedora...)
// onto a USB or external drive so Lucid can bring it in: your folders, app settings, browsers, Steam games
// with their saves, your app list, Wi-Fi, wallpaper, and (only if you turn them on) your keys.
//
// It opens in your web browser, but nothing goes on the internet: the page is served from this computer
// only (127.0.0.1) and is locked with a random key. Copies only; nothing on this computer is moved or deleted.
// Wi-Fi passwords and keys are locked with a code that's shown only on screen (AES-256-GCM, same lock as
// the Windows and Mac versions).
package main

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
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
	"strings"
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
)

func sh(name string, args ...string) string {
	out, _ := exec.Command(name, args...).Output()
	return strings.TrimSpace(string(out))
}

func readFile(p string) string {
	b, _ := os.ReadFile(p)
	return string(b)
}

func emit(m map[string]interface{}) {
	select {
	case events <- m:
	default:
	}
}

// ------------------------------------------------------------------ what's what (same lists Lucid uses)

var xdgKeys = map[string]string{"DESKTOP": "Desktop", "DOCUMENTS": "Documents", "DOWNLOAD": "Downloads", "PICTURES": "Pictures",
	"MUSIC": "Music", "VIDEOS": "Videos"}
var folderOrder = []string{"Desktop", "Documents", "Downloads", "Pictures", "Music", "Videos"}

func set(xs ...string) map[string]bool {
	m := map[string]bool{}
	for _, x := range xs {
		m[x] = true
	}
	return m
}

// Settings that belong to the old desktop or system, not your apps: copying them would fight Lucid.
var skipConfig = set("dconf", "cinnamon", "cinnamon-session", "autostart", "pulse", "systemd", "ibus", "xfce4", "plasma-workspace",
	"kdeglobals", "kwinrc", "plasmarc", "plasmashellrc", "gnome-session", "monitors.xml", "monitors.xml~",
	"user-dirs.dirs", "user-dirs.locale", "mimeapps.list", "lucid", "Claude", "nemo", "caja", "mate", "lxsession",
	"lxpanel", "openbox", "budgie-desktop", "cosmic", "pop-shell", "gtk-2.0", "gtk-3.0", "gtk-4.0", "fontconfig",
	"menus", "update-notifier", "mintupdate", "mintwelcome", "hypnotix", "evolution", "goa-1.0", "Trolltech.conf",
	"QtProject.conf", "xsettingsd", "enchant", "procps", "htop")
var skipShare = set("Trash", "recently-used.xbel", "flatpak", "Steam", "gvfs-metadata", "keyrings", "cinnamon", "nemo", "tracker3",
	"tracker", "gnome-shell", "applications", "sounds", "xorg", "lucid", "sddm", "zeitgeist", "baloo", "akonadi",
	"kactivitymanagerd", "pop-shop", "mintinstall", "ibus-typing-booster", "session_migration",
	"webkitgtk", "gstreamer-1.0", "Claude", "evolution")
var homeDot = []string{".mozilla", ".thunderbird", ".var/app", ".minecraft", ".wine", ".local/share/lutris", ".config/heroic",
	".vscode", ".obs-studio", ".audacity-data", ".blender", ".gimp-2.8", ".inkscape", ".darktable", ".kodi",
	".java", ".m2", ".npm", ".cargo", ".rustup", ".bashrc", ".profile", ".bash_aliases", ".zshrc", ".gitconfig",
	".vimrc", ".vim", ".tmux.conf", ".fonts", ".icons", ".themes", ".local/share/fonts", ".local/share/icons",
	".local/share/themes", ".local/bin", "snap/firefox/common/.mozilla", "snap/chromium/common/chromium"}
var keyDirs = []string{".ssh", ".gnupg", ".local/share/keyrings", ".pki"}
var cacheDirs = set("Cache", "cache", "Code Cache", "GPUCache", "ShaderCache", "cache2", "CacheStorage", "GrShaderCache", "DawnCache")
var junkTop = set("snap", "Steam", "lost+found", "Templates", "Public")
var browserDirs = [][2]string{{".mozilla/firefox", "Firefox"}, {".config/google-chrome", "Chrome"}, {".config/chromium", "Chromium"},
	{".config/BraveSoftware", "Brave"}, {".config/microsoft-edge", "Edge"}, {".config/vivaldi", "Vivaldi"}, {".config/opera", "Opera"},
	{"snap/firefox/common/.mozilla/firefox", "Firefox (snap)"}, {".var/app/org.mozilla.firefox", "Firefox (Flatpak)"},
	{".var/app/com.google.Chrome", "Chrome (Flatpak)"}, {".var/app/com.brave.Browser", "Brave (Flatpak)"}}

func isDir(p string) bool {
	st, err := os.Lstat(p)
	return err == nil && st.IsDir()
}

func exists(p string) bool {
	_, err := os.Lstat(p)
	return err == nil
}

// ------------------------------------------------------------------ the check

type checkItem struct {
	State string `json:"state"`
	Title string `json:"title"`
	Text  string `json:"text"`
}

type checkResult struct {
	Items  []checkItem `json:"items"`
	Distro string      `json:"distro"`
}

func distro() string {
	m := regexp.MustCompile(`(?m)^PRETTY_NAME="?([^"\n]+)"?`).FindStringSubmatch(readFile("/etc/os-release"))
	if m != nil {
		return m[1]
	}
	return "Linux"
}

func check() checkResult {
	r := checkResult{Distro: distro()}
	add := func(s, t, x string) { r.Items = append(r.Items, checkItem{s, t, x}) }
	add("ok", r.Distro, "Lucid Transfer packs your stuff from here. Nothing on this computer is moved, changed or deleted.")
	if sh("uname", "-m") == "x86_64" {
		add("ok", "Intel or AMD processor", "Lucid can be installed on this computer too.")
	} else {
		add("warn", "ARM processor", "Lucid runs on Intel and AMD computers. You can still pack your stuff here and bring it to a PC running Lucid.")
	}
	var kb float64
	fmt.Sscanf(regexp.MustCompile(`MemTotal:\s+(\d+)`).FindStringSubmatch(readFile("/proc/meminfo")+"MemTotal: 0")[1], "%f", &kb)
	gb := kb / (1 << 20)
	switch {
	case gb >= 12:
		add("ok", fmt.Sprintf("%.0f GB memory", gb), "Lucid keeps your apps ready to open fast with this much.")
	case gb >= 6:
		add("ok", fmt.Sprintf("%.0f GB memory", gb), "Lucid runs well. It squeezes memory on its own so it stays smooth.")
	default:
		add("warn", fmt.Sprintf("%.0f GB memory", gb), "Lucid runs, but heavy apps and big games need more memory.")
	}
	if _, err := exec.LookPath("steam"); err == nil && sh("pgrep", "-x", "steam") != "" {
		add("warn", "Steam is open", "Close Steam before packing games, so their files aren't changing while they're copied.")
	}
	return r
}

// ------------------------------------------------------------------ inventory

type item struct {
	ID    string `json:"id"`
	Name  string `json:"name"`
	Path  string `json:"path"`
	Size  int64  `json:"size"`
	Files int    `json:"files"`
}

type game struct {
	AppID  string `json:"appid"`
	Name   string `json:"name"`
	Dir    string `json:"dir"`
	Size   int64  `json:"size"`
	Lib    string `json:"-"`
	Compat bool   `json:"compat"`
}

type driveItem struct {
	Path string `json:"path"`
	Name string `json:"name"`
	Free int64  `json:"free"`
	FS   string `json:"fs"`
}

type inventory struct {
	Folders      []item      `json:"folders"`
	Extra        []item      `json:"extra"`
	Settings     []string    `json:"settings"`
	SettingsSize int64       `json:"settings_size"`
	Browsers     []string    `json:"browsers"`
	Keys         []string    `json:"keys"`
	Games        []game      `json:"games"`
	Pkgs         []string    `json:"pkgs"`
	Flatpaks     []string    `json:"flatpaks"`
	Wifi         []string    `json:"wifi"`
	Wallpaper    string      `json:"wallpaper"`
	Drives       []driveItem `json:"drives"`
	Distro       string      `json:"distro"`
}

func walkSize(root string, skipCache bool) (int64, int) {
	var t int64
	n := 0
	st, err := os.Lstat(root)
	if err != nil {
		return 0, 0
	}
	if st.Mode().IsRegular() {
		return st.Size(), 1
	}
	filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() && skipCache && cacheDirs[d.Name()] && p != root {
			return filepath.SkipDir
		}
		if d.Type().IsRegular() {
			if i, e := d.Info(); e == nil {
				t += i.Size()
				n++
			}
		}
		return nil
	})
	return t, n
}

func userDirs() map[string]string {
	out := map[string]string{}
	re := regexp.MustCompile(`(?m)^XDG_(\w+)_DIR="([^"]*)"`)
	for _, m := range re.FindAllStringSubmatch(readFile(filepath.Join(home, ".config", "user-dirs.dirs")), -1) {
		if id, ok := xdgKeys[m[1]]; ok {
			p := strings.ReplaceAll(m[2], "$HOME", home)
			if isDir(p) && filepath.Clean(p) != filepath.Clean(home) {
				out[id] = p
			}
		}
	}
	for _, f := range folderOrder {
		if _, ok := out[f]; !ok && isDir(filepath.Join(home, f)) {
			out[f] = filepath.Join(home, f)
		}
	}
	return out
}

func settingsItems() []string {
	var items []string
	have := map[string]bool{}
	for _, b := range []struct {
		base string
		skip map[string]bool
	}{{".config", skipConfig}, {".local/share", skipShare}} {
		ents, _ := os.ReadDir(filepath.Join(home, b.base))
		for _, e := range ents {
			if b.skip[e.Name()] || strings.HasPrefix(e.Name(), ".") || e.Type()&fs.ModeSymlink != 0 {
				continue
			}
			rel := b.base + "/" + e.Name()
			items = append(items, rel)
			have[rel] = true
		}
	}
	for _, rel := range homeDot {
		if exists(filepath.Join(home, rel)) && !have[rel] {
			items = append(items, rel)
		}
	}
	return items
}

func steamLibs() []string {
	var libs []string
	seen := map[string]bool{}
	addLib := func(p string) {
		r, err := filepath.EvalSymlinks(p)
		if err != nil || seen[r] || !isDir(r) {
			return
		}
		seen[r] = true
		libs = append(libs, r)
	}
	for _, base := range []string{".local/share/Steam", ".steam/steam", ".steam/debian-installation", ".var/app/com.valvesoftware.Steam/.local/share/Steam"} {
		sa := filepath.Join(home, base, "steamapps")
		if _, err := os.Stat(sa); err != nil {
			continue
		}
		addLib(sa)
		for _, m := range regexp.MustCompile(`"path"\s+"([^"]+)"`).FindAllStringSubmatch(readFile(filepath.Join(sa, "libraryfolders.vdf")), -1) {
			addLib(filepath.Join(m[1], "steamapps"))
		}
	}
	return libs
}

var skipApps = set("228980", "1070560", "1391110", "1628350")

func readGames(lib string) []game {
	var out []game
	files, _ := filepath.Glob(filepath.Join(lib, "appmanifest_*.acf"))
	re := regexp.MustCompile(`"(\w+)"\s+"([^"]*)"`)
	for _, f := range files {
		kv := map[string]string{}
		for _, m := range re.FindAllStringSubmatch(readFile(f), -1) {
			if _, ok := kv[m[1]]; !ok {
				kv[m[1]] = m[2]
			}
		}
		if kv["appid"] == "" || kv["installdir"] == "" || skipApps[kv["appid"]] ||
			strings.HasPrefix(kv["name"], "Proton") || strings.HasPrefix(kv["name"], "Steam Linux Runtime") {
			continue
		}
		if !isDir(filepath.Join(lib, "common", kv["installdir"])) {
			continue
		}
		var size int64
		fmt.Sscanf(kv["SizeOnDisk"], "%d", &size)
		name := kv["name"]
		if name == "" {
			name = kv["installdir"]
		}
		out = append(out, game{kv["appid"], name, kv["installdir"], size, lib, isDir(filepath.Join(lib, "compatdata", kv["appid"]))})
	}
	return out
}

var pkgSkip = regexp.MustCompile(`^(lib|linux-|firmware|gir1\.2|fonts-|language-|python3-|xserver|grub|shim|mint|ubuntu-|pop-)`)

// Apps you installed yourself with apt (not the ones the system came with). Fedora: dnf's list of your installs.
func packages() []string {
	status := readFile("/var/lib/dpkg/status")
	var mine []string
	if status != "" {
		pkgRe := regexp.MustCompile(`(?m)^Package: (\S+)`)
		installed := map[string]bool{}
		for _, b := range strings.Split(status, "\n\n") {
			if m := pkgRe.FindStringSubmatch(b); m != nil && strings.Contains(b, "Status: install ok installed") &&
				!strings.Contains(b, "\nEssential: yes") && !strings.Contains(b, "\nPriority: required") && !strings.Contains(b, "\nPriority: important") {
				installed[m[1]] = true
			}
		}
		notMine := map[string]bool{}
		for _, b := range strings.Split(readFile("/var/lib/apt/extended_states"), "\n\n") {
			if m := pkgRe.FindStringSubmatch(b); m != nil && strings.Contains(b, "Auto-Installed: 1") {
				notMine[m[1]] = true
			}
		}
		if f, err := os.Open("/var/log/installer/initial-status.gz"); err == nil {
			if z, err := gzip.NewReader(f); err == nil {
				b, _ := io.ReadAll(z)
				for _, m := range pkgRe.FindAllStringSubmatch(string(b), -1) {
					notMine[m[1]] = true
				}
			}
			f.Close()
		}
		for p := range installed {
			if !notMine[p] && !pkgSkip.MatchString(p) {
				mine = append(mine, p)
			}
		}
	} else if _, err := exec.LookPath("dnf"); err == nil {
		for _, l := range strings.Split(sh("dnf", "repoquery", "--userinstalled", "--qf", "%{name}\n"), "\n") {
			l = strings.TrimSpace(l)
			if l != "" && !pkgSkip.MatchString(l) {
				mine = append(mine, l)
			}
		}
	}
	sort.Strings(mine)
	if mine == nil {
		mine = []string{}
	}
	return mine
}

func flatpaks() []string {
	ids := []string{}
	for _, l := range strings.Split(sh("flatpak", "list", "--app", "--columns=application"), "\n") {
		if l = strings.TrimSpace(l); strings.Contains(l, ".") {
			ids = append(ids, l)
		}
	}
	return ids
}

func wifiNames() []string {
	var out []string
	for _, l := range strings.Split(sh("nmcli", "-t", "-f", "NAME,TYPE", "connection", "show"), "\n") {
		if strings.HasSuffix(l, ":802-11-wireless") {
			out = append(out, strings.ReplaceAll(strings.TrimSuffix(l, ":802-11-wireless"), `\:`, ":"))
		}
	}
	return out
}

func wallpaper() string {
	for _, k := range [][2]string{{"org.cinnamon.desktop.background", "picture-uri"}, {"org.gnome.desktop.background", "picture-uri"},
		{"org.mate.background", "picture-filename"}} {
		p := strings.TrimPrefix(strings.Trim(sh("gsettings", "get", k[0], k[1]), "'"), "file://")
		if st, err := os.Stat(p); p != "" && err == nil && st.Mode().IsRegular() {
			return p
		}
	}
	return ""
}

func drives() []driveItem {
	var out []driveItem
	for _, l := range strings.Split(readFile("/proc/self/mounts"), "\n") {
		f := strings.Fields(l)
		if len(f) < 3 {
			continue
		}
		mp := strings.ReplaceAll(f[1], `\040`, " ")
		if !strings.HasPrefix(mp, "/media/") && !strings.HasPrefix(mp, "/run/media/") && !strings.HasPrefix(mp, "/mnt/") {
			continue
		}
		var s syscall.Statfs_t
		if syscall.Statfs(mp, &s) != nil || syscall.Access(mp, 2) != nil {
			continue
		}
		out = append(out, driveItem{mp, filepath.Base(mp), int64(s.Bavail) * int64(s.Bsize), f[2]})
	}
	return out
}

func getInventory() inventory {
	inv := inventory{Folders: []item{}, Extra: []item{}, Browsers: []string{}, Keys: []string{}, Games: []game{},
		Wifi: []string{}, Pkgs: []string{}, Flatpaks: []string{}, Distro: distro()}
	ud := userDirs()
	known := map[string]bool{}
	for _, id := range folderOrder {
		if p, ok := ud[id]; ok {
			s, n := walkSize(p, false)
			inv.Folders = append(inv.Folders, item{id, filepath.Base(p), p, s, n})
			known[filepath.Clean(p)] = true
		}
	}
	ents, _ := os.ReadDir(home)
	for _, e := range ents {
		p := filepath.Join(home, e.Name())
		if strings.HasPrefix(e.Name(), ".") || junkTop[e.Name()] || !e.IsDir() || known[p] {
			continue
		}
		s, n := walkSize(p, false)
		inv.Extra = append(inv.Extra, item{e.Name(), e.Name(), p, s, n})
	}
	inv.Settings = settingsItems()
	for _, rel := range inv.Settings {
		s, _ := walkSize(filepath.Join(home, rel), true)
		inv.SettingsSize += s
	}
	for _, b := range browserDirs {
		if isDir(filepath.Join(home, b[0])) {
			inv.Browsers = append(inv.Browsers, b[1])
		}
	}
	for _, k := range keyDirs {
		if exists(filepath.Join(home, k)) {
			inv.Keys = append(inv.Keys, k)
		}
	}
	for _, lib := range steamLibs() {
		inv.Games = append(inv.Games, readGames(lib)...)
	}
	sort.Slice(inv.Games, func(i, j int) bool { return strings.ToLower(inv.Games[i].Name) < strings.ToLower(inv.Games[j].Name) })
	inv.Pkgs = packages()
	inv.Flatpaks = flatpaks()
	inv.Wifi = wifiNames()
	inv.Wallpaper = wallpaper()
	inv.Drives = drives()
	return inv
}

// ------------------------------------------------------------------ locking (same lock as Windows and Mac)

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

func seal(plain []byte, code, magic string) ([]byte, error) {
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
	out := append([]byte(magic), salt...)
	out = append(out, nonce...)
	return g.Seal(out, nonce, plain, []byte(magic)), nil
}

// Wi-Fi passwords: your desktop may ask for your password to let Lucid Transfer read them.
func readWifi(names []string) []wifiNet {
	var nets []wifiNet
	for _, n := range names {
		out, err := exec.Command("nmcli", "-s", "-g", "802-11-wireless.ssid,802-11-wireless-security.psk,802-11-wireless-security.key-mgmt",
			"connection", "show", n).Output()
		if err != nil {
			continue
		}
		v := strings.Split(strings.TrimRight(string(out), "\n"), "\n")
		for len(v) < 3 {
			v = append(v, "")
		}
		ssid := v[0]
		if ssid == "" {
			ssid = n
		}
		auth := "WPA2PSK"
		switch {
		case v[2] == "":
			auth = "open"
		case strings.Contains(v[2], "sae"):
			auth = "WPA3SAE"
		case strings.Contains(v[2], "eap"):
			continue // work/school Wi-Fi: sign in once by hand on Lucid
		}
		nets = append(nets, wifiNet{ssid, v[1], auth})
	}
	return nets
}

// Keys: SSH, GPG, login keyrings — packed into one locked file.
func packKeys(rels []string) ([]byte, error) {
	var buf bytes.Buffer
	tw := tar.NewWriter(&buf)
	for _, rel := range rels {
		ok := false
		for _, k := range keyDirs {
			if rel == k {
				ok = true
			}
		}
		if !ok {
			continue
		}
		root := filepath.Join(home, rel)
		filepath.WalkDir(root, func(p string, d fs.DirEntry, err error) error {
			if err != nil || !(d.IsDir() || d.Type().IsRegular()) {
				return nil
			}
			info, err := d.Info()
			if err != nil {
				return nil
			}
			r, _ := filepath.Rel(home, p)
			h, _ := tar.FileInfoHeader(info, "")
			h.Name = filepath.ToSlash(r)
			h.Uid, h.Gid, h.Uname, h.Gname = 0, 0, "", ""
			if d.IsDir() {
				h.Name += "/"
				return tw.WriteHeader(h)
			}
			b, err := os.ReadFile(p)
			if err != nil {
				return nil
			}
			h.Size = int64(len(b))
			if tw.WriteHeader(h) == nil {
				tw.Write(b)
			}
			return nil
		})
	}
	if err := tw.Close(); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}

// ------------------------------------------------------------------ packing

type packRequest struct {
	Drive     string   `json:"drive"`
	Folders   []string `json:"folders"`
	Extra     []string `json:"extra"`
	Settings  bool     `json:"settings"`
	Keys      bool     `json:"keys"`
	Games     []string `json:"games"`
	Wifi      []string `json:"wifi"`
	Wallpaper bool     `json:"wallpaper"`
}

type job struct {
	src, dst  string
	skipCache bool
}

func pack(req packRequest) {
	defer running.Store(false)
	fail := func(m string) { emit(map[string]interface{}{"type": "terror", "message": m}) }
	inv := getInventory()
	ok := false
	fat := false
	for _, d := range inv.Drives {
		if d.Path == req.Drive {
			ok = true
			fat = d.FS == "vfat" || d.FS == "msdos"
		}
	}
	if !ok {
		fail("Pick a USB or external drive to save to.")
		return
	}
	dest := filepath.Join(req.Drive, packName)
	if err := os.MkdirAll(dest, 0755); err != nil {
		fail("Can't write to that drive. Is it locked or full?")
		return
	}
	host, _ := os.Hostname()
	man := map[string]interface{}{"version": 1, "from": "Linux", "distro": inv.Distro, "made": time.Now().Format("2006-01-02 15:04"),
		"computer": host, "user": os.Getenv("USER"), "apps": []interface{}{}, "browsers": inv.Browsers,
		"pkgs": inv.Pkgs, "flatpaks": inv.Flatpaks}
	wantF, wantX, wantG := set(req.Folders...), set(req.Extra...), set(req.Games...)
	var jobs []job
	var total int64
	folders := map[string]string{}
	for _, f := range inv.Folders {
		if wantF[f.ID] {
			jobs = append(jobs, job{f.Path, filepath.Join(dest, "files", f.ID), false})
			folders[f.ID] = "files/" + f.ID
			total += f.Size
		}
	}
	extra := map[string]string{}
	for _, f := range inv.Extra {
		if wantX[f.ID] {
			jobs = append(jobs, job{f.Path, filepath.Join(dest, "extra", f.ID), false})
			extra[f.ID] = "extra/" + f.ID
			total += f.Size
		}
	}
	man["folders"], man["extra"] = folders, extra
	if req.Settings {
		for _, rel := range inv.Settings {
			jobs = append(jobs, job{filepath.Join(home, rel), filepath.Join(dest, "home", rel), true})
		}
		man["settings"] = inv.Settings
		total += inv.SettingsSize
	}
	var games []game
	var userdata string
	for _, g := range inv.Games {
		if wantG[g.AppID] {
			games = append(games, g)
			jobs = append(jobs, job{filepath.Join(g.Lib, "common", g.Dir), filepath.Join(dest, "steam", "common", g.Dir), false})
			if g.Compat {
				jobs = append(jobs, job{filepath.Join(g.Lib, "compatdata", g.AppID), filepath.Join(dest, "steam", "compatdata", g.AppID), false})
			}
			total += g.Size
			if userdata == "" {
				if u := filepath.Join(filepath.Dir(g.Lib), "userdata"); isDir(u) {
					userdata = u
				}
			}
		}
	}
	if userdata != "" {
		jobs = append(jobs, job{userdata, filepath.Join(dest, "steam", "userdata"), true})
	}
	man["games"] = games
	var s syscall.Statfs_t
	syscall.Statfs(req.Drive, &s)
	if free := int64(s.Bavail) * int64(s.Bsize); total > free {
		fail(fmt.Sprintf("That's %.1f GB, but the drive only has %.1f GB free. Pick less, or use a bigger drive.", float64(total)/1e9, float64(free)/1e9))
		return
	}
	code := ""
	if len(req.Wifi) > 0 {
		emit(map[string]interface{}{"type": "tprogress", "phase": "Wi-Fi", "file": "Your desktop may ask for your password to read Wi-Fi passwords"})
		if nets := readWifi(req.Wifi); len(nets) > 0 {
			code = newCode()
			plain, _ := json.Marshal(nets)
			if b, err := seal(plain, code, "LUCIDWIFI1"); err == nil && os.WriteFile(filepath.Join(dest, "wifi.lucid"), b, 0600) == nil {
				man["wifi"] = "wifi.lucid"
				man["wifi_count"] = len(nets)
			}
		}
	}
	if req.Keys && len(inv.Keys) > 0 {
		emit(map[string]interface{}{"type": "tprogress", "phase": "Keys", "file": "Locking your keys"})
		if code == "" {
			code = newCode()
		}
		if plain, err := packKeys(inv.Keys); err == nil {
			if b, err := seal(plain, code, "LUCIDKEYS1"); err == nil && os.WriteFile(filepath.Join(dest, "keys.lucid"), b, 0600) == nil {
				man["keys_file"] = "keys.lucid"
			}
		}
	}
	if code != "" {
		emit(map[string]interface{}{"type": "tcode", "code": code})
	}
	if req.Wallpaper && inv.Wallpaper != "" {
		out := filepath.Join(dest, "wallpaper"+strings.ToLower(filepath.Ext(inv.Wallpaper)))
		if copyFile(inv.Wallpaper, out) == nil {
			man["wallpaper"] = filepath.Base(out)
		}
	}
	var done int64
	var skipped, execs []string
	start := time.Now()
	last := time.Time{}
	buf := make([]byte, 4<<20)
	homeOut := filepath.Join(dest, "home")
	for _, j := range jobs {
		st, err := os.Lstat(j.src)
		if err != nil {
			continue
		}
		if st.Mode().IsRegular() { // a single settings file (.bashrc, .gitconfig...)
			if e := copyFile(j.src, j.dst); e != nil {
				skipped = append(skipped, j.src)
			}
			done += st.Size()
			continue
		}
		filepath.WalkDir(j.src, func(p string, d fs.DirEntry, err error) error {
			if cancel.Load() {
				return filepath.SkipAll
			}
			if err != nil {
				skipped = append(skipped, p)
				return nil
			}
			rel, _ := filepath.Rel(j.src, p)
			out := filepath.Join(j.dst, rel)
			if d.IsDir() {
				if j.skipCache && cacheDirs[d.Name()] && p != j.src {
					return filepath.SkipDir
				}
				os.MkdirAll(out, 0755)
				return nil
			}
			if !d.Type().IsRegular() { // links, sockets, lock files: not data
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
			if info.Mode()&0111 != 0 && strings.HasPrefix(out, homeOut+string(os.PathSeparator)) {
				r, _ := filepath.Rel(homeOut, out)
				execs = append(execs, filepath.ToSlash(r))
			}
			if o, err := os.Stat(out); err == nil && o.Size() == info.Size() && o.ModTime().Equal(info.ModTime()) {
				done += info.Size()
				return nil
			}
			emit(map[string]interface{}{"type": "tfile", "file": rel})
			if err := copyWith(p, out, info, buf, func(n int64) {
				done += n
				if time.Since(last) > 250*time.Millisecond {
					last = time.Now()
					bps := float64(done) / time.Since(start).Seconds()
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
	for _, g := range games {
		copyFile(filepath.Join(g.Lib, "appmanifest_"+g.AppID+".acf"), filepath.Join(dest, "steam", "appmanifest_"+g.AppID+".acf"))
	}
	if len(execs) > 0 {
		man["exec"] = execs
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
		"Lucid's Welcome screen (or Settings > Accounts > Lucid Transfer) brings in your files, app settings, games, Wi-Fi and wallpaper, "+
		"and gets your apps back.\n\nNothing was removed from your old computer. Wi-Fi passwords and keys are locked with the code you were shown.\n"), 0644)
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
	os.Chmod(dst, info.Mode().Perm())
	os.Chtimes(dst, info.ModTime(), info.ModTime())
	return nil
}

// ------------------------------------------------------------------ the web page (this computer only)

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
	mux.HandleFunc("/api/open", authed(func(w http.ResponseWriter, r *http.Request) {
		p := filepath.Clean(r.URL.Query().Get("p"))
		for _, d := range drives() {
			if p == filepath.Join(d.Path, packName) {
				exec.Command("xdg-open", p).Start()
			}
		}
		jsonOut(w, true)
	}))
	mux.HandleFunc("/api/quit", authed(func(w http.ResponseWriter, r *http.Request) {
		jsonOut(w, true)
		go func() { time.Sleep(300 * time.Millisecond); os.Exit(0) }()
	}))
	url := fmt.Sprintf("http://%s/?k=%s", ln.Addr().String(), token)
	lastSeen.Store(time.Now().Unix())
	go func() {
		// Closes on its own if the page has been closed for a while and nothing is running.
		for range time.Tick(time.Minute) {
			if !running.Load() && time.Now().Unix()-lastSeen.Load() > 20*60 {
				os.Exit(0)
			}
		}
	}()
	if len(os.Args) > 1 && os.Args[1] == "--print-url" {
		fmt.Println(url)
	} else {
		exec.Command("xdg-open", url).Start()
	}
	srv := &http.Server{Handler: mux, ReadHeaderTimeout: 10 * time.Second}
	srv.Serve(ln)
}
