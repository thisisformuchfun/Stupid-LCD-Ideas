"""Stage: qa. Qwen 4 (forge/qwen.py, vision on) looks at every unchecked attempt and scores it 1 to 10.
Fail = under qa.min_score (9), wrong object, no visible screen, screen is a separate gadget, or (qa.require_rgb) a screen that
is not a full-color RGB pixel display. Failed items get redrawn by the next images pass, qa.max_attempts at a time, and go
back in line for more rounds until one passes (images.py). It also writes the one line the show says about the picture.

The line (showcase.py) sends briefs that start from the real object (specs.ground). Those get the design review instead
(review_ask): Qwen 4 sees the original (the plain object as sold today, drawn first) next to the candidate and answers a
checklist: is it still the true object with every must-have feature, does the screen sit on the part the brief names,
are the working surfaces free, is the screen a believable size, can the text be read, is the candidate at least as well
made as the original, does it show the claimed improvement. One false answer on form, place, surfaces, size or quality
fails the candidate whatever score Qwen 4 gives, and its "fix" sentence goes into the next brief (specs.rebrief)."""
import os, time
from PIL import Image
from .util import cfg, log, out, jload, event
from . import llm, build, images, thermal, qwen, ideajudge

SYSTEM = "You are a strict photo checker for a product concept catalog. Look at the image and answer only with the JSON asked for."
SCHEMA = {"type": "object", "properties": {
    "object_ok": {"type": "boolean"}, "lcd_visible": {"type": "boolean"}, "lcd_on_object": {"type": "boolean"},
    "rgb_screen": {"type": "boolean"},
    "clean": {"type": "boolean"}, "score": {"type": "integer", "minimum": 1, "maximum": 10}, "problem": {"type": "string"},
    "line": {"type": "string"}},                           # last, so the joke cannot sway the verdict
    "required": ["object_ok", "lcd_visible", "lcd_on_object", "rgb_screen", "clean", "score", "problem", "line"]}


B = {"type": "boolean"}
GSCHEMA = {"type": "object", "properties": {
    "differs": {"type": "string"}, "object_ok": B, "true_form": B, "missing": {"type": "string"}, "lcd_visible": B, "lcd_on_object": B, "rgb_screen": B,
    "place_ok": B, "clear_ok": B, "size_ok": B, "text_ok": B, "as_good": B, "better": B, "clean": B,
    "score": {"type": "integer", "minimum": 1, "maximum": 10}, "problem": {"type": "string"}, "fix": {"type": "string"},
    "line": {"type": "string"}},
    "required": ["differs", "object_ok", "true_form", "missing", "lcd_visible", "lcd_on_object", "rgb_screen", "place_ok", "clear_ok", "size_ok",
                 "text_ok", "as_good", "better", "clean", "score", "problem", "fix", "line"]}
HARD = [("true_form", "not the true form of the object"), ("place_ok", "the screen is in the wrong place or not built in"),
        ("clear_ok", "the screen covers a working surface"), ("size_ok", "the screen is the wrong size for the object"),
        ("as_good", "it looks less real than the original")]


def review_ask(it, spec, pil, ref=None, model=None, live=None):
    """The design review of one candidate of a brief from specs.ground. ref: the original (PIL) or None."""
    s = spec; nm = it["name"]; two = ref is not None
    must = "; ".join(s.get("must") or []) or "the usual parts"
    clear = s.get("clear") or "the working surfaces"
    cand = "picture 2" if two else "the picture"
    user = ((f"Two pictures. Picture 1 is the original: an ordinary {nm} as it is sold today, with no screen. Picture 2 is the candidate: "
             f"the same object with one small full-color screen built {s.get('where')}.\n" if two else
             f"The picture is a candidate design: an ordinary {nm} with one small full-color screen built {s.get('where')}.\n")
            + f"The real object: {s.get('real')}\nIt must have: {must}.\nSurfaces that stay free and unchanged: {clear}.\n"
            f"The screen: {s.get('size') or 'small'}, showing \"{s.get('shows')}\".\n"
            + (f"Display versions that already exist: {s['existing']}\n" if s.get("existing") else "")
            + f"The claim: {s.get('better')}\n"
            f"Judge {cand}. Ignore the background and the camera angle. Small printed labels, markings and logos on the object may be garbled: that is a "
            f"limit of the image model, do not count it; only the text on the screen has to be right. Answer each question about {cand}:\n"
            + ("differs: look at both objects first. In a few words, how does the object in picture 2 differ from the one in picture 1 in shape, "
               "proportions, parts and scale, apart from the screen? \"nothing\" when it is the same object.\n" if two else
               "differs: in a few words, how does the object differ from the real object described above in shape, proportions and parts, apart from the screen? "
               "\"nothing\" when it matches.\n")
            + f"object_ok: is the main subject clearly a {nm}?\n"
            f"true_form: does it have the form and construction of the real object{', as in picture 1 and' if two else ', as in'} the description, with every must-have "
            "feature? False for a different kind of object, another shape or other proportions, a part that is missing, added, deformed or built differently "
            "(for example an outside thread where the real one has none). What you wrote under differs decides this: anything more than a small detail means false.\n"
            "missing: the must-have features that are missing or wrong, a few words, or empty.\n"
            "lcd_visible: is a small digital screen clearly visible?\n"
            "lcd_on_object: is the screen part of the object itself (not a phone, tablet or separate gadget next to it)?\n"
            "rgb_screen: is the screen a full-color RGB pixel display, like a tiny smartphone screen, with more than one color on it?"
            " Answer false for a seven-segment or other segment display, a character or dot-matrix LCD, a one-color backlit screen or e-paper.\n"
            f"place_ok: does the screen sit {s.get('where')}, flush in a rigid part, the way a manufacturer would build it? False when it floats, "
            "looks glued on like a sticker, sits on a soft or flexible part, or is somewhere else on the object.\n"
            f"clear_ok: are {clear} free and unchanged? False when the screen covers, replaces or blocks a working surface.\n"
            f"size_ok: is the screen small and believable for this object ({s.get('size') or 'small'})? False when it dominates the object or is too small to read.\n"
            f"text_ok: can you read \"{s.get('shows')}\" or nearly that on the screen? False for garbled or different text.\n"
            + (f"as_good: is picture 2 at least as well made as picture 1: as real, as clean, proportions as true? False when the object in picture 2 "
               "looks cheaper, deformed or less real than the original.\n" if two else
               "as_good: does it look as real and as well made as a manufacturer's photo of the plain object would? False when it looks cheap, deformed or fake.\n")
            + "better: does the picture show the claim, so a buyer would pick this over the plain one"
            + (" and over the display versions that exist" if s.get("existing") else "") + "?\n"
            "clean: no people, no hands, no watermark, no garbled duplicate objects, no big random text?\n"
            "score: 1 to 10. Be a hard judge. 9-10: every answer above is true and it could pass for a manufacturer's photo of a real product. "
            "7-8: all true but for one small flaw. 5-6: one of true_form, place_ok, clear_ok, size_ok, as_good is false. 1-4: several are false, or it is not the object.\n"
            "problem: the main problem in a few words, or empty.\n"
            "fix: one sentence for the artist: what to change in the next drawing so it passes (the object's description, the screen's place or size, "
            "the text). Empty when nothing needs to change.\n"
            + ideajudge.line_brief() + _house())
    side = int(cfg()["qa"].get("jpeg_side", 640))
    ims = ([llm.img_b64(ref, side)] if two else []) + [llm.img_b64(pil, side)]
    r = llm.chat_json(model, SYSTEM, user, GSCHEMA, temperature=0.1, images=ims, kind="qa", task=f"Design review: {nm}", live=live, max_tokens=800)
    bad = [w for k, w in HARD if not r.get(k)]
    r["raw"] = int(r["score"])
    base = [w for k, w in (("object_ok", "not clearly the object"), ("lcd_visible", "no screen to be seen"), ("lcd_on_object", "the screen is not part of the object"))
            if not r.get(k)]
    if not r.get("rgb_screen") and bool(cfg()["qa"].get("require_rgb", True)):
        base.append("the screen is not a full-color display")
    bad = base + bad                                       # what fails the picture also caps its score: no 9 of 10 that did not pass
    cap = 10 if not bad else 6 if len(bad) == 1 else 4
    if not bad and not (r.get("text_ok") and r.get("better")):
        cap = 8
    r["score"] = max(1, min(int(r["score"]), cap))
    if bad and not str(r.get("problem") or "").strip():
        r["problem"] = bad[0]
    if bad and not str(r.get("fix") or "").strip():
        r["fix"] = "Fix this: " + "; ".join(bad) + (f" (missing: {r['missing']})" if str(r.get("missing") or "").strip() else "")
    r["review"] = 1; r["ref"] = bool(two)
    return r


RSCHEMA = {"type": "object", "properties": {"sees": {"type": "string"}, "ok": B, "problem": {"type": "string"}}, "required": ["sees", "ok", "problem"]}


def ask_ref(it, spec, pil):
    return ref_check(it, spec, pil, judge_model(), live={"id": it["id"], "name": it["name"], "rank": it["rank"], "img": f"/ref/{int(it['id'])}.webp"})


def ref_check(it, spec, pil, model=None, live=None):
    """Is the original a true picture of the plain object? Everything is compared with it, so a wrong one is drawn again."""
    s = spec or {}
    user = (f"The picture should show an ordinary {it['name']} as it is sold in stores today, with no screen and no electronics.\n"
            f"The real object: {s.get('real')}\nIt must have: {'; '.join(s.get('must') or []) or 'the usual parts'}.\n"
            "Ignore the background and the camera angle. Small printed labels and markings on it may be garbled: that is a limit of the image model, do not count it.\n"
            "sees: what the main subject of the picture is, a few words.\n"
            f"ok: is it clearly that object, whole, in its real form and proportions, with the must-have features, and without a screen? "
            "False for another kind of object, a deformed or wrong one, or one with a display.\n"
            "problem: what is wrong, a few words, or empty.")
    return llm.chat_json(model, SYSTEM, user, RSCHEMA, temperature=0.1, images=[llm.img_b64(pil, int(cfg()["qa"].get("jpeg_side", 640)))],
                         kind="qa", task=f"Checking the original: {it['name']}", live=live, max_tokens=300)


PSCHEMA = {"type": "object", "properties": {"notes": {"type": "string"}, "best": {"type": "integer", "minimum": 1, "maximum": 6}, "why": {"type": "string"}},
           "required": ["notes", "best", "why"]}


def pick(it, spec, cands, ref=None, model=None, live=None):
    """Side by side: which candidate is the best product picture? cands: PIL images in order. Returns (index from 0, why) or (None, "")."""
    s = spec or {}; n = len(cands)
    if n < 2:
        return None, ""
    first = 2 if ref is not None else 1
    user = ((f"Picture 1 is the original: an ordinary {it['name']} as it is sold today. Pictures {first} to {first + n - 1} are candidates 1 to {n}: " if ref is not None else
             f"The pictures are candidates 1 to {n}: ")
            + f"the same object with one small full-color screen built {s.get('where')}, showing \"{s.get('shows')}\".\n"
            f"The real object: {s.get('real')}\nSurfaces that stay free: {s.get('clear')}.\n"
            "Ignore the background and the camera angle.\n"
            "notes: one short remark per candidate: how true its form is to the real object and how well the screen is built in.\n"
            f"best: the number of the candidate (1 to {n}) a manufacturer would put in its catalog: first the truest form of the real object, "
            "then the best built-in, readable screen, then the cleanest picture.\n"
            "why: the reason in one plain sentence, at most 16 words, no score in it.")
    side = int(cfg()["qa"].get("jpeg_side", 640))
    ims = ([llm.img_b64(ref, side)] if ref is not None else []) + [llm.img_b64(c, side) for c in cands]
    r = llm.chat_json(model, SYSTEM, user, PSCHEMA, temperature=0.1, images=ims, kind="qa", task=f"Side by side: {it['name']}", live=live, max_tokens=400)
    b = int(r.get("best") or 0)
    return (b - 1, ideajudge.clean_line(r.get("why"), 160)) if 1 <= b <= n else (None, "")


def judge_model():
    """The judge is Qwen 4. The name goes on every verdict (event field m)."""
    return qwen.alias()


def ask(it, spec, pil, model=None, live=None):
    if spec and spec.get("g"):
        ref = None
        try:
            rp = images.ref_path(it["id"])
            if os.path.exists(rp):
                with Image.open(rp) as im0:
                    ref = im0.convert("RGB")
        except Exception:
            ref = None
        return review_ask(it, spec, pil, ref, model, live)
    obj = (spec or {}).get("object") or it["name"]
    user = (f"The image should show: a {it['name']} ({obj}) with a small full-color screen built into it"
            f"{' ' + spec['where'] if spec and spec.get('where') else ''}.\n"
            f"object_ok: is the main subject clearly a {it['name']}?\n"
            "lcd_visible: is a small digital screen or display clearly visible?\n"
            "lcd_on_object: is the screen part of the object itself (not a phone, tablet or separate gadget next to it)?\n"
            "rgb_screen: is the screen a full-color RGB pixel display, like a tiny smartphone or TV screen, showing several colors"
            " or color graphics? Answer false for a seven-segment or other segment display, a character or dot-matrix LCD,"
            " a one-color backlit screen (all blue, green, amber or gray-green with dark or light characters), or e-paper.\n"
            "clean: no people, no hands, no watermark, no garbled duplicate objects, no big random text?\n"
            "score: 1 to 10, how good is this as a product concept photo of that object with a built-in full-color screen? Be a hard judge: "
            "9-10 only if it looks like a real product photo, clearly that object, the screen clearly built in, nothing off. 7-8: good with a flaw. "
            "5-6: something is clearly wrong. 1-4: unusable.\n"
            "problem: a few words on the main problem, or empty.\n"
            + ideajudge.line_brief() + _house())
    return llm.chat_json(model, SYSTEM, user, SCHEMA, temperature=0.1, images=[llm.img_b64(pil, int(cfg()["qa"].get("jpeg_side", 640)))],
                         kind="qa", task=f"Judging the render: {it['name']}", live=live, max_tokens=600)


def _house():
    """What the host has said about pictures on the stream so far (forge/host.py): the judge takes it into account."""
    try:
        from . import host
        n = host.notes("picture")
        return ("\nThe producer's standing notes about pictures; a picture that goes against them scores lower: " + " ".join(f"({k + 1}) {x}" for k, x in enumerate(n))) if n else ""
    except Exception:
        return ""


def run(limit=None, prefer=None, until=None, only=None):
    """prefer: attempt files to judge first (interleaved runs judge what was just drawn, then the backlog by rank)."""
    qc = cfg()["qa"]
    if not qc["enabled"]:
        log("qa: disabled"); return 0
    items = {str(it["id"]): it for it in build.items()}
    sp = jload(out("specs.json"), {}) or {}
    st = images.prepare()
    max_att = int(qc["max_attempts"]); minsc = int(qc["min_score"]); rgb = bool(qc.get("require_rgb", True))
    try:                                                   # the bar moves toward what the host accepts and sends back (forge/host.py)
        from . import host
        minsc = host.threshold(minsc)
    except Exception:
        pass
    todo = [(k, a) for k, e in st.items() if isinstance(e, dict) for a in images.live(e) if a.get("qa") is None and a.get("qa_errs", 0) < 3]
    if only is not None:
        todo = [ka for ka in todo if ka[0] == str(only)]
    pf = set(prefer or [])
    todo.sort(key=lambda ka: (ka[1]["file"] not in pf, items[ka[0]]["rank"] if ka[0] in items else 10 ** 9))
    if limit:
        todo = todo[:limit]
    log(f"qa: {len(todo)} attempts to check")
    event("stage", s="qa", todo=len(todo))
    if not todo:
        return 0
    if not qwen.ready():
        log(f"qa: Qwen 4 is not set up yet (missing {qwen.missing()}); judging waits"); return 0
    jm = judge_model()
    n = fails = 0
    try:
        for k, a in todo:
            if until and a["file"] not in pf and time.time() > until:
                break
            it = items.get(k)
            if it is None:
                continue
            tq = time.time()
            try:
                with Image.open(out("img", "att", a["file"])) as im:
                    r = ask(it, sp.get(k), im.convert("RGB"), jm,
                            live={"id": it["id"], "name": it["name"], "rank": it["rank"], "img": "/att/" + a["file"], "n": n + 1, "of": len(todo)})
                r["scale"] = 10
                ok = bool(r["object_ok"] and r["lcd_visible"] and r["lcd_on_object"] and (r["rgb_screen"] or not rgb) and int(r["score"]) >= minsc)
                sc = int(r["score"]) + 2 * bool(r["object_ok"]) + 2 * bool(r["lcd_visible"]) + 2 * bool(r["rgb_screen"]) + bool(r["lcd_on_object"]) + bool(r["clean"])
                if r.get("review"):                        # the design review: every hard answer has to be true as well
                    ok = ok and all(bool(r.get(k)) for k, _ in HARD)
                    sc += 2 * sum(bool(r.get(k)) for k, _ in HARD) + bool(r.get("text_ok")) + bool(r.get("better"))
            except Exception as e:
                a["qa_errs"] = a.get("qa_errs", 0) + 1
                log(f"  qa {k}/{a['a']} error: {e}"); continue
            r["line"] = ideajudge.clean_line(r.get("line"), 200)
            a.update(qa=r, score=sc, **{"pass": ok})
            thermal.gate(time.time() - tq)
            event("qa", id=it["id"], rank=it["rank"], name=it["name"], file=a["file"], ok=ok, rgb=bool(r["rgb_screen"]),
                  score=int(r["score"]), problem=str(r.get("problem") or "")[:80], n=n + 1, of=len(todo), m=jm)
            e = st[k]
            if ok or len(images.live(e)) >= images.budget(e, max_att):
                images.finalize(st, int(k))
            fails += not ok; n += 1
            if n % 50 == 0:
                images.save_state(st); log(f"  qa {n}/{len(todo)}  fail rate {fails / n:.0%}")
                from . import site
                site.maybe_refresh()
    finally:
        images.save_state(st)
    log(f"qa: checked {n}, failed {fails}")
    return n
