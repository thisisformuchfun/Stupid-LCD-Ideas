"""Download the model SteveBench runs on the stream (stevebench: in config.yaml), natively on Windows.

Started by forge/stevebench.py as a detached process, so a restart of the run does not cut it off. Resumes a partial
file (HTTP range requests), checks every file against the SHA-256 the Hub publishes, and only then gives it its real
name. Progress goes to out/bench/fetch.json (read by the live view) and out/bench/fetch.log.

    .venv\\Scripts\\python -m forge.bench_fetch
"""
import hashlib, json, os, shutil, sys, time

import requests

from .util import cfg, out, event, jsave, jload

CHUNK = 8 * 2 ** 20


def _log(msg):
    line = time.strftime("%Y-%m-%d %H:%M:%S ") + msg
    print(line, flush=True)
    try:
        with open(out("bench", "fetch.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def plan():
    """[(path in the repo, local path)] for the configured quant: both files of the split, kept side by side, then the vision projector."""
    c = cfg()["stevebench"]
    q = c["quant"]
    base = f"{q}/Qwen4-35B-A3B-{q}"
    names = [f"{base}-00001-of-00002.gguf", f"{base}-00002-of-00002.gguf"]
    mm = (cfg().get("qwen") or {}).get("mmproj", "mmproj-F16.gguf")       # the vision projector: Qwen 4 looks at renders (forge/qwen.py)
    if mm:
        names.append(mm)
    return [(n, os.path.join(c["models"], *n.split("/"))) for n in names]


def meta(repo, paths):
    """Size and SHA-256 of each file, from the Hub (paths-info), so a finished download can be checked."""
    r = requests.post(f"https://huggingface.co/api/models/{repo}/paths-info/main", json={"paths": paths, "expand": True}, timeout=60)
    r.raise_for_status()
    res = {}
    for row in r.json():
        lfs = row.get("lfs") or {}
        res[row["path"]] = {"size": int(lfs.get("size") or row.get("size") or 0), "sha256": lfs.get("oid") or lfs.get("sha256")}
    return res


def sha256(path, prog=None):
    h = hashlib.sha256()
    n = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            h.update(b)
            n += len(b)
            if prog:
                prog(n)
    return h.hexdigest()


class Progress:
    def __init__(self, files):
        self.files = files                                    # path -> {"size", "done", "state"}
        self.t = 0.0
        self.speed = None
        self.last = (time.time(), self.total_done())
        self.pct_said = -10

    def total_done(self):
        return sum(f["done"] for f in self.files.values())

    def total(self):
        return sum(f["size"] for f in self.files.values())

    def save(self, state, force=False, note=""):
        now = time.time()
        if not force and now - self.t < 2:
            return
        t0, d0 = self.last
        d = self.total_done()
        if now - t0 >= 2:
            inst = (d - d0) / (now - t0)
            self.speed = inst if self.speed is None else 0.8 * self.speed + 0.2 * inst
            self.last = (now, d)
        self.t = now
        tot = self.total() or 1
        left = tot - d
        eta = left / self.speed if self.speed and self.speed > 1e5 else None
        c = cfg()["stevebench"]
        jsave(out("bench", "fetch.json"), {"t": now, "state": state, "note": note, "model": c.get("name"), "quant": c["quant"],
                                           "done": d, "total": tot, "pct": round(100 * d / tot, 1), "mbps": round((self.speed or 0) / 2 ** 20, 1),
                                           "eta_s": round(eta) if eta else None, "files": self.files, "pid": os.getpid(), "ver": VER})
        pct = int(100 * d / tot)
        if state == "downloading" and pct >= self.pct_said + 10:
            self.pct_said = pct - pct % 10
            event("bench_fetch", pct=pct, model=c.get("name"), mbps=round((self.speed or 0) / 2 ** 20))


VER = 2
BLOCK = 64 * 2 ** 20


def download(sess, url, dest, size, prog, key):
    """Parallel ranged download (one connection was held to about 5 MB/s): 64 MB blocks, several at a time, written in
    place. dest.part.json lists the finished blocks, so a restart resumes; a .part from a sequential download (version 1)
    counts every block it already covers."""
    import threading
    part, side = dest + ".part", dest + ".part.json"
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    nblk = (size + BLOCK - 1) // BLOCK
    done = set()
    st = jload(side, None) if os.path.exists(side) else None
    if st and st.get("size") == size and st.get("block") == BLOCK and os.path.exists(part):
        done = set(st.get("done") or [])
    elif os.path.exists(part):
        have = os.path.getsize(part)
        if have < size:                                        # version 1 left a plain prefix: every whole block in it is good
            done = set(range(have // BLOCK))
        elif have == size and prog.files[key].get("sha256") and sha256(part) == prog.files[key]["sha256"]:
            return part                                        # complete, only the rename was missing
        else:                                                  # full size with no record of which blocks are real: start over
            os.remove(part)
    jsave(side, {"size": size, "block": BLOCK, "done": sorted(done)}, compact=True)   # before the file is sized, so it always has a record
    mode = "r+b" if os.path.exists(part) else "w+b"
    with open(part, mode) as f:
        f.truncate(size)
    lock = threading.Lock()
    todo = [b for b in range(nblk) if b not in done]
    prog.files[key]["done"] = sum(min(BLOCK, size - b * BLOCK) for b in done)
    inflight = {}
    errors = []

    def save_side():
        jsave(side, {"size": size, "block": BLOCK, "done": sorted(done)}, compact=True)

    def worker():
        s = requests.Session()
        s.headers["User-Agent"] = "lcd-forge-stevebench/2"
        with open(part, "r+b") as f:
            while True:
                with lock:
                    if not todo or len(errors) > 60:
                        return
                    b = todo.pop(0)
                    inflight[b] = 0
                a, z = b * BLOCK, min(size, (b + 1) * BLOCK) - 1
                tries = 0
                while True:
                    got = 0
                    try:
                        with s.get(url, headers={"Range": f"bytes={a}-{z}"}, stream=True, timeout=(20, 60), allow_redirects=True) as r:
                            if r.status_code != 206:
                                raise IOError(f"HTTP {r.status_code} for a range request")
                            f.seek(a)
                            for chunk in r.iter_content(2 ** 20):
                                if not chunk:
                                    continue
                                f.write(chunk)
                                got += len(chunk)
                                with lock:
                                    inflight[b] = got
                        if got != z - a + 1:
                            raise IOError(f"short block: {got} of {z - a + 1} bytes")
                        f.flush()
                        with lock:
                            inflight.pop(b, None)
                            done.add(b)
                            prog.files[key]["done"] += got
                        break
                    except (requests.RequestException, IOError, OSError) as e:
                        tries += 1
                        with lock:
                            inflight[b] = 0
                            errors.append(str(e)[:160])
                        if tries > 8:
                            with lock:
                                inflight.pop(b, None)
                                todo.append(b)
                            _log(f"{key}: block {b} failed 8 times ({str(e)[:160]}); put back in the queue")
                            break
                        time.sleep(min(120, 3 * 2 ** tries))

    n = max(1, min(16, int(cfg()["stevebench"].get("fetch_conns", 8))))
    _log(f"{key}: {len(todo)} of {nblk} blocks to fetch, {n} connections")
    ths = [threading.Thread(target=worker, daemon=True) for _ in range(n)]
    for t in ths:
        t.start()
    last_side = time.time()
    while any(t.is_alive() for t in ths):
        time.sleep(1)
        with lock:
            base = sum(min(BLOCK, size - b * BLOCK) for b in done)
            prog.files[key]["done"] = base + sum(inflight.values())
        prog.save("downloading")
        if time.time() - last_side > 10:
            with lock:
                save_side()
            last_side = time.time()
    with lock:
        save_side()
    if len(done) != nblk:
        raise IOError(f"{key}: {nblk - len(done)} blocks still missing after {len(errors)} errors (last: {errors[-1] if errors else '-'})")
    try:
        os.remove(side)
    except OSError:
        pass
    return part


_LOCK = None


def _single():
    """Only one downloader at a time: an OS lock held for the life of the process (gone with it if it dies)."""
    global _LOCK
    f = open(out("bench", "fetch.lock"), "a+")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _LOCK = f
    return True


def main():
    if not _single():
        print("another download is already running", flush=True)
        return 0
    c = cfg()["stevebench"]
    repo = c["hf_repo"]
    jobs = plan()
    os.makedirs(out("bench"), exist_ok=True)
    try:
        info = meta(repo, [p for p, _ in jobs])
    except Exception as e:
        _log(f"could not read file sizes from the Hub: {e}")
        jsave(out("bench", "fetch.json"), {"t": time.time(), "state": "error", "note": f"Hub lookup failed: {str(e)[:200]}"})
        return 2
    files = {p: {"size": info.get(p, {}).get("size", 0), "done": 0, "state": "waiting", "sha256": info.get(p, {}).get("sha256")} for p, _ in jobs}
    prog = Progress(files)
    for p, dest in jobs:
        if os.path.exists(dest) and os.path.getsize(dest) == files[p]["size"]:
            files[p].update(done=files[p]["size"], state="done")
    left = sum(f["size"] - f["done"] for f in files.values())
    free = shutil.disk_usage(c["models"] if os.path.exists(c["models"]) else os.path.splitdrive(c["models"])[0] + "\\").free
    if left + 5 * 2 ** 30 > free:
        _log(f"not enough disk: need {left / 2 ** 30:.1f} GB + 5 GB spare, {free / 2 ** 30:.1f} GB free")
        prog.save("no space", force=True, note=f"needs {left / 2 ** 30:.0f} GB, {free / 2 ** 30:.0f} GB free")
        return 3
    _log(f"{repo} {c['quant']}: {left / 2 ** 30:.1f} GB to fetch into {c['models']}")
    sess = requests.Session()
    sess.headers["User-Agent"] = "lcd-forge-stevebench/1"
    for p, dest in jobs:
        if files[p]["state"] == "done":
            continue
        files[p]["state"] = "downloading"
        url = f"https://huggingface.co/{repo}/resolve/main/{p}"
        t0 = time.time()
        want = info.get(p, {}).get("sha256")
        for attempt in (1, 2):
            part = download(sess, url, dest, files[p]["size"], prog, p)
            files[p]["state"] = "checking"
            prog.save("checking", force=True)
            got = sha256(part)
            if not want or got == want:
                break
            _log(f"{p}: SHA-256 mismatch ({got} != {want}); deleting it to fetch again")
            for x in (part, dest + ".part.json"):
                if os.path.exists(x):
                    os.remove(x)
            files[p].update(state="downloading", done=0)
            if attempt == 2:
                prog.save("error", force=True, note=f"{p} failed its checksum twice")
                return 4
        os.replace(part, dest)
        files[p]["state"] = "done"
        _log(f"{p}: {files[p]['size'] / 2 ** 30:.2f} GB in {(time.time() - t0) / 60:.1f} min, " + ("SHA-256 ok" if want else "no checksum published"))
        prog.save("downloading", force=True)
    prog.save("done", force=True)
    event("bench_fetch", pct=100, model=c.get("name"), done=True)
    _log("all files present and checked")
    return 0


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    try:
        sys.exit(main())
    except Exception as e:
        _log(f"fetch failed: {e!r}")
        try:
            prev = jload(out("bench", "fetch.json"), {}) or {}
            jsave(out("bench", "fetch.json"), dict(prev, t=time.time(), state="error", note=str(e)[:200]))
        except Exception:
            pass
        sys.exit(1)
