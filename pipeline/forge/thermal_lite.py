"""GPU temperature guard with no dependencies (the CAD workers run in their own venv and import this directly).
Limits come from the environment (LCD_TMAX, LCD_TTARGET), set by the pipeline from config.yaml thermal.*"""
import os, subprocess, time

_C = {"t": 0.0, "temp": None, "power": None, "nvml": None, "errs": 0}


def _nvml():
    """NVML handle for GPU 0 (pip package nvidia-ml-py): a reading takes about a millisecond. None if unavailable."""
    if _C["nvml"] is None:
        try:
            import pynvml
            pynvml.nvmlInit(); _C["nvml"] = (pynvml, pynvml.nvmlDeviceGetHandleByIndex(0))
            _C["errs"] = 0
        except Exception:
            _C["nvml"] = False
    return _C["nvml"] or None


def read():
    """(temp C, power W): NVML when available (fresh every 0.2 s), else nvidia-smi (cached 1.5 s); (None, None) if neither."""
    n = _nvml()
    if n:
        if time.time() - _C["t"] < 0.2:
            return _C["temp"], _C["power"]
        try:
            nv, h = n
            _C["temp"] = float(nv.nvmlDeviceGetTemperature(h, 0)); _C["power"] = nv.nvmlDeviceGetPowerUsage(h) / 1000.0
            _C["t"] = time.time(); _C["errs"] = 0
            return _C["temp"], _C["power"]
        except Exception:
            _C["errs"] = _C.get("errs", 0) + 1
            if _C["errs"] >= 5:
                _C["nvml"] = False
    if time.time() - _C["t"] < 1.5:
        return _C["temp"], _C["power"]
    _C["t"] = time.time()
    try:
        r = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu,power.draw", "--format=csv,noheader,nounits"],
                           capture_output=True, text=True, timeout=5, creationflags=0x08000000 if os.name == "nt" else 0)
        a = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
        _C["temp"] = float(a[0]); _C["power"] = float(a[1]) if a[1].replace(".", "", 1).isdigit() else None
    except Exception:
        _C["temp"] = None; _C["power"] = None
    return _C["temp"], _C["power"]


def limits():
    return float(os.environ.get("LCD_TMAX", 75)), float(os.environ.get("LCD_TTARGET", 69))


def wait_cool(max_wait=180):
    """Before a chunk of GPU work: if the card is near the ceiling, idle until it is back under target. Returns seconds waited."""
    tmax, target = limits()
    t, _ = read()
    if t is None or t < tmax - 2:
        return 0.0
    t0 = time.time()
    while time.time() - t0 < max_wait:
        time.sleep(2)
        t, _ = read()
        if t is None or t <= target - 2:
            break
    return time.time() - t0
