"""GPU power cap while the run works, and only then (thermal.power_cap_w, default 320 W).
Setting a power limit needs admin rights, so set_power_cap.bat (one prompt, once) registers two scheduled tasks that run
power_guard.ps1 elevated; this module only starts them, which needs no prompt. The guard caps the card, watches
out/run.lock every 3 s and resets to the default when the run stops: right away on a clean exit or pause (stop()), and
within 20 s if the run crashes or is killed. A reboot resets the limit anyway."""
import os, subprocess
from .util import cfg, log, out

GUARD = "LCDs On Everything power guard"
OFF = "LCDs On Everything power cap off"
_NOTED = {"missing": False}


def _run_task(name):
    if os.name != "nt":
        return False
    try:
        r = subprocess.run(["schtasks", "/Run", "/TN", name], capture_output=True, text=True, timeout=20, creationflags=0x08000000)
        return r.returncode == 0
    except Exception:
        return False


def start():
    """At the start of a working run: cap the GPU (no-op when not set up or turned off)."""
    w = int((cfg().get("thermal") or {}).get("power_cap_w", 320) or 0)
    if w <= 0 or os.name != "nt":
        return
    try:
        if os.path.exists(out("power_guard.stop")):
            os.remove(out("power_guard.stop"))
    except OSError:
        pass
    if _run_task(GUARD):
        log(f"power: guard started, GPU capped at {w} W while this run works")
    elif not _NOTED["missing"]:
        _NOTED["missing"] = True
        log("power: no cap (the power guard is not installed; run set_power_cap.bat once to allow it)")


def stop():
    """On any clean exit or pause: put the card back to its default now."""
    if os.name != "nt":
        return
    try:
        with open(out("power_guard.stop"), "w", encoding="utf-8") as f:
            f.write("stop")
    except OSError:
        pass
    _run_task(OFF)


def status():
    try:
        import json
        with open(out("power_guard.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None
