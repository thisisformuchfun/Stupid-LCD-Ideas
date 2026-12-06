"""Stage: review. The design review: does the CAD still read as the product?
The CAD models only ever see shapes. This stage gives a vision model the brief (product name, what it is, where the
screen goes) and one picture with three panels: A the product render, B the 3D mesh made from it, C the CAD solid rebuilt
from the mesh. B and C are fixed gray renders of the real geometry from the same two cameras (cad_select.py render),
never a generated picture. It answers: is the mesh still the product, did the CAD keep its shape, is there a place for
the screen, what got lost. Together with the measured overlap this says where an item first went wrong
(render -> mesh -> CAD) instead of calling anything that executes a pass.
State: out/review.json, sheets: out/review/<id>.webp. Runs in the extras turn, best ranks first."""
import json, os, shutil, time
from PIL import Image, ImageDraw, ImageFont
from .util import cfg, log, out, jload, jsave, ROOT, event
from . import build, llm, grade

VERSION = 3            # prompt version: a new one makes every item get reviewed again
# Tried on the 4090 PC, Dec 1, against 16 sheets judged by eye: qwen3-vl:8b-instruct said "fine, 5 of 5" to smooth lumps
# with the plain yes/no prompt (v1) and "blob, 1 of 5" to everything, good meshes included, once the prompt warned it
# about lumps (v2). It follows the wording, not the picture. So this prompt stays neutral, asks for parts before any
# verdict, and the verdict only counts from a model listed in cad.review.trusted (grade.py).
SYSTEM = ("You review an engineering pipeline that turns a product picture into a 3D mesh and then into CAD. "
          "Look carefully at each panel, judge only what the picture shows, and answer only with the JSON asked for. "
          "Some CAD rebuilds are good and some are bad; say what you see.")
# the parts are listed first so the verdict rests on something: cad_ok is worked out from them, not asked for
SCHEMA = {"type": "object", "properties": {
    "mesh_ok": {"type": "boolean"},
    "parts_b": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    "parts_c": {"type": "array", "items": {"type": "string"}, "maxItems": 5},
    "c_kind": {"type": "string", "enum": ["blob", "primitive", "rough", "faithful"]},
    "screen_spot": {"type": "boolean"},
    "missing": {"type": "string"}, "score": {"type": "integer", "minimum": 1, "maximum": 5}},
    "required": ["mesh_ok", "parts_b", "parts_c", "c_kind", "screen_spot", "missing", "score"]}
W, H, BAR = 512, 768, 44


_SAID = {}


def conf():
    c = dict(cfg()["cad"].get("review") or {})
    c.setdefault("enabled", True); c.setdefault("per_slice", 18); c.setdefault("side", 1536); c.setdefault("model", "auto")
    c.setdefault("think", "low")
    return c


def state():
    return jload(out("review.json"), {}) or {}


def _font(px):
    try:
        return ImageFont.load_default(size=px)
    except Exception:
        return ImageFont.load_default()


def sheet(i, rdir, has_cad):
    """A | B | C on one image. Returns the PIL image."""
    im = Image.new("RGB", (W * 3, H + BAR), "white"); d = ImageDraw.Draw(im); f = _font(24)
    heads = ["A  PRODUCT RENDER (the design)", "B  3D MESH made from A", "C  CAD SOLID rebuilt from B"]
    for k, t in enumerate(heads):
        d.rectangle([k * W, 0, (k + 1) * W - 1, BAR - 1], fill=(24, 26, 34)); d.text((k * W + 12, 9), t, font=f, fill=(255, 255, 255))
    try:
        a = Image.open(out("img", f"{i}.webp")).convert("RGB"); a.thumbnail((W, W))
        im.paste(a, ((W - a.width) // 2, BAR + (H - a.height) // 2))
    except Exception:
        d.text((20, BAR + 20), "render missing", font=f, fill=(160, 0, 0))
    for col, stem in ((1, "mesh"), (2, "cad")):
        for k in range(2):
            p = os.path.join(rdir, f"{stem}_{k}.png")
            if os.path.exists(p):
                v = Image.open(p).convert("RGB").resize((W, H // 2)); im.paste(v, (col * W, BAR + k * (H // 2)))
            elif stem == "cad" and k == 0:
                d.text((col * W + 20, BAR + 20), "no valid CAD solid", font=f, fill=(160, 0, 0))
    for k in (1, 2):
        d.line([k * W, 0, k * W, H + BAR], fill=(24, 26, 34), width=2)
    return im


def ask(it, spec, im, model):
    obj = (spec or {}).get("object") or it["name"]
    where = (spec or {}).get("where") or ""
    user = (f"Product: {it['name']} ({obj}). It is an everyday object with a small screen built in{' ' + where if where else ''}.\n"
            "The picture has three panels. A: the product render, which is the design. B: two gray views of the 3D mesh made from A. "
            "C: two views (same cameras as B) of the CAD solid rebuilt from B.\n"
            f"mesh_ok: compare B with A only. Is B recognizable as the {it['name']} in A, in one piece, with its main parts? "
            "B has no color and no screen picture; that is normal.\n"
            "parts_b: the 2 to 5 main visible parts of the object in B (for example body, cap, neck, handle, spout, lid, hinge, legs, post).\n"
            "parts_c: of those parts, the ones that are there in C as their own recognizable feature. The list may be empty.\n"
            "c_kind: what C is, looked at on its own. blob = a smooth lump, bent tube, egg or pebble with no separate parts. "
            "primitive = one plain box, slab, disc or cylinder. rough = the right kind of object with some of its parts, even if crude. "
            "faithful = clearly the same object with most parts.\n"
            "screen_spot: does C have a flat face or recess where the screen could sit, in about the place A shows it?\n"
            "missing: the most important part or feature of the product that C lost, in a few words; empty if nothing important is lost.\n"
            "score: 1 to 5, how well C preserves the design in A (1 unrelated shape, 2 only the outline, 3 right form with some parts, 5 faithful).")
    a = llm.chat_json(model, SYSTEM, user, SCHEMA, temperature=0.1, images=[llm.img_b64(im, int(conf()["side"]))],
                      num_ctx=8192, think=conf().get("think", "low"))
    pb = [str(x)[:24] for x in (a.get("parts_b") or [])][:5]; pc = [str(x)[:24] for x in (a.get("parts_c") or [])][:5]
    a["parts_b"], a["parts_c"] = pb, pc
    a["cad_ok"] = bool(a.get("c_kind") in ("rough", "faithful") and len(pc) >= max(1, (len(pb) + 1) // 2) and int(a.get("score") or 0) >= 3)
    return a


def sees_images(model):
    """Can this Ollama model actually read a picture? It is shown a number and has to read it back. Remembered per model."""
    import random
    p = out("review_models.json"); known = jload(p, {}) or {}
    if model in known:
        return bool(known[model])
    n = random.randint(1000, 9999)
    im = Image.new("RGB", (640, 320), "white"); ImageDraw.Draw(im).text((120, 90), str(n), font=_font(130), fill=(0, 0, 0))
    ok = False; answered = False
    try:
        r = llm.chat_json(model, "Read the picture.", "What number is written in the picture? Answer 0 if you see no picture.",
                          {"type": "object", "properties": {"number": {"type": "integer"}}, "required": ["number"]},
                          temperature=0.0, images=[llm.img_b64(im, 640)], retries=2, num_ctx=2048)
        ok = int(r.get("number") or 0) == n
        answered = True
    except Exception as e:
        log(f"review: {model} could not be tested with a picture: {str(e)[:120]}")
    finally:
        llm.unload(model)
    if answered:
        known[model] = ok; jsave(p, known)
        log(f"review: {model} {'reads pictures' if ok else 'does not read pictures'}")
    return ok


# 15 sheets judged by eye on Dec 1 (True = the CAD is still recognizably the product, False = lump, plain primitive or junk).
# /api/reviewcheck?model=NAME on the dashboard runs a reviewer over them and reports how often it agrees.
BY_EYE = {16: True, 3578: True, 8: True, 1: False, 2: False, 3: False, 4: False, 5: False, 7: False, 9: False, 13: False,
          14: False, 17: False, 20: False, 3574: False}


def check(model):
    """Agreement of a reviewer model with BY_EYE, using frozen benchmark sheets (data/review_bench) or out/review."""
    items = {it["id"]: it for it in build.items()}; sp = jload(out("specs.json"), {}) or {}; rows = []
    bench = os.path.join(ROOT, "data", "review_bench")
    try:
        for i, want in BY_EYE.items():
            p = os.path.join(bench, f"{i}.webp")
            if not os.path.exists(p):
                p = out("review", f"{i}.webp")
            if i not in items or not os.path.exists(p):
                continue
            try:
                with Image.open(p) as im:
                    a = ask(items[i], sp.get(str(i)), im.convert("RGB"), model)
                rows.append({"id": i, "eye": want, "model": bool(a["cad_ok"]), "kind": a.get("c_kind"), "score": a.get("score"), "mesh_ok": a.get("mesh_ok")})
            except Exception as e:
                rows.append({"id": i, "eye": want, "err": str(e)[:120]})
    finally:
        llm.unload(model)
    done = [r for r in rows if "model" in r]
    return {"model": model, "agree": sum(r["eye"] == r["model"] for r in done), "of": len(done),
            "good_found": sum(r["eye"] and r["model"] for r in done), "good": sum(r["eye"] for r in done),
            "lumps_passed": sum((not r["eye"]) and r["model"] for r in done), "rows": rows}


def pick_model():
    """cad.review.model, or with "auto"/empty: the big idea model when it reads pictures, else the QA judge."""
    rc = conf(); m = str(rc.get("model") or "auto")
    from . import qa
    if m != "auto":
        return m
    big = cfg()["ollama"].get("idea_model")
    if big and rc.get("prefer_big", True) and llm.has_model(big) and sees_images(big):
        return big
    return qa.judge_model()


def _render_pass(e):
    """Did the final render pass the image judge? None when unknown."""
    if not e or not e.get("final"):
        return None
    for a in e.get("att", []):
        if a.get("a") == e.get("best") and a.get("qa") is not None:
            return bool(a.get("pass"))
    return None


def run(limit=None, until=None):
    from . import cad, thermal
    rc = conf(); c = cfg()["cad"]
    if not rc["enabled"] or not c.get("enabled", True) or c.get("mock"):
        return 0
    py = cad.worker_python()
    if not py:
        return 0
    st = cad.state(); rv = state()
    items = {it["id"]: it for it in build.items()}
    if until and until - time.time() < 60:
        return 0
    ollama_up = llm.ping() is not None
    model = pick_model() if ollama_up else str(rc.get("model") or "auto")
    judge = ollama_up and model in grade.trusted(cfg())
    if not judge and not _SAID.get(model):
        _SAID[model] = True
        log(f"review: no trusted reviewer ({model} not in cad.review.trusted): drawing comparison sheets only, no verdicts")
    def stale(k, e):
        r = rv.get(k) or {}
        same = grade.same_cad(e, r)
        if not judge:                                    # sheets only: once per CAD revision
            return not (same and r.get("sheet") == 2 and os.path.exists(out("review", f"{k}.webp"))) and r.get("tries", 0) < 2
        return (not same or r.get("model") != model or r.get("v") != VERSION) and r.get("tries", 0) < 2
    todo = sorted([int(k) for k, e in st.items() if e.get("ok") and int(k) in items and os.path.exists(out("cad", k, "best.stl")) and stale(k, e)],
                  key=lambda i: items[i]["rank"])[: int(limit or rc["per_slice"])]
    if not todo:
        return 0
    wdir = out("cad", "work_rv"); shutil.rmtree(wdir, ignore_errors=True); os.makedirs(wdir, exist_ok=True)
    jobs = []; keep = {}
    for i in todo:
        r0 = rv.get(str(i)) or {}
        if grade.same_cad(st[str(i)], r0) and r0.get("sheet") == 2 and os.path.exists(out("review", f"{i}.webp")):
            keep[i] = r0; continue                        # same CAD, sheet already drawn: only the reviewer changed
        try:
            stl = cad.ensure_stl(i)
            jobs.append({"id": i, "ref": stl, "cad": os.path.abspath(out("cad", str(i), "best.stl")), "out": os.path.join(wdir, str(i))})
        except Exception as e:
            rv[str(i)] = {"t": time.time(), "src": st[str(i)].get("src"), "rev": st[str(i)].get("rev"), "err": f"mesh: {e}"[:160], "tries": (rv.get(str(i)) or {}).get("tries", 0) + 1}
    if not jobs and not keep:
        jsave(out("review.json"), rv); return 0
    jp = out("cad", "jobs_review.json")
    with open(jp, "w", encoding="utf-8") as f:
        json.dump(jobs, f)
    t0 = time.time()
    log(f"review: {len(jobs) + len(keep)} CAD models ({len(jobs)} to render), " + (f"reviewer {model}" if judge else "sheets only (no trusted reviewer)"))
    event("stage", s="review", todo=len(jobs) + len(keep))
    if jobs and cad.run_worker([py, os.path.join(ROOT, "forge", "cad_select.py"), "render", "--jobs", jp], "select.log") != 0:
        log("review: the render step failed, see out/cad/select.log"); shutil.rmtree(wdir, ignore_errors=True); return 0
    jobs = sorted(jobs + [{"id": i, "out": None} for i in keep], key=lambda j: items[j["id"]]["rank"])
    sp = jload(out("specs.json"), {}) or {}
    imgs = jload(out("images.json"), {}) or {}
    os.makedirs(out("review"), exist_ok=True)
    n = good = 0
    try:
        for j in jobs:
            if until and time.time() > until:
                break
            i = j["id"]; k = str(i); e = st[k]; it = items[i]
            old = rv.get(k) or {}
            ent = {"t": round(time.time()), "src": e.get("src"), "rev": e.get("rev"), "model": model, "v": VERSION, "tries": old.get("tries", 0) + 1}
            if "cad_ok" in old and grade.same_cad(e, old) and old.get("model") != model:
                ent["prev"] = {"model": old.get("model"), "cad_ok": old.get("cad_ok"), "score": old.get("score")}   # to compare reviewers
            if j["out"] is None:
                r = {"ok": True, "cad": True, "iou": keep[i].get("iou")}
            else:
                r = jload(os.path.join(j["out"], "render.json"), {}) or {}
            if not r.get("ok") or not r.get("cad"):
                ent["err"] = (r.get("err") or r.get("cad_err") or "render failed")[:160]; rv[k] = ent; continue
            tq = time.time()
            try:
                if j["out"] is None:
                    with Image.open(out("review", f"{i}.webp")) as im0:
                        im = im0.convert("RGB")
                else:
                    im = sheet(i, j["out"], True)
                    tmp_s = out("review", f"{i}.tmp.webp")
                    im.save(tmp_s, "WEBP", quality=82, method=4)
                    os.replace(tmp_s, out("review", f"{i}.webp"))
                if not judge:                                # the picture is the product: people (and a better model later) judge it
                    ent = {"t": round(time.time()), "src": e.get("src"), "rev": e.get("rev"), "sheet": 2, "iou": round(float(r.get("iou") or 0), 4), "tries": 0}
                    rv[k] = ent
                    if j["out"] is not None and r.get("iou") is not None:
                        e.setdefault("iou", {})[e.get("src")] = round(float(r["iou"]), 4); e["ov"] = 2; st[k] = e
                    n += 1
                    event("review", id=i, name=it["name"], rank=it["rank"], level=grade.grade(e, None, cfg())["level"], iou=ent["iou"], src=e.get("src"), sheet=True, n=n, of=len(jobs))
                    continue
                a = ask(it, sp.get(k), im, model)
            except Exception as ex:
                ent["err"] = f"review: {ex}"[:160]; rv[k] = ent; log(f"  review {i} error: {str(ex)[:120]}"); continue
            thermal.gate(time.time() - tq)
            ent.update(mesh_ok=bool(a["mesh_ok"]), cad_ok=bool(a["cad_ok"]), screen_spot=bool(a["screen_spot"]), kind=a.get("c_kind"),
                       parts_b=a.get("parts_b"), parts_c=a.get("parts_c"),
                       missing=str(a.get("missing") or "").strip()[:90], score=int(a["score"]), iou=round(float(r.get("iou") or 0), 4), tries=0, sheet=2)
            rv[k] = ent
            if j["out"] is not None and r.get("iou") is not None:           # the render step measured the overlap: keep the number
                e.setdefault("iou", {})[e.get("src")] = round(float(r["iou"]), 4); e["ov"] = 2; st[k] = e
            g = grade.grade(e, ent, cfg()); brk = grade.first_break(_render_pass(imgs.get(k)), e, ent, cfg())
            good += g["level"] >= 3; n += 1
            event("review", id=i, name=it["name"], rank=it["rank"], level=g["level"], label=g["label"], iou=g["iou"], brk=brk,
                  score=ent["score"], missing=ent["missing"], ckind=ent.get("kind"), src=e.get("src"), n=n, of=len(jobs))
            if n % 8 == 0:
                jsave(out("review.json"), rv)
    finally:
        jsave(out("review.json"), rv); jsave(out("cad.json"), st)
        shutil.rmtree(wdir, ignore_errors=True)
        if judge:
            llm.unload(model)
    if judge:
        log(f"review: {n} reviewed in {time.time() - t0:.0f}s with {model}; {good} keep the design")
    else:
        log(f"review: {n} comparison sheets drawn in {time.time() - t0:.0f}s (no verdicts)")
    return n
