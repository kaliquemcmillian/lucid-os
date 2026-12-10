//go:build windows

package main

import (
	"bufio"
	"crypto/sha256"
	_ "embed"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"
	"unsafe"

	webview2 "github.com/jchv/go-webview2"
	"golang.org/x/sys/windows"
)

//go:embed ui/index.html
var indexHTML string

const base = "https://github.com/kaliquemcmillian/lucid-os/releases/latest/download/"

var (
	user32        = windows.NewLazySystemDLL("user32.dll")
	procDpi       = user32.NewProc("GetDpiForSystem")
	shell32       = windows.NewLazySystemDLL("shell32.dll")
	procShellExec = shell32.NewProc("ShellExecuteW")
)

type manifest struct {
	Version string
	Size    int64
	Parts   []string
}

type app struct {
	w       webview2.WebView
	mu      sync.Mutex
	running bool
	cancel  atomic.Bool
}

func (a *app) emit(v interface{}) {
	b, _ := json.Marshal(v)
	s := string(b)
	a.w.Dispatch(func() { a.w.Eval("window.gl && gl.on(" + s + ")") })
}

func desktopDir() string {
	if p, err := windows.KnownFolderPath(windows.FOLDERID_Desktop, 0); err == nil && p != "" {
		return p
	}
	h, _ := os.UserHomeDir()
	return filepath.Join(h, "Desktop")
}

func isoPath() string { return filepath.Join(desktopDir(), "Lucid OS.iso") }

var client = &http.Client{Timeout: 0}

func getText(url string) (string, error) {
	c := &http.Client{Timeout: 30 * time.Second}
	resp, err := c.Get(url)
	if err != nil {
		return "", errors.New("couldn't reach GitHub. Check your internet connection")
	}
	defer resp.Body.Close()
	if resp.StatusCode == 404 {
		return "", errors.New("Lucid OS hasn't been published on GitHub yet. Try again later")
	}
	if resp.StatusCode != 200 {
		return "", fmt.Errorf("GitHub answered with error %d", resp.StatusCode)
	}
	b, err := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	return string(b), err
}

func fetchManifest() (*manifest, string, error) {
	txt, err := getText(base + "Lucid-OS-amd64.manifest")
	if err != nil {
		return nil, "", err
	}
	m := &manifest{}
	sc := bufio.NewScanner(strings.NewReader(txt))
	for sc.Scan() {
		k, v, ok := strings.Cut(strings.TrimSpace(sc.Text()), "=")
		if !ok {
			continue
		}
		switch k {
		case "version":
			m.Version = v
		case "size":
			m.Size, _ = strconv.ParseInt(v, 10, 64)
		case "part":
			m.Parts = append(m.Parts, v)
		}
	}
	if len(m.Parts) == 0 || m.Size == 0 {
		return nil, "", errors.New("the download list on GitHub looks damaged")
	}
	sum, err := getText(base + "Lucid-OS-amd64.iso.sha256")
	if err != nil {
		return nil, "", err
	}
	return m, strings.ToLower(strings.TrimSpace(strings.Fields(sum + " x")[0])), nil
}

type speed struct {
	start time.Time
	from  int64
	last  time.Time
}

func (a *app) progress(phase string, done, total int64, sp *speed) {
	now := time.Now()
	if done < total && now.Sub(sp.last) < 200*time.Millisecond {
		return
	}
	sp.last = now
	el := now.Sub(sp.start).Seconds()
	var bps float64
	if el > 1 {
		bps = float64(done-sp.from) / el
	}
	eta := -1
	if bps > 0 {
		eta = int(float64(total-done) / bps)
	}
	a.emit(map[string]interface{}{"type": "progress", "phase": phase, "done": done, "total": total, "speed": bps, "eta": eta})
}

func (a *app) run() {
	defer func() {
		a.mu.Lock()
		a.running = false
		a.mu.Unlock()
	}()
	fail := func(err error) { a.emit(map[string]interface{}{"type": "error", "message": err.Error()}) }

	a.emit(map[string]interface{}{"type": "progress", "phase": "connecting"})
	m, want, err := fetchManifest()
	if err != nil {
		fail(err)
		return
	}
	final := isoPath()
	part := final + ".download"

	// Already have it?
	if st, err := os.Stat(final); err == nil && st.Size() == m.Size {
		if got, err := a.hashFile(final, m.Size); err == nil && got == want {
			a.emit(map[string]interface{}{"type": "done", "path": final, "version": m.Version, "already": true})
			return
		}
	}

	// Resume where a previous run stopped.
	var have int64
	if st, err := os.Stat(part); err == nil {
		have = st.Size()
		if have > m.Size {
			os.Remove(part)
			have = 0
		}
	}
	f, err := os.OpenFile(part, os.O_CREATE|os.O_WRONLY, 0644)
	if err != nil {
		fail(fmt.Errorf("can't save to your desktop: %v", err))
		return
	}
	if _, err := f.Seek(have, 0); err != nil {
		f.Close()
		fail(err)
		return
	}
	sp := &speed{start: time.Now(), from: have}
	partSize := int64(1900 * 1024 * 1024)
	buf := make([]byte, 1<<20)
	for i, name := range m.Parts {
		pStart := int64(i) * partSize
		pEnd := pStart + partSize
		if pEnd > m.Size {
			pEnd = m.Size
		}
		if have >= pEnd {
			continue
		}
		offset := have - pStart
		var resp *http.Response
		for try := 0; try < 5; try++ {
			if a.cancel.Load() {
				f.Close()
				a.emit(map[string]interface{}{"type": "cancelled"})
				return
			}
			req, _ := http.NewRequest("GET", base+name, nil)
			req.Header.Set("User-Agent", "GetLucidOS/1.0")
			if offset > 0 {
				req.Header.Set("Range", fmt.Sprintf("bytes=%d-", offset))
			}
			resp, err = client.Do(req)
			if err == nil && (resp.StatusCode == 200 || resp.StatusCode == 206) {
				break
			}
			if resp != nil {
				resp.Body.Close()
			}
			time.Sleep(time.Duration(2*(try+1)) * time.Second)
			resp = nil
		}
		if resp == nil {
			f.Close()
			fail(errors.New("the download keeps failing. Check your connection and press Download again; it picks up where it stopped"))
			return
		}
		if offset > 0 && resp.StatusCode == 200 { // server ignored Range: start this part over
			have = pStart
			f.Seek(have, 0)
		}
		for {
			if a.cancel.Load() {
				resp.Body.Close()
				f.Close()
				a.emit(map[string]interface{}{"type": "cancelled"})
				return
			}
			n, rerr := resp.Body.Read(buf)
			if n > 0 {
				if _, werr := f.Write(buf[:n]); werr != nil {
					resp.Body.Close()
					f.Close()
					fail(fmt.Errorf("couldn't write to your desktop (is the drive full?): %v", werr))
					return
				}
				have += int64(n)
				a.progress("downloading", have, m.Size, sp)
			}
			if rerr == io.EOF {
				break
			}
			if rerr != nil {
				resp.Body.Close()
				f.Close()
				fail(errors.New("the connection dropped. Press Download again; it picks up where it stopped"))
				return
			}
		}
		resp.Body.Close()
	}
	f.Close()
	if have != m.Size {
		fail(errors.New("the download came out the wrong size. Press Download again"))
		return
	}
	got, err := a.hashFile(part, m.Size)
	if err != nil {
		if err.Error() == "cancelled" {
			a.emit(map[string]interface{}{"type": "cancelled"})
			return
		}
		fail(err)
		return
	}
	if got != want {
		os.Remove(part)
		fail(errors.New("the download was damaged on the way, so it was deleted. Press Download to try again"))
		return
	}
	os.Remove(final)
	if err := os.Rename(part, final); err != nil {
		fail(err)
		return
	}
	a.emit(map[string]interface{}{"type": "done", "path": final, "version": m.Version})
}

func (a *app) hashFile(p string, size int64) (string, error) {
	f, err := os.Open(p)
	if err != nil {
		return "", err
	}
	defer f.Close()
	h := sha256.New()
	buf := make([]byte, 4<<20)
	sp := &speed{start: time.Now()}
	var done int64
	for {
		if a.cancel.Load() {
			return "", errors.New("cancelled")
		}
		n, err := f.Read(buf)
		if n > 0 {
			h.Write(buf[:n])
			done += int64(n)
			a.progress("checking", done, size, sp)
		}
		if err == io.EOF {
			break
		}
		if err != nil {
			return "", err
		}
	}
	return hex.EncodeToString(h.Sum(nil)), nil
}

func shellOpen(target, args string) {
	verb, _ := windows.UTF16PtrFromString("open")
	t, _ := windows.UTF16PtrFromString(target)
	var ap *uint16
	if args != "" {
		ap, _ = windows.UTF16PtrFromString(args)
	}
	procShellExec.Call(0, uintptr(unsafe.Pointer(verb)), uintptr(unsafe.Pointer(t)), uintptr(unsafe.Pointer(ap)), 0, 1)
}

func flashPointPath() string {
	for _, p := range []string{os.Getenv("ProgramFiles") + `\Flash Point\FlashPoint.exe`, `C:\Program Files\Flash Point\FlashPoint.exe`} {
		if _, err := os.Stat(p); err == nil {
			return p
		}
	}
	return ""
}

func main() {
	if len(os.Args) >= 4 && os.Args[1] == "--clone" {
		os.Exit(cloneMain(os.Args[2], os.Args[3]))
	}
	dpi := uintptr(96)
	if procDpi.Find() == nil {
		if d, _, _ := procDpi.Call(); d > 0 {
			dpi = d
		}
	}
	sc := func(n uint) uint { return n * uint(dpi) / 96 }
	w := webview2.NewWithOptions(webview2.WebViewOptions{
		AutoFocus: true,
		DataPath:  filepath.Join(os.Getenv("LOCALAPPDATA"), "Get Lucid OS"),
		WindowOptions: webview2.WindowOptions{Title: "Get Lucid OS", Width: sc(560), Height: sc(600), IconId: 1, Center: true},
	})
	if w == nil {
		windows.MessageBox(0, windows.StringToUTF16Ptr("This needs the Microsoft Edge WebView2 Runtime, which comes with Windows 11."), windows.StringToUTF16Ptr("Get Lucid OS"), 0x10)
		return
	}
	defer w.Destroy()
	a := &app{w: w}
	a.bindTransfer()
	w.SetSize(int(sc(560)), int(sc(600)), webview2.HintFixed)
	w.Bind("glStart", func() error {
		a.mu.Lock()
		defer a.mu.Unlock()
		if a.running {
			return nil
		}
		a.running = true
		a.cancel.Store(false)
		go a.run()
		return nil
	})
	w.Bind("glCancel", func() { a.cancel.Store(true) })
	w.Bind("glReveal", func() { shellOpen("explorer.exe", `/select,"`+isoPath()+`"`) })
	w.Bind("glHasFlashPoint", func() bool { return flashPointPath() != "" })
	w.Bind("glFlashPoint", func() {
		if p := flashPointPath(); p != "" {
			shellOpen(p, "")
		}
	})
	w.Bind("glExisting", func() bool { _, err := os.Stat(isoPath() + ".download"); return err == nil })
	w.SetHtml(indexHTML)
	w.Run()
}
