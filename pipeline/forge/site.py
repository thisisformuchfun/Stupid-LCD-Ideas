"""Stage: site. Builds out/site, a static folder ready to publish (under the 512-file limit of the host).
  atlas/aNNN.webp   image sheets, 50 items each in rank order (10 x 5 tiles)
  img/<id>.webp     full-size renders for the top N ranks (detail view)
  clips/vNN.mp4     motion clips, 50 per file, 6 s each, seek by offset
  glb/mNN.bin       GLB models packed together, fetched by byte range
  movie/*.mp4       countdown movies
  items.json        compact rows; labels are rebuilt in the page"""
import hashlib, html, json, os, shutil, subprocess, time
from PIL import Image
from .util import cfg, log, out, jload, jsave, ROOT
from . import build, images, clips as clipmod

FIELDS = ["id", "name", "concept", "cat", "room", "env", "freq", "size", "batch", "U", "W", "F", "M", "A", "S", "R", "N",
          "score", "bom", "retail", "margin", "diff", "proto", "battery", "viral", "value", "rank", "b", "t", "c", "g", "k", "hi", "gen"]
COLS = 10
HERE = os.path.dirname(os.path.abspath(__file__))
CDN = "https://cdn.jsdelivr.net/npm/three@0.170.0/"


def _qn():
    try:
        from . import qwen
        return qwen.name()
    except Exception:
        return "Qwen4 35B-A3B"


def _h(parts):
    return hashlib.md5(json.dumps(parts).encode()).hexdigest()


def page(cdn=CDN):
    with open(os.path.join(HERE, "_head.html"), encoding="utf-8") as f:
        head = f.read()
    with open(os.path.join(HERE, "_body.html"), encoding="utf-8") as f:
        body = f.read()
    imap = ('<script type="importmap">{"imports":{"three":"' + cdn + 'build/three.module.js","three/addons/":"' + cdn + 'examples/jsm/"}}</script>\n')
    head = head.replace("<style>", imap + "<style>", 1)
    head = head.replace("<title>Add an LCD</title>", f"<title>{html.escape(str(cfg()['site']['title']))}</title>")
    return head + body


def run(cdn=None):
    sc = cfg()["site"]; S = out("site")
    T = int(sc.get("tile", 320)); B = int(sc.get("bundle_size", 100)); ROWS = B // COLS; assert B == COLS * ROWS
    CB = int(sc.get("clip_bundle", 100))
    hi_n = int(sc.get("hires_top_n", 200))
    items = sorted(build.items(), key=lambda x: x["rank"])
    stt = jload(out("site_state.json"), {}) or {}
    ist = images.migrate_rgb(images.state())             # in memory only; the images stage saves it
    for d in ("atlas", "img", "clips", "glb", "cad", "movie"):
        os.makedirs(os.path.join(S, d), exist_ok=True)

    # the image a card shows: the QA-picked final; until QA has picked one, the best live render (passed > unchecked >
    # failed, newest first), so the site fills in while images are still being made. Never a screen that is not full
    # color: retired attempts (the old character / segment / e-paper styles) and ones the judge failed for a non-RGB
    # screen are left out, and such a card waits for its new render instead.
    def rgb_ok(a):
        return not a.get("retired") and not (isinstance(a.get("qa"), dict) and a["qa"].get("rgb_screen") is False)

    pick = {}
    for it in items:
        e = ist.get(str(it["id"])) or {}
        p = out("img", f"{it['id']}.webp")
        best = next((a for a in e.get("att") or [] if a["a"] == e.get("best")), None)
        if not (e.get("final") and os.path.exists(p) and (best is None or rgb_ok(best))):
            p = None
            att = [a for a in (e.get("att") or []) if rgb_ok(a)]
            for a in sorted(att, key=lambda a: (2 if a.get("pass") else (1 if a.get("qa") is None else 0), a.get("score", 0), a["a"]),
                            reverse=True):
                q = out("img", "att", a["file"])
                if os.path.exists(q):
                    p = q; break
        pick[it["id"]] = p

    def final(it):
        return pick.get(it["id"])

    # ---- image sheets, in rank order so the default views touch few files
    made = 0
    for b in range(0, len(items), B):
        chunk = items[b:b + B]; bi = b // B
        key = _h([[it["id"], os.path.getmtime(final(it)) if final(it) else 0] for it in chunk] + [T])
        dst = os.path.join(S, "atlas", f"a{bi:03d}.webp")
        for k, it in enumerate(chunk):
            it["b"], it["t"] = (bi, k) if final(it) else (-1, 0)
        if stt.get(f"a{bi}") == key and os.path.exists(dst):
            continue
        sheet = Image.new("RGB", (COLS * T, ROWS * T), (198, 210, 159))
        for k, it in enumerate(chunk):
            if final(it):
                sheet.paste(Image.open(final(it)).convert("RGB").resize((T, T), Image.LANCZOS), ((k % COLS) * T, (k // COLS) * T))
        sheet.save(dst + ".tmp", "WEBP", quality=80, method=5); os.replace(dst + ".tmp", dst)
        stt[f"a{bi}"] = key; made += 1
        if made % 5 == 0:
            jsave(out("site_state.json"), stt)             # an interrupted build keeps what it finished
    log(f"site: {made} image sheets rebuilt of {(len(items) + B - 1) // B}")

    # ---- full-size renders for the top
    want = set()
    for it in items[:hi_n]:
        it["hi"] = 0
        if final(it):
            dst = os.path.join(S, "img", f"{it['id']}.webp"); want.add(os.path.basename(dst))
            if not os.path.exists(dst) or os.path.getmtime(dst) < os.path.getmtime(final(it)):
                tmp = dst + ".tmp"
                with Image.open(final(it)) as im:
                    im.convert("RGB").save(tmp, "WEBP", quality=86, method=5)
                os.replace(tmp, dst)
            it["hi"] = 1
    for f in os.listdir(os.path.join(S, "img")):
        if f not in want:
            os.remove(os.path.join(S, "img", f))

    # ---- clip bundles (concat, no re-encode)
    top_n = int(cfg()["clips"]["top_n"]) if cfg()["clips"]["enabled"] else 0
    for it in items:
        it["c"] = 0
    nb = 0
    for b in range(0, min(top_n, len(items)), CB):
        chunk = [it for it in items[b:b + CB] if os.path.exists(out("clips", f"{it['id']}.mp4"))]
        if not chunk:
            continue
        cb = b // CB
        for k, it in enumerate(chunk):
            it["c"] = [cb, k]
        key = _h([[it["id"], os.path.getmtime(out("clips", f"{it['id']}.mp4"))] for it in chunk])
        dst = os.path.join(S, "clips", f"v{cb:02d}.mp4")
        if stt.get(f"v{cb}") == key and os.path.exists(dst):
            continue
        lst = out("clips", f"_v{cb}.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for it in chunk:
                f.write("file '" + os.path.abspath(out("clips", f"{it['id']}.mp4")).replace("\\", "/") + "'\n")
        tmp = dst + ".tmp.mp4"
        subprocess.run([clipmod.ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c", "copy", "-movflags", "+faststart", tmp], check=True)
        os.replace(tmp, dst)
        stt[f"v{cb}"] = key; nb += 1
    log(f"site: {nb} clip files rebuilt")

    # ---- 3D (TRELLIS.2) and CAD packs: append-only, so a growing site never rewrites gigabytes
    pk = jload(out("packs.json"), {}) or {}
    cap = int(float(sc.get("pack_mb", 30)) * 1e6)
    for kind in ("glb", "cad"):                        # site folder rebuilt or edited by hand: start that kind over
        P = pk.get(kind)
        if P and any(not os.path.exists(os.path.join(S, kind, x["file"])) or os.path.getsize(os.path.join(S, kind, x["file"])) != x["size"] for x in P["packs"]):
            pk.pop(kind, None)
            for f in os.listdir(os.path.join(S, kind)):
                os.remove(os.path.join(S, kind, f))

    def add(kind, prefix, key, sig, loader):
        P = pk.setdefault(kind, {"packs": [], "map": {}, "src": {}})
        if P["src"].get(key) == sig and key in P["map"]:
            return P["map"][key]
        parts = loader()
        blob = b"".join(parts["data"]); n = len(blob)
        if not P["packs"] or P["packs"][-1]["size"] + n > cap:
            P["packs"].append({"file": f"{prefix}{len(P['packs']):02d}.bin", "size": 0})
        last = P["packs"][-1]; pi = len(P["packs"]) - 1; off = last["size"]
        with open(os.path.join(S, kind, last["file"]), "ab") as fo:
            fo.write(blob)
            pad = (-n) % 8; fo.write(b"\0" * pad)
        last["size"] = off + n + pad
        m = [pi, off] + [x for x in parts["lens"]]
        P["map"][key] = m; P["src"][key] = sig
        return m
    os.makedirs(os.path.join(S, "cad"), exist_ok=True)
    gst = jload(out("glb.json"), {}) or {}
    cst = jload(out("cad.json"), {}) or {}
    n3 = nc = 0
    for it in items:
        it["g"] = 0; it["k"] = 0
        key = str(it["id"])
        gp = out("glb", f"{it['id']}.glb")
        ge = gst.get(key) or {}
        if ge.get("ok") and ge.get("web", True) and os.path.exists(gp):
            st_g = os.stat(gp)
            sig = [st_g.st_size, st_g.st_mtime]
            def _load_glb(p=gp):
                with open(p, "rb") as f:
                    d = f.read()
                return {"data": [d], "lens": [len(d)]}
            m = add("glb", "m", key, sig, _load_glb)
            it["g"] = [m[0], m[1], m[2]]; n3 += 1
        cg = out("cad", "glb", f"{it['id']}.glb"); cp = os.path.join(out("cad"), key, "best.py")      # (out() would make a folder per item)
        if cst.get(key, {}).get("ok") and os.path.exists(cg) and os.path.exists(cp):
            st_cg, st_cp = os.stat(cg), os.stat(cp)
            sig = [st_cg.st_size, st_cp.st_size, st_cg.st_mtime, st_cp.st_mtime]
            def _load_cad(pg=cg, pp=cp):
                with open(pg, "rb") as f1, open(pp, "rb") as f2:
                    g, code = f1.read(), f2.read()
                return {"data": [g, code], "lens": [len(g), len(code)]}
            m = add("cad", "c", key, sig, _load_cad)
            it["k"] = [m[0], m[1], m[2], m[1] + m[2], m[3]]; nc += 1
    jsave(out("packs.json"), pk)
    glbs = n3
    log(f"site: {n3} 3D models, {nc} CAD models in {len(pk.get('glb', {}).get('packs', []))} + {len(pk.get('cad', {}).get('packs', []))} packs")

    # ---- movies
    movies = []
    for name, label, cap in (("top100", "Play Top 100", "Top 100 countdown, #100 to #1"), ("next100", "Play 101 to 200", "Countdown #200 to #101")):
        p = os.path.join(S, "movie", f"{name}.mp4")
        if os.path.exists(p):
            secs = 0
            try:
                r = subprocess.run([clipmod.ffmpeg(), "-i", p], capture_output=True, text=True)
                t = r.stderr.split("Duration: ")[1].split(",")[0].split(":"); secs = int(float(t[0]) * 3600 + float(t[1]) * 60 + float(t[2]))
            except Exception:
                pass
            movies.append({"file": name, "label": label, "cap": cap, "len": f"{secs // 60}:{secs % 60:02d}"})

    # ---- text for the footer, from what actually happened
    seed_n = sum(1 for it in items if it["gen"] == "hand"); new_n = len(items) - seed_n
    crazy_seed = sum(1 for it in items if it["gen"] == "hand" and it["batch"] == "crazy")
    backends = {}
    for e in ist.values():
        for a in e.get("att", []):
            if a.get("backend") != "sdxl-kept":
                backends[a.get("backend", "?")] = backends.get(a.get("backend", "?"), 0) + 1
    names = {"zimage": "Z-Image-Turbo", "flux2klein": "FLUX.2 [klein] 4B", "sdturbo": "SD-Turbo", "mock": "placeholder art"}
    bk = ", ".join(names.get(k, k) for k in sorted(backends, key=lambda k: -backends[k])) or "none yet"
    kept = sum(1 for e in ist.values() if isinstance(e, dict) and e.get("final") and any(
        a.get("backend") == "sdxl-kept" and a["a"] == e.get("best") for a in e.get("att", [])))
    rej = sum(1 for e in ist.values() if isinstance(e, dict) for a in e.get("att", []) if a.get("retired") or (a.get("qa") and not a.get("pass")))
    ideas_text = (f"The first {seed_n:,} were written and scored by hand, and every one was rewritten in December 2026 into a specific job for its screen."
                  + (f" The other {new_n:,} came from {(cfg().get('ollama') or {}).get('idea_model', 'a local model')} running locally on one RTX 4090, scored with the same eight-part rubric, "
                     "then calibrated so their score spread matches the hand-scored set. Near-duplicate names were dropped." if new_n else ""))
    media_text = ((f"{kept:,} {'render is' if kept == 1 else 'renders are'} the hand-prompted SDXL images from the first version. " if kept else "")
                  + f"The rest were rendered locally with {bk}, every screen asked for as a full-color RGB display"
                  + (f", and {_qn()} checked every image: {rej:,} attempts with the wrong object, no visible screen,"
                     " or a screen that was not a full-color display were thrown out and redrawn." if rej else ".")
                  + (f" {_qn()} wrote every render brief." if bk != "none yet" else "")
                  + (f" {nc:,} have parametric CAD (build123d code, STEP and a 3D model), drafted locally by {_qn()}: it looks at the render,"
                     " writes the program, looks at four views of what it built, and fixes it, up to three rounds." if nc else "")
                  + " All of it is concept art: the screens and text are invented by the models.")

    rows = []
    cats = sorted({it["cat"] for it in items}); ci = {c: n for n, c in enumerate(cats)}
    for it in sorted(items, key=lambda x: x["rank"]):
        r = []
        for k in FIELDS:
            v = it.get(k, 0)
            if k == "cat":
                v = ci[v]
            r.append(v)
        rows.append(r)
    meta = {"cols": COLS, "rows": ROWS, "clipSecs": int(cfg()["clips"]["seconds"]), "page": 300, "movies": movies,
            "ideasText": ideas_text, "mediaText": media_text, "built": time.strftime("%Y-%m-%d %H:%M")}
    jsave(os.path.join(S, "items.json"), {"v": 2, "f": FIELDS, "cats": cats, "meta": meta, "rows": rows}, compact=True)
    with open(os.path.join(S, "index.html.tmp"), "w", encoding="utf-8") as f:
        f.write(page(cdn or sc.get("three_cdn") or CDN))
    os.replace(os.path.join(S, "index.html.tmp"), os.path.join(S, "index.html"))
    jsave(out("site_state.json"), stt)
    m = manifest()
    try:
        from . import github
        github.maybe_push()                                # the catalog on GitHub Pages follows every build (github.push_pages)
    except Exception as e:
        log(f"github: push not started ({str(e)[:160]})")
    return m


_last = [0.0]


def maybe_refresh(force=False, cdn=None):
    """Rebuild out/site at most every site.refresh_min minutes while long stages run (only changed sheets are redrawn)."""
    m = float(cfg()["site"].get("refresh_min", 30))
    if m <= 0 or (not force and time.time() - _last[0] < m * 60):
        return
    _last[0] = time.time()
    try:
        run(cdn)
        from .util import event
        event("site")
    except Exception as e:
        log(f"site: refresh failed ({str(e)[:200]})")


def manifest():
    """List every file with its size and split them into publish batches the host accepts."""
    S = out("site"); files = []
    for dp, _, fs in os.walk(S):
        for f in fs:
            if f.endswith(".tmp"):
                continue
            p = os.path.join(dp, f); rel = os.path.relpath(p, S).replace("\\", "/")
            files.append({"as": rel, "path": os.path.abspath(p), "bytes": os.path.getsize(p)})
    files.sort(key=lambda x: (x["as"] != "index.html", x["as"] != "items.json", x["as"]))
    big = [f["as"] for f in files if f["bytes"] > 32 * 2 ** 20]
    batches, cur, size = [], [], 0
    for f in files:
        if cur and (len(cur) >= 200 or size + f["bytes"] > 60 * 2 ** 20):
            batches.append(cur); cur, size = [], 0
        cur.append(f["as"]); size += f["bytes"]
    if cur:
        batches.append(cur)
    m = {"count": len(files), "mb": round(sum(f["bytes"] for f in files) / 1e6, 1), "too_big": big, "batches": batches, "files": files}
    jsave(out("site_manifest.json"), m)
    log(f"site: {m['count']} files, {m['mb']} MB, {len(batches)} publish batches" + (f", TOO BIG: {big}" if big else ""))
    if m["count"] > 500:
        log("site: WARNING more than 500 files; lower clips.top_n, site.hires_top_n or model3d.top_n")
    return m


def pack(max_mb=190):
    """Zip out/site into out/publish/site_N.zip parts (stored, the media is already compressed) for moving to another machine."""
    import zipfile
    m = jload(out("site_manifest.json")) or manifest()
    d = out("publish"); os.makedirs(d, exist_ok=True)
    for f in os.listdir(d):
        os.remove(os.path.join(d, f))
    part, size, z = 0, 0, None
    for f in m["files"]:
        if z is None or size + f["bytes"] > max_mb * 2 ** 20:
            if z:
                z.close()
            part += 1; size = 0
            z = zipfile.ZipFile(os.path.join(d, f"site_{part}.zip"), "w", zipfile.ZIP_STORED)
        z.write(f["path"], f["as"]); size += f["bytes"]
    if z:
        z.close()
    log(f"pack: {part} zip parts in {d}")
