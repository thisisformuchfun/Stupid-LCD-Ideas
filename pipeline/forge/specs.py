"""Stage: specs. Every item gets a render spec: object, where, shows, setting.
New ideas bring theirs. The old 2,052 get one from the LLM (the hand list for 101-200 is used as-is).
Then prompts are built from spec + a screen style picked per item and attempt. Every style is a full-color RGB pixel display."""
from .util import cfg, log, out, data, jload, jsave, ascii_clean, stable_int
from . import llm, build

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


def run(limit=None):
    items = build.items()
    specs = jload(out("specs.json"), {}) or {}
    for k, v in hand_specs().items():
        specs.setdefault(k, v)
    todo = [it for it in sorted(items, key=lambda x: x["rank"]) if str(it["id"]) not in specs]
    if limit:
        todo = todo[:limit]
    log(f"specs: {len(specs)} have specs, {len(todo)} to write")
    if not todo:
        jsave(out("specs.json"), specs); return
    oc = cfg()["ollama"]
    if llm.ping() is None:
        raise SystemExit("Ollama is not running at " + oc["url"])
    B = 20
    for b in range(0, len(todo), B):
        chunk = todo[b:b + B]
        user = "Items:\n" + "\n".join(f"{it['id']} | {it['name']} | screen shows: {it['concept']} | seen in: {it['room']}" for it in chunk)
        try:
            res = llm.chat_json(oc["idea_model"], SYSTEM, user, SCHEMA, temperature=0.5)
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
    llm.unload(oc["idea_model"])


def style(it, attempt=0):
    styles = cfg()["images"]["lcd_styles"]
    return styles[(stable_int(it["id"], 997) + attempt) % len(styles)]


def prompt(it, spec, attempt=0):
    st = style(it, attempt)
    s = spec or {"object": it["name"].lower(), "where": "on the front", "shows": it["name"].upper()[:12], "setting": "on a clean white studio background"}
    return (f"Professional product photograph of {s['object']}. Built {s['where']} is a small {st}. "
            f"The screen glows sharp and colorful like a modern phone screen and clearly shows \"{s['shows']}\" in large clean type. "
            f"The object is the {it['name'].lower()}, shown whole and centered, three-quarter view, "
            f"{s['setting']}. Realistic materials, soft studio lighting, sharp focus, high detail, no people, no extra text.")
