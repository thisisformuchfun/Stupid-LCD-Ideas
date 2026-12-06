"""Stage: specs. Every item gets a render spec: object, where, shows, setting.
New ideas bring theirs. The rest get one from Qwen 4 just before they are drawn (rotation.py asks for the next batch's
specs at the start of each render cycle), twenty to a call; the hand list for 101-200 is used as-is.
Then prompts are built from spec + a screen style picked per item and attempt. Every style is a full-color RGB pixel display."""
from .util import cfg, log, out, data, jload, jsave, ascii_clean, stable_int
from . import llm, build, qwen

SYSTEM = """You write render specs for an image model. Each item is an ordinary unpowered object that now has one small built-in full-color screen (an RGB pixel display, like a tiny phone screen).
For each item return:
object = what the physical object looks like (materials, color, shape), 6 to 16 words, no brand names
where = where the LCD sits on the object, 3 to 8 words (e.g. "set into the wooden handle", "on the lid")
shows = the exact short text on the screen, max 14 characters, uppercase (e.g. "PLUNGE 12", "3 DAYS", "TEMP OK")
setting = a simple realistic background, 3 to 8 words (e.g. "on a bathroom tile floor")
Plain ASCII only. The screen must be small and believable, like a real product."""

SCHEMA = {"type": "object", "properties": {"specs": {"type": "array", "items": {"type": "object", "properties": {
    "id": {"type": "integer"}, "object": {"type": "string"}, "where": {"type": "string"}, "shows": {"type": "string"}, "setting": {"type": "string"}},
    "required": ["id", "object", "where", "shows", "setting"]}}}, "required": ["specs"]}


def _house():
    """What the producer has asked for on the stream so far (forge/host.py), as standing notes for the brief."""
    try:
        from . import host
        n = host.notes("picture")
        return ("\nThe producer's standing notes, follow them: " + " ".join(f"({k + 1}) {x}" for k, x in enumerate(n))) if n else ""
    except Exception:
        return ""


def hand_specs():
    sp = {}
    try:
        for ln in open(data("place200.txt"), encoding="utf-8"):
            p = ln.strip().split("|")
            if len(p) >= 4 and p[0].isdigit():
                sp[p[0]] = {"object": p[1], "where": p[2], "shows": p[3].upper()[:16], "setting": "on a clean white studio background"}
    except FileNotFoundError:
        pass
    return sp


def run(limit=None, only=None):
    """only: this id, also while it waits for its live build (showcase.py)."""
    items = build.items()
    specs = jload(out("specs.json"), {}) or {}
    named = {str(it["id"]) for it in items if it.get("renamed")}
    for k, v in hand_specs().items():
        if k not in named:                                 # the hand list describes the old object
            specs.setdefault(k, v)
    todo = [it for it in sorted(items, key=lambda x: x["rank"]) if str(it["id"]) not in specs]
    from . import ideajudge
    ok = ideajudge.cleared()                               # no brief before the idea has had its hearing
    if only is not None:
        todo = [it for it in todo if int(it["id"]) == int(only)]
    elif ok is not None:
        todo = [it for it in todo if int(it["id"]) in ok]
    if limit:
        todo = todo[:limit]
    log(f"specs: {len(specs)} have specs, {len(todo)} to write")
    if not todo:
        jsave(out("specs.json"), specs); return
    if not qwen.ready():
        log(f"specs: Qwen 4 is not set up yet (missing {qwen.missing()})"); return
    B = 20
    for b in range(0, len(todo), B):
        chunk = todo[b:b + B]
        user = "Items:\n" + "\n".join(f"{it['id']} | {it['name']} | screen shows: {it['concept']} | seen in: {it['room']}" for it in chunk)
        try:
            res = llm.chat_json(None, SYSTEM + _house(), user, SCHEMA, temperature=0.5, kind="spec", max_tokens=2600,
                                task=f"Writing render briefs {b + 1}-{b + len(chunk)} of {len(todo)}",
                                live={"id": chunk[0]["id"], "name": chunk[0]["name"], "rank": chunk[0]["rank"]})
        except Exception as e:
            log(f"  specs batch failed: {e}"); continue
        ids = {it["id"] for it in chunk}
        got = 0
        for s in res.get("specs", []):
            if s.get("id") in ids and s.get("object"):
                specs[str(s["id"])] = {k: ascii_clean(s[k]) for k in ["object", "where", "shows", "setting"]}
                specs[str(s["id"])]["shows"] = specs[str(s["id"])]["shows"].upper()[:16]
                got += 1
        jsave(out("specs.json"), specs)
        log(f"  specs {b + len(chunk)}/{len(todo)} (+{got})")


REDO = SYSTEM + """
These items were drawn and every picture of them failed the judge. Each comes with its last spec and what the judge said about
the pictures. Write a new spec that fixes that: usually a plainer object description, a clearer spot for the screen, simpler text
on it, a plainer background."""


def rebrief(items, st, note=""):
    """New render briefs for items starting another round of renders (images.py), written with the judge's complaints about
    the last round. The old brief stays as "base", so build.run does not put it back."""
    from .images import live
    specs = jload(out("specs.json"), {}) or {}
    todo = []
    for it in items:
        e = st.get(str(it["id"])) or {}
        old = specs.get(str(it["id"]))
        if not old:
            continue
        probs = []
        for a in reversed(live(e)):
            q = a.get("qa") or {}
            p = (str(q.get("fix") or "").strip() or str(q.get("problem") or "").strip())
            if p and p not in probs:
                probs.append(p)
        why = "; ".join(probs[:3])[:400] or "low score"
        if note:
            why += ". The producer looked at them and said: " + ascii_clean(note)[:200]
        todo.append((it, old, why))
    if not todo or not qwen.ready():
        return 0
    got = 0
    gr = [t for t in todo if t[1].get("g")]
    if gr:
        got += _reground(gr)
        todo = [t for t in todo if not t[1].get("g")]
        specs = jload(out("specs.json"), {}) or {}
    for b in range(0, len(todo), 20):
        chunk = todo[b:b + 20]
        user = "Items:\n" + "\n".join(f"{it['id']} | {it['name']} | screen shows: {it['concept']} | last spec: object={o['object']}; where={o['where']}; "
                                       f"shows={o['shows']}; setting={o['setting']} | the judge said: {why}" for it, o, why in chunk)
        try:
            res = llm.chat_json(None, REDO + _house(), user, SCHEMA, temperature=0.7, kind="spec", max_tokens=2600,
                                task=f"Rewriting render briefs for another round: {len(chunk)} items",
                                live={"id": chunk[0][0]["id"], "name": chunk[0][0]["name"], "rank": chunk[0][0]["rank"]})
        except Exception as e:
            log(f"  rebrief failed: {e}"); continue
        olds = {it["id"]: o for it, o, _ in chunk}
        for s in res.get("specs", []):
            o = olds.get(s.get("id"))
            if o is not None and s.get("object"):
                n = {k: ascii_clean(s[k]) for k in ["object", "where", "shows", "setting"]}
                n["shows"] = n["shows"].upper()[:16]
                n["redo"] = int(o.get("redo") or 0) + 1
                n["base"] = o.get("base") or {k: o[k] for k in ["object", "where", "shows", "setting"]}
                specs[str(s["id"])] = n; got += 1
        jsave(out("specs.json"), specs)
    log(f"specs: {got} briefs rewritten for another round of renders")
    return got


GROUND = """You are an industrial designer preparing a render brief for an image model. The product is an ordinary object that people
already know, with one small built-in full-color screen added. The picture only works when the object is the true, familiar one
and the screen sits where a real product team would put it. Think about the real object first, then answer:
real = the standard version of this object as it is sold in stores today, with no screen: its shape, its parts, materials and usual colors, 20 to 40 words. The common one, not a designer variant.
must = 3 to 5 short visual features without which nobody would recognize the object, each 2 to 6 words. Shapes and parts, never printed text or labels.
clear = the working surfaces a screen must never cover or change (what touches food, skin, water or the work; grips, blades, openings, bristles, soft or flexible parts). A noun phrase starting with "the", 3 to 12 words.
exists = "none", "some" or "common": are versions of this object with a display or electronics already sold?
existing = when some or common: what those look like and what their display shows, one short sentence, at most 18 words. Otherwise empty.
better = one short sentence, at most 18 words: what this version does better than the plain object and than any display version that exists, in a way a photo can show.
object = what the image model draws: the real object from "real", 10 to 24 words, no brand names. Do not mention the screen here.
where = the rigid part that carries the screen and how it sits there, 4 to 12 words, starting with "flush in", "in", "on" or "into" (e.g. "flush in the flat top of the cap", "in the handle near the thumb"). A part the real object has. When no part can carry a screen, add a slim rigid housing that fits the design (a collar, a thicker handle end, a clip-on base) and say so.
size = how big the screen is next to the object, 3 to 8 words (e.g. "thumbnail sized, about 25 mm wide"). Small and believable.
shows = the exact short text on the screen, max 14 characters, uppercase.
ui = what the screen looks like besides the text, 6 to 14 words: a simple real product interface in full color, with at least two differently colored elements next to the text (e.g. "dark screen, white digits, green status bar, small orange warning icon"). Never one color only.
setting = a simple realistic background, 3 to 8 words: the place where this object is normally used or stands (a walker on a hallway floor, a tire cap on a car wheel), or a plain surface.
Plain ASCII only."""

GKEYS = ["real", "clear", "exists", "existing", "better", "object", "where", "size", "shows", "ui", "setting"]
GSCHEMA = {"type": "object", "properties": dict({k: {"type": "string"} for k in GKEYS}, must={"type": "array", "items": {"type": "string"}},
                                                exists={"type": "string", "enum": ["none", "some", "common"]}),
           "required": ["real", "must", "clear", "exists", "existing", "better", "object", "where", "size", "shows", "ui", "setting"]}

GREDO = """You are an industrial designer. A render brief of yours was drawn and the design review sent every picture back.
The facts about the real object do not change: its real form, its must-have features, the surfaces that stay clear, what already
exists. Write a new brief that fixes what the reviewer said: usually a plainer and truer object description, a better part
for the screen, a smaller screen, simpler text, a plainer background. Fields:
object = what the image model draws, 10 to 24 words, the real object, no brand names. Do not mention the screen here.
where = the rigid part that carries the screen and how it sits there, 4 to 12 words, starting with "flush in", "in", "on" or "into".
size = how big the screen is next to the object, 3 to 8 words.
shows = the exact short text on the screen, max 14 characters, uppercase.
ui = what the screen looks like besides the text, 6 to 14 words: a simple real product interface in full color, with at least two differently colored elements next to the text. Never one color only.
setting = a simple realistic background, 3 to 8 words.
Plain ASCII only."""
RKEYS = ["object", "where", "size", "shows", "ui", "setting"]
RSCHEMA = {"type": "object", "properties": {k: {"type": "string"} for k in RKEYS}, "required": RKEYS}


def _gclean(res, keys):
    n = {k: ascii_clean(str(res.get(k) or ""))[:300].strip() for k in keys}
    n["shows"] = n["shows"].upper()[:16]
    for k in ("where", "size", "ui", "setting", "clear"):
        if k in n:
            n[k] = n[k].rstrip(".")
    return n


def ground(it, force=False):
    """The line's brief (showcase.py), one item per call: Qwen 4 first describes the real object as it is sold today and what
    already exists with a display, then puts the screen on a part that can carry one. Returns the brief (None when it failed)."""
    specs = jload(out("specs.json"), {}) or {}
    k = str(it["id"]); old = specs.get(k)
    if old and old.get("g") and not force:
        return old
    if not qwen.ready():
        log(f"specs: Qwen 4 is not set up yet (missing {qwen.missing()})"); return old
    user = f"Item: {it['name']}\nWhat its screen is for: {it['concept']}\nCategory: {it.get('cat') or ''}"     # not the room: that is a catalog shelf, not a place
    try:
        res = llm.chat_json(None, GROUND + _house(), user, GSCHEMA, temperature=0.4, kind="spec", max_tokens=1100,
                            task=f"Describing the real {it['name']} and writing the brief",
                            live={"id": it["id"], "name": it["name"], "rank": it["rank"]})
    except Exception as e:
        log(f"  specs: reference brief failed: {str(e)[:160]}"); return old
    if not res.get("object") or not res.get("real"):
        return old
    n = _gclean(res, GKEYS)
    n["must"] = [ascii_clean(str(x))[:60].strip().rstrip(".") for x in (res.get("must") or []) if str(x).strip()][:5]
    n["exists"] = n["exists"] if n["exists"] in ("none", "some", "common") else "none"
    if n["exists"] == "none":
        n["existing"] = ""
    n["g"] = 1
    specs = jload(out("specs.json"), {}) or {}
    specs[k] = n; jsave(out("specs.json"), specs)
    log(f"specs: reference brief for {it['name']}: exists={n['exists']}, screen {n['where']}")
    return n


def _reground(todo):
    """Another round for briefs from ground(): the reference facts stay, the drawing brief is rewritten from the review."""
    got = 0
    for it, old, why in todo:
        user = (f"Item: {it['name']}\nWhat its screen is for: {it['concept']}\n"
                f"The real object: {old.get('real')}\nMust-have features: {'; '.join(old.get('must') or [])}\n"
                f"Surfaces that stay clear: {old.get('clear')}\n"
                + (f"Display versions that exist: {old.get('existing')}\n" if old.get("existing") else "")
                + f"What this one does better: {old.get('better')}\n"
                f"Last brief: object={old.get('object')}; where={old.get('where')}; size={old.get('size')}; shows={old.get('shows')}; "
                f"ui={old.get('ui')}; setting={old.get('setting')}\nThe design review said: {why}")
        try:
            res = llm.chat_json(None, GREDO + _house(), user, RSCHEMA, temperature=0.6, kind="spec", max_tokens=600,
                                task=f"Rewriting the brief from the design review: {it['name']}",
                                live={"id": it["id"], "name": it["name"], "rank": it["rank"]})
        except Exception as e:
            log(f"  rebrief failed: {e}"); continue
        if not res.get("object"):
            continue
        n = dict(old); n.update(_gclean(res, RKEYS))
        n["redo"] = int(old.get("redo") or 0) + 1
        n["base"] = old.get("base") or {k: old.get(k) for k in RKEYS}
        specs = jload(out("specs.json"), {}) or {}
        specs[str(it["id"])] = n; jsave(out("specs.json"), specs); got += 1
    return got


REAL_STYLES = ["small backlit full-color LCD screen, bright like a miniature smartphone display",       # backlit and bright: never an e-paper or
               "small backlit full-color IPS display behind flat glass with a thin black bezel",        # one-color look (Steve, Nov 29: RGB only)
               "small glowing full-color TFT screen set flush into the surface"]


def real_style(it, attempt=0):
    styles = cfg()["images"].get("lcd_styles_real") or REAL_STYLES
    return styles[(stable_int(it["id"], 997) + attempt) % len(styles)]


def _cap(s):
    s = str(s or "").strip()
    return s[:1].upper() + s[1:]


def _must(s):
    m = [str(x).strip() for x in (s.get("must") or []) if str(x).strip()]
    return (" Recognizable features: " + ", ".join(m[:-1]) + (" and " if len(m) > 1 else "") + m[-1] + ".") if m else ""


def ref_prompt(it, spec):
    """The original: the plain object as it is sold today, no screen. Every candidate is compared with this picture."""
    s = spec or {}
    return (f"Professional product photograph of an ordinary {it['name'].lower()}: {s.get('real') or s.get('object') or it['name'].lower()}.{_must(s)} "
            f"The plain, common version sold in stores today, with no screen and no electronics. "
            f"Shown whole and centered, three-quarter view, {s.get('setting') or 'on a clean white studio background'}. "
            "Realistic proportions and materials, soft studio lighting, sharp focus, high detail, no people, no text.")


def style(it, attempt=0):
    styles = cfg()["images"]["lcd_styles"]
    return styles[(stable_int(it["id"], 997) + attempt) % len(styles)]


def prompt(it, spec, attempt=0):
    if spec and spec.get("g"):                             # the line: the real object first, then one small screen on a part that can carry it
        s = spec; st = real_style(it, attempt)
        return (f"Professional product photograph of an ordinary {it['name'].lower()}: {s['object']}.{_must(s)} "
                f"It looks like the common {it['name'].lower()} sold in stores today, with one addition: a {st}, {s.get('size') or 'small'}, built {s['where']}. "
                + (f"{_cap(s['clear'])} stay free and unchanged. " if s.get("clear") else "")
                + f"The screen is switched on, in full color, and clearly shows \"{s['shows']}\" in large clean type" + (f". Its interface: {s['ui']}" if s.get("ui") else "") + ". "
                f"The object is shown whole and centered, three-quarter view, {s['setting']}. "
                "Realistic proportions and materials, soft studio lighting, sharp focus, high detail, no people, no extra text.")
    st = style(it, attempt)
    s = spec or {"object": it["name"].lower(), "where": "on the front", "shows": it["name"].upper()[:12], "setting": "on a clean white studio background"}
    return (f"Professional product photograph of {s['object']}. Built {s['where']} is a small {st}. "
            f"The screen glows sharp and colorful like a modern phone screen and clearly shows \"{s['shows']}\" in large clean type. "
            f"The object is the {it['name'].lower()}, shown whole and centered, three-quarter view, "
            f"{s['setting']}. Realistic materials, soft studio lighting, sharp focus, high detail, no people, no extra text.")
