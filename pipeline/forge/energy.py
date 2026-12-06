"""The electricity meter next to the token counter on the stream: what the GPU has used for this job, in dollars.
The dashboard reads the card's own power sensor every 5 s while a run is working and adds it up in out/energy.json, so it
survives restarts. electricity.usd_per_kwh is the price; electricity.other_watts adds a fixed number of watts for the rest of
the PC (0 = only the measured GPU). Delete out/energy.json to start over."""
import os, threading, time
from .util import cfg, out, jload, jsave

STEP = 5.0
_S = {"d": None, "w": 0.0, "on": False}
_LOCK = threading.Lock()


def conf():
    c = cfg().get("electricity") or {}
    return float(c.get("usd_per_kwh", 0.25)), float(c.get("other_watts", 0))


def _load():
    if _S["d"] is None:
        _S["d"] = dict({"wh": 0.0, "since": round(time.time())}, **(jload(out("energy.json"), None) or {}))
    return _S["d"]


def tick(watts, running, dt):
    """Add dt seconds at this many watts. A gap (sleep, a stuck read) counts as one step at most, never as hours."""
    with _LOCK:
        d = _load(); _S["on"] = bool(running and watts); _S["w"] = (float(watts) + conf()[1]) if _S["on"] else 0.0
        if not os.path.exists(out("energy.json")):             # deleted: a reset
            d.clear(); d.update(wh=0.0, since=round(time.time()))
        d["wh"] += _S["w"] * min(max(dt, 0.0), 3 * STEP) / 3600.0
        jsave(out("energy.json"), d, compact=True)


def total():
    with _LOCK:
        d = _load(); p, o = conf()
        return {"kwh": round(d["wh"] / 1000, 6), "usd": round(d["wh"] / 1000 * p, 6), "rate": p, "w": round(_S["w"], 1), "gpu_only": o == 0}


def loop(gpu, running):
    last = time.time()
    while True:
        time.sleep(STEP)
        try:
            on = running(); w = (gpu() or {}).get("power") if on else 0
            now = time.time(); tick(w or 0, on, now - last); last = now
        except Exception:
            last = time.time()
