"""Readings for Lucid Task Manager: what each app uses and totals for the graphs.

Everything comes from the kernel's own files (/proc and /sys), so nothing extra runs in the background.
"""
import glob, os, re, time

PAGE = os.sysconf("SC_PAGE_SIZE")
TICKS = os.sysconf("SC_CLK_TCK")


def _read(p):
    try:
        with open(p) as f:
            return f.read()
    except OSError:
        return ""


# ---------- per app ----------

def pids():
    return [int(d) for d in os.listdir("/proc") if d.isdigit()]


def proc_basic(pid):
    """name, user id, cpu ticks used so far, memory in bytes, command line. None if it's gone or a kernel thread."""
    stat = _read("/proc/%d/stat" % pid)
    if not stat:
        return None
    try:
        r = stat.rindex(")")
        name = stat[stat.index("(") + 1:r]
        f = stat[r + 2:].split()
        ppid = int(f[1])
        ticks = int(f[11]) + int(f[12])
        flags = int(f[6])
    except (ValueError, IndexError):
        return None
    if flags & 0x00200000 or pid == 2 or ppid == 2:   # kernel threads
        return None
    mem = 0
    for line in _read("/proc/%d/status" % pid).splitlines():
        if line.startswith("RssAnon:") or line.startswith("RssShmem:"):
            mem += int(line.split()[1]) * 1024
        elif line.startswith("Uid:"):
            uid = int(line.split()[1])
    raw = _read("/proc/%d/cmdline" % pid)
    argv = [a for a in raw.split("\0") if a]
    cmd = " ".join(argv)
    try:
        return {"name": name, "uid": uid, "ticks": ticks, "mem": mem, "cmd": cmd, "argv": argv, "ppid": ppid}
    except NameError:
        return None


def proc_io(pid):
    """bytes read + written from disk so far (only readable for your own apps unless the helper runs)."""
    t = _read("/proc/%d/io" % pid)
    if not t:
        return None
    rb = wb = 0
    for line in t.splitlines():
        if line.startswith("read_bytes:"):
            rb = int(line.split()[1])
        elif line.startswith("write_bytes:"):
            wb = int(line.split()[1])
    return rb + wb


def proc_gpu(pid, seen):
    """nanoseconds of graphics card work so far (AMD reports this per app)."""
    total = 0
    d = "/proc/%d/fdinfo" % pid
    try:
        fds = os.listdir("/proc/%d/fd" % pid)
    except OSError:
        return None
    for fd in fds:
        try:
            if not os.readlink("/proc/%d/fd/%s" % (pid, fd)).startswith("/dev/dri/"):
                continue
        except OSError:
            continue
        info = _read("%s/%s" % (d, fd))
        m = re.search(r"drm-client-id:\s*(\d+)", info)
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        for v in re.findall(r"drm-engine-\w+:\s*(\d+) ns", info):
            total += int(v)
    return total


# ---------- totals for the graphs ----------

def cpu_total():
    f = _read("/proc/stat").splitlines()[0].split()[1:]
    v = [int(x) for x in f]
    idle = v[3] + (v[4] if len(v) > 4 else 0)
    return sum(v[:8]), idle


def mem_total():
    m = {}
    for line in _read("/proc/meminfo").splitlines():
        k, _, rest = line.partition(":")
        m[k] = int(rest.split()[0]) * 1024
    total = m.get("MemTotal", 1)
    return total - m.get("MemAvailable", 0), total


def disk_total():
    """bytes read + written so far across real disks."""
    t = 0
    for line in _read("/proc/diskstats").splitlines():
        f = line.split()
        if len(f) < 10:
            continue
        name = f[2]
        if re.match(r"^(loop|ram|zram|dm-|sr|fd)", name):
            continue
        if re.match(r"^(sd[a-z]+|vd[a-z]+|hd[a-z]+|xvd[a-z]+)\d+$", name) or re.match(r"^(nvme\d+n\d+|mmcblk\d+)p\d+$", name):
            continue   # partitions; count whole disks only
        t += (int(f[5]) + int(f[9])) * 512
    return t


def net_total():
    """bytes received, sent so far (all real connections)."""
    rx = tx = 0
    for line in _read("/proc/net/dev").splitlines()[2:]:
        name, _, rest = line.partition(":")
        name = name.strip()
        if name == "lo" or name.startswith(("veth", "docker", "virbr", "br-")):
            continue
        f = rest.split()
        rx += int(f[0]); tx += int(f[8])
    return rx, tx


def gpus():
    """AMD graphics cards: busy %, memory used/total. Built-in graphics counts too."""
    out = []
    for dev in sorted(glob.glob("/sys/class/drm/card[0-9]*/device")):
        if "-" in os.path.basename(os.path.dirname(dev)):
            continue
        busy = _read(dev + "/gpu_busy_percent").strip()
        if not busy:
            continue
        used = _read(dev + "/mem_info_vram_used").strip()
        tot = _read(dev + "/mem_info_vram_total").strip()
        name = ""
        for line in _read(dev + "/uevent").splitlines():
            if line.startswith("PCI_SLOT_NAME="):
                name = line.split("=", 1)[1]
        out.append({"id": name, "busy": int(busy), "vram_used": int(used or 0), "vram_total": int(tot or 0)})
    return out


def gpu_names():
    """Readable names for the cards, from lspci (once)."""
    names = {}
    try:
        import subprocess
        out = subprocess.run(["lspci", "-mm"], capture_output=True, text=True, timeout=5).stdout
        for line in out.splitlines():
            f = re.findall(r'"([^"]*)"', line)
            slot = line.split()[0]
            if len(f) >= 3 and ("VGA" in f[0] or "Display" in f[0] or "3D" in f[0]):
                n = f[2]
                m = re.search(r"\[(.+?)\]", n)
                names["0000:" + slot] = (m.group(1) if m else n)
    except Exception:
        pass
    return names
