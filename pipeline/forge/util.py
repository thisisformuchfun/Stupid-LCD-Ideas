import json, os, re, sys, time, hashlib, tempfile, threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CFG = None
_LOGF = None
_LOG_LOCK = threading.Lock()
_EV_LOCK = threading.Lock()


def load_config(path=None):
    global _CFG
    import yaml
    with open(path or os.path.join(ROOT, "config.yaml"), encoding="utf-8") as f:
        _CFG = yaml.safe_load(f)
    return _CFG


def cfg():
    return _CFG if _CFG is not None else load_config()


def out(*parts):
    p = os.path.join(ROOT, cfg().get("out_dir", "out"), *parts)
    os.makedirs(os.path.dirname(p) if os.path.splitext(p)[1] else p, exist_ok=True)
    return p


def data(*parts):
    return os.path.join(ROOT, "data", *parts)


def log(*a):
    global _LOGF
    msg = time.strftime("%H:%M:%S ") + " ".join(str(x) for x in a)
    print(msg, flush=True)
    with _LOG_LOCK:
        try:
            p = out("forge.log")
            if _LOGF is not None and _LOGF.tell() > 10 * 2 ** 20:
                _LOGF.close(); _LOGF = None
            if _LOGF is None:
                if os.path.exists(p) and os.path.getsize(p) > 10 * 2 ** 20:
                    for i in range(10):
                        try:
                            os.replace(p, out("forge.1.log")); break
                        except PermissionError:
                            time.sleep(0.05 * (i + 1))
                _LOGF = open(p, "a", encoding="utf-8")
            _LOGF.write(msg + "\n"); _LOGF.flush()
        except Exception:
            pass


_EVF = None


def event(kind, **kw):
    """One line per thing that happened (a render, a QA verdict, a clip, a mesh, a CAD model, a stage start) in
    out/events.jsonl, for the live dashboard. Never raises; rolls over to events.1.jsonl past 8 MB."""
    global _EVF
    with _EV_LOCK:
        try:
            p = out("events.jsonl")
            if _EVF is None:
                if os.path.exists(p) and os.path.getsize(p) > 8 * 2 ** 20:
                    for i in range(20):
                        try:
                            os.replace(p, out("events.1.jsonl")); break
                        except PermissionError:
                            time.sleep(0.05 * (i + 1))
                _EVF = open(p, "a", encoding="utf-8")
            _EVF.write(json.dumps(dict(t=round(time.time(), 2), k=kind, **kw), separators=(",", ":"), ensure_ascii=True) + "\n"); _EVF.flush()
            if _EVF.tell() > 8 * 2 ** 20:
                _EVF.close(); _EVF = None
        except Exception:
            pass


def jload(path, default=None):
    if not os.path.exists(path):
        return default
    for i in range(8):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (PermissionError, json.JSONDecodeError):
            if i == 7:
                raise
            time.sleep(0.04 * (i + 1))


def jsave(path, obj, compact=False):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d or ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            if compact:
                json.dump(obj, f, separators=(",", ":"), ensure_ascii=True)
            else:
                json.dump(obj, f, indent=1, ensure_ascii=True)
        try:
            os.chmod(tmp, 0o644)
        except Exception:
            pass
        # Windows refuses to replace a file another process has open (the live view reads these files all the time):
        # wait for it instead of failing (a failed save here used to end the whole run)
        for i in range(40):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                time.sleep(min(0.25, 0.05 * (i + 1)))
        os.replace(tmp, path)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise


def jl_read(path):
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        rows.append(json.loads(ln))
                    except Exception:
                        pass
    return rows


def jl_append(path, row):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=True) + "\n")


_ASCII = {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "…": "...", " ": " ", "°": " deg"}


def ascii_clean(s):
    s = "".join(_ASCII.get(c, c) for c in str(s))
    s = s.encode("ascii", "ignore").decode()
    s = s.replace("|", "/")
    return re.sub(r"\s+", " ", s).strip()


def norm_name(s):
    s = re.sub(r"[^a-z0-9 ]", " ", s.lower())
    words = [w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w for w in s.split()]
    return " ".join(words)


def stable_int(s, mod):
    return int(hashlib.md5(str(s).encode()).hexdigest()[:8], 16) % mod


def item_path_img(i):
    return out("img", f"{i}.webp")
