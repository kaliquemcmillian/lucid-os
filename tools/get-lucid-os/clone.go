//go:build windows

// "Bring my Windows": a slim clone of this Windows for Lucid's Windows-in-a-box.
// Takes Windows, your programs and their settings. Leaves out your personal folders (they go to
// Lucid itself), Steam games, and junk (temp files, caches, pagefile, old updates).
// Runs as admin in a separate copy of this program (Windows asks once), and writes its progress
// to a small file the window reads.
package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

const virtioURL = "https://fedorapeople.org/groups/virt/virtio-win/direct-downloads/stable-virtio/virtio-win.iso"

const wimScript = `[ExclusionList]
\$ntfs.log
\hiberfil.sys
\pagefile.sys
\swapfile.sys
\System Volume Information
\RECYCLER
\$Recycle.Bin
\$WINDOWS.~BT
\$WINDOWS.~WS
\Windows.old
\Windows\CSC
\Windows\SoftwareDistribution\Download
\Windows\Temp\*
\Windows\Prefetch\*
\Windows\Logs\*
\ProgramData\Microsoft\Windows\WER\*
\ProgramData\Microsoft\Windows Defender\Scans\*
\Users\*\Desktop\*
\Users\*\Documents\*
\Users\*\Downloads\*
\Users\*\Pictures\*
\Users\*\Music\*
\Users\*\Videos\*
\Users\*\OneDrive\*
\Users\*\OneDrive - *\*
\Users\*\AppData\Local\Temp\*
\Users\*\AppData\Local\CrashDumps\*
\Users\*\AppData\Local\Microsoft\Windows\INetCache\*
\Users\*\AppData\Local\Google\Chrome\User Data\*\Cache\*
\Users\*\AppData\Local\Microsoft\Edge\User Data\*\Cache\*
\Program Files (x86)\Steam\steamapps\common\*
\Program Files (x86)\Steam\steamapps\shadercache\*
\Program Files (x86)\Steam\steamapps\downloading\*
`

// ------------------------------------------------------------------ estimate (no admin needed)

type cloneEstimate struct {
	Bytes  int64  `json:"bytes"`  // about how big the clone will be
	Need   int64  `json:"need"`   // free space needed while it's made
	Reason string `json:"reason"` // why it can't be done here, if it can't
}

func estimateClone(inv inventory) cloneEstimate {
	sys := os.Getenv("SystemDrive")
	root, _ := windows.UTF16PtrFromString(sys + `\`)
	var free, total, tf uint64
	windows.GetDiskFreeSpaceEx(root, &free, &total, &tf)
	used := int64(total - tf)
	for _, f := range inv.Folders {
		if strings.EqualFold(filepath.VolumeName(f.Path), sys) {
			used -= f.Size
		}
	}
	for _, g := range inv.Games {
		if strings.EqualFold(filepath.VolumeName(g.Lib), sys) {
			used -= g.Size
		}
	}
	for _, p := range []string{`\pagefile.sys`, `\hiberfil.sys`, `\swapfile.sys`} {
		if st, err := os.Stat(sys + p); err == nil {
			used -= st.Size()
		}
	}
	if used < 15e9 {
		used = 15e9
	}
	est := cloneEstimate{Bytes: used, Need: used + used*6/10 + 1e9} // the clone + a packed copy made on the way
	if runtime64() == false {
		est.Reason = "This Windows isn't 64-bit."
	}
	return est
}

func runtime64() bool { return strings.Contains(strings.ToLower(os.Getenv("PROCESSOR_ARCHITECTURE")+os.Getenv("PROCESSOR_ARCHITEW6432")), "64") }

// ------------------------------------------------------------------ starting it (asks Windows for admin)

func (a *app) runCloneElevated(dest string, emit func(map[string]interface{})) error {
	self, _ := os.Executable()
	status := filepath.Join(os.TempDir(), fmt.Sprintf("lucid-clone-%d.log", time.Now().UnixNano()))
	os.Remove(status)
	args := fmt.Sprintf(`--clone "%s" "%s"`, dest, status)
	var sei struct {
		cbSize       uint32
		fMask        uint32
		hwnd         uintptr
		lpVerb       *uint16
		lpFile       *uint16
		lpParameters *uint16
		lpDirectory  *uint16
		nShow        int32
		hInstApp     uintptr
		lpIDList     uintptr
		lpClass      *uint16
		hkeyClass    uintptr
		dwHotKey     uint32
		hIcon        uintptr
		hProcess     windows.Handle
	}
	sei.cbSize = uint32(unsafe.Sizeof(sei))
	sei.fMask = 0x40 // SEE_MASK_NOCLOSEPROCESS
	sei.lpVerb, _ = windows.UTF16PtrFromString("runas")
	sei.lpFile, _ = windows.UTF16PtrFromString(self)
	sei.lpParameters, _ = windows.UTF16PtrFromString(args)
	sei.nShow = 0
	proc := shell32.NewProc("ShellExecuteExW")
	if r, _, _ := proc.Call(uintptr(unsafe.Pointer(&sei))); r == 0 || sei.hProcess == 0 {
		return errors.New("Windows didn't give permission to make the clone")
	}
	defer windows.CloseHandle(sei.hProcess)
	// Follow the progress file until the admin copy finishes.
	var off int64
	for {
		ev, _ := windows.WaitForSingleObject(sei.hProcess, 500)
		if f, err := os.Open(status); err == nil {
			f.Seek(off, 0)
			sc := bufio.NewScanner(f)
			for sc.Scan() {
				off += int64(len(sc.Bytes())) + 1
				var m map[string]interface{}
				if json.Unmarshal(sc.Bytes(), &m) == nil {
					emit(m)
				}
			}
			f.Close()
		}
		if a.cancel.Load() {
			os.WriteFile(status+".stop", []byte("1"), 0644)
		}
		if ev == windows.WAIT_OBJECT_0 {
			break
		}
	}
	var code uint32
	windows.GetExitCodeProcess(sei.hProcess, &code)
	os.Remove(status)
	if code != 0 {
		return errors.New("the clone didn't finish")
	}
	return nil
}

// ------------------------------------------------------------------ the admin side

type cloner struct {
	dest, status string
	out          *os.File
	shadowID     string
	link         string
	vdisk        string
	sysL, winL   string
	isoPath      string
	isoMounted   bool
	hiveLoaded   []string
}

func (c *cloner) say(m map[string]interface{}) {
	b, _ := json.Marshal(m)
	c.out.Write(append(b, '\n'))
	c.out.Sync()
}

func (c *cloner) step(phase, text string) {
	c.say(map[string]interface{}{"type": "cprogress", "phase": phase, "file": text})
}

func (c *cloner) stopped() bool {
	_, err := os.Stat(c.status + ".stop")
	return err == nil
}

func runHidden(name string, args ...string) (string, error) {
	cmd := hidden(name, args...)
	b, err := cmd.CombinedOutput()
	return string(b), err
}

// runProgress runs a tool that prints percentages and passes them on.
func (c *cloner) runProgress(phase string, name string, args ...string) error {
	cmd := hidden(name, args...)
	pipe, _ := cmd.StdoutPipe()
	cmd.Stderr = cmd.Stdout
	if err := cmd.Start(); err != nil {
		return err
	}
	rx := regexp.MustCompile(`(\d{1,3}(?:\.\d)?)%`)
	buf := make([]byte, 4096)
	var tail strings.Builder
	last := -1.0
	for {
		n, err := pipe.Read(buf)
		if n > 0 {
			s := string(buf[:n])
			tail.WriteString(s)
			if m := rx.FindAllStringSubmatch(s, -1); len(m) > 0 {
				p, _ := strconv.ParseFloat(m[len(m)-1][1], 64)
				if p != last {
					last = p
					c.say(map[string]interface{}{"type": "cprogress", "phase": phase, "pct": p})
				}
			}
		}
		if c.stopped() {
			cmd.Process.Kill()
			return errors.New("stopped")
		}
		if err == io.EOF || err != nil {
			break
		}
	}
	if err := cmd.Wait(); err != nil {
		t := tail.String()
		if len(t) > 800 {
			t = t[len(t)-800:]
		}
		return fmt.Errorf("%s: %s", phase, strings.TrimSpace(t))
	}
	return nil
}

func freeLetter(skip string) string {
	mask, _ := windows.GetLogicalDrives()
	for i := 25; i >= 7; i-- { // Z: down to H:
		l := string(rune('A' + i))
		if mask&(1<<uint(i)) == 0 && l != skip {
			return l
		}
	}
	return ""
}

func (c *cloner) cleanup() {
	for _, h := range c.hiveLoaded {
		runHidden("reg", "unload", h)
	}
	if c.isoMounted {
		powershell(fmt.Sprintf(`Dismount-DiskImage -ImagePath '%s'`, c.isoPath))
	}
	if c.vdisk != "" {
		script := filepath.Join(os.TempDir(), "lucid-detach.txt")
		os.WriteFile(script, []byte(fmt.Sprintf("select vdisk file=\"%s\"\r\ndetach vdisk\r\n", c.vdisk)), 0644)
		runHidden("diskpart", "/s", script)
		os.Remove(script)
	}
	if c.link != "" {
		os.Remove(c.link)
	}
	if c.shadowID != "" {
		runHidden("vssadmin", "delete", "shadows", "/shadow="+c.shadowID, "/quiet")
	}
	os.Remove(filepath.Join(c.dest, "windows-temp.wim"))
}

func cloneMain(dest, status string) int {
	f, err := os.OpenFile(status, os.O_CREATE|os.O_WRONLY|os.O_APPEND, 0644)
	if err != nil {
		return 2
	}
	c := &cloner{dest: dest, status: status, out: f}
	defer f.Close()
	defer c.cleanup()
	if err := c.run(); err != nil {
		os.Remove(filepath.Join(dest, "windows.vhdx"))
		c.say(map[string]interface{}{"type": "cerror", "message": err.Error()})
		return 1
	}
	return 0
}

func (c *cloner) run() error {
	sys := os.Getenv("SystemDrive") // C:
	os.MkdirAll(c.dest, 0755)

	// 1. A frozen snapshot of Windows as it is right now (works while Windows runs, BitLocker included).
	c.step("Snapshot", "Taking a snapshot of Windows")
	out := powershell(fmt.Sprintf(`$r=(Get-WmiObject -List Win32_ShadowCopy).Create('%s\','ClientAccessible');`+
		`$s=Get-WmiObject Win32_ShadowCopy | ? {$_.ID -eq $r.ShadowID}; "$($s.ID)|$($s.DeviceObject)"`, sys))
	parts := strings.SplitN(strings.TrimSpace(out), "|", 2)
	if len(parts) != 2 || parts[1] == "" {
		return errors.New("Windows couldn't take a snapshot of itself (Volume Shadow Copy is turned off)")
	}
	c.shadowID = parts[0]
	c.link = sys + `\LucidShadow`
	os.Remove(c.link)
	if o, err := runHidden("cmd", "/c", "mklink", "/d", c.link, parts[1]+`\`); err != nil {
		return fmt.Errorf("couldn't open the snapshot: %s", o)
	}

	// 2. Pack only what Windows needs into a temporary image.
	ini := filepath.Join(os.TempDir(), "lucid-wimscript.ini")
	os.WriteFile(ini, []byte(strings.ReplaceAll(wimScript, "\n", "\r\n")), 0644)
	wim := filepath.Join(c.dest, "windows-temp.wim")
	os.Remove(wim)
	c.step("Copying Windows", "Windows, your programs and their settings")
	if err := c.runProgress("Copying Windows", "dism", "/Capture-Image", "/ImageFile:"+wim, "/CaptureDir:"+c.link+`\`,
		"/Name:Lucid", "/Compress:fast", "/ConfigFile:"+ini); err != nil {
		return err
	}
	os.Remove(c.link)
	c.link = ""
	runHidden("vssadmin", "delete", "shadows", "/shadow="+c.shadowID, "/quiet")
	c.shadowID = ""

	// 3. A virtual drive for Lucid's Windows box, growing only as it fills.
	st, _ := os.Stat(wim)
	sizeMB := int64(65536)
	if st != nil {
		if want := st.Size()*3/1e6 + 30000; want > sizeMB {
			sizeMB = want
		}
	}
	c.sysL, c.winL = freeLetter(""), ""
	c.winL = freeLetter(c.sysL)
	if c.sysL == "" || c.winL == "" {
		return errors.New("no free drive letters to build the clone")
	}
	c.vdisk = filepath.Join(c.dest, "windows.vhdx")
	os.Remove(c.vdisk)
	c.step("Building the drive", "Making the drive for Lucid's Windows")
	dp := fmt.Sprintf("create vdisk file=\"%s\" maximum=%d type=expandable\r\nselect vdisk file=\"%s\"\r\nattach vdisk\r\nconvert gpt\r\n"+
		"create partition efi size=260\r\nformat quick fs=fat32 label=\"System\"\r\nassign letter=%s\r\n"+
		"create partition msr size=16\r\ncreate partition primary\r\nformat quick fs=ntfs label=\"Windows\"\r\nassign letter=%s\r\n",
		c.vdisk, sizeMB, c.vdisk, c.sysL, c.winL)
	script := filepath.Join(os.TempDir(), "lucid-diskpart.txt")
	os.WriteFile(script, []byte(dp), 0644)
	if o, err := runHidden("diskpart", "/s", script); err != nil {
		return fmt.Errorf("couldn't make the virtual drive: %s", lastLines(o, 4))
	}
	os.Remove(script)
	W := c.winL + `:\`

	// 4. Put Windows onto it.
	c.step("Setting up", "Putting Windows onto the new drive")
	if err := c.runProgress("Setting up", "dism", "/Apply-Image", "/ImageFile:"+wim, "/Index:1", "/ApplyDir:"+W); err != nil {
		return err
	}
	os.Remove(wim)

	// 5. Drivers so Windows runs fast in the box (open source, from Fedora).
	c.step("Box drivers", "Downloading the drivers Windows needs in the box (about 700 MB)")
	c.isoPath = filepath.Join(os.TempDir(), "lucid-virtio-win.iso")
	if err := c.download(virtioURL, c.isoPath); err != nil {
		return errors.New("couldn't download the box drivers. Check your internet and try again")
	}
	drv := strings.TrimSpace(powershell(fmt.Sprintf(`(Mount-DiskImage -ImagePath '%s' -PassThru | Get-Volume).DriveLetter`, c.isoPath)))
	if drv == "" {
		return errors.New("couldn't open the box drivers")
	}
	c.isoMounted = true
	osdir := "w10"
	if build := windowsBuild(); build >= 22000 {
		osdir = "w11"
	}
	for _, d := range []string{"viostor", "vioscsi", "NetKVM", "Balloon", "vioserial", "viorng", "qxldod", "viogpudo", "vioinput"} {
		for _, v := range []string{osdir, "w10"} {
			p := fmt.Sprintf(`%s:\%s\%s\amd64`, drv, d, v)
			if _, err := os.Stat(p); err == nil {
				runHidden("dism", "/Image:"+W, "/Add-Driver", "/Driver:"+p)
				break
			}
		}
	}
	powershell(fmt.Sprintf(`Dismount-DiskImage -ImagePath '%s'`, c.isoPath))
	c.isoMounted = false
	os.Remove(c.isoPath)

	// 6. Make it start.
	c.step("Making it start", "Setting up Windows' start-up files")
	if o, err := runHidden(filepath.Join(os.Getenv("SystemRoot"), `System32\bcdboot.exe`), W+"Windows", "/s", c.sysL+":", "/f", "UEFI"); err != nil {
		return fmt.Errorf("couldn't set up Windows' start-up files: %s", lastLines(o, 3))
	}

	// 7. Settings in the clone only (your real Windows isn't touched):
	//    app windows on (Remote Desktop, reachable only from Lucid), no fast-startup,
	//    and your Documents, Pictures… point to your Lucid folders.
	c.step("Finishing", "Connecting the clone to Lucid")
	c.tweakHives(W)

	user := os.Getenv("USERNAME")
	info := map[string]interface{}{
		"file": "windows.vhdx", "user": user, "made": time.Now().Format("2006-01-02 15:04"),
		"build": windowsBuild(), "edition": windowsEdition(), "ms_account": msAccount(),
	}
	if st, err := os.Stat(c.vdisk); err == nil {
		info["bytes"] = st.Size()
	}
	b, _ := json.MarshalIndent(info, "", "  ")
	os.WriteFile(filepath.Join(c.dest, "windows-clone.json"), b, 0644)
	c.say(map[string]interface{}{"type": "cdone", "bytes": info["bytes"]})
	return nil
}

func (c *cloner) download(url, dst string) error {
	if st, err := os.Stat(dst); err == nil && st.Size() > 300e6 {
		return nil
	}
	resp, err := http.Get(url)
	if err != nil || resp.StatusCode != 200 {
		return errors.New("download failed")
	}
	defer resp.Body.Close()
	f, err := os.Create(dst + ".part")
	if err != nil {
		return err
	}
	var done int64
	buf := make([]byte, 1<<20)
	last := time.Now()
	for {
		n, rerr := resp.Body.Read(buf)
		if n > 0 {
			f.Write(buf[:n])
			done += int64(n)
			if time.Since(last) > 300*time.Millisecond && resp.ContentLength > 0 {
				last = time.Now()
				c.say(map[string]interface{}{"type": "cprogress", "phase": "Box drivers", "pct": float64(done) * 100 / float64(resp.ContentLength)})
			}
		}
		if c.stopped() {
			f.Close()
			return errors.New("stopped")
		}
		if rerr != nil {
			break
		}
	}
	f.Close()
	return os.Rename(dst+".part", dst)
}

func (c *cloner) tweakHives(W string) {
	load := func(key, file string) bool {
		if _, err := runHidden("reg", "load", key, file); err == nil {
			c.hiveLoaded = append(c.hiveLoaded, key)
			return true
		}
		return false
	}
	add := func(key, name, typ, val string) { runHidden("reg", "add", key, "/v", name, "/t", typ, "/d", val, "/f") }

	if load(`HKLM\LucidSYS`, W+`Windows\System32\config\SYSTEM`) {
		for _, cs := range []string{"ControlSet001", "ControlSet002"} {
			add(`HKLM\LucidSYS\`+cs+`\Control\Terminal Server`, "fDenyTSConnections", "REG_DWORD", "0")
			add(`HKLM\LucidSYS\`+cs+`\Control\Session Manager\Power`, "HiberbootEnabled", "REG_DWORD", "0")
			// Turn on the Remote Desktop firewall rules (they only matter inside the box).
			k, err := registry.OpenKey(registry.LOCAL_MACHINE, `LucidSYS\`+cs+`\Services\SharedAccess\Parameters\FirewallPolicy\FirewallRules`, registry.READ|registry.SET_VALUE)
			if err == nil {
				names, _ := k.ReadValueNames(-1)
				for _, n := range names {
					if strings.HasPrefix(n, "RemoteDesktop-") {
						v, _, err := k.GetStringValue(n)
						if err == nil {
							k.SetStringValue(n, strings.Replace(v, "Active=FALSE", "Active=TRUE", 1))
						}
					}
				}
				k.Close()
			}
		}
	}
	if load(`HKLM\LucidSW`, W+`Windows\System32\config\SOFTWARE`) {
		add(`HKLM\LucidSW\Microsoft\Windows NT\CurrentVersion\Terminal Server\TSAppAllowList`, "fDisabledAllowList", "REG_DWORD", "1")
		add(`HKLM\LucidSW\Policies\Microsoft\Windows NT\Terminal Services`, "fAllowUnlistedRemotePrograms", "REG_DWORD", "1")
	}
	user := os.Getenv("USERNAME")
	if load(`HKU\LucidUser`, W+`Users\`+user+`\NTUSER.DAT`) {
		k := `HKU\LucidUser\Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders`
		for name, folder := range map[string]string{
			"Personal": "Documents", "My Pictures": "Pictures", "My Music": "Music", "My Video": "Videos",
			"Desktop": "Desktop", "{374DE290-123F-4565-9164-39C4925E467B}": "Downloads",
		} {
			add(k, name, "REG_EXPAND_SZ", `\\tsclient\home\`+folder)
		}
	}
	for i := len(c.hiveLoaded) - 1; i >= 0; i-- {
		runHidden("reg", "unload", c.hiveLoaded[i])
	}
	c.hiveLoaded = nil
}

func lastLines(s string, n int) string {
	l := strings.Split(strings.TrimSpace(s), "\n")
	if len(l) > n {
		l = l[len(l)-n:]
	}
	return strings.TrimSpace(strings.Join(l, " "))
}

func windowsBuild() int {
	k, err := registry.OpenKey(registry.LOCAL_MACHINE, `SOFTWARE\Microsoft\Windows NT\CurrentVersion`, registry.READ)
	if err != nil {
		return 0
	}
	defer k.Close()
	s, _, _ := k.GetStringValue("CurrentBuildNumber")
	n, _ := strconv.Atoi(s)
	return n
}

func windowsEdition() string {
	k, err := registry.OpenKey(registry.LOCAL_MACHINE, `SOFTWARE\Microsoft\Windows NT\CurrentVersion`, registry.READ)
	if err != nil {
		return ""
	}
	defer k.Close()
	s, _, _ := k.GetStringValue("ProductName")
	if windowsBuild() >= 22000 {
		s = strings.Replace(s, "Windows 10", "Windows 11", 1)
	}
	return s
}

func msAccount() bool {
	out, _ := runHidden("whoami", "/upn")
	return strings.Contains(out, "@")
}
