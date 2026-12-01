"""The voice booth for the live show: spoken lines from Kokoro (kokoro-onnx, Apache-2.0 model, 82M parameters), on the CPU.

The dashboard server owns one Booth. It asks for a line (a role and a text), gets back a short id at once, and the page
plays /voice/<id>.wav when it exists. Lines are made one at a time by forge/voice_worker.py, cached in out/voice
(voice.cache_mb in config.yaml, oldest files go first), and never block the show: a line that is not ready in time
is shown as a caption without sound.

First start (once, a few minutes, in the background; the show runs silent with captions until it is done):
  1. makes .venv-voice next to .venv (its own environment, like .venv-cad, so the pipeline's packages are not touched)
  2. pip installs kokoro-onnx there
  3. downloads kokoro-v1.0.onnx (310 MB) and voices-v1.0.bin (27 MB) into models\\kokoro from the kokoro-onnx GitHub release
Log: out\\voice\\setup.log (setup) and out\\voice\\worker.log (the worker). A failed setup is retried every 30 minutes.

config.yaml, voice: enabled (true), threads (4, CPU threads Kokoro may use), cache_mb (400), python (an interpreter that
already has kokoro_onnx: skips steps 1 and 2), model_dir (where the two model files are).
Who sounds like what is CAST below: a Kokoro voice or a weighted blend of two, a speed and a pitch for the two booth
voices and each of the 24 judges.
"""
import hashlib, json, os, queue, subprocess, sys, threading, time
from .util import cfg, out, ROOT

PKG = "kokoro-onnx==0.6.1"
REL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = [("kokoro-v1.0.onnx", REL + "kokoro-v1.0.onnx", 300_000_000), ("voices-v1.0.bin", REL + "voices-v1.0.bin", 20_000_000)]
VER = "1"                              # part of every line's id: bump it to re-voice everything
NOWIN = 0x08000000 | 0x00004000 if os.name == "nt" else 0      # CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS

# role: (voice or blend, speed, pitch). 28 English voices ship with Kokoro v1.0: af_/am_ American, bf_/bm_ British.
CAST = {
    "announcer": ("am_onyx:0.6+am_fenrir:0.4", 0.98, 1.0),          # play-by-play
    "analyst": ("af_heart", 1.08, 1.0),                             # the numbers
    "pixel-peeper": ("bm_daniel", 0.95, 1.12),
    "captain-bezel": ("am_fenrir:0.5+bm_lewis:0.5", 0.95, 0.92),
    "rgb-inquisitor": ("bm_lewis:0.5+bm_george:0.5", 0.88, 0.85),
    "grandma-gamut": ("bf_emma", 0.86, 0.97),
    "count-dithercula": ("bm_lewis", 0.9, 0.86),
    "sir-segmentus": ("bm_fable", 0.86, 0.9),
    "baron-kerning": ("bm_daniel", 0.94, 0.98),
    "dr-moire": ("am_puck", 1.14, 1.1),
    "lady-backlight": ("af_bella", 0.92, 1.0),
    "big-dave": ("am_adam", 1.0, 0.9),
    "gamma-goblin": ("am_puck:0.5+am_echo:0.5", 1.15, 1.25),
    "admiral-antialias": ("bm_george:0.5+am_michael:0.5", 0.92, 0.96),
    "nana-nits": ("bf_alice", 0.86, 1.08),
    "prof-polarizer": ("bm_fable", 0.96, 1.03),
    "agent-smudge": ("am_michael", 0.93, 0.93),
    "saint-refresh": ("am_liam", 0.86, 1.0),
    "chef-contrast": ("am_eric", 1.12, 0.95),
    "burn-in-phantom": ("af_nicole", 0.88, 0.95),
    "madame-aspect": ("bf_isabella", 0.9, 0.97),
    "lord-lumen": ("am_santa", 0.95, 1.0),
    "coach-glare": ("am_echo", 1.18, 1.0),
    "plunger-paladin": ("bm_george", 0.9, 1.0),
    "mx-colortemp": ("af_river:0.5+am_liam:0.5", 1.0, 1.0),
    "sgt-stuck-pixel": ("am_fenrir", 1.18, 1.06),
}


def conf():
    return cfg().get("voice") or {}


def enabled():
    return bool(conf().get("enabled", True))


def cast(role):
    v, sp, pi = CAST.get(role) or CAST["announcer"]
    return {"voice": v, "speed": sp, "pitch": pi, "lang": "en-gb" if v.startswith("b") else "en-us"}


def line_id(role, text):
    c = cast(role)
    return hashlib.sha1("|".join([VER, c["voice"], str(c["speed"]), str(c["pitch"]), text]).encode("utf-8")).hexdigest()[:20]


def vdir():
    d = os.path.join(ROOT, cfg().get("out_dir", "out"), "voice"); os.makedirs(d, exist_ok=True)
    return d


def wav_path(h):
    return os.path.join(vdir(), h + ".wav")


def venv_dir():
    return os.path.join(ROOT, ".venv-voice")


def venv_py():
    return conf().get("python") or (os.path.join(venv_dir(), "Scripts", "python.exe") if os.name == "nt" else os.path.join(venv_dir(), "bin", "python"))


def model_dir():
    return conf().get("model_dir") or os.path.join(ROOT, "models", "kokoro")


def base_py():
    py = sys.executable
    if os.name == "nt" and py.lower().endswith("pythonw.exe") and os.path.exists(py[:-11] + "python.exe"):
        py = py[:-11] + "python.exe"
    return py


class Booth:
    def __init__(self):
        self.state = "off"; self.note = ""; self.made = 0; self.failed = 0
        self.q = queue.PriorityQueue(); self.seq = 0; self.pending = {}; self.lock = threading.Lock()
        self.proc = None; self.replies = queue.Queue(); self.jid = 0

    # ---------- what the server calls ----------
    def start(self):
        if not enabled():
            self.state = "off"; self.note = "voice.enabled is false"; return
        self.state = "setup"; self.note = "starting"
        threading.Thread(target=self._run, daemon=True).start()

    def status(self):
        return {"state": self.state, "note": self.note, "queue": self.q.qsize(), "made": self.made, "failed": self.failed}

    def want(self, role, text, prio=5, make=True):
        """The id of this line. Queues it for the worker unless it is already on disk (or make is False)."""
        h = line_id(role, text)
        if os.path.exists(wav_path(h)) or not make or self.state != "ready":
            return h
        with self.lock:
            if h in self.pending or self.q.qsize() > 60:
                return h
            self.pending[h] = threading.Event(); self.seq += 1
            self.q.put((prio, self.seq, h, role, text))
        return h

    def wait(self, h, timeout=8.0):
        """True once /voice/<h>.wav can be served. Waits for a line that is queued or being made."""
        p = wav_path(h)
        if os.path.exists(p):
            return True
        ev = self.pending.get(h)
        if ev is None or self.state != "ready":
            return False
        ev.wait(timeout)
        return os.path.exists(p)

    # ---------- the worker thread ----------
    def _log(self, msg, name="setup.log"):
        try:
            with open(os.path.join(vdir(), name), "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
        except Exception:
            pass

    def _sh(self, args, timeout):
        self._log("run: " + " ".join(args))
        with open(os.path.join(vdir(), "setup.log"), "a", encoding="utf-8") as f:
            r = subprocess.run(args, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=timeout, cwd=ROOT, creationflags=NOWIN)
        return r.returncode

    def _has_pkg(self, py):
        try:
            return subprocess.run([py, "-c", "import kokoro_onnx, onnxruntime, numpy"], capture_output=True, timeout=120, creationflags=NOWIN).returncode == 0
        except Exception:
            return False

    def _download(self, url, path, min_bytes):
        import urllib.request
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".part"; n = 0
        self._log("download: " + url)
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "lcd-forge/1.0"}), timeout=120) as r, open(tmp, "wb") as f:
            total = int(r.headers.get("Content-Length") or 0)
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b); n += len(b)
                self.note = f"downloading {os.path.basename(path)} {n >> 20} MB" + (f" of {total >> 20}" if total else "")
        if n < min_bytes or (total and n != total):
            raise RuntimeError(f"{os.path.basename(path)}: got {n} bytes, expected {total or min_bytes}")
        os.replace(tmp, path)
        self._log(f"saved {path} ({n} bytes)")

    def _setup(self):
        py = venv_py()
        if not conf().get("python"):
            if not os.path.exists(py):
                self.note = "making .venv-voice"
                if self._sh([base_py(), "-m", "venv", venv_dir()], 900) != 0 or not os.path.exists(py):
                    raise RuntimeError("could not make .venv-voice")
            if not self._has_pkg(py):
                self.note = "installing " + PKG
                self._sh([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", PKG], 2400)
                if not self._has_pkg(py):
                    raise RuntimeError("kokoro-onnx did not install")
        elif not self._has_pkg(py):
            raise RuntimeError("voice.python has no kokoro_onnx")
        for name, url, min_bytes in FILES:
            p = os.path.join(model_dir(), name)
            if not (os.path.exists(p) and os.path.getsize(p) >= min_bytes):
                self._download(url, p, min_bytes)

    def _spawn(self):
        self._stop()
        args = [venv_py(), os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_worker.py"),
                os.path.join(model_dir(), FILES[0][0]), os.path.join(model_dir(), FILES[1][0]), str(int(conf().get("threads", 4)))]
        self.replies = queue.Queue()
        self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open(os.path.join(vdir(), "worker.log"), "a"),
                                     text=True, encoding="utf-8", bufsize=1, cwd=ROOT, creationflags=NOWIN)
        pr, rq = self.proc, self.replies

        def reader():
            try:
                for ln in pr.stdout:
                    try:
                        rq.put(json.loads(ln))
                    except Exception:
                        pass
            except Exception:
                pass
            rq.put({"dead": True})
        threading.Thread(target=reader, daemon=True).start()
        first = self.replies.get(timeout=300)                 # the model load
        if not first.get("ready"):
            raise RuntimeError("voice worker did not start (out\\voice\\worker.log)")

    def _stop(self):
        pr, self.proc = self.proc, None
        if pr and pr.poll() is None:
            try:
                pr.kill()
            except Exception:
                pass

    def _prune(self):
        cap = int(conf().get("cache_mb", 400)) * 2 ** 20
        try:
            fs = [(e.stat().st_mtime, e.stat().st_size, e.path) for e in os.scandir(vdir()) if e.name.endswith(".wav")]
        except OSError:
            return
        tot = sum(s for _, s, _ in fs)
        if tot <= cap:
            return
        for _, s, p in sorted(fs):
            try:
                os.remove(p); tot -= s
            except OSError:
                pass
            if tot <= cap * 0.75:
                break

    def _run(self):
        while True:                                           # setup, retried every 30 minutes until it works
            try:
                self.state = "setup"; self._setup(); self.note = "loading the model"; self._spawn()
                self.state = "ready"; self.note = ""; self._log("voice booth ready")
                break
            except Exception as e:
                self.state = "error"; self.note = str(e)[:160]; self._log("setup failed: " + str(e)[:300])
                with self.lock:                               # nothing can be made: let the waiters go
                    for ev in self.pending.values():
                        ev.set()
                    self.pending.clear()
                while not self.q.empty():
                    try:
                        self.q.get_nowait()
                    except queue.Empty:
                        break
                time.sleep(1800)
        self._prune(); fails = 0
        while True:
            prio, _, h, role, text = self.q.get()
            ev = self.pending.get(h); ok = os.path.exists(wav_path(h))
            if not ok:
                try:
                    if self.proc is None or self.proc.poll() is not None:
                        self._spawn()
                    self.jid += 1; job = dict(cast(role), id=self.jid, text=text, out=wav_path(h))
                    self.proc.stdin.write(json.dumps(job) + "\n"); self.proc.stdin.flush()
                    while True:
                        ans = self.replies.get(timeout=90)
                        if ans.get("dead"):
                            raise RuntimeError("worker exited")
                        if ans.get("id") == self.jid:
                            break
                    ok = bool(ans.get("ok"))
                    if not ok:
                        self._log(f"line failed ({role}): {ans.get('err')}", "worker.log")
                    fails = 0
                except Exception as e:
                    self._log(f"worker problem: {str(e)[:200]}", "worker.log"); self._stop(); fails += 1
                    if fails >= 3:
                        self.note = "worker keeps failing (out\\voice\\worker.log)"; time.sleep(120); fails = 0
            self.made += ok; self.failed += (not ok)
            with self.lock:
                self.pending.pop(h, None)
            if ev:
                ev.set()
            if self.made and self.made % 300 == 0:
                self._prune()
