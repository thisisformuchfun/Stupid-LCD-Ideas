"""Running count of LLM tokens used by the whole job, for the live stream.
Every process that runs a language model calls add(model, tokens_in, tokens_out); each process keeps its own small file
in out/tokens/<process>.json (cumulative, picked up again after a restart), so nothing is shared or locked.
total() adds the files up. Stdlib only: the CAD workers import this file directly from .venv-cad.
Counted: Ollama calls (ideas, specs, the QA judge), CADReasoner and CAD-Coder generations.
Not counted: StepCAD (vLLM inside WSL does not report its usage), image, 3D and voice models (no text tokens).
out/tokens/_history.json holds an estimate for work done before the counter existed."""
import atexit, json, os, sys, threading, time

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(_ROOT, "out", "tokens")
_S = {"by": None, "t": 0.0, "dirty": False, "name": None}
_LOCK = threading.Lock()
_LAST_FILES = {}


def _dir():
    try:
        from . import util
        if util._CFG is not None:
            return os.path.join(_ROOT, util._CFG.get("out_dir", "out"), "tokens")
    except Exception:
        pass
    return DIR


def _file():
    if not _S["name"]:
        n = os.path.splitext(os.path.basename(sys.argv[0] or "py"))[0] or "py"
        if n == "run" and len(sys.argv) > 1 and sys.argv[1] == "dash":
            n = "run_dash"
        _S["name"] = "".join(c for c in n if c.isalnum() or c in "_-")[:40] or "py"
    return os.path.join(_dir(), _S["name"] + ".json")


def flush(force=True):
    with _LOCK:
        if not _S["dirty"] or (not force and time.time() - _S["t"] < 3):
            return
        try:
            d = _dir(); os.makedirs(d, exist_ok=True)
            dst = _file(); tmp = f"{dst}.{os.getpid()}.tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"by": _S["by"], "t": time.time()}, f)
            for i in range(10):
                try:
                    os.replace(tmp, dst); break
                except PermissionError:
                    time.sleep(0.03 * (i + 1))
            else:
                os.replace(tmp, dst)
            _S["dirty"] = False; _S["t"] = time.time()
        except Exception:
            pass                                             # a reader had the file open: the next call writes it


def add(model, tin, tout, calls=1):
    """Count one or more model calls. Never raises."""
    try:
        with _LOCK:
            if _S["by"] is None:
                try:
                    with open(_file(), encoding="utf-8") as f:
                        _S["by"] = json.load(f).get("by") or {}
                except Exception:
                    _S["by"] = {}
                atexit.register(flush)
            r = _S["by"].setdefault(str(model), [0, 0, 0])
            r[0] += max(0, int(tin or 0)); r[1] += max(0, int(tout or 0)); r[2] += int(calls)
            _S["dirty"] = True
        flush(False)
    except Exception:
        pass


def total():
    """{"n": all tokens, "in", "out", "calls", "est": tokens that are estimates, "by": {model: [in, out, calls]}}"""
    by = {}; est = 0
    d_path = _dir()
    try:
        names = [f for f in os.listdir(d_path) if f.endswith(".json")]
    except Exception:
        names = []
    for f in names:
        fp = os.path.join(d_path, f)
        d = None
        for i in range(4):
            try:
                with open(fp, encoding="utf-8") as fh:
                    d = json.load(fh)
                _LAST_FILES[fp] = d
                break
            except Exception:
                time.sleep(0.02 * (i + 1))
        if d is None:
            d = _LAST_FILES.get(fp)
        if not d:
            continue
        for m, r in (d.get("by") or {}).items():
            b = by.setdefault(m, [0, 0, 0])
            for k in range(3):
                b[k] += int(r[k])
            if d.get("est"):
                est += int(r[0]) + int(r[1])
    tin = sum(b[0] for b in by.values()); tout = sum(b[1] for b in by.values())
    return {"n": tin + tout, "in": tin, "out": tout, "calls": sum(b[2] for b in by.values()), "est": est, "by": by}
