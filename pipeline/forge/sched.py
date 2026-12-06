"""While the stream is up, the pipeline works no matter who is using the PC (schedule.run_while_streaming, default on).

"The stream is up" means OBS (obs64.exe) is open. Two parts:
  stream_override()   run.py asks this in its schedule check, so a run is neither refused nor paused while OBS is open.
  keeper()            runs inside the dashboard server. Windows cannot start the scheduled task on idle while OBS streams
                      (a stream keeps the PC "in use"), so the keeper starts the lcd-forge task itself whenever OBS is
                      open and no run is alive. A run that ends within 10 minutes is retried after 10, 20, 40 ... minutes
                      (6 hours at most); a run that worked longer than that is started again within a minute.
To turn it off: schedule.run_while_streaming: false in config.yaml, then restart_forge.bat. Starts are noted in out\\tasks.log.
"""
import os, subprocess, threading, time
from .util import cfg, out

TASK = "lcd-forge"
NOWIN = 0x08000000                     # CREATE_NO_WINDOW
_obs = [0.0, False]
_OBS_LOCK = threading.Lock()


def obs_running(max_age=20):
    """True while OBS is open on this PC (tasklist, remembered for max_age seconds)."""
    if os.name != "nt":
        return False
    with _OBS_LOCK:
        if time.time() - _obs[0] < max_age:
            return _obs[1]
        try:
            r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq obs64.exe", "/NH"], capture_output=True, text=True, timeout=15, creationflags=NOWIN)
            _obs[1] = "obs64.exe" in (r.stdout or "").lower()
        except Exception:
            pass                           # keep the last answer
        _obs[0] = time.time()
        return _obs[1]


def enabled():
    return bool((cfg().get("schedule") or {}).get("run_while_streaming", True))


def stream_override():
    return enabled() and obs_running()


def _pid_alive(pid):
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            if code.value != 259:
                return False
            buf = ctypes.create_unicode_buffer(512)
            sz = ctypes.c_ulong(len(buf))
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                exe = os.path.basename(buf.value).lower()
                if exe and not exe.startswith("python"):
                    return False
            return True
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    try:
        os.kill(pid, 0); return True
    except Exception:
        return False


def run_alive():
    try:
        with open(out("run.lock"), encoding="utf-8") as f:
            pid = int(f.read().strip() or 0)
    except Exception:
        return False
    return bool(pid) and _pid_alive(pid)


def _note(msg):
    try:
        with open(out("tasks.log"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%a %m/%d/%Y %H:%M:%S") + " " + msg + "\n")
    except Exception:
        pass


def start_task():
    r = subprocess.run(["schtasks", "/Run", "/TN", TASK], capture_output=True, text=True, timeout=30, creationflags=NOWIN)
    return r.returncode == 0, ((r.stdout or "") + (r.stderr or "")).strip().replace("\r", "").replace("\n", " ")[:160]


class Keeper:
    """The decision, apart from the clock and Windows, so it can be tested: step(now, streaming, alive) says whether to start."""
    FIRST, MOST, LONG = 600.0, 6 * 3600.0, 600.0

    def __init__(self):
        self.wait = 0.0; self.last = 0.0; self.alive_at = 0.0

    def step(self, now, streaming, alive):
        if not streaming:
            return False
        if alive:
            self.alive_at = now; return False
        if self.last and self.alive_at - self.last > self.LONG:
            self.wait = 0.0                                  # the last run worked for a while (paused, restarted, finished a pass): go again
        if now - self.last < self.wait:
            return False
        self.last = now; self.alive_at = 0.0
        self.wait = min(max(self.wait * 2, self.FIRST), self.MOST)
        return True


def keeper(every=60):
    if os.name != "nt":
        return
    k = Keeper()
    while True:
        time.sleep(every)
        try:
            if any(os.path.exists(out(f)) for f in ("restart.flag", "crash.flag", "done.flag", "hold.flag")):
                continue
            if k.step(time.time(), stream_override(), run_alive()):
                ok, msg = start_task()
                _note(f"keeper: OBS is open and no run is active, starting the {TASK} task" + ("" if ok else f" FAILED ({msg})")
                      + f"; next try in {int(k.wait // 60)} min if it does not stay up")
        except Exception as e:
            _note(f"keeper: {str(e)[:160]}")
