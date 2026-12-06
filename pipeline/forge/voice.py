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
Vic and Penny have better voices than Kokoro can do: Chatterbox Nano (Resemble AI, MIT, 110M parameters) speaks their lines
in the voice of a short clip, data\voices\vic.wav and penny.wav, also on the CPU (forge/clone_worker.py, its own environment
.venv-voice2, weights in models/chatterbox-nano). The clips were designed from a description with OmniVoice; they are nobody's
real voice. Put another clip of 6 to 15 s in their place and the booth changes voice. Missing or failing: Kokoro speaks their lines.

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

# role: (voice or blend, speed, pitch, {extras}). Extras: prosody = take the melody from another voice and keep this one's sound;
# hype = every full stop is said as an exclamation; tight = no pause inside a line is longer than this many seconds. 28 English voices ship with Kokoro v1.0: af_/am_ American, bf_/bm_ British.
CAST = {
    "announcer": ("am_onyx:0.6+am_fenrir:0.4", 1.18, 1.0, {"prosody": "am_fenrir", "hype": 1, "tight": 0.16}),     # Vic Voltage, play-by-play
    "analyst": ("af_heart", 1.22, 1.0, {"prosody": "af_sarah", "tight": 0.16}),     # Penny Pixel, the comebacks and the numbers
    "dj": ("am_eric:0.5+am_onyx:0.5", 1.08, 0.94, {"tight": 0.18}),      # Takeoff FM, the radio between the songs
    "qwen": ("am_michael", 1.04, 1.0),                              # Qwen 4, the judge: plain and dry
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


CLONE = {                              # tempo = faster at the same pitch; temp = how much each take varies
    "announcer": {"ref": "vic.wav", "tempo": 1.0, "tight": 0.16, "temp": 0.8},
    "analyst": {"ref": "penny.wav", "tempo": 1.0, "tight": 0.16, "temp": 0.8},
}


def conf():
    return cfg().get("voice") or {}


def enabled():
    return bool(conf().get("enabled", True))


def cast(role):
    v, sp, pi, *x = CAST.get(role) or CAST["announcer"]
    c = {"voice": v, "speed": sp, "pitch": pi, "lang": "en-gb" if v.startswith("b") else "en-us"}
    c.update(x[0] if x else {})
    return c


def line_id(role, text):
    c = cast(role)
    return hashlib.sha1("|".join([VER, c["voice"], str(c["speed"]), str(c["pitch"])] + ([c["accent"]] if c.get("accent") else []) + [f"{k}={c[k]}" for k in ("prosody", "hype", "tight") if c.get(k)] + [text]).encode("utf-8")).hexdigest()[:20]


def clone_paths():
    return (os.path.join(ROOT, ".venv-voice2", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python"),
            os.path.join(ROOT, "models", "chatterbox-nano"))


def clone(role):
    """What the cloned voice needs for this role, or None: Kokoro speaks it."""
    c = CLONE.get(role)
    if not c or not conf().get("clone", True):
        return None
    p = os.path.join(ROOT, "data", "voices", c["ref"])
    return dict(c, ref=p) if os.path.exists(p) else None


def clone_id(c, text):
    st = os.stat(c["ref"])
    return hashlib.sha1("|".join(["nano1", str(st.st_size), str(int(st.st_mtime)), str(c["tempo"]), str(c["tight"]), str(c["temp"]), text]).encode("utf-8")).hexdigest()[:20]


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
    lane = None

    def __init__(self):
        self.state = "off"; self.note = ""; self.made = 0; self.new_made = 0; self.failed = 0; self.late = 0.0
        self.q = queue.PriorityQueue(); self.seq = 0; self.pending = {}; self.lock = threading.Lock()
        self.proc = None; self.replies = queue.Queue(); self.jid = 0; self.worker_jobs = 0

    # ---------- what the server calls ----------
    def start(self):
        if not enabled():
            self.state = "off"; self.note = "voice.enabled is false"; return
        self.state = "setup"; self.note = "starting"
        threading.Thread(target=self._run, daemon=True).start()
        if type(self) is Booth:
            self.lane = CloneBooth(); self.lane.start()

    def status(self):
        return {"state": self.state, "note": self.note, "queue": self.q.qsize(), "made": self.made, "failed": self.failed, "late": round(self.late, 1), "lane": self.lane.status() if self.lane else None}

    def want(self, role, text, prio=5, make=True, main=True):
        """The id of this line. Queues it for the worker unless it is already on disk (or make is False)."""
        if self.lane and self.lane.state == "ready" and clone(role):
            return self.lane.want(role, text, prio, make, main)
        h = self._id(role, text)
        if os.path.exists(wav_path(h)) or not make or self.state != "ready":
            return h
        with self.lock:
            if h in self.pending or self.q.qsize() > (24 if main else 2):
                return h
            self.pending[h] = threading.Event(); self.seq += 1        # the newest request first: what is on air now matters more than what was planned a minute ago
            self.q.put((prio + (0 if main else 10), -int(time.time() / 2), self.seq, h, role, text, time.time()))
        return h

    def can_serve(self, h):
        return os.path.exists(wav_path(h)) or h in self.pending or bool(self.lane and h in self.lane.pending)

    def _id(self, role, text):
        return line_id(role, text)

    def _job(self, role, text):
        return cast(role)

    def _args(self):
        return [venv_py(), os.path.join(os.path.dirname(os.path.abspath(__file__)), "voice_worker.py"),
                os.path.join(model_dir(), FILES[0][0]), os.path.join(model_dir(), FILES[1][0]), str(int(conf().get("threads", 4)))]

    def wait(self, h, timeout=8.0):
        """True once /voice/<h>.wav can be served. Waits for a line that is queued or being made."""
        p = wav_path(h)
        if os.path.exists(p):
            try:
                os.utime(p, None)                              # touch mtime for true LRU cache pruning
            except OSError:
                pass
            return True
        if self.lane and h in self.lane.pending:
            return self.lane.wait(h, timeout)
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
        args = self._args()
        self.replies = queue.Queue(); self.worker_jobs = 0
        with open(os.path.join(vdir(), "worker.log"), "a", encoding="utf-8") as lf:
            self.proc = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=lf,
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
        try:
            first = self.replies.get(timeout=300)                 # the model load
            if not first.get("ready"):
                raise RuntimeError("voice worker did not start (out\\voice\\worker.log)")
        except Exception:
            self._stop()
            raise

    def close(self):
        for b in (self.lane, self):
            if b:
                b._stop()

    def _stop(self):
        pr, self.proc = self.proc, None
        if pr:
            try:
                if pr.stdin:
                    pr.stdin.close()
            except Exception:
                pass
            if pr.poll() is None:
                try:
                    pr.kill()
                    pr.wait(timeout=3)
                except Exception:
                    pass
            try:
                if pr.stdout:
                    pr.stdout.close()
            except Exception:
                pass

    def _prune(self):
        cap = int(conf().get("cache_mb", 400)) * 2 ** 20
        cutoff = time.time() - 120                            # never evict a WAV that was just served or queued
        try:
            fs = [(e.stat().st_mtime, e.stat().st_size, e.path) for e in os.scandir(vdir()) if e.name.endswith(".wav")]
        except OSError:
            return
        tot = sum(s for _, s, _ in fs)
        if tot <= cap:
            return
        for mt, s, p in sorted(fs):
            if mt >= cutoff:
                continue
            try:
                os.remove(p); tot -= s
            except OSError:
                pass
            if tot <= cap * 0.78:
                break

    def _run(self):
        while True:                                           # setup, retried every 30 minutes until it works
            try:
                self.state = "setup"; self._setup(); self.note = "loading the model"; self._spawn()
                self.state = "ready"; self.note = ""; self._log("voice booth ready")
                break
            except Exception as e:
                self._stop()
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
            *_, h, role, text, asked = self.q.get()
            ev = self.pending.get(h); existed = os.path.exists(wav_path(h)); ok = existed
            if not ok and time.time() - asked > 45:               # nobody waits for it any more
                pass
            elif not ok:
                try:
                    if self.proc is None or self.proc.poll() is not None or self.worker_jobs >= 2000:
                        self._spawn()
                    self.jid += 1; job = dict(self._job(role, text), id=self.jid, text=text, out=wav_path(h))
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
                    else:
                        self.worker_jobs += 1; self.new_made += 1
                    fails = 0
                except Exception as e:
                    self._log(f"worker problem: {str(e)[:200]}", "worker.log"); self._stop(); fails += 1
                    if fails >= 3:
                        self.note = "worker keeps failing (out\\voice\\worker.log)"
                        with self.lock:
                            for pev in self.pending.values():
                                pev.set()
                            self.pending.clear()
                        st0 = self.state
                        if type(self) is not Booth:
                            self.state = "error"                  # Kokoro takes over for two minutes
                        time.sleep(120); fails = 0; self.state = st0
            self.made += ok; self.failed += (not ok); self.late = time.time() - asked
            with self.lock:
                self.pending.pop(h, None)
            if ev:
                ev.set()
            if self.new_made and self.new_made % 50 == 0 and not existed:
                self._prune()


class CloneBooth(Booth):
    """The second worker: Vic and Penny through Chatterbox Nano. Not ready or broken means the first one speaks for them."""
    def _id(self, role, text):
        return clone_id(clone(role), text)

    def _job(self, role, text):
        return clone(role)

    def _args(self):
        py, md = clone_paths()
        return [py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "clone_worker.py"), md, str(int(conf().get("clone_threads", 5)))]

    def _setup(self):
        py, md = clone_paths()
        if not (os.path.exists(py) and os.path.exists(os.path.join(md, "t3_nano_v1.safetensors")) and os.path.exists(os.path.join(md, "s3gen_meanflow.safetensors"))):
            raise RuntimeError("no .venv-voice2 or models/chatterbox-nano: Kokoro speaks for Vic and Penny")
        if not any(clone(r) for r in CLONE):
            raise RuntimeError("no clips in data\voices, or voice.clone is false: Kokoro speaks for Vic and Penny")
