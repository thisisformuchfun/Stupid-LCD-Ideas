"""Incremental publishing of out/site to the live "Add an LCD" page. Claude's scheduled publisher runs this
(plain python3, stdlib only), uploads what it lists, then records it. Nothing here talks to the network.

  python3 publish_sync.py plan            JSON plan: changed files in upload batches, files to remove, first publish?
  python3 publish_sync.py mark REL ...    record those site files as published (size + mtime)
  python3 publish_sync.py forget REL ...  record removed files as gone
  python3 publish_sync.py status          one line: what is published vs what is built

State lives in out/published.json. Delete it to force a full republish (the next publish then replaces the page).
"""
import json, os, sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(ROOT, "out", "site")
STATE = os.path.join(ROOT, "out", "published.json")
PLAN = os.path.join(ROOT, "out", "publish_plan.json")    # sizes/mtimes as planned; "mark" records these, not the
                                                          # files as they are later, so a file rebuilt mid-upload goes again
MAX_FILES = 40                 # device_stage_files takes 50 per call
MAX_BYTES = 60 * 2 ** 20       # publish_files takes 64 MiB per call
MAX_FILE = 32 * 2 ** 20        # and 32 MiB per file
LAST = ("items.json", "index.html")


def load():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"files": {}}


def save(st):
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f)
    os.replace(tmp, STATE)


def scan():
    files = {}
    for dp, _, fs in os.walk(SITE):
        for n in fs:
            if n.endswith(".tmp"):
                continue
            p = os.path.join(dp, n); rel = os.path.relpath(p, SITE).replace("\\", "/")
            s = os.stat(p); files[rel] = [s.st_size, round(s.st_mtime, 2)]
    return files


def batches(rels, files):
    out, cur, size = [], [], 0
    for r in rels:
        b = files[r][0]
        if cur and (len(cur) >= MAX_FILES or size + b > MAX_BYTES):
            out.append(cur); cur, size = [], 0
        cur.append(r); size += b
    if cur:
        out.append(cur)
    return out


def order(r):
    # what the default view needs first: sheets in rank order, full-size renders, then clips, 3D, CAD, movies
    top = r.split("/")[0]
    return ({"atlas": 0, "img": 1, "clips": 2, "glb": 3, "cad": 4, "movie": 5}.get(top, 6), r)


def plan(write=True):
    if not os.path.exists(os.path.join(SITE, "index.html")) or not os.path.exists(os.path.join(SITE, "items.json")):
        return {"ready": False, "why": "out/site is not built yet"}
    st = load(); files = scan(); pub = st.get("files", {})
    first = not pub
    changed = [r for r, v in files.items() if pub.get(r) != v]
    too_big = [r for r in changed if files[r][0] > MAX_FILE]
    changed = [r for r in changed if r not in too_big]
    removed = sorted(r for r in pub if r not in files)
    data = sorted((r for r in changed if r not in LAST), key=order)
    last = [r for r in LAST if r in changed]
    if first:
        # replace mode on the first call clears the old page, so the page itself goes in that call
        last = [r for r in LAST if r in files]
        b = batches(last + data, files)
    else:
        b = batches(data, files) + ([last] if last else [])
    try:
        with open(os.path.join(SITE, "items.json"), encoding="utf-8") as f:
            built = json.load(f).get("meta", {}).get("built")
    except Exception:
        built = None
    if write:
        tmp = PLAN + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({r: files[r] for r in changed}, f)
        os.replace(tmp, PLAN)
    return {"ready": True, "first": first, "changed": len(changed), "removed": removed, "too_big": too_big,
            "mb": round(sum(files[r][0] for r in changed) / 2 ** 20, 1), "built": built,
            "site_dir": SITE, "batches": b}


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "status"
    if cmd == "plan":
        print(json.dumps(plan(write=True)))
    elif cmd == "mark":
        st = load()
        try:
            with open(PLAN, encoding="utf-8") as f:
                snap = json.load(f)
        except Exception:
            snap = {}
        marked = 0
        for r in sys.argv[2:]:
            if r in snap:
                st.setdefault("files", {})[r] = snap[r]; marked += 1
        save(st); print(f"marked {marked}/{len(sys.argv) - 2}")
    elif cmd == "forget":
        st = load()
        for r in sys.argv[2:]:
            st.get("files", {}).pop(r, None)
        save(st); print(f"forgot {len(sys.argv) - 2}")
    else:
        p = plan(write=False)
        if not p.get("ready"):
            print(p.get("why"))
        else:
            warn = f", WARNING {len(p['too_big'])} file(s) > 32 MiB skipped: {p['too_big']}" if p.get("too_big") else ""
            print(f"built {p['built']}: {p['changed']} files to upload ({p['mb']} MB) in {len(p['batches'])} batches, "
                  f"{len(p['removed'])} to remove{', first publish (replace)' if p['first'] else ''}{warn}")


if __name__ == "__main__":
    main()
