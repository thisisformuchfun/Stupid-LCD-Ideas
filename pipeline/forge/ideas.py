"""Stage: ideas. Extend the hand-made 2,052 ideas to cfg.ideas.target_total with a local LLM.
New ideas also carry their render spec (object / where / shows / setting) so the specs stage only has to cover the old ones."""
import difflib, random, re
from collections import defaultdict
from .util import cfg, log, out, data, jload, jl_read, jl_append, ascii_clean, norm_name
from . import llm

ENVS = ["dry", "body", "cold", "wet", "food", "out", "hot"]

# Places, people and moments used to push the model into corners it would not reach on its own.
THEMES = """hospital ward|dentist office|vet clinic|school classroom|college dorm|daycare|nursing home|church or temple|funeral home|wedding
hotel room|airport gate|airplane cabin|train station|bus stop|cruise ship|campground|ski lodge|beach|public pool|marina|fishing trip
farm barn|horse stable|vineyard|beekeeping|greenhouse|orchard|ranch|chicken coop|dairy|food truck|bakery|butcher shop|coffee shop
bar and nightclub|casino floor|bowling alley|movie theater|stadium seats|gym locker room|yoga studio|boxing gym|golf course|tennis court
skate park|climbing gym|bike shop|auto body shop|gas station|car wash|parking garage|toll road|construction site|lumber yard|plumber van
electrician truck|roofer|painter|welder shop|machine shop|warehouse dock|grocery store aisle|checkout lane|pharmacy|hardware store
laundromat|dry cleaner|tailor|barber shop|nail salon|tattoo studio|pawn shop|thrift store|flea market|garage sale|post office|library
museum|art studio|pottery studio|music practice room|recording studio|theater backstage|magic show|circus|zoo|aquarium|science lab
courtroom|police front desk|fire station|city park|playground|dog park|community garden|cemetery|voting booth|DMV line|office cubicle
conference room|break room|server room closet|call center|newsroom|film set|photo studio|print shop|bookbindery|sewing room|knitting circle
first apartment|baby nursery|teen bedroom|home office|attic|basement|crawl space|shed|mudroom|pantry|wine cellar|walk-in closet|porch
backyard grill|fire pit|tree house|pool deck|hot tub|garden pond|chicken run|rv camper|tiny house|houseboat|cabin in the woods|desert road trip
arctic winter|hurricane season|tornado shelter|power outage|moving day|first day of school|graduation|retirement party|birthday party|Halloween
Thanksgiving dinner|Christmas morning|Lunar New Year|Diwali|Ramadan iftar|Passover seder|Fourth of July|Super Bowl party|tailgate|prom night
camping with kids|new parents at 3am|college finals week|tax season|spring cleaning|back to school|summer camp|road trip with dogs|marathon day
medieval reenactment|cosplay convention|board game night|poker night|escape room|haunted house|renaissance faire|county fair|rodeo|car show
""".replace("\n", "|").split("|")
THEMES = [t.strip() for t in THEMES if t.strip()]

BANNED = re.compile(r"\b(phone|smartphone|laptop|tablet|computer|tv|television|monitor|lamp|light bulb|bulb|charger|battery|batteries|electric|electronic|"
                    r"speaker|headphone|earbud|remote|thermostat|router|camera|drone|robot|microwave|toaster|blender|kettle|fridge|refrigerator|oven|"
                    r"dishwasher|washing machine|clothes dryer|vacuum cleaner|space heater|ceiling fan|box fan|led|smart|digital|app|bluetooth|wifi|usb|sensor|alarm|clock|watch|scale|meter|gauge|"
                    r"radio|printer|keyboard|computer mouse|console|game controller|e-?reader|vape|e-?bike|electric scooter|power tool|power drill|chainsaw|hair ?dryer|curling iron|"
                    r"straightener|shaver|toothbrush \(electric\))\b", re.I)

SYSTEM = """You invent product ideas for a catalog called "Add an LCD".
Rule: take an ordinary physical object that has NO power and NO electronics today (it is passive: wood, metal, plastic, cloth, paper, glass, ceramic, food, nature) and add one small built-in LCD that shows something genuinely useful or funny. The famous example is a smart toilet plunger whose handle LCD counts plunges and shows pressure.
Never pick an object that already has a battery, plug, screen, motor, sensor or chip. Never pick a gauge, meter, clock, watch, scale or alarm (those already show information).
Write plain ASCII. Be concrete. Names are short noun phrases (1 to 5 words, Capitalized like "Dish sponge"), no brand names, no word "smart".
concept = what the screen shows, max 110 characters, starts with a verb or a noun, no period at the end.
room = where people see it (2 to 4 words).
Scores are integers 1 to 9, judged honestly and harshly, using the whole range:
U useful in daily life, W wow factor, F feasibility to build cheaply, M market size, A smart-plunger factor (absurd but you get it), S safety impact, R recurring revenue potential, N novelty (9 = nobody has done this).
freq: H many times a day, D daily, W weekly or less. size: S pocket, M handheld, L large. env: dry, body (worn on skin), cold, wet, food (food contact), out (outdoor UV), hot (high heat).
Render fields for an image model: object = a visual description of the physical object (materials, color, shape, 6 to 16 words); where = where the LCD sits on it (3 to 8 words, e.g. "set into the wooden handle"); shows = the exact short text on the screen (max 14 characters, e.g. "PLUNGE 12" or "3 DAYS"); setting = a simple realistic background (3 to 8 words)."""


def schema(cats):
    item = {"type": "object", "properties": {
        "name": {"type": "string"}, "concept": {"type": "string"}, "cat": {"type": "string", "enum": cats}, "room": {"type": "string"},
        "freq": {"type": "string", "enum": ["H", "D", "W"]}, "size": {"type": "string", "enum": ["S", "M", "L"]}, "env": {"type": "string", "enum": ENVS},
        **{k: {"type": "integer", "minimum": 1, "maximum": 9} for k in "UWFMASRN"},
        "object": {"type": "string"}, "where": {"type": "string"}, "shows": {"type": "string"}, "setting": {"type": "string"}},
        "required": ["name", "concept", "cat", "room", "freq", "size", "env", "U", "W", "F", "M", "A", "S", "R", "N", "object", "where", "shows", "setting"]}
    return {"type": "object", "properties": {"ideas": {"type": "array", "items": item}}, "required": ["ideas"]}


_SEED = {"k": None, "v": None}


def seed_items():
    """The 10,000 hand-written ideas, with the Dec 5 rewrite laid over them (data/ideas_v4.jsonl: one line per idea, id, name,
    concept; an idea not in the file yet keeps its original text). ideas.rewrite: false in config.yaml gives the original list."""
    import os, json, copy
    p0, p1 = data("seed_items.json"), data("ideas_v4.jsonl")
    on = bool(cfg()["ideas"].get("rewrite", True)) and os.path.exists(p1)
    key = (os.path.getmtime(p0), os.path.getmtime(p1) if on else 0)
    if _SEED["k"] != key:
        items = jload(p0)
        if on:
            by = {int(x["id"]): x for x in items}
            with open(p1, encoding="utf-8") as f:
                for ln in f:
                    ln = ln.strip()
                    if not ln:
                        continue
                    try:
                        r = json.loads(ln); x = by.get(int(r["id"]))
                    except (ValueError, KeyError, TypeError):
                        continue
                    if not x or not r.get("concept"):
                        continue
                    if r.get("name") and norm_name(r["name"]) != norm_name(x["name"]):
                        x["was"] = x["name"]; x["name"] = ascii_clean(r["name"]); x["renamed"] = True
                    x["concept"] = ascii_clean(r["concept"]); x["rw"] = True
                    for k in "UWFMASRN":
                        if isinstance(r.get(k), int) and 1 <= r[k] <= 9:
                            x[k] = r[k]
        _SEED["k"], _SEED["v"] = key, items
    return copy.deepcopy(_SEED["v"])


class Deduper:
    def __init__(self, items, ratio):
        self.ratio = ratio
        self.exact = set()
        self.concepts = set()                              # screen jobs already on the list (ideajudge: no two ideas with the same one)
        self.bycat = defaultdict(list)
        for it in items:
            self.add(it)

    def add(self, it):
        n = norm_name(it["name"]); self.exact.add(n); self.bycat[it["cat"]].append(n)
        if it.get("concept"):
            self.concepts.add(norm_name(it["concept"]))

    def dupe(self, it):
        n = norm_name(it["name"])
        if not n or n in self.exact:
            return True
        sm = difflib.SequenceMatcher(None, n, "")
        for m in self.bycat[it["cat"]]:
            sm.set_seq2(m)
            if sm.real_quick_ratio() >= self.ratio and sm.quick_ratio() >= self.ratio and sm.ratio() >= self.ratio:
                return True
        return False


def clean_idea(x, cats):
    try:
        it = {k: ascii_clean(x[k]) for k in ["name", "concept", "cat", "room", "object", "where", "shows", "setting"]}
        for k in "UWFMASRN":
            it[k] = int(min(9, max(1, int(x[k]))))
        it["freq"] = x["freq"] if x["freq"] in ("H", "D", "W") else "D"
        it["size"] = x["size"] if x["size"] in ("S", "M", "L") else "M"
        it["env"] = x["env"] if x["env"] in ENVS else "dry"
    except Exception:
        return None, "bad fields"
    it["name"] = re.sub(r"^(smart|digital|lcd)\s+", "", it["name"], flags=re.I).strip(" .")
    it["name"] = it["name"][:1].upper() + it["name"][1:]
    it["concept"] = it["concept"].rstrip(".")[:140]
    it["shows"] = it["shows"].upper()[:16]
    if it["cat"] not in cats:
        return None, "bad category"
    if not (2 <= len(it["name"]) <= 48) or len(it["name"].split()) > 6:
        return None, "name length"
    if len(it["concept"]) < 12:
        return None, "concept short"
    if BANNED.search(it["name"]):
        return None, "powered object"
    return it, None


def run(limit=None):
    c = cfg()["ideas"]; oc = cfg().get("ollama") or {"url": "(retired)", "idea_model": None}
    seed = seed_items()
    cats = sorted({i["cat"] for i in seed})
    newp = out("ideas", "new.jsonl")
    new = jl_read(newp)
    target = c["target_total"]
    need = target - len(seed) - len(new)
    if limit:
        need = min(need, limit)
    log(f"ideas: {len(seed)} seed + {len(new)} new so far, target {target}, need {max(0, need)}")
    if need <= 0:
        return
    if not c.get("llm_fill", False):
        log(f"ideas: llm_fill is off; using the {len(seed)} hand-written ideas"); return
    if llm.ping() is None:
        raise SystemExit("Ollama is not running at " + oc["url"] + " (start it, or run with --dry-run)")
    dd = Deduper(seed + new, c["fuzzy_dupe_ratio"])
    names_by_cat = defaultdict(list)
    for it in seed + new:
        names_by_cat[it["cat"]].append(it["name"])
    count_by_cat = defaultdict(int)
    for it in seed + new:
        count_by_cat[it["cat"]] += 1
    rng = random.Random(len(new) + 17)
    sch = schema(cats)
    made, calls, rej = 0, 0, defaultdict(int)
    crazy_share = sum(1 for i in seed if i["batch"] == "crazy") / len(seed)
    while made < need:
        # least-filled categories get picked first so the catalog stays balanced
        cat = min(rng.sample(cats, 6), key=lambda k: count_by_cat[k])
        theme = rng.choice(THEMES)
        crazy = rng.random() < crazy_share
        avoid = rng.sample(names_by_cat[cat], min(60, len(names_by_cat[cat])))
        n = min(c["batch_size"], need - made + 3)
        user = (f"Category: {cat}\nPush your thinking toward this place or moment: {theme}\n"
                + ("Make these WILD: absurd, surprising, still a real object people could see. " if crazy else "Make these practical everyday objects that millions of people touch. ")
                + f"\nAlready in the catalog, do NOT repeat or rename these: {'; '.join(avoid)}\n"
                + f"Write {n} new ideas. Every one must be a different object. cat must be \"{cat}\" unless one clearly fits another listed category better.")
        calls += 1
        try:
            res = llm.chat_json(oc["idea_model"], SYSTEM, user, sch, temperature=c["temperature"])
        except Exception as e:
            log(f"  call {calls} failed: {e}"); continue
        got = 0
        for x in res.get("ideas", []):
            it, why = clean_idea(x, cats)
            if not it:
                rej[why] += 1; continue
            if dd.dupe(it):
                rej["duplicate"] += 1; continue
            it["batch"] = "crazy" if crazy else "original"
            it["theme"] = theme
            it["raw"] = {k: it[k] for k in "UWFMASRN"}
            dd.add(it); names_by_cat[it["cat"]].append(it["name"]); count_by_cat[it["cat"]] += 1
            jl_append(newp, it); got += 1; made += 1
            if made >= need:
                break
        log(f"  call {calls}: +{got} ({cat} / {theme}{' / crazy' if crazy else ''}) total new {len(new) + made}/{target - len(seed)}  rejected {dict(rej)}")
    llm.unload(oc["idea_model"])
