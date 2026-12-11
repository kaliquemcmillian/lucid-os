"""Lucid Home Tunnel: pairing on the home network, the router door, and status.

Pairing happens only on the home network. The home computer shows a code; the other device
types it. Everything sent during pairing is locked with that code (AES-256-GCM, key from
PBKDF2-SHA256 with 300,000 rounds). Each device makes its own private key and never sends it.
"""
import base64, hashlib, hmac, ipaddress, json, os, re, secrets, socket, socketserver, struct, subprocess, threading, time

HELPER = "/usr/local/sbin/lucid-tunnel-admin"
PORT = 51820
PAIR_PORT = 51821
HOME_IP = "10.77.0.1"
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
MAGIC = b"LUCIDTUN1"
CGNAT = ipaddress.ip_network("100.64.0.0/10")


class WrongCode(Exception):
    pass


class Failed(Exception):
    pass


# ------------------------------------------------------------ settings kept for the user (no secrets but the refresh key)
def _cfg_path():
    d = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "lucid")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, "tunnel.json")


def load():
    try:
        return json.load(open(_cfg_path()))
    except Exception:
        return {}


def save(c):
    p = _cfg_path()
    fd = os.open(p + ".new", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(c, f, indent=1)
    os.replace(p + ".new", p)


def helper(*args, data=None):
    """Runs the admin helper (one password prompt, remembered for a few minutes)."""
    p = subprocess.run(["pkexec", HELPER] + list(args), input=json.dumps(data) if data is not None else None,
                       capture_output=True, text=True, timeout=120)
    if p.returncode in (126, 127):
        raise Failed("cancelled")
    try:
        out = json.loads(p.stdout.strip().splitlines()[-1])
    except Exception:
        raise Failed(p.stderr.strip() or "The helper didn't answer")
    if isinstance(out, dict) and out.get("error"):
        raise Failed(out["error"])
    return out


def status():
    """Role and devices, read from the user's own copy (no password needed)."""
    return load()


# ------------------------------------------------------------ this network
def lan():
    """(this computer's address, home network range, router address) on the network to the internet."""
    try:
        r = json.loads(subprocess.run(["ip", "-j", "route", "get", "1.1.1.1"], capture_output=True, text=True, timeout=5).stdout)[0]
        dev, src, gw = r["dev"], r.get("prefsrc"), r.get("gateway")
        a = json.loads(subprocess.run(["ip", "-j", "-4", "addr", "show", "dev", dev], capture_output=True, text=True, timeout=5).stdout)[0]
        info = next(x for x in a["addr_info"] if x.get("local") == src)
        net = str(ipaddress.ip_network("%s/%d" % (src, info["prefixlen"]), strict=False))
        return src, net, gw
    except Exception:
        return None, None, None


def on_tunnel():
    """True when the tunnel answers (home end reachable)."""
    p = subprocess.run(["ping", "-c", "1", "-W", "2", HOME_IP], capture_output=True)
    return p.returncode == 0


def primary_conn():
    """The Wi-Fi or wired network this computer is using right now (its saved-network id)."""
    p = subprocess.run(["nmcli", "-t", "-f", "UUID,TYPE,DEVICE", "connection", "show", "--active"], capture_output=True, text=True, timeout=8)
    for line in p.stdout.splitlines():
        u, t, d = (line.split(":") + ["", "", ""])[:3]
        if t in ("802-11-wireless", "802-3-ethernet") and d:
            return u
    return None


def tunnel_active():
    p = subprocess.run(["nmcli", "-t", "-f", "NAME", "connection", "show", "--active"], capture_output=True, text=True, timeout=8)
    return "Lucid Home Tunnel" in p.stdout.splitlines()


# ------------------------------------------------------------ the router door (UPnP)
def router_open(lan_ip):
    """Asks the router to open UDP 51820 to this computer. Returns (ok, outside address or None)."""
    ok = False
    for lease in ("0", "604800"):
        p = subprocess.run(["upnpc", "-e", "Lucid Home Tunnel", "-a", lan_ip, str(PORT), str(PORT), "UDP", lease],
                           capture_output=True, text=True, timeout=40)
        if p.returncode == 0 and "is redirected to" in p.stdout:
            ok = True
            break
    return ok, router_address()


def router_close():
    subprocess.run(["upnpc", "-d", str(PORT), "UDP"], capture_output=True, timeout=30)


def router_address():
    try:
        p = subprocess.run(["upnpc", "-s"], capture_output=True, text=True, timeout=30)
        m = re.search(r"ExternalIPAddress\s*=\s*([0-9.]+)", p.stdout)
        return m.group(1) if m else None
    except Exception:
        return None


def address_kind(a):
    """'ok', 'shared' (internet company shares one address between homes) or 'none'."""
    if not a:
        return "none"
    ip = ipaddress.ip_address(a)
    if ip in CGNAT or ip.is_private:
        return "shared"
    return "ok"


def lookup_address():
    """Only when the person taps 'Find it for me': asks api.ipify.org for this home's address."""
    import urllib.request
    with urllib.request.urlopen("https://api.ipify.org", timeout=10) as r:
        a = r.read().decode().strip()
    ipaddress.ip_address(a)
    return a


# ------------------------------------------------------------ locking pairing messages with the code
def new_code():
    c = "".join(secrets.choice(ALPHABET) for _ in range(8))
    return c[:4] + "-" + c[4:]


def _key(code, salt):
    norm = code.replace("-", "").replace(" ", "").upper().encode()
    return hashlib.pbkdf2_hmac("sha256", norm, salt, 300000, 32)


def seal(code, obj, salt=None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    salt = salt or os.urandom(16)
    nonce = os.urandom(12)
    return MAGIC + salt + nonce + AESGCM(_key(code, salt)).encrypt(nonce, json.dumps(obj).encode(), MAGIC)


def unseal(code, blob, key=None):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    if not blob.startswith(MAGIC) or len(blob) < len(MAGIC) + 28:
        raise WrongCode()
    salt, nonce, ct = blob[9:25], blob[25:37], blob[37:]
    try:
        k = key or _key(code, salt)
        return json.loads(AESGCM(k).decrypt(nonce, ct, MAGIC)), salt, k
    except Exception:
        raise WrongCode()


def _send(sock, b):
    sock.sendall(struct.pack(">I", len(b)) + b)


def _recv(sock):
    h = b""
    while len(h) < 4:
        c = sock.recv(4 - len(h))
        if not c:
            raise Failed("closed")
        h += c
    n = struct.unpack(">I", h)[0]
    if n > 65536:
        raise Failed("too big")
    b = b""
    while len(b) < n:
        c = sock.recv(n - len(b))
        if not c:
            raise Failed("closed")
        b += c
    return b


# ------------------------------------------------------------ home side
class HomeDoor:
    """Listens on the home network for pairing (while a code is showing) and for address refreshes (always).

    on_pair(name, pub) must return the reply dict (it calls the helper) or raise.
    """

    def __init__(self, on_pair=None, on_event=None):
        self.code = None
        self.until = 0
        self.tries = 0
        self.on_pair = on_pair
        self.on_event = on_event or (lambda *a: None)
        self.srv = None

    def start(self):
        door = self

        class H(socketserver.BaseRequestHandler):
            def handle(self):
                self.request.settimeout(15)
                try:
                    peer = ipaddress.ip_address(self.client_address[0])
                    if not peer.is_private:
                        return
                    msg = _recv(self.request)
                    if msg.startswith(b"REFRESH1"):
                        door.refresh(self.request, msg)
                    elif msg.startswith(MAGIC):
                        door.pair(self.request, msg)
                except Exception:
                    pass

        class S(socketserver.ThreadingMixIn, socketserver.TCPServer):
            allow_reuse_address = True
            daemon_threads = True
        self.srv = S(("0.0.0.0", PAIR_PORT), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.srv:
            self.srv.shutdown()
            self.srv.server_close()
            self.srv = None

    def show_code(self, minutes=5):
        self.code = new_code()
        self.until = time.time() + minutes * 60
        self.tries = 0
        return self.code

    def hide_code(self):
        self.code = None

    def pair(self, sock, msg):
        if not self.code or time.time() > self.until:
            _send(sock, b"CLOSED")
            return
        try:
            req, salt, k = unseal(self.code, msg)
        except WrongCode:
            self.tries += 1
            if self.tries >= 5:
                self.code = None
                self.on_event("too-many")
            _send(sock, b"WRONG")
            return
        code = self.code
        self.code = None  # one device per code
        try:
            reply = self.on_pair(str(req.get("name", "Device"))[:40], req.get("pub", ""))
            _send(sock, seal(code, reply, salt))
            self.on_event("paired", req.get("name"))
        except Exception as e:
            _send(sock, b"FAILED")
            self.on_event("failed", str(e))

    def refresh(self, sock, msg):
        """A paired device on the home Wi-Fi asks for home's current outside address."""
        c = load()
        try:
            pub, nonce, mac = msg[8:].split(b"|", 2)
            pub = pub.decode()
            dev = next(d for d in c.get("devices", []) if d["pub"] == pub)
            want = hmac.new(base64.b64decode(dev["refresh"]), b"REFRESH1" + nonce, "sha256").hexdigest().encode()
            if not hmac.compare_digest(want, mac):
                return
            body = json.dumps({"endpoint": c.get("endpoint")}).encode()
            _send(sock, body + b"|" + hmac.new(base64.b64decode(dev["refresh"]), body + nonce, "sha256").hexdigest().encode())
        except Exception:
            pass


def host_reply(name, pub):
    """Called while pairing on the home side: adds the device and builds what it needs."""
    c = load()
    r = helper("host-add-peer", data={"pub": pub, "name": name})
    refresh = base64.b64encode(os.urandom(32)).decode()
    devs = [d for d in c.get("devices", []) if d["pub"] != pub]
    devs.append({"pub": pub, "name": name, "ip": r["ip"], "refresh": refresh, "added": time.strftime("%b %d, %Y")})
    c["devices"] = devs
    save(c)
    _ip, net, _gw = lan()
    return {"host_pub": r["host_pub"], "endpoint": "%s:%d" % (c.get("endpoint_ip"), r["port"]), "ip": r["ip"], "ip6": r["ip6"],
            "psk": r["psk"], "lan": net, "refresh": refresh, "home": socket.gethostname()}


# ------------------------------------------------------------ away side
def find_home(timeout=0.35):
    """Looks for the home computer on this network (it listens while Home Tunnel is on)."""
    ip, net, _gw = lan()
    if not net:
        return []
    n = ipaddress.ip_network(net)
    if n.num_addresses > 1024:
        n = ipaddress.ip_network("%s/22" % ip, strict=False)
    found, lock = [], threading.Lock()

    def probe(a):
        s = socket.socket()
        s.settimeout(timeout)
        try:
            if s.connect_ex((str(a), PAIR_PORT)) == 0:
                with lock:
                    found.append(str(a))
        finally:
            s.close()
    hosts = [h for h in n.hosts() if str(h) != ip]
    for i in range(0, len(hosts), 128):
        ts = [threading.Thread(target=probe, args=(h,)) for h in hosts[i:i + 128]]
        [t.start() for t in ts]
        [t.join() for t in ts]
        if found:
            break
    return found


def pair_with_home(code, all_traffic=True, progress=lambda t: None):
    """Away side: find home, send our public key locked with the code, save what comes back."""
    progress("Looking for your home computer on this Wi-Fi…")
    homes = find_home()
    if not homes:
        raise Failed("not-found")
    progress("Making this device's key…")
    me = helper("away-key")
    last = None
    for h in homes:
        progress("Pairing…")
        try:
            s = socket.create_connection((h, PAIR_PORT), timeout=10)
            s.settimeout(60)
            _send(s, seal(code, {"pub": me["pub"], "name": socket.gethostname()}))
            ans = _recv(s)
            s.close()
        except Exception as e:
            last = Failed("no-answer")
            continue
        if ans in (b"WRONG", b"CLOSED", b"FAILED"):
            last = WrongCode() if ans == b"WRONG" else Failed(ans.decode().lower())
            continue
        r, _salt, _k = unseal(code, ans)
        progress("Saving…")
        helper("away-set", data={"host_pub": r["host_pub"], "endpoint": r["endpoint"], "ip": r["ip"], "ip6": r["ip6"],
                                 "psk": r["psk"], "lan": r.get("lan"), "all": all_traffic})
        save({"role": "away", "pub": me["pub"], "home": r.get("home", "Home"), "endpoint": r["endpoint"],
              "refresh": r["refresh"], "all": all_traffic, "on": True, "paired": time.strftime("%b %d, %Y")})
        return r.get("home", "Home")
    raise last or Failed("not-found")


def refresh_address():
    """On the home Wi-Fi: ask home for its current outside address and update the tunnel if it moved."""
    c = load()
    if c.get("role") != "away" or not c.get("refresh"):
        return None
    key = base64.b64decode(c["refresh"])
    for h in find_home():
        try:
            nonce = secrets.token_hex(16).encode()
            s = socket.create_connection((h, PAIR_PORT), timeout=5)
            _send(s, b"REFRESH1" + c["pub"].encode() + b"|" + nonce + b"|" +
                  hmac.new(key, b"REFRESH1" + nonce, "sha256").hexdigest().encode())
            ans = _recv(s)
            s.close()
            body, mac = ans.rsplit(b"|", 1)
            if not hmac.compare_digest(hmac.new(key, body + nonce, "sha256").hexdigest().encode(), mac):
                continue
            ep = json.loads(body)["endpoint"]
            if ep and ep != c.get("endpoint"):
                return ep
            return None
        except Exception:
            continue
    return None
