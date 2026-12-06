"""LCDs On Everything live (Meatbag Labs): a local web page that shows the run as it happens (sunrise over the water, a jet ski riding the
work, every render and QA verdict as it lands). Read-only: it only reads files in out/ and asks nvidia-smi for GPU stats.

  python run.py dash            serve on http://127.0.0.1:8765 (dashboard.port in config.yaml)
  python run.py dash --open     same, and open it in the browser
  watch.bat                     start it if needed and open it full screen

run.py starts it in the background at the start of every run; a second copy exits at once (the port is taken).
"""
import json, os, re, subprocess, sys, threading, time
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from .util import cfg, out, data, jload, ROOT
from . import tokens, grade, energy

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = 15                   # bump when this file changes in a way an already-running server must pick up
STAGES = ["ideas", "specs", "images", "qa", "clips", "3d", "cad", "site"]


def port():
    return int((cfg().get("dashboard") or {}).get("port", 8765))


def host():
    return "0.0.0.0" if (cfg().get("dashboard") or {}).get("lan") else "127.0.0.1"


def url():
    return f"http://127.0.0.1:{port()}/"


def lan_ip():
    """This PC's address on the home network (no packet is sent)."""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.connect(("10.255.255.255", 1)); ip = s.getsockname()[0]; s.close()
        return ip if not ip.startswith("127.") else None
    except Exception:
        return None


def phone_url():
    ip = lan_ip() if (cfg().get("dashboard") or {}).get("lan") else None
    return f"http://{ip}:{port()}/" if ip else None


CLOUDFLARED = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
CATALOG = "https://claude.ai/artifact/BkK3w54krNnDZHcdJpv7uJ"
FINE_PRINT = ["All designs shown are being published openly: free to download for noncommercial use, commercial licenses from Meatbag Labs. Published as prior art.",
              "The top-ranked items will be built and launched on Kickstarter by the Meatbag Labs and North Street Labs teams. Catalog and files: links in the description."]


def fine_print():
    """The small print on the broadcast view (/?broadcast=1, what OBS sends to YouTube). dashboard.fine_print in config.yaml
    replaces it: a list of one or two lines."""
    v = (cfg().get("dashboard") or {}).get("fine_print")
    return [str(x) for x in v][:2] if isinstance(v, list) and v else FINE_PRINT


def share_state():
    try:
        with open(out("share.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def share_url():
    st = share_state()
    return st.get("url") if st.get("pid") and pid_alive(st["pid"]) else None


def share_start():
    """dashboard.share: a Cloudflare quick tunnel (free, no account) gives the dashboard a random public https link.
    cloudflared runs as its own process so the link survives dashboard reloads; it dies with a reboot or share: false."""
    if share_url():
        return
    exe = os.path.join(ROOT, "tools", "cloudflared.exe")
    if not os.path.exists(exe):
        import urllib.request
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        tmp = exe + ".part"
        with urllib.request.urlopen(urllib.request.Request(CLOUDFLARED, headers={"User-Agent": "lcd-forge/1.0"}), timeout=300) as r, open(tmp, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
        os.replace(tmp, exe)
    logp = out("share.log")
    flags = 0x00000008 | 0x00000200 | 0x08000000 if os.name == "nt" else 0
    with open(logp, "w", encoding="utf-8") as lf:
        pr = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port()}"], cwd=ROOT, creationflags=flags,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=lf, close_fds=True)
    url = None
    for _ in range(90):
        time.sleep(1)
        if pr.poll() is not None:
            break
        try:
            with open(logp, encoding="utf-8", errors="replace") as rf:
                m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", rf.read())
        except OSError:
            m = None
        if m:
            url = m.group(0); break
    with open(out("share.json"), "w", encoding="utf-8") as sf:
        json.dump({"pid": pr.pid, "url": url, "started": time.strftime("%Y-%m-%d %H:%M:%S")}, sf)


def share_stop():
    st = share_state()
    if st.get("pid") and pid_alive(st["pid"]):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(st["pid"]), "/F"], capture_output=True, timeout=10, creationflags=0x08000000)
            else:
                os.kill(st["pid"], 15)
        except Exception:
            pass
    try:
        os.remove(out("share.json"))
    except OSError:
        pass


def owner_key():
    """Secret for the owner link: through the public tunnel it unlocks the log and the stats panel."""
    import secrets
    p = out("owner.key")
    try:
        with open(p, encoding="utf-8") as f:
            k = f.read().strip()
    except OSError:
        k = ""
    if len(k) < 16:
        k = secrets.token_urlsafe(12)
        with open(p, "w", encoding="utf-8") as f:
            f.write(k)
    return k


def owner_url():
    u = share_url()
    return f"{u}/?key={owner_key()}" if u else None


def device(ua):
    ua = ua or ""
    os_ = ("iPhone" if "iPhone" in ua else "iPad" if "iPad" in ua else "Android" if "Android" in ua else "Mac" if "Macintosh" in ua
           else "Windows" if "Windows" in ua else "Linux" if "Linux" in ua else "?")
    br = ("Edge" if "Edg/" in ua else "Chrome" if ("Chrome/" in ua or "CriOS" in ua) else "Firefox" if ("Firefox/" in ua or "FxiOS" in ua)
          else "Safari" if "Safari/" in ua else "?")
    return f"{os_} {br}"


NAME_OK = re.compile(r"[^A-Za-z0-9 .'_-]")


class Audience:
    """Who is watching: one record per browser (a random id the page keeps), never an IP address.
    Country comes from Cloudflare for people on the shared link; home Wi-Fi and this PC say so instead."""
    def __init__(self):
        self.p = out("visitors.json"); self.lock = threading.Lock(); self.saved = 0.0
        try:
            with open(self.p, encoding="utf-8") as f:
                d = json.load(f)
        except Exception:
            d = {}
        self.v = d.get("visitors", {}); self.loads = d.get("loads", {}); self.bytes = d.get("bytes", {"online": 0, "home": 0})

    def save(self, force=False):
        now = time.time()
        with self.lock:
            min_gap = 5.0 if force else 60.0
            if now - self.saved < min_gap:
                return
            self.saved = now
            snap = {"visitors": {k: dict(v) for k, v in self.v.items()}, "loads": dict(self.loads), "bytes": dict(self.bytes)}
        try:
            tmp = f"{self.p}.{threading.get_ident()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(snap, f)
            os.replace(tmp, self.p)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except OSError:
                pass

    def seen(self, vid, via, ua, country):
        if not vid or not re.match(r"^[A-Za-z0-9]{8,40}\Z", vid):
            return
        now = time.time()
        with self.lock:
            r = self.v.setdefault(vid, {"first": now, "polls": 0, "name": ""})
            r.update(last=now, via=via, dev=device(ua), cc=country or r.get("cc") or ""); r["polls"] += 1
            if len(self.v) > 5000:                     # keep the newest
                for k in sorted(self.v, key=lambda k: self.v[k]["last"])[:500]:
                    self.v.pop(k, None)
        self.save()

    def hello(self, vid, name):
        name = NAME_OK.sub("", name or "").strip()[:20]
        changed = False
        with self.lock:
            if vid in self.v and self.v[vid].get("name") != name:
                self.v[vid]["name"] = name; changed = True
        if changed:
            self.save(force=True)
        return name

    def load(self, online):
        d = time.strftime("%Y-%m-%d")
        with self.lock:
            self.loads[d] = self.loads.get(d, 0) + 1
            for k in sorted(self.loads)[:-30]:
                self.loads.pop(k, None)

    def sent(self, n, online):
        k = "online" if online else "home"
        with self.lock:
            self.bytes[k] = self.bytes.get(k, 0) + n

    def watching(self):
        now = time.time()
        with self.lock:
            live = [r for r in self.v.values() if now - r["last"] < 25]
        return {"n": len(live), "names": sorted({r["name"] for r in live if r.get("name")})[:8]}

    def summary(self):
        now = time.time(); day0 = time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
        with self.lock:
            rs = list(self.v.values())
        live = sorted([r for r in rs if now - r["last"] < 25], key=lambda r: r["first"])
        today = [r for r in rs if r["last"] >= day0]
        cnt = lambda key, xs: dict(sorted(((k, sum(1 for r in xs if (r.get(key) or "?") == k)) for k in {r.get(key) or "?" for r in xs}), key=lambda kv: -kv[1]))
        row = lambda r: {"name": r.get("name") or "", "dev": r.get("dev"), "via": r.get("via"), "cc": r.get("cc"), "first": r["first"], "last": r["last"], "polls": r["polls"]}
        return {"now": [row(r) for r in live], "recent": [row(r) for r in sorted(today, key=lambda r: -r["last"])[:25]],
                "today": len(today), "all": len(rs), "loadsToday": self.loads.get(time.strftime("%Y-%m-%d"), 0),
                "countries": cnt("cc", today), "devices": cnt("dev", today), "bytes": dict(self.bytes)}


def local_client(ip):
    """Only this PC and devices on the home network: loopback, private ranges, link-local."""
    import ipaddress
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
        if a.version == 6 and a.ipv4_mapped:
            a = a.ipv4_mapped
        return a.is_loopback or a.is_private or a.is_link_local
    except Exception:
        return False


def pid_alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)); ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(pid, 0); return True
    except Exception:
        return False


class Cache:
    """Thread-safe cache that re-reads a file (or set of files) only when mtime changes."""
    def __init__(self, path, fn, default, extra_paths=()):
        self.path, self.fn, self.default, self.extra = path, fn, default, tuple(extra_paths)
        self.m, self.v, self.lock = None, default, threading.Lock()

    def _sig(self):
        m = os.path.getmtime(self.path)
        if not self.extra:
            return m
        xs = [m]
        for ep in self.extra:
            try:
                xs.append(os.path.getmtime(ep))
            except OSError:
                xs.append(None)
        return tuple(xs)

    def get(self):
        try:
            m = self._sig()
        except OSError:
            return self.default
        if m != self.m:
            with self.lock:
                try:
                    m2 = self._sig()
                    if m2 != self.m:
                        self.v = self.fn(self.path); self.m = m2
                except Exception:
                    pass                                   # half-written file: keep the last good value
        return self.v


def _images(p):
    import random
    with open(p, encoding="utf-8") as f:
        st = json.load(f)
    c = dict(items=0, final=0, live=0, pending=0, passed=0, failed=0, retired=0, need=0)
    seen = 0; rp = []; rnd = random.Random(int(os.path.getmtime(p)))
    for k, e in st.items():
        if not isinstance(e, dict):
            continue
        for a in e.get("att", []):                     # a random sample of real verdicts, for exhibition bouts
            q = a.get("qa")
            if a.get("retired"):                       # renders retired by the full-color rule: they did fail it
                r = {"id": int(k), "file": a["file"], "ok": False, "score": 1, "rgb": False, "problem": "not a full-color screen"}
            elif q:
                r = {"id": int(k), "file": a["file"], "ok": bool(a.get("pass")), "score": int(q.get("score") or 0),
                     "rgb": q.get("rgb_screen"), "problem": str(q.get("problem") or "")[:80]}
            else:
                continue
            seen += 1
            if len(rp) < 60:
                rp.append(r)
            elif rnd.random() < 60 / seen:
                rp[rnd.randrange(60)] = r
        c["items"] += 1
        att = e.get("att", []); live = [a for a in att if not a.get("retired")]
        c["final"] += bool(e.get("final") or e.get("kept"))
        c["retired"] += len(att) - len(live); c["live"] += len(live)
        c["pending"] += sum(1 for a in live if a.get("qa") is None)
        c["passed"] += sum(1 for a in live if a.get("pass"))
        c["failed"] += sum(1 for a in live if a.get("qa") is not None and not a.get("pass"))
        c["need"] += not live and not e.get("final") and not e.get("kept")
    c["replays"] = rp
    return c


def _okcount(p):
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    return {"ok": sum(1 for v in d.values() if isinstance(v, dict) and v.get("ok")), "all": len(d)}


def _qalias():
    try:
        from . import qwen
        return qwen.alias()
    except Exception:
        return "Qwen4-35B-A3B"


def _qwen_brief():
    try:
        from . import qwen
        return qwen.public()
    except Exception:
        return None


def _build():
    """The live build every ten approved ideas (forge/showcase.py)."""
    try:
        from . import showcase
        return showcase.public()
    except Exception:
        return None


def _ideas_brief():
    """How far Qwen 4 is with judging the ideas as text (forge/ideajudge.py)."""
    try:
        from . import ideajudge
        return ideajudge.counts()
    except Exception:
        return None


def _cadcount(p):
    """CAD models by what they achieved (grade.py): ok = runs, match = the screen is on the body, design = Qwen 4 says it reads as the product."""
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    rv = jload(out("review.json"), {}) or {}
    c = {"ok": 0, "all": len(d), "match": 0, "design": 0, "scored": 0, "reviewed": 0, "sheets": 0}
    for k, v in d.items():
        if not isinstance(v, dict) or not v.get("ok"):
            continue
        r = rv.get(k)
        g = grade.grade(v, r, cfg())
        c["ok"] += 1; c["scored"] += g.get("score") is not None; c["match"] += bool(g["match"]); c["design"] += g["level"] >= 3
        c["reviewed"] += g["design"] is not None
        if isinstance(r, dict) and r.get("sheet") == 2 and grade.same_cad(v, r):
            c["sheets"] += 1
    return c


def _clips(p):
    with open(p, encoding="utf-8") as f:
        d = json.load(f)
    return {"done": len(d), "rgb": sum(1 for v in d.values() if isinstance(v, list) and len(v) > 2 and v[2] == "rgb1")}


class Events:
    """Tails out/events.jsonl: keeps the last 600 events and per-kind counts for today."""
    def __init__(self):
        self.path = out("events.jsonl"); self.off = 0; self.ino = None; self.ring = []; self.day = time.strftime("%Y-%m-%d")
        self.today = {}; self.lock = threading.Lock()

    def poll(self):
        with self.lock:
            try:
                sz = os.path.getsize(self.path)
            except OSError:
                return
            if sz < self.off:                          # rolled over
                self.off = 0
            if sz == self.off:
                return
            with open(self.path, "rb") as f:
                if self.off == 0 and sz > 2 * 2 ** 20:
                    self.off = sz - 2 * 2 ** 20        # first look at a big file: the last 2 MB is plenty
                    f.seek(self.off); f.readline(); self.off = f.tell()
                f.seek(self.off); chunk = f.read(sz - self.off)
            end = chunk.rfind(b"\n")
            if end < 0:
                return
            self.off += end + 1
            for ln in chunk[:end].split(b"\n"):
                try:
                    ev = json.loads(ln)
                except Exception:
                    continue
                self.ring.append(ev)
                d = time.strftime("%Y-%m-%d", time.localtime(ev.get("t", 0)))
                if d != self.day:
                    if d > self.day:
                        self.day = d; self.today = {}
                    else:
                        continue
                k = ev.get("k", "?")
                if k == "qa":
                    k = "qa_ok" if ev.get("ok") else "qa_fail"
                self.today[k] = self.today.get(k, 0) + 1
            del self.ring[:-600]

    def since(self, t):
        with self.lock:
            return [e for e in self.ring if e.get("t", 0) > t][-120:]

    def rate(self, kind, mins=5):
        now = time.time()
        with self.lock:
            n = sum(1 for e in self.ring if e.get("k") == kind and now - e.get("t", 0) <= mins * 60)
        return round(n / mins, 1)

    def last(self, kind, n):
        with self.lock:
            return [e for e in self.ring if e.get("k") == kind][-n:]


class Gpu:
    def __init__(self):
        self.t = 0.0; self.ok_t = 0.0; self.v = None; self.lock = threading.Lock()

    def get(self):
        now = time.time()
        if now - self.t < 2:
            return self.v
        with self.lock:
            now = time.time()
            if now - self.t < 2:
                return self.v
            self.t = now
            try:
                r = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
                                    "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                                   creationflags=0x08000000 if os.name == "nt" else 0)
                p = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
                f = lambda x: float(x) if re.match(r"^[\d.]+$", x) else None
                self.v = {"name": p[0], "util": f(p[1]), "mem": f(p[2]), "memTotal": f(p[3]), "temp": f(p[4]), "power": f(p[5]), "powerMax": f(p[6])}
                self.ok_t = now
            except Exception:
                if now - self.ok_t > 12:
                    self.v = None
            return self.v


PROG = re.compile(r"^\d\d:\d\d:\d\d\s+(images|qa|clips|3d|specs|cad|ideas|review)\s+(\d+)/(\d+)(.*)$")


def parse_log(lines):
    """Current stage and progress from the newest progress line in forge.log (works for runs older than events.jsonl)."""
    info = {}
    for ln in reversed(lines):
        m = PROG.match(ln.strip())
        if m:
            rest = m.group(4)
            info = {"stage": m.group(1), "n": int(m.group(2)), "of": int(m.group(3)), "line": ln.strip()}
            r = re.search(r"([\d.]+)/min", rest); e = re.search(r"eta (\d+) min", rest); fr = re.search(r"fail rate (\d+)%", rest)
            if r: info["rate"] = float(r.group(1))
            if e: info["eta"] = int(e.group(1))
            if fr: info["failRate"] = int(fr.group(1))
            break
    for ln in reversed(lines):
        m = re.match(r"^\d\d:\d\d:\d\d\s+(\w+):", ln.strip())
        if m and m.group(1) in ("images", "qa", "clips", "3d", "cad", "site", "specs", "ideas", "rank", "done"):
            info.setdefault("stage", m.group(1)); info["headline"] = ln.strip()[9:]
            break
    return info


def bc_health(h):
    """One line from the stream page in OBS every 30 s: fights, frame rate, page size, memory, item draws, reloads.
    Only from this PC (OBS), capped at about 1 MB."""
    try:
        d = json.loads(h[:2000])
        p = out("broadcast_health.log")
        if os.path.exists(p) and os.path.getsize(p) > 1_000_000:
            os.replace(p, p + ".1")
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + json.dumps(d, separators=(",", ":")) + "\n")
    except Exception:
        pass


def _power():
    try:
        with open(out("power_guard.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _thermal():
    try:
        with open(out("thermal.json"), encoding="utf-8") as f:
            d = json.load(f)
        return d if time.time() - d.get("t", 0) < 120 else None
    except Exception:
        return None


def tail(path, n=60, max_bytes=64 * 1024):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2); sz = f.tell(); f.seek(max(0, sz - max_bytes))
            return [x.decode("utf-8", "replace").rstrip("\r") for x in f.read().split(b"\n") if x.strip()][-n:]
    except OSError:
        return []


class State:
    def __init__(self):
        self.ev = Events(); self.gpu = Gpu()
        self.img = Cache(out("images.json"), _images, None)
        self.glb = Cache(out("glb.json"), _okcount, {"ok": 0, "all": 0})
        self.cad = Cache(out("cad.json"), _cadcount, {"ok": 0, "all": 0, "match": 0, "design": 0, "scored": 0, "reviewed": 0, "sheets": 0},
                         extra_paths=(out("review.json"),))
        self.clp = Cache(out("clips.json"), _clips, {"done": 0, "rgb": 0})
        self.newest = (0.0, []); self.newest_lock = threading.Lock()
        self.names = None; self.names_m = 0.0; self.names_lock = threading.Lock()

    def item_names(self):
        try:
            m = os.path.getmtime(out("items.json"))            # the list changes while Qwen 4 judges the ideas
        except OSError:
            m = 0.0
        if self.names is None or m != self.names_m:
            with self.names_lock:
                if self.names is None or m != self.names_m:
                    try:
                        from . import show
                        self.names = {i: (it["name"], it["rank"]) for i, it in show.items().items()}; self.names_m = m
                    except Exception:
                        self.names = self.names or {}
        return self.names

    def run_stats(self):
        with self.ev.lock:
            ring = list(self.ev.ring)
        secs = [e["sec"] for e in ring if e.get("k") == "render" and e.get("sec")][-60:]
        lane = [e for e in ring if e.get("k") == "qa"][-60:]
        qa_sec = None
        if len(lane) > 5:
            gaps = sorted(b["t"] - a["t"] for a, b in zip(lane, lane[1:]) if b["t"] - a["t"] < 60)
            qa_sec = round(gaps[len(gaps) // 2], 1) if gaps else None
        im = self.img.get() or {}
        return {"renderSec": round(sorted(secs)[len(secs) // 2], 1) if secs else None, "qaSec": qa_sec,
                "judge": (lane[-1].get("m") if lane and lane[-1].get("m") else _qalias()), "fallback": None,
                "pendingQA": im.get("pending"), "toDraw": im.get("need"), "retired": im.get("retired")}

    def replays(self):
        names = self.item_names(); res = []
        for r in (self.img.get() or {}).get("replays", []):
            nm, rk = names.get(r["id"], (f"#{r['id']}", 0))
            res.append(dict(r, name=nm, rank=rk))
        return res

    def newest_renders(self, n=14):
        """Newest files in out/img/att (locked and cached 120 s when no renders are landing, avoiding 21k-file scan storms)."""
        im = self.img.get() or {}
        ttl = 300 if not im.get("need") and not im.get("pending") else 30
        if time.time() - self.newest[0] < ttl and self.newest[1]:
            return self.newest[1]
        with self.newest_lock:
            if time.time() - self.newest[0] < ttl and self.newest[1]:
                return self.newest[1]
            d = out("img", "att"); best = []
            try:
                with os.scandir(d) as it:
                    for e in it:
                        if e.name.endswith(".webp"):
                            best.append((e.stat().st_mtime, e.name))
            except OSError:
                pass
            best = sorted(best)[-n:]
            names = self.item_names(); res = []
            for t, f in best:
                m = re.match(r"^(\d+)_(\d+)\.webp\Z", f)
                if m:
                    i = int(m.group(1)); nm, rk = names.get(i, (f"#{i}", 0))
                    res.append({"t": round(t, 2), "k": "render", "id": i, "file": f, "name": nm, "rank": rk, "old": True})
            self.newest = (time.time(), res)
            return res

    def snapshot(self, since):
        self.ev.poll()
        lock = out("run.lock"); pid = 0
        try:
            with open(lock, encoding="utf-8") as f:
                pid = int(f.read().strip() or 0)
        except Exception:
            pass
        running = pid_alive(pid)
        try:
            from . import sched
            streaming = sched.stream_override()
        except Exception:
            streaming = False
        sc = cfg().get("schedule", {}); h = int(time.strftime("%H"))
        ns, ne = int(sc.get("night_start", 18)), int(sc.get("night_end", 9))
        night = h >= ns or h < ne
        lines = tail(out("forge.log"), 60)
        lg = parse_log(lines)
        if running:
            phase = "running"
        else:
            last = lines[-1] if lines else ""
            phase = "paused" if "pausing" in last else ("between runs" if night else "resting")
        evs = self.ev.since(since) if since else self.ev.since(time.time() - 3600)
        renders = self.ev.last("render", 14)
        if not renders or time.time() - renders[-1].get("t", 0) > 900:
            renders = self.newest_renders()
        with self.ev.lock:
            today = dict(self.ev.today)
        cd = self.cad.get()
        c_all = cfg()
        return {
            "build": _build(), "thermal": _thermal(), "power": _power(), "v": VERSION, "hv": int(os.path.getmtime(os.path.join(HERE, "_dash.html"))), "now": time.time(), "running": running, "streaming": streaming, "phoneUrl": phone_url(), "shareUrl": share_url(), "pid": pid if running else None, "phase": phase, "night": night, "slice": jload(out("slice.json"), None) if running else None,
            "nightStart": ns, "nightEnd": ne, "idleMin": sc.get("idle_minutes", 15),
            "log": lines[-40:], "progress": lg, "events": evs, "renders": renders, "qa": self.ev.last("qa", 10),
            "today": today, "rates": {"idea": self.ev.rate("idea"), "render": self.ev.rate("render"), "qa": self.ev.rate("qa"), "clip": self.ev.rate("clip"),
                                      "mesh": self.ev.rate("mesh", 30), "cad": self.ev.rate("cad", 30)},
            "replays": self.replays(), "images": {k: v for k, v in (self.img.get() or {}).items() if k != "replays"}, "glb": self.glb.get(), "cad": cd, "clips": self.clp.get(),
            "target": int(c_all.get("ideas", {}).get("target_total", 10000)),
            "top3d": int(c_all.get("model3d", {}).get("top_n", 1000)),
            "hasReviewer": bool(cd.get("reviewed")),
            "gpu": self.gpu.get(), "tokens": _tokens(), "energy": energy.total(), "bench": _bench_brief(), "qwen": _qwen_brief(), "ideas": _ideas_brief(),
        }


def construction():
    """out/construction.json while the system is being rebuilt: every view gets the construction page (/?live=1 skips it)."""
    try:
        with open(out("construction.json"), encoding="utf-8") as f:
            c = json.load(f)
        return dict(c, on=True) if c.get("on", True) else None
    except Exception:
        return None


def _bench_brief():
    """Is a SteveBench design on air (forge/stevebench.py)? Cheap: one stat of out/bench/live.json."""
    try:
        from . import stevebench
        return stevebench.brief()
    except Exception:
        return None


_TOK = {"t": 0.0, "v": None}
_TOK_LOCK = threading.Lock()


def _tokens():
    """Token counter for the stream (forge/tokens.py), reread at most every 2 s."""
    now = time.time()
    if now - _TOK["t"] > 2 or _TOK["v"] is None:
        with _TOK_LOCK:
            now = time.time()
            if now - _TOK["t"] > 2 or _TOK["v"] is None:
                try:
                    v = tokens.total(); v.pop("by", None)
                except Exception:
                    v = _TOK["v"] or {"n": 0}
                _TOK.update(t=now, v=v)
    return _TOK["v"]


SAFE_MP4 = re.compile(r"^\d+\.mp4\Z")
SAFE_GLB = re.compile(r"^\d+\.glb\Z")
SAFE_VIEW = re.compile(r"^/cadview/(\d{1,6})/(\d)\.jpg\Z")
SAFE_ATT = re.compile(r"^\d+_\d+\.webp\Z"); SAFE_IMG = re.compile(r"^\d+\.webp\Z"); SAFE_FONT = re.compile(r"^[\w]+\.ttf\Z")
SAFE_JUDGE = re.compile(r"^[a-z0-9-]+_(stance|attack|cheer|hurt)\.webp\Z|^arena_[a-z0-9-]+\.webp\Z")
SAFE_VOICE = re.compile(r"^[0-9a-f]{20}\.wav\Z")


def music():
    """{scene: [files]} of the stream's own music (data/music, made with ACE-Step 1.5, see README)."""
    d = {}
    try:
        for fn in sorted(os.listdir(os.path.join(ROOT, "data", "music"))):
            m = re.match(r"^([a-z]+)_\d{1,2}\.ogg\Z", fn)
            if m:
                d.setdefault(m.group(1), []).append("/music/" + fn + "?v=%d" % os.path.getmtime(os.path.join(ROOT, "data", "music", fn)))
    except OSError:
        pass
    try:                                                   # the radio: song names for the page, and how the day is split
        from . import music as _mus
        r = _mus.radio(); mc = cfg().get("music") or {}
        r["block"] = int(mc.get("radio_block", 2)); r["score_min"] = float(mc.get("score_min", 6))
        d["_radio"] = r
    except Exception:
        pass
    return d


AUD = None
BOOTH = None


def booth_start():
    """The voice booth (forge/voice.py): Kokoro lines for the show. A problem here never stops the dashboard."""
    global BOOTH
    try:
        from . import voice
        BOOTH = voice.Booth(); BOOTH.start()
    except Exception as e:
        BOOTH = None
        try:
            open(out("dash.log"), "a").write(f"voice booth: {str(e)[:200]}\n")
        except Exception:
            pass


OBS_T = [0.0]


def beat_json(q, make, ua=""):
    """One segment's lines for the show page: the caption text, and where each spoken line will be (/voice/<id>.wav).
    make: only this PC and the home network may have new lines voiced; anyone else gets captions and what is already cached."""
    from . import show
    b = show.beat(q)
    if b is None:
        return None
    now = (q.get("now") or [""])[0] == "1"
    if "OBS/" in ua:
        OBS_T[0] = time.time()
    main = "OBS/" in ua or time.time() - OBS_T[0] > 60     # other open pages must not take the voices' time away from the stream
    for k, ln in enumerate(b["lines"]):
        spoken = ln["t"]; ln["t"] = ln.pop("c", None) or show.caption(spoken); ln["ms"] = int(min(11000, max(1300, 420 + len(spoken) * 62)))
        ln["u"] = None
        if BOOTH is not None and BOOTH.state in ("ready", "setup"):
            try:
                h = BOOTH.want(ln["r"], spoken, prio=(1 if now else 5), make=make, main=main)
                if BOOTH.state == "ready" and BOOTH.can_serve(h):
                    ln["u"] = "/voice/" + h + ".wav"
            except Exception:
                pass
    return b


def serve(open_browser=False):
    global AUD
    S = State(); AUD = Audience(); owner_key(); booth_start()
    my_lan = lan_ip()

    class H(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            try:
                self.request.settimeout(15.0)
            except Exception:
                pass

        def log_message(self, *a):
            pass

        def online(self):
            return bool(self.headers.get("Cf-Ray") or self.headers.get("Cf-Connecting-Ip"))

        def is_local_pc(self):
            ip = self.client_address[0]
            return (ip in ("127.0.0.1", "::1") or ip.startswith("127.")) and not self.online()

        def valid_host(self):
            """Defend against DNS rebinding on localhost/LAN while allowing the Cloudflare tunnel hostname."""
            h = (self.headers.get("Host") or "").strip().lower()
            if not h:
                return True
            hn = h.split(":")[0] if not h.startswith("[") else h.split("]")[0].lstrip("[")
            if hn in ("127.0.0.1", "localhost", "::1"):
                return True
            if my_lan and hn == my_lan:
                return True
            if self.online() and hn.endswith(".trycloudflare.com"):
                return True
            return local_client(hn)

        def is_owner(self, q):
            if not self.online():
                return True                            # this PC or the home network
            import hmac
            k = (q.get("key") or [""])[0]
            return bool(k) and hmac.compare_digest(k, owner_key())

        def send(self, code, body, ctype, cache="no-store"):
            self._headers_sent = True
            try:
                AUD.sent(len(body), self.online())
            except Exception:
                pass
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache); self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers()
            self.wfile.write(body)

        def file(self, path, ctype):
            try:
                sz = os.path.getsize(path)
                f = open(path, "rb")
            except OSError:
                return self.send(404, b"not found", "text/plain")
            with f:
                self._headers_sent = True
                try:
                    AUD.sent(sz, self.online())
                except Exception:
                    pass
                self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(sz))
                self.send_header("Cache-Control", "max-age=86400"); self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers()
                while True:
                    buf = f.read(65536)
                    if not buf:
                        break
                    self.wfile.write(buf)

        def host_get(self, p, q):
            from . import host
            if not self.is_local_pc():
                return self.send(403, b"this PC only", "text/plain")
            g = lambda k, d="": (q.get(k) or [d])[0]
            if p == "/host":
                host.stt().start()                         # first time: sets up speech recognition in the background
                with open(os.path.join(HERE, "_host.html"), "rb") as f:
                    return self.send(200, f.read(), "text/html; charset=utf-8")
            if p == "/host/avatar":
                for nm, ct in (("avatar.png", "image/png"), ("avatar.jpg", "image/jpeg"), ("avatar.webp", "image/webp")):
                    ap = os.path.join(ROOT, "data", "host", nm)
                    if os.path.exists(ap):
                        return self.file(ap, ct)
                return self.send(404, b"no avatar", "text/plain")
            if p == "/api/host/state":
                return self.send(200, json.dumps(host.public(full=True)).encode(), "application/json")
            if p == "/api/host/rtc":
                try:
                    return self.send(200, json.dumps(host.rtc_get(g("side", "app"), int(g("a", "0") or 0), int(g("gen", "0") or 0))).encode(), "application/json")
                except ValueError:
                    return self.send(400, b"bad", "text/plain")
            if p == "/api/host/find":
                return self.send(200, json.dumps(host.find(g("q"))).encode(), "application/json")
            return self.send(404, b"not found", "text/plain")

        def do_POST(self):
            """Only the chime-in app and the broadcast page on this PC post anything (forge/host.py)."""
            self._headers_sent = False
            try:
                if not self.is_local_pc() or not self.valid_host():
                    return self.send(403, b"this PC only", "text/plain")
                origin = (self.headers.get("Origin") or "").lower()
                if origin and not re.match(r"^https?://(127\.0\.0\.1|localhost|\[::1\])(:\d+)?\Z", origin):
                    return self.send(403, b"wrong origin", "text/plain")
                u = urlparse(self.path); p = u.path; q = parse_qs(u.query)
                try:
                    n = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    n = 0
                if not p.startswith("/api/host/") or n > 6_000_000:
                    return self.send(404, b"not found", "text/plain")
                raw = self.rfile.read(n) if n else b""
                from . import host
                J = lambda d: self.send(200, json.dumps(d).encode(), "application/json")
                if p == "/api/host/utter":                 # one utterance, 16-bit mono PCM: recognize it, then act on it
                    try:
                        rate = int((q.get("rate") or ["16000"])[0])
                    except ValueError:
                        rate = 16000
                    txt = host.stt().hear(raw, rate)
                    if txt is None:
                        return J({"ok": False, "stt": host.stt().status()})
                    return J(dict(host.said(txt, "voice") if len(txt) > 1 else {"ok": False}, text=txt))
                try:
                    d = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    return self.send(400, b"bad json", "text/plain")
                if p == "/api/host/beat":
                    return J(host.beat(d))
                if p == "/api/host/said":
                    return J(host.said(str(d.get("text") or ""), "typed"))
                if p == "/api/host/control":
                    return J(host.set_control(bool(d.get("on"))))
                if p == "/api/host/decide":
                    return J({"ok": host.answer(str(d.get("id") or ""), str(d.get("choice") or ""), str(d.get("note") or ""), "button")})
                if p == "/api/host/feedback":
                    host.reward(int(d.get("n") or 0), max(-1.0, min(1.0, float(d.get("r") or 0))), str(d.get("why") or "thumb")); return J({"ok": True})
                if p == "/api/host/over":
                    host.talked_over(int(d.get("n") or 0)); return J({"ok": True})
                if p == "/api/host/next":
                    return J({"next": host.queue_next(int(d.get("id") or 0))})
                if p == "/api/host/note":
                    if d.get("drop") is not None:
                        host.drop_note(str(d.get("kind") or "picture"), int(d["drop"]))
                    else:
                        host.add_note(str(d.get("kind") or "picture"), str(d.get("text") or ""))
                    return J({"ok": True})
                if p == "/api/host/rtc":
                    return J(host.rtc_post(str(d.get("side") or "app"), d))
                return self.send(404, b"not found", "text/plain")
            except (ConnectionError, TimeoutError, OSError):
                return
            except Exception as e:
                if not getattr(self, "_headers_sent", False):
                    try:
                        return self.send(500, str(e)[:300].encode(), "text/plain")
                    except ConnectionError:
                        return

        def do_GET(self):
            self._headers_sent = False
            if not local_client(self.client_address[0]):
                return self.send(403, b"home network only", "text/plain")
            if not self.valid_host():
                return self.send(403, b"invalid host", "text/plain")
            u = urlparse(self.path); p = u.path; q = parse_qs(u.query)
            try:
                if p in ("/", "/index.html"):
                    if "broadcast" not in u.query:     # the OBS capture is not a visitor
                        AUD.load(self.online())
                    page = "_construction.html" if construction() and "live=1" not in u.query else "_dash.html"
                    with open(os.path.join(HERE, page), "rb") as f:
                        html_bytes = f.read()
                    return self.send(200, html_bytes, "text/html; charset=utf-8")
                if p == "/api/state":
                    try:
                        since = float((q.get("since") or ["0"])[0] or 0)
                    except ValueError:
                        return self.send(400, b"bad since", "text/plain")
                    bc = (q.get("bc") or [""])[0] == "1"       # the broadcast view: always the friends' show, never counted as a viewer
                    on = self.online(); own = self.is_owner(q) and not bc
                    ip = self.client_address[0]
                    if not bc:
                        AUD.seen((q.get("vid") or [""])[0], "online" if on else ("this PC" if ip.startswith("127.") or ip == "::1" else "home Wi-Fi"),
                                 self.headers.get("User-Agent", ""), self.headers.get("Cf-Ipcountry", "") if on else "home")
                    snap = dict(S.snapshot(since), watching=AUD.watching(), catalog=CATALOG, owner=own)
                    if own:
                        snap.update(audience=AUD.summary(), runStats=S.run_stats())
                        if self.is_local_pc() or on:           # never leak owner.key to arbitrary LAN devices
                            snap["ownerUrl"] = owner_url()
                    else:                              # a friend on the shared link: the show, not the log
                        snap = dict(snap, public=True, log=[], pid=None, phoneUrl=None, shareUrl=None,
                                    progress={k: v for k, v in (snap.get("progress") or {}).items() if k not in ("line", "headline")})
                    snap["voice"] = (lambda v: {"state": v["state"], "note": v["note"] if own else "", **({k: v[k] for k in ("queue", "late", "lane")} if own else {})})(BOOTH.status()) if BOOTH is not None else {"state": "off", "note": ""}
                    try:                               # the host from the chime-in app (forge/host.py)
                        from . import host
                        snap["host"] = host.public()
                        snap["hostrx"] = bool(bc and self.is_local_pc())      # only the page OBS shows receives his camera and mic
                    except Exception:
                        snap["host"] = None
                    if bc:                             # no viewer names on YouTube
                        snap.update(bc=True, fine=fine_print(), watching={"n": 0, "names": []})
                        h = (q.get("h") or [""])[0]
                        if h and self.is_local_pc():   # OBS on this PC, not the tunnel
                            try:                       # which browser sent it (OBS says "OBS/" in its user agent)
                                ua = self.headers.get("User-Agent") or ""
                                hd = json.loads(h[:2000]); hd["ua"] = "obs" if "OBS/" in ua else ("chrome" if "Chrome/" in ua else ua[:20]); h = json.dumps(hd)
                            except Exception:
                                pass
                            bc_health(h)               # the OBS page's own health line (out/broadcast_health.log)
                    return self.send(200, json.dumps(snap).encode(), "application/json")
                if p == "/api/hello":
                    n = AUD.hello((q.get("vid") or [""])[0], (q.get("name") or [""])[0])
                    return self.send(200, json.dumps({"name": n}).encode(), "application/json")
                if p.startswith("/att/") and SAFE_ATT.match(p[5:]):
                    return self.file(out("img", "att", p[5:]), "image/webp")
                if p.startswith("/img/") and SAFE_IMG.match(p[5:]):
                    return self.file(out("img", p[5:]), "image/webp")
                if p.startswith("/ref/") and SAFE_IMG.match(p[5:]):     # the original of a product: the plain object, no screen (images.draw_ref)
                    return self.file(out("img", "ref", p[5:]), "image/webp")
                if p.startswith("/glb/") and SAFE_GLB.match(p[5:]):
                    return self.file(out("glb", p[5:]), "model/gltf-binary")
                if p.startswith("/cadglb/") and SAFE_GLB.match(p[8:]):
                    return self.file(out("cad", "glb", p[8:]), "model/gltf-binary")
                vm = SAFE_VIEW.match(p)
                if vm:                                 # Qwen 4's four views of its own CAD, one sheet per round
                    i, r = vm.group(1), vm.group(2)
                    f = os.path.join(out("cad"), i, "views.jpg") if r == "0" else os.path.join(out("cad"), i, f"r{r}", "views.jpg")
                    return self.file(f, "image/jpeg")
                if p.startswith("/fonts/") and SAFE_FONT.match(p[7:]):
                    return self.file(data("fonts", p[7:]), "font/ttf")
                if p.startswith("/judges/") and SAFE_JUDGE.match(p[8:]):
                    return self.file(out("judges", p[8:]), "image/webp")
                if p.startswith("/review/") and SAFE_IMG.match(p[8:]):
                    return self.file(out("review", p[8:]), "image/webp")
                if p == "/api/reviewtest" and self.is_local_pc():
                    # strictly this PC only (never through Cloudflare tunnel or LAN): run design reviewer on one sheet
                    from . import review, show, llm, qa
                    from PIL import Image
                    g = S.gpu.get() or {}
                    if (q.get("force") or [""])[0] != "1" and (g.get("mem") or 0) > 6500:
                        return self.send(409, json.dumps({"err": f"GPU busy ({g.get('mem')} MiB in use); retry between turns or pass &force=1"}).encode(), "application/json")
                    try:
                        i = int((q.get("id") or ["0"])[0]); model = (q.get("model") or [""])[0] or qa.judge_model()
                        it = show.items().get(i); sp = (jload(out("specs.json"), {}) or {}).get(str(i))
                        with Image.open(out("review", f"{i}.webp")) as im0:
                            a = review.ask(it, sp, im0.convert("RGB"), model)
                        if (q.get("unload") or [""])[0] == "1":
                            llm.unload(model)
                        return self.send(200, json.dumps(dict(a, id=i, model=model)).encode(), "application/json")
                    except Exception as e:
                        return self.send(500, json.dumps({"err": str(e)[:300]}).encode(), "application/json")
                if p == "/api/reviewcheck" and self.is_local_pc():
                    from . import review                  # strictly this PC only (never through Cloudflare tunnel or LAN)
                    g = S.gpu.get() or {}
                    if (q.get("force") or [""])[0] != "1" and (g.get("mem") or 0) > 6500:
                        return self.send(409, json.dumps({"err": f"GPU busy ({g.get('mem')} MiB in use); retry between turns or pass &force=1"}).encode(), "application/json")
                    hold = out("gpu_hold.flag")
                    try:
                        with open(hold, "w", encoding="utf-8") as hf:
                            hf.write(str(os.getpid()))
                        return self.send(200, json.dumps(review.check((q.get("model") or [""])[0] or _qalias())).encode(), "application/json")
                    except Exception as e:
                        return self.send(500, json.dumps({"err": str(e)[:300]}).encode(), "application/json")
                    finally:
                        try:
                            if os.path.exists(hold):
                                os.remove(hold)
                        except OSError:
                            pass
                if p.startswith("/clip/") and SAFE_MP4.match(p[6:]):
                    return self.file(out("clips", p[6:]), "video/mp4")
                if p == "/host" or p.startswith("/api/host/") or p == "/host/avatar":      # the chime-in app: this PC only, never the tunnel or the LAN
                    return self.host_get(p, q)
                m = re.match(r"^/cadpy/(\d{1,6})\Z", p)
                if m:                                      # the build123d program of an item, for the code panel next to its model
                    return self.file(os.path.join(out("cad"), m.group(1), "best.py"), "text/plain; charset=utf-8")
                if p == "/api/build":                      # the live build (forge/showcase.py)
                    from . import showcase
                    return self.send(200, json.dumps(showcase.full()).encode(), "application/json")
                if p == "/api/beat":
                    b = beat_json(q, make=not self.online(), ua=self.headers.get("User-Agent") or "")
                    return self.send(200 if b else 404, json.dumps(b or {}).encode(), "application/json")
                if p == "/api/construction":
                    c = construction() or {"on": False}
                    return self.send(200, json.dumps(c).encode(), "application/json")
                if p == "/api/bench":
                    from . import stevebench
                    return self.send(200, json.dumps(stevebench.public()).encode(), "application/json")
                if p == "/api/benchfile":
                    from . import stevebench
                    cid = (q.get("case") or [""])[0]
                    if not re.match(r"^[a-z]{2,20}\Z", cid):
                        return self.send(400, b"bad case", "text/plain")
                    txt = stevebench.artifact(cid)
                    return self.send(200 if txt is not None else 404, json.dumps({"text": txt}).encode(), "application/json")
                if p == "/api/qwen":                       # what Qwen 4 is doing right now, with the code it is writing
                    d = jload(out("qwen", "live.json"), None) or {}
                    return self.send(200, json.dumps(d).encode(), "application/json")
                if p == "/api/ideas":                      # the newest text verdicts, for the hearing on the stream
                    from . import ideajudge
                    return self.send(200, json.dumps({"counts": ideajudge.counts(), "recent": ideajudge.recent(40)}).encode(), "application/json")
                if p == "/api/cadrounds":
                    try:
                        cid = int((q.get("id") or ["0"])[0] or 0)
                    except ValueError:
                        return self.send(400, b"bad id", "text/plain")
                    rr = jload(os.path.join(out("cad"), str(cid), "rounds.json"), None) or []
                    keep = [{k: r.get(k) for k in ("round", "ok", "err", "checks", "look", "dims", "tok", "s", "views_url")} for r in rr]
                    return self.send(200, json.dumps(keep).encode(), "application/json")
                if p == "/api/vault":
                    from . import show
                    return self.send(200, json.dumps(show.vault()).encode(), "application/json")
                if p == "/api/cad":
                    from . import show
                    try:
                        cid = int((q.get("id") or ["0"])[0] or 0)
                    except ValueError:
                        return self.send(400, b"bad id", "text/plain")
                    ci = show.cad_info(cid)
                    return self.send(200 if ci else 404, json.dumps(ci or {}).encode(), "application/json")
                if p.startswith("/voice/") and SAFE_VOICE.match(p[7:]):
                    from . import voice
                    if BOOTH is not None and BOOTH.wait(p[7:-4], 10.0):
                        return self.file(voice.wav_path(p[7:-4]), "audio/wav")
                    return self.send(404, b"not voiced", "text/plain")
                if p == "/api/music":                      # the tracks in data/music: scene_number.ogg (forge/_dash.html picks by scene)
                    return self.send(200, json.dumps(music()).encode(), "application/json")
                if p == "/api/dj":                         # what the station says before a radio song (Kokoro, voice "dj")
                    from . import music as _mus
                    fn = (q.get("f") or [""])[0]
                    try:
                        line = _mus.dj_line(fn, int((q.get("n") or ["0"])[0] or 0)) if re.match(r"^radio_\d{1,2}\.ogg\Z", fn) else None
                    except ValueError:
                        line = None
                    u = None
                    if line and BOOTH is not None and BOOTH.state == "ready":
                        try:
                            h = BOOTH.want("dj", line, prio=5, make=not self.online(), main=True)
                            if BOOTH.can_serve(h):
                                u = "/voice/" + h + ".wav"
                        except Exception:
                            pass
                    return self.send(200, json.dumps({"t": line, "u": u}).encode(), "application/json")
                if p.startswith("/music/") and re.match(r"^[a-z]+_\d{1,2}\.ogg\Z", p[7:]):
                    return self.file(os.path.join(ROOT, "data", "music", p[7:]), "audio/ogg")
                if p == "/api/judges":
                    from . import judges
                    return self.send(200, json.dumps(judges.catalog()).encode(), "application/json")
            except (ConnectionError, TimeoutError, OSError) as e:
                if isinstance(e, (ConnectionError, TimeoutError)) or getattr(e, "winerror", None) in (10053, 10054, 10058):
                    return
                if not getattr(self, "_headers_sent", False):
                    try:
                        return self.send(500, str(e)[:300].encode(), "text/plain")
                    except ConnectionError:
                        return
                return
            except Exception as e:
                if not getattr(self, "_headers_sent", False):
                    try:
                        return self.send(500, str(e)[:300].encode(), "text/plain")
                    except ConnectionError:
                        return
                return
            self.send(404, b"not found", "text/plain")

    try:
        srv = ThreadingHTTPServer((host(), port()), H)
    except OSError:
        print(f"dashboard already running at {url()}")
        if open_browser:
            open_it()
        return
    print(f"dashboard at {url()}" + (f"  phone: {phone_url()}" if phone_url() else "") + "  (Ctrl+C to stop)")
    try:
        with open(out("dash.json"), "w", encoding="utf-8") as f:
            json.dump({"pid": os.getpid(), "v": VERSION, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "url": url(), "phone": phone_url()}, f)
    except Exception:
        pass

    reload = threading.Event()

    def watch_code():                                  # new code on disk: hand over to a fresh server
        files = [os.path.join(HERE, f) for f in ("dash.py", "judges.py", "sheets.py", "util.py", "sched.py", "voice.py", "voice_worker.py", "show.py", "showcase.py", "music.py", "booth.py", "tokens.py", "grade.py", "review.py", "llm.py", "qwen.py", "stevebench.py", "bench_briefs.py", "energy.py", "ideajudge.py", "host.py", "ideas.py", "_construction.html")] + [os.path.join(ROOT, "config.yaml")]
        files = [f for f in files if os.path.exists(f)]
        m0 = [os.path.getmtime(f) for f in files]
        while True:
            time.sleep(15)
            try:
                if [os.path.getmtime(f) for f in files] != m0:
                    reload.set(); srv.shutdown(); return
            except Exception:
                pass
    threading.Thread(target=watch_code, daemon=True).start()
    from . import sched
    threading.Thread(target=energy.loop, args=(S.gpu.get, sched.run_alive), daemon=True).start()     # the $ counter
    threading.Thread(target=sched.keeper, daemon=True).start()   # OBS open and no run alive: start the scheduled task
    if (cfg().get("dashboard") or {}).get("share"):
        threading.Thread(target=share_keeper, daemon=True).start()
    elif share_state():
        share_stop()
    if (cfg().get("dashboard") or {}).get("judges_art", True):
        from . import judges
        threading.Thread(target=judges.background, args=(threading.Event(),), daemon=True).start()
    if open_browser:
        threading.Timer(0.8, open_it).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    AUD.save(force=True)
    try:
        if BOOTH is not None:
            BOOTH.close()
    except Exception:
        pass
    if reload.is_set():
        srv.server_close(); spawn([x for x in sys.argv[1:] if x != "--open"]); os.kill(os.getpid(), 15)                  # on Windows: ends at once. os._exit can hang there with the GPU library loaded


def open_it():
    """Open full screen in Edge or Chrome app mode if found, else the default browser."""
    u = url()
    if os.name == "nt":
        for exe in (r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
                    r"C:\Program Files\Google\Chrome\Application\chrome.exe"):
            if os.path.exists(exe):
                subprocess.Popen([exe, f"--app={u}", "--start-maximized"]); return
    import webbrowser
    webbrowser.open(u)


def running():
    import socket
    try:
        with socket.create_connection(("127.0.0.1", port()), timeout=0.5):
            return True
    except OSError:
        return False


def share_keeper():
    """Keep the friends link up: retry with backoff when Cloudflare is busy (429), reopen if the tunnel dies."""
    wait = 45
    _note_share()
    while True:
        try:
            if not share_url():
                share_start()
                _note_share()
                if share_url():
                    wait = 45
                else:
                    share_stop(); wait = min(wait * 2, 900)
        except Exception as e:
            try:
                open(out("share.log"), "a").write(f"\nkeeper: {str(e)[:200]}\n")
            except Exception:
                pass
            wait = min(wait * 2, 900)
        time.sleep(wait if not share_url() else 60)


def _note_share():
    try:
        with open(out("dash.json"), encoding="utf-8") as f:
            d = json.load(f)
        d["share"] = share_url(); d["owner"] = owner_url()
        tmp = out("dash.json") + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f)
        os.replace(tmp, out("dash.json"))
    except Exception:
        pass


def server_version():
    import urllib.request
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port()}/api/state?since=9e12", timeout=8) as r:
            return json.load(r).get("v")
    except Exception:
        return None


def kill_old_server():
    """Only stop a dead/hung dashboard whose PID matches our own dash.json."""
    if os.name != "nt":
        return
    try:
        with open(out("dash.json"), encoding="utf-8") as f:
            old_pid = int(json.load(f).get("pid") or 0)
    except Exception:
        return
    if not old_pid or old_pid == os.getpid():
        return
    try:
        r = subprocess.run(["tasklist", "/FI", f"PID eq {old_pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=10, creationflags=0x08000000)
        if "python" in (r.stdout or "").lower():
            subprocess.run(["taskkill", "/PID", str(old_pid), "/F"], capture_output=True, timeout=10, creationflags=0x08000000)
            time.sleep(1.5)
    except Exception:
        pass


def ensure(open_browser=False):
    """Start the dashboard server in the background if it is not up (used at the start of every run)."""
    if not (cfg().get("dashboard") or {}).get("enabled", True):
        return
    if running():
        v = server_version()
        if v is None:
            time.sleep(2.0)
            v = server_version()
            if v is None:
                kill_old_server()
    if not running():
        spawn()
    if open_browser:
        time.sleep(1.0); open_it()
    shortcut()


def spawn(args=None):
    flags = 0
    if os.name == "nt":
        flags = 0x00000008 | 0x00000200 | 0x08000000    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
    py = sys.executable
    if os.name == "nt" and py.lower().endswith("python.exe") and os.path.exists(py[:-10] + "pythonw.exe"):
        py = py[:-10] + "pythonw.exe"
    try:
        with open(out("dash.log"), "a", encoding="utf-8") as lf:
            subprocess.Popen([py, os.path.join(ROOT, "run.py")] + (args or ["dash"]), cwd=ROOT, creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=lf)
    except Exception:
        return


def shortcut():
    """A desktop link to the dashboard, made once."""
    if os.name != "nt":
        return
    for d in (os.path.join(os.environ.get("USERPROFILE", ""), "Desktop"), os.path.join(os.environ.get("OneDrive", ""), "Desktop")):
        if d and os.path.isdir(d):
            p = os.path.join(d, "LCDs On Everything live.url"); old = os.path.join(d, "LCD Forge live.url")
            if os.path.exists(old) and not os.path.exists(p):
                try:
                    os.replace(old, p)
                except Exception:
                    pass
            if not os.path.exists(p):
                try:
                    open(p, "w").write(f"[InternetShortcut]\nURL={url()}\n")
                except Exception:
                    pass
            return
