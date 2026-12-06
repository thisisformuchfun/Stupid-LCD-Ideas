"""Thermal governor: keeps the GPU under thermal.max_c (default 75 C) without admin rights, by pausing between units of
GPU work. Two layers:
  pause        after each unit (an image batch, a QA check), if the GPU reads above thermal.target_c, sleep 30% of that
               unit's time per degree over (the card's temperature answers within seconds, so this settles fast)
  hard stop    at max_c - 1, stop and wait until the GPU is back under target - 3 (usually 2-5 seconds)
Long single jobs (a 3D mesh, a CAD batch) wait for target - 3 before they start, since they cannot pause midway.
A power cap (set_power_cap.bat, one admin prompt) does the same job more efficiently; the governor still guards the ceiling.
The state goes to out/thermal.json for the live view."""
import json, os, time
from .util import cfg, log, out, event, jsave
from . import thermal_lite

_S = {"p": 0.0, "paused": 0.0, "since": time.time(), "w": 0.0, "stops": 0, "lastlog": 0.0, "hot": 0}


def _cfg():
    c = cfg().get("thermal") or {}
    tmax, target = float(c.get("max_c", 75)), float(c.get("target_c", 69))
    os.environ["LCD_TMAX"] = str(tmax); os.environ["LCD_TTARGET"] = str(target)   # for the CAD workers
    return bool(c.get("enabled", True)), tmax, target


def _note(t, pw, tmax, target, msg=None):
    now = time.time()
    if msg or now - _S["w"] > 10:
        _S["w"] = now
        try:
            jsave(out("thermal.json"), {"t": now, "temp": t, "power": pw, "max": tmax, "target": target, "duty": round(_S["p"], 3),
                                        "paused": round(_S["paused"]), "since": _S["since"], "stops": _S["stops"]}, compact=True)
        except Exception:
            pass
    if msg and now - _S["lastlog"] > 120:
        _S["lastlog"] = now; log("thermal: " + msg); event("thermal", msg=msg, temp=t)


def gate(work_s=None, long=False):
    """Call between units of GPU work. work_s: how long the unit just took (for the duty cycle).
    long=True: before a job that cannot pause midway, start it only once the GPU is comfortably cool."""
    on, tmax, target = _cfg()
    if not on:
        return 0.0
    t, pw = thermal_lite.read()
    if t is None:
        return 0.0
    waited = 0.0
    hit_ceil = t >= tmax - 1
    if hit_ceil or (long and t > target - 3):
        # at the ceiling (or before a long job): wait it out. This card sheds heat in seconds, so it is a short wait.
        t0 = time.time(); goal = target - 3
        while time.time() - t0 < 180:
            time.sleep(1)
            t, pw = thermal_lite.read()
            if t is None or t <= goal:
                break
        waited = time.time() - t0; _S["paused"] += waited
        now_str = f"{t:.0f} C" if t is not None else "unknown"
        if hit_ceil:
            _S["stops"] += 1
            _note(t, pw, tmax, target, f"GPU reached {tmax - 1:.0f} C, cooled for {waited:.0f}s (now {now_str})")
        elif t is not None and t > goal and waited >= 175:
            _note(t, pw, tmax, target, f"GPU stayed above {goal:.0f} C after 180s cool-down (now {now_str})")
        else:
            _note(t, pw, tmax, target)
        return waited
    # proportional pause: each degree over target adds 30% of the unit's own time (no wind-up: the GPU's temperature
    # answers within seconds, so the next reading already shows the effect)
    over = t - target
    d = min(20.0, work_s * 0.3 * over) if (over > 0 and work_s) else 0.0
    if d > 0:
        time.sleep(d); waited = d; _S["paused"] += d
    if work_s:
        _S["p"] = 0.8 * _S["p"] + 0.2 * (d / (d + work_s))           # smoothed share of time spent cooling
    _note(t, pw, tmax, target)
    return waited


def report(f, t):
    """The render limiter's share of time spent idle, for out/thermal.json and the live view."""
    _S["p"] = f
    on, tmax, target = _cfg()
    _note(t, thermal_lite._C.get("power"), tmax, target)


def status():
    try:
        with open(out("thermal.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None
