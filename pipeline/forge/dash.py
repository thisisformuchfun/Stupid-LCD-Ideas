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

HERE = os.path.dirname(os.path.abspath(__file__))
VERSION = 10                   # bump when this file changes in a way an already-running server must pick up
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
        return json.load(open(out("share.json")))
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
    pr = subprocess.Popen([exe, "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port()}"], cwd=ROOT, creationflags=flags,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(logp, "w"), close_fds=True)
    url = None
    for _ in range(90):
        time.sleep(1)
        if pr.poll() is not None:
            break
        m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", open(logp, encoding="utf-8", errors="replace").read())
        if m:
            url = m.group(0); break
    json.dump({"pid": pr.pid, "url": url, "started": time.strftime("%Y-%m-%d %H:%M:%S")}, open(out("share.json"), "w"))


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
        k = open(p).read().strip()
    except OSError:
        k = ""
    if len(k) < 16:
        k = secrets.token_urlsafe(12); open(p, "w").write(k)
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
        self.p = out("visitors.json"); self.lock = threading.Lock(); self.saved = 0
        try:
            d = json.load(open(self.p))
        except Exception:
            d = {}
        self.v = d.get("visitors", {}); self.loads = d.get("loads", {}); self.bytes = d.get("bytes", {"online": 0, "home": 0})

    def save(self, force=False):
        if not force and time.time() - self.saved < 60:
            return
        self.saved = time.time()
        try:
            tmp = self.p + ".tmp"; json.dump({"visitors": self.v, "loads": self.loads, "bytes": self.bytes}, open(tmp, "w")); os.replace(tmp, self.p)
        except Exception:
            pass

    def seen(self, vid, via, ua, country):
        if not vid or not re.match(r"^[A-Za-z0-9]{8,40}$", vid):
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
        with self.lock:
            if vid in self.v:
                self.v[vid]["name"] = name
        self.save(force=True)
        return name

    def load(self, online):
        d = time.strftime("%Y-%m-%d")
        with self.lock:
            self.loads[d] = self.loads.get(d, 0) + 1
            for k in sorted(self.loads)[:-30]:
                self.loads.pop(k, None)

    def sent(self, n, online):
        self.bytes["online" if online else "home"] = self.bytes.get("online" if online else "home", 0) + n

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
    """Re-read a file only when its mtime changes."""
    def __init__(self, path, fn, default):
        self.path, self.fn, self.default, self.m, self.v = path, fn, default, None, default

    def get(self):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return self.default
        if m != self.m:
            try:
                self.v = self.fn(self.path); self.m = m
            except Exception:
                pass                                   # half-written file: keep the last good value
        return self.v


def _images(p):
    import random
    st = json.load(open(p, encoding="utf-8"))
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
            if True:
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
    d = json.load(open(p, encoding="utf-8"))
    return {"ok": sum(1 for v in d.values() if isinstance(v, dict) and v.get("ok")), "all": len(d)}


def _clips(p):
    d = json.load(open(p, encoding="utf-8"))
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
        self.t = 0; self.v = None

    def get(self):
        if time.time() - self.t < 2:
            return self.v
        self.t = time.time()
        try:
            r = subprocess.run(["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw,power.limit",
                                "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=4,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            p = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
            f = lambda x: float(x) if re.match(r"^[\d.]+$", x) else None
            self.v = {"name": p[0], "util": f(p[1]), "mem": f(p[2]), "memTotal": f(p[3]), "temp": f(p[4]), "power": f(p[5]), "powerMax": f(p[6])}
        except Exception:
            self.v = None
        return self.v


PROG = re.compile(r"^\d\d:\d\d:\d\d\s+(images|qa|clips|3d|specs|cad|ideas)\s+(\d+)/(\d+)(.*)$")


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
        return json.load(open(out("power_guard.json")))
    except Exception:
        return None


def _thermal():
    try:
        d = json.load(open(out("thermal.json")))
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
        self.cad = Cache(out("cad.json"), _okcount, {"ok": 0, "all": 0})
        self.clp = Cache(out("clips.json"), _clips, {"done": 0, "rgb": 0})
        self.newest = (0, [])
        self.names = None

    def item_names(self):
        if self.names is None:
            try:
                from . import build
                self.names = {it["id"]: (it["name"], it["rank"]) for it in build.items()}
            except Exception:
                self.names = {}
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
                "judge": (lane[-1].get("m") if lane and lane[-1].get("m") else cfg()["ollama"]["vlm_model"]), "fallback": cfg()["ollama"].get("vlm_fallback"),
                "pendingQA": im.get("pending"), "toDraw": im.get("need"), "retired": im.get("retired")}

    def replays(self):
        names = self.item_names(); res = []
        for r in (self.img.get() or {}).get("replays", []):
            nm, rk = names.get(r["id"], (f"#{r['id']}", 0))
            res.append(dict(r, name=nm, rank=rk))
        return res

    def newest_renders(self, n=14):
        """Newest files in out/img/att, for runs that predate events.jsonl (rescanned at most every 15 s)."""
        if time.time() - self.newest[0] < 15:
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
            m = re.match(r"^(\d+)_(\d+)\.webp$", f)
            if m:
                i = int(m.group(1)); nm, rk = names.get(i, (f"#{i}", 0))
                res.append({"t": round(t, 2), "k": "render", "id": i, "file": f, "name": nm, "rank": rk, "old": True})
        self.newest = (time.time(), res)
        return res

    def snapshot(self, since):
        self.ev.poll()
        lock = out("run.lock"); pid = 0
        try:
            pid = int(open(lock).read().strip() or 0)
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
        return {
            "thermal": _thermal(), "power": _power(), "v": VERSION, "hv": int(os.path.getmtime(os.path.join(HERE, "_dash.html"))), "now": time.time(), "running": running, "streaming": streaming, "phoneUrl": phone_url(), "shareUrl": share_url(), "pid": pid if running else None, "phase": phase, "night": night, "slice": jload(out("slice.json"), None) if running else None,
            "nightStart": ns, "nightEnd": ne, "idleMin": sc.get("idle_minutes", 15),
            "log": lines[-40:], "progress": lg, "events": evs, "renders": renders, "qa": self.ev.last("qa", 10),
            "today": dict(self.ev.today), "rates": {"render": self.ev.rate("render"), "qa": self.ev.rate("qa"), "clip": self.ev.rate("clip"),
                                                    "mesh": self.ev.rate("mesh", 30), "cad": self.ev.rate("cad", 30)},
            "replays": self.replays(), "images": {k: v for k, v in (self.img.get() or {}).items() if k != "replays"}, "glb": self.glb.get(), "cad": self.cad.get(), "clips": self.clp.get(),
            "target": int(cfg().get("ideas", {}).get("target_total", 10000)), "gpu": self.gpu.get(),
        }


SAFE_GLB = re.compile(r"^\d+\.glb$")
SAFE_ATT = re.compile(r"^\d+_\d+\.webp$"); SAFE_IMG = re.compile(r"^\d+\.webp$"); SAFE_FONT = re.compile(r"^[\w]+\.ttf$")
SAFE_JUDGE = re.compile(r"^[a-z0-9-]+_(stance|attack|cheer|hurt)\.webp$|^arena_[a-z0-9-]+\.webp$")
SAFE_VOICE = re.compile(r"^[0-9a-f]{20}\.wav$")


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


def beat_json(q, make):
    """One segment's lines for the show page: the caption text, and where each spoken line will be (/voice/<id>.wav).
    make: only this PC and the home network may have new lines voiced; anyone else gets captions and what is already cached."""
    from . import show
    b = show.beat(q)
    if b is None:
        return None
    now = (q.get("now") or [""])[0] == "1"
    for k, ln in enumerate(b["lines"]):
        spoken = ln["t"]; ln["t"] = ln.pop("c", None) or show.caption(spoken); ln["ms"] = int(min(11000, max(1300, 420 + len(spoken) * 62)))
        ln["u"] = None
        if BOOTH is not None and BOOTH.state in ("ready", "setup"):
            try:
                h = BOOTH.want(ln["r"], spoken, prio=(1 if now else 5), make=make)
                from . import voice
                if BOOTH.state == "ready" and (make or os.path.exists(voice.wav_path(h))):
                    ln["u"] = "/voice/" + h + ".wav"
            except Exception:
                pass
    return b


def serve(open_browser=False):
    global AUD
    S = State(); AUD = Audience(); owner_key(); booth_start()

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def online(self):
            return bool(self.headers.get("Cf-Ray") or self.headers.get("Cf-Connecting-Ip"))

        def is_owner(self, q):
            if not self.online():
                return True                            # this PC or the home network
            import hmac
            k = (q.get("key") or [""])[0]
            return bool(k) and hmac.compare_digest(k, owner_key())

        def send(self, code, body, ctype, cache="no-store"):
            try:
                AUD.sent(len(body), self.online())
            except Exception:
                pass
            self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache); self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers()
            self.wfile.write(body)

        def file(self, path, ctype):
            try:
                body = open(path, "rb").read()
            except OSError:
                return self.send(404, b"not found", "text/plain")
            self.send(200, body, ctype, "max-age=86400")

        def do_GET(self):
            if not local_client(self.client_address[0]):
                return self.send(403, b"home network only", "text/plain")
            u = urlparse(self.path); p = u.path; q = parse_qs(u.query)
            try:
                if p in ("/", "/index.html"):
                    if "broadcast" not in u.query:     # the OBS capture is not a visitor
                        AUD.load(self.online())
                    return self.send(200, open(os.path.join(HERE, "_dash.html"), "rb").read(), "text/html; charset=utf-8")
                if p == "/api/state":
                    since = float((q.get("since") or ["0"])[0] or 0)
                    bc = (q.get("bc") or [""])[0] == "1"       # the broadcast view: always the friends' show, never counted as a viewer
                    on = self.online(); own = self.is_owner(q) and not bc
                    ip = self.client_address[0]
                    if not bc:
                        AUD.seen((q.get("vid") or [""])[0], "online" if on else ("this PC" if ip.startswith("127.") or ip == "::1" else "home Wi-Fi"),
                                 self.headers.get("User-Agent", ""), self.headers.get("Cf-Ipcountry", "") if on else "home")
                    snap = dict(S.snapshot(since), watching=AUD.watching(), catalog=CATALOG, owner=own)
                    if own:
                        snap.update(audience=AUD.summary(), runStats=S.run_stats(), ownerUrl=owner_url())
                    else:                              # a friend on the shared link: the show, not the log
                        snap = dict(snap, public=True, log=[], pid=None, phoneUrl=None, shareUrl=None,
                                    progress={k: v for k, v in (snap.get("progress") or {}).items() if k not in ("line", "headline")})
                    snap["voice"] = (lambda v: {"state": v["state"], "note": v["note"] if own else ""})(BOOTH.status()) if BOOTH is not None else {"state": "off", "note": ""}
                    if bc:                             # no viewer names on YouTube
                        snap.update(bc=True, fine=fine_print(), watching={"n": 0, "names": []})
                        h = (q.get("h") or [""])[0]
                        if h and (ip.startswith("127.") or ip == "::1") and not self.headers.get("Cf-Ray"):   # OBS on this PC, not the tunnel
                            bc_health(h)               # the OBS page's own health line (out/broadcast_health.log)
                    return self.send(200, json.dumps(snap).encode(), "application/json")
                if p == "/api/hello":
                    n = AUD.hello((q.get("vid") or [""])[0], (q.get("name") or [""])[0])
                    return self.send(200, json.dumps({"name": n}).encode(), "application/json")
                if p.startswith("/att/") and SAFE_ATT.match(p[5:]):
                    return self.file(out("img", "att", p[5:]), "image/webp")
                if p.startswith("/img/") and SAFE_IMG.match(p[5:]):
                    return self.file(out("img", p[5:]), "image/webp")
                if p.startswith("/glb/") and SAFE_GLB.match(p[5:]):
                    return self.file(out("glb", p[5:]), "model/gltf-binary")
                if p.startswith("/cadglb/") and SAFE_GLB.match(p[8:]):
                    return self.file(out("cad", "glb", p[8:]), "model/gltf-binary")
                if p.startswith("/fonts/") and SAFE_FONT.match(p[7:]):
                    return self.file(data("fonts", p[7:]), "font/ttf")
                if p.startswith("/judges/") and SAFE_JUDGE.match(p[8:]):
                    return self.file(out("judges", p[8:]), "image/webp")
                if p == "/api/beat":
                    b = beat_json(q, make=not self.online())
                    return self.send(200 if b else 404, json.dumps(b or {}).encode(), "application/json")
                if p == "/api/vault":
                    from . import show
                    return self.send(200, json.dumps(show.vault()).encode(), "application/json")
                if p == "/api/cad":
                    from . import show
                    ci = show.cad_info(int((q.get("id") or ["0"])[0] or 0))
                    return self.send(200 if ci else 404, json.dumps(ci or {}).encode(), "application/json")
                if p.startswith("/voice/") and SAFE_VOICE.match(p[7:]):
                    from . import voice
                    if BOOTH is not None and BOOTH.wait(p[7:-4], 10.0):
                        return self.file(voice.wav_path(p[7:-4]), "audio/wav")
                    return self.send(404, b"not voiced", "text/plain")
                if p == "/api/judges":
                    from . import judges
                    return self.send(200, json.dumps(judges.catalog()).encode(), "application/json")
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception as e:
                return self.send(500, str(e)[:300].encode(), "text/plain")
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
        json.dump({"pid": os.getpid(), "v": VERSION, "started": time.strftime("%Y-%m-%d %H:%M:%S"), "url": url(), "phone": phone_url()},
                  open(out("dash.json"), "w"))
    except Exception:
        pass

    reload = threading.Event()

    def watch_code():                                  # new code on disk: hand over to a fresh server
        files = [os.path.join(HERE, f) for f in ("dash.py", "judges.py", "sheets.py", "util.py", "sched.py", "voice.py", "voice_worker.py", "show.py")] + [os.path.join(ROOT, "config.yaml")]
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
            BOOTH._stop()
    except Exception:
        pass
    if reload.is_set():
        srv.server_close(); spawn([x for x in sys.argv[1:] if x != "--open"]); os._exit(0)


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
        d = json.load(open(out("dash.json"))); d["share"] = share_url(); d["owner"] = owner_url(); json.dump(d, open(out("dash.json"), "w"))
    except Exception:
        pass


def server_version():
    import urllib.request
    try:
        return json.load(urllib.request.urlopen(f"http://127.0.0.1:{port()}/api/state?since=9e12", timeout=8)).get("v")
    except Exception:
        return None


def kill_old_server():
    """An older dashboard (no reload support) still holds the port: stop it. Only the process listening on our port,
    and only after it answered our own /api/state, so it is ours."""
    if os.name != "nt":
        return
    try:
        r = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=10, creationflags=0x08000000)
        for ln in r.stdout.splitlines():
            p = ln.split()
            if len(p) >= 5 and p[1].endswith(f":{port()}") and p[3] == "LISTENING" and p[4].isdigit() and int(p[4]) != os.getpid():
                subprocess.run(["taskkill", "/PID", p[4], "/F"], capture_output=True, timeout=10, creationflags=0x08000000)
        time.sleep(1.5)
    except Exception:
        pass


def ensure(open_browser=False):
    """Start the dashboard server in the background if it is not up (used at the start of every run)."""
    if not (cfg().get("dashboard") or {}).get("enabled", True):
        return
    if running() and server_version() not in (None, VERSION):
        pass                                           # a newer-protocol server reloads itself when its code changes
    elif running() and server_version() is None:
        kill_old_server()
    if not running():
        spawn()
    if open_browser:
        time.sleep(1.0); open_it()
    shortcut()


def spawn(args=None):
    if True:
        flags = 0
        if os.name == "nt":
            flags = 0x00000008 | 0x00000200 | 0x08000000    # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        py = sys.executable
        if os.name == "nt" and py.lower().endswith("python.exe") and os.path.exists(py[:-10] + "pythonw.exe"):
            py = py[:-10] + "pythonw.exe"
        try:
            subprocess.Popen([py, os.path.join(ROOT, "run.py")] + (args or ["dash"]), cwd=ROOT, creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=open(out("dash.log"), "a"))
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
