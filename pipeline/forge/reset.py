"""Start over without losing anything: when out/reset.flag is there, the run moves the listed outputs into
out/_archive/<stamp>/ before it loads any state, then deletes the flag (run.py calls maybe() first thing in the all stage).

The flag is JSON: {"why": "...", "move": ["images.json", "img", ...]}. Names are relative to the out folder; anything not
there is skipped; nothing outside the out folder is touched. Dec 5: used for the move to the rewritten idea list and the
line (the pictures and CAD made for the old ideas no longer belong to their ids)."""
import json, os, shutil, time
from .util import out, log


def maybe():
    p = out("reset.flag")
    if not os.path.exists(p):
        return 0
    try:
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        log(f"reset: out\\reset.flag is not readable ({str(e)[:80]}); nothing moved")
        os.replace(p, p + ".bad")
        return 0
    base = os.path.realpath(out())
    dest = out("_archive", time.strftime("%Y%m%d-%H%M%S")); os.makedirs(dest, exist_ok=True)
    n = 0
    import glob
    names = []
    for name in d.get("move") or []:                       # a name may hold * or [0-9] (cad/[0-9]*)
        hits = glob.glob(os.path.join(base, str(name))) if any(c in str(name) for c in "*[?") else [os.path.join(base, str(name))]
        names += [os.path.relpath(h, base) for h in hits]
    for name in names:
        src = os.path.realpath(os.path.join(base, str(name)))
        if not src.startswith(base + os.sep) or not os.path.exists(src) or "_archive" in os.path.relpath(src, base).split(os.sep):
            continue
        dst = os.path.join(dest, os.path.relpath(src, base))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        try:
            shutil.move(src, dst); n += 1
        except Exception as e:
            log(f"reset: could not move {name}: {str(e)[:120]}")
    with open(os.path.join(dest, "WHY.txt"), "w", encoding="utf-8") as f:
        f.write(str(d.get("why") or "") + "\n" + time.strftime("%Y-%m-%d %H:%M:%S") + "\n")
    os.remove(p)
    log(f"reset: {n} outputs moved to {os.path.relpath(dest, base)} ({str(d.get('why') or '')[:120]})")
    return n
