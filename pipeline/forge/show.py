"""The show on top of the live view: what the booth says, what the side panel shows, and what plays when nothing is live.

Used by the dashboard server (forge/dash.py) for the broadcast view (/?broadcast=1) and /?show=1:
  facts(id)     one item's card for the side panel: rank, name, what the screen shows, the 8 hand scores, the money numbers
  vault()       things to show while the GPU has nothing new: finished meshes, CAD solids, failed renders (hall of shame),
                the top 10, and items for the price check. Only ids that have their files on disk.
  beat(q)       the spoken lines for one segment (a verdict in the arena, a mesh reveal, the CAD corner, ...): who says what.
                Every line is built here from the catalog and the verdict, never from text a browser sends.
Live work always goes first: the page only asks for vault segments while no fresh verdict, mesh or CAD model is waiting.

The two booth voices are named in config.yaml (show.announcer, show.analyst). Lines come from the phrase lists below;
which phrase is used depends on the item and the round, so the same item is not always called the same way.
"""
import hashlib, json, os, random, re, time
from .util import cfg, out, ROOT

DIM_NAMES = {"U": "Useful", "W": "Wow", "F": "Feasible", "M": "Market", "A": "Plunger factor", "S": "Safety", "R": "Recurring", "N": "Novelty"}
DIM_SAY = {"U": "usefulness", "W": "wow factor", "F": "feasibility", "M": "market size", "A": "smart plunger factor", "S": "safety", "R": "recurring revenue", "N": "novelty"}
SRC = {"reasoner": "CADReasoner 2B, from the 3D mesh", "mesh": "CAD-Coder 13B, from a render of the 3D mesh", "img": "CAD-Coder 13B, from the product render"}
SRC_SAY = {"reasoner": "cad reasoner, working from the three D mesh", "mesh": "cad coder, working from a render of the mesh", "img": "cad coder, working from the product render"}


def conf():
    return cfg().get("show") or {}


def _p(*parts):
    """A path under out/ for looking only (util.out also makes folders, which a request must never do)."""
    return os.path.join(ROOT, cfg().get("out_dir", "out"), *parts)


def booth_names():
    return str(conf().get("announcer") or "Vic Voltage"), str(conf().get("analyst") or "Penny Pixel")


# ---------------- numbers and names, the way a person says them ----------------
ONES = "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split()
TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()


def num(n):
    n = int(n)
    if n < 0:
        return "minus " + num(-n)
    if n < 20:
        return ONES[n]
    if n < 100:
        return TENS[n // 10] + ("" if n % 10 == 0 else " " + ONES[n % 10])
    if n < 1000:
        return ONES[n // 100] + " hundred" + ("" if n % 100 == 0 else " " + num(n % 100))
    if n < 1000000:
        return num(n // 1000) + " thousand" + ("" if n % 1000 == 0 else " " + num(n % 1000))
    return str(n)


def rank_say(n):
    """1507 -> fifteen oh seven, 7417 -> seventy four seventeen, 2000 -> two thousand, 168 -> one sixty eight."""
    n = int(n or 0)
    if n < 100 or n % 1000 == 0 or n >= 10000:
        return num(n)
    if n < 1000:
        return num(n) if n % 100 == 0 else ONES[n // 100] + " " + ("oh " + ONES[n % 100] if n % 100 < 10 else num(n % 100))
    hi, lo = divmod(n, 100)
    return num(hi) + " hundred" if lo == 0 else num(hi) + " " + ("oh " + ONES[lo] if lo < 10 else num(lo))


def money(x):
    """5.0 -> five dollars, 5.5 -> five fifty, 23.99 -> twenty three ninety nine."""
    c = int(round(float(x) * 100)); d, c = divmod(c, 100)
    return num(d) + (" dollar" if d == 1 else " dollars") if c == 0 else num(d) + " " + ("oh " + ONES[c] if c < 10 else num(c))


WORDS = [(r"&", " and "), (r"\b3D\b", "three D"), (r"\bCAD\b", "cad"), (r"\bQA\b", "Q A"), (r"\bGPU\b", "G P U"), (r"\bRTX\b", "R T X"),
         (r"\b4090\b", "forty ninety"), (r"\bCadQuery\b", "cad query"), (r"\bCADReasoner\b", "cad reasoner"), (r"\bCAD-Coder\b", "cad coder"),
         (r"\bHz\b", "hertz"), (r"\bgal\b", "gallon"), (r"\b3 D\b", "three D"), (r"\bUV\b", "U V"), (r"\bvs\.?\b", "versus"), (r"\bmin\b", "minutes"), (r"\btemp\b", "temperature"),
         (r"\bw/\s*", "with "), (r"%", " percent"), (r"#", "number "), (r"\+", " plus "), (r"=", " equals "), (r"\s/\s", " or "), (r"/", " or ")]


def speak(text):
    """Any catalog or verdict text as something Kokoro reads well: no symbols, numbers as words, plain ASCII."""
    s = str(text or "").encode("ascii", "ignore").decode()
    s = re.sub(r"\$(\d+(?:\.\d\d?)?)", lambda m: money(m.group(1)), s)
    s = re.sub(r"\b(\d)/(\d)\b", lambda m: num(m.group(1)) + " " + {"2": "half", "3": "third", "4": "quarter", "8": "eighth"}.get(m.group(2), "over " + num(m.group(2))), s)
    s = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)
    for a, b in WORDS:
        s = re.sub(a, b, s)
    s = re.sub(r"(\d+)\.(\d+)", lambda m: num(m.group(1)) + " point " + " ".join(ONES[int(c)] for c in m.group(2)), s)
    s = re.sub(r"\d+", lambda m: num(m.group(0)) if len(m.group(0)) < 7 else " ".join(ONES[int(c)] for c in m.group(0)), s)
    s = re.sub(r"[()\[\]{}<>\"*_|\\^~`]", " ", s)
    s = re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", s)).strip()
    return s[:400]


def _lc(s):
    return s[0].lower() + s[1:] if len(s) > 1 and s[0].isupper() and not s[1].isupper() else s


def name_say(name):
    """'Wheelchair (hospital)' -> 'hospital wheelchair'; other names as they are, lower-cased unless they start with an acronym."""
    n = str(name or "").strip()
    m = re.match(r"^(.*?)\s*\(([^()]*)\)\s*$", n)
    if m:
        base, q = m.group(1).strip(), m.group(2).strip()
        if q.lower() == "crazy":
            n = base
        elif len(q.split()) <= 2 and not re.search(r"\d", q) and len(base.split()) <= 4:
            n = q + " " + _lc(base)
        else:
            n = base + ", " + q
    return speak(_lc(n))


def sentence(s, cap=150):
    """A verdict's reason as one clean sentence (cut at a sentence end or a word, never mid-word)."""
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    if not s:
        return ""
    m = re.match(r"^(.{12,%d}?[.!?])(\s|$)" % cap, s)
    if m:
        s = m.group(1)
    elif len(s) > cap:
        s = s[:cap].rsplit(" ", 1)[0]
    s = s.rstrip(" ,;:")
    return s if s[-1:] in ".!?" else s + "."


# ---------------- the catalog and the files on disk ----------------
class _Cache:
    def __init__(self, path, fn):
        self.path, self.fn, self.m, self.v = path, fn, None, None

    def get(self):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return self.v
        if m != self.m:
            try:
                self.v = self.fn(self.path); self.m = m
            except Exception:
                pass
        return self.v


def _jl(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


_ITEMS = _GLB = _CAD = _IMG = None


def items():
    global _ITEMS
    if _ITEMS is None:
        _ITEMS = _Cache(out("items.json"), lambda p: {int(it["id"]): it for it in _jl(p)})
    return _ITEMS.get() or {}


def _glb():
    global _GLB
    if _GLB is None:
        _GLB = _Cache(out("glb.json"), _jl)
    return _GLB.get() or {}


def _cad():
    global _CAD
    if _CAD is None:
        _CAD = _Cache(out("cad.json"), _jl)
    return _CAD.get() or {}


def _images():
    """Per attempt file: the judge's full reason and score. Per item: whether a final render exists."""
    global _IMG

    def load(p):
        fails, final, att = [], set(), {}
        for k, e in _jl(p).items():
            if not isinstance(e, dict):
                continue
            if e.get("final") or e.get("kept"):
                final.add(int(k))
            for a in e.get("att", []):
                q = a.get("qa") or {}
                prob = str(q.get("problem") or "")
                if a.get("retired"):
                    att[a["file"]] = ("The screen is not a full-color display.", 1)
                elif q:
                    att[a["file"]] = (prob, int(q.get("score") or 0))
                    if not a.get("pass") and len(prob) > 12:
                        fails.append((int(k), a["file"], prob))
        return {"fails": fails, "final": final, "att": att}
    if _IMG is None:
        _IMG = _Cache(out("images.json"), load)
    return _IMG.get() or {"fails": [], "final": set(), "att": {}}


def facts(i):
    it = items().get(int(i))
    if not it:
        return None
    return {"id": it["id"], "rank": it["rank"], "name": it["name"], "concept": it["concept"], "cat": it.get("cat"), "room": it.get("room"),
            "batch": it.get("batch"), "freq": it.get("freqLabel"), "size": it.get("sizeLabel"), "env": it.get("envLabel"),
            "dims": [[k, DIM_NAMES[k], int(it.get(k) or 0)] for k in DIM_NAMES], "score": it.get("score"), "bom": it.get("bom"),
            "retail": it.get("retail"), "margin": it.get("margin"), "proto": it.get("proto"), "battery": it.get("battery"), "viral": it.get("viral"),
            "img": int(it["id"]) in _images()["final"]}


def cad_info(i):
    """The CadQuery program for an item: who wrote it, how many CadQuery calls it makes, and its first lines (for the CAD corner)."""
    p = _p("cad", str(int(i)), "best.py")
    try:
        src = open(p, encoding="utf-8", errors="replace").read(6000)
    except OSError:
        return None
    lines = [ln for ln in src.splitlines() if ln.strip()]
    m = re.match(r"^#\s*CAD by (.+?)\s*\(lcd-forge\)", lines[0]) if lines else None
    rec = _cad().get(str(int(i))) or {}
    return {"by": m.group(1) if m else SRC.get(rec.get("src"), "a local CAD model"), "src": rec.get("src"), "n": len(re.findall(r"\.[A-Za-z_]+\(", src)),
            "code": "\n".join(ln[:160] for ln in lines[:14])[:1500]}


_VAULT = [0, None]


def vault():
    """Reshuffled every 10 minutes. Only things whose files exist."""
    if _VAULT[1] is not None and time.time() - _VAULT[0] < 600:
        return _VAULT[1]
    rnd = random.Random(int(time.time() // 600)); its = items(); im = _images()
    mesh = [int(k) for k, v in _glb().items() if isinstance(v, dict) and v.get("ok") and int(k) in its]
    rnd.shuffle(mesh)
    mesh = [i for i in mesh[:120] if os.path.exists(_p("glb", f"{i}.glb"))][:40]
    cad = [int(k) for k, v in _cad().items() if isinstance(v, dict) and v.get("ok") and int(k) in its]
    rnd.shuffle(cad)
    cad = [i for i in cad[:120] if os.path.exists(_p("cad", "glb", f"{i}.glb")) and os.path.exists(_p("cad", str(i), "best.py"))][:40]
    plain = [f for f in im["fails"] if not re.search(r"monochrome|full-color|full color|segment", f[2], re.I)]
    mono = [f for f in im["fails"] if f not in plain]
    rnd.shuffle(plain); rnd.shuffle(mono)
    shame = [{"id": i, "file": fn} for i, fn, _ in (plain[:48] + mono[:12]) if i in its and os.path.exists(_p("img", "att", fn))]
    rnd.shuffle(shame)
    ranked = sorted((it for it in its.values() if int(it["id"]) in im["final"]), key=lambda it: it["rank"])
    top = [it["id"] for it in ranked[:10]]
    pool = [it["id"] for it in ranked[10:2000]]
    rnd.shuffle(pool)
    glb = _glb()
    _VAULT[0] = time.time()
    _VAULT[1] = {"mesh": [{"id": i, "mb": (glb.get(str(i)) or {}).get("mb"), "s": (glb.get(str(i)) or {}).get("s")} for i in mesh],
                 "cad": cad, "shame": shame[:45], "top": top, "price": pool[:40]}
    return _VAULT[1]


# ---------------- the lines ----------------
def _pick(seed, tag, options):
    return options[int(hashlib.md5(f"{seed}|{tag}".encode()).hexdigest()[:8], 16) % len(options)]


def _fact_lines(it, seed, n=2, first=None):
    """n short facts about an item for the analyst. The first one is what the screen shows unless told otherwise."""
    dims = sorted(((int(it.get(k) or 0), k) for k in DIM_NAMES), reverse=True)
    best, worst = dims[0], dims[-1]
    pool = {
        "screen": _pick(seed, "sc", ["The screen shows {c}.", "On the screen: {c}.", "What it shows: {c}."]).format(c=_lc(speak(it["concept"]).rstrip("."))),
        "price": _pick(seed, "pr", ["{b} in parts, {r} at retail.", "Parts cost {b}. It would sell for {r}.", "{r} on the shelf, and {m} percent of that is margin."]).format(
            b=money(it["bom"]), r=money(it["retail"]), m=num(it["margin"])),
        "battery": _pick(seed, "ba", ["{n} months on one battery.", "The battery lasts about {n} months."]).format(n=num(it["battery"])),
        "proto": _pick(seed, "pt", ["About {n} weeks to a working prototype.", "A prototype would take about {n} weeks."]).format(n=num(it["proto"])),
        "scores": (_pick(seed, "sd", ["Best score: {a}, {x} out of nine. Weakest: {b}, {y}.", "It scores {x} out of nine for {a}, and {y} for {b}."]).format(
            a=DIM_SAY[best[1]], x=num(best[0]), b=DIM_SAY[worst[1]], y=num(worst[0])) if best[0] != worst[0] else f"A flat {num(best[0])} out of nine across the board."),
        "viral": _pick(seed, "vi", ["Viral potential: {n} out of a hundred.", "On the viral scale it gets {n} out of a hundred."]).format(n=num(it["viral"])),
        "where": _pick(seed, "wh", ["It lives in the {room}, and gets handled {f}.", "Category: {cat}. Handled {f}."]).format(
            room=speak(it.get("room") or "house").lower(), cat=speak(it.get("cat") or "odds and ends").lower(), f=str(it.get("freqLabel") or "weekly").lower()),
        "overall": _pick(seed, "ov", ["Overall score, {s} out of a hundred.", "It scores {s} overall."]).format(s=speak(str(round(float(it.get("score") or 0))))),
    }
    if it.get("batch") == "crazy":
        pool["crazy"] = _pick(seed, "cz", ["This one is from the crazy list.", "Yes, it is from the crazy list."])
    order = [first or "screen"]
    rest = [k for k in pool if k not in order]
    random.Random(str(seed) + "facts").shuffle(rest)
    return " ".join(pool[k] for k in (order + rest)[:n])


def _caps(s):
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)


WRITTEN = [(r"\bR T X forty ninety\b", "RTX 4090"), (r"\bG P U\b", "GPU"), (r"\bthree D\b", "3D"), (r"\bcad query\b", "CadQuery"), (r"\bcad reasoner\b", "CADReasoner"),
           (r"\bcad coder\b", "CAD-Coder"), (r"\b[Cc]ad\b", "CAD"), (r"\bQ A\b", "QA"), (r"\bU V\b", "UV")]


def caption(spoken):
    """The line as it is written on screen: the spoken text with GPU, 3D, CAD and friends spelled the usual way."""
    s = spoken
    for a, b in WRITTEN:
        s = re.sub(a, b, s)
    return s


INTRO = {
    "image": ["Live verdict. Ranked {rank}: the {name}.", "Just judged, ranked {rank} of ten thousand: the {name}.",
              "{judge} has a fresh one. The {name}, ranked {rank}.", "Straight off the G P U: the {name}, ranked {rank}.",
              "New render in the arena. Number {rank}, the {name}."],
    "replay": ["From the vault: {judge} against the {name}, ranked {rank}.", "A replay while the G P U works. The {name}, ranked {rank}.",
               "Earlier in the run: the {name}, ranked {rank}, in front of {judge}.", "Back to the tape. Number {rank}, the {name}."],
    "3d": ["Fresh off the sculpting table: the {name}, ranked {rank}, now in three D.", "New mesh, just finished. The {name}, ranked {rank}.",
           "The G P U just sculpted number {rank}: the {name}."],
    "cad": ["New from the cad bench: the {name}, ranked {rank}, as a solid model.", "Fresh cad. Number {rank}, the {name}.",
            "A new parametric model just landed: the {name}, ranked {rank}."],
}
PASS = {
    "image": ["{score} out of five. Promote it!", "Full color and clean. {score} out of five.", "The screen is on the object, and it is in color. It goes through.",
              "I looked for a reason to say no. {score} out of five. Promote it!", "That is a real screen on a real {short}. Approved."],
    "3d": ["The mesh holds together. Promote it!", "Solid from every side. It goes through.", "I walked all the way around it. Approved."],
    "cad": ["A valid solid. Promote it!", "It builds, and it closes. Approved.", "Real geometry you can edit. It goes through."],
}
FAIL = {
    "image": ["{why} Finish it!", "{quip} {why}", "Not on my bench. {why}", "{why} Draw it again.", "{quip} Finish it!"],
    "3d": ["The mesh fell apart. Finish it!", "{quip} That is not a mesh.", "No. Sculpt it again."],
    "cad": ["No valid solid. Finish it!", "{quip} It does not build.", "That is not geometry. Back to the bench."],
}
CALL_OK = {
    "image": ["{move}! The {short} moves on to three D.", "{judge} with the {move}! The {short} is promoted.", "There it is, the {move}! The {short} goes through.",
              "{move}! Another one for the catalog."],
    "3d": ["{move}! The mesh goes in the catalog.", "{judge} with the {move}! One more three D model, free to download."],
    "cad": ["{move}! The solid goes in the catalog.", "{judge} with the {move}! Cad query code and a step file, free to download."],
}
CALL_NO = {
    "image": ["{move}! The {short} goes back for a redraw.", "{judge} with the {move}! Back to the easel.", "Oh, the {move}! The G P U will draw that one again.",
              "{move}! That render is gone."],
    "3d": ["{move}! Back in the sculpting queue.", "{judge} with the {move}! That mesh gets another try."],
    "cad": ["{move}! Back to the cad bench.", "{judge} with the {move}! The other cad model gets a turn."],
}


def _short(name):
    """The item's last word or two, for the second mention: 'hospital wheelchair' -> 'wheelchair'."""
    w = name_say(name).split(",")[0].split()
    return " ".join(w[-2:]) if len(w) > 2 and len(w[-1]) < 5 else (w[-1] if w else "item")


def _judge(slug):
    from . import judges
    for j in judges.ROSTER:
        if j[0] == slug:
            return {"slug": j[0], "name": j[1], "quip": j[7]}
    return None


def beat(q):
    """q: the page's request (seg, id, judge slug, ok, kind, move, file, exhibition flag, a counter). Returns
    {"item": facts, "lines": [{"r": role, "who": name on the caption, "t": text, "k": part}]} or None for a bad request."""
    g = lambda k, d="": (q.get(k) or [d])[0]
    seg = g("seg", "bout"); an, al = booth_names()
    try:
        i = int(g("id", "0") or 0)
    except ValueError:
        return None
    it = items().get(i) if i else None
    seed = f"{seg}|{i}|{g('n', '0')[:8]}"
    L = []
    def say(role, who, part, text, shown=None):           # shown: the caption, when it should differ from the spoken words (digits)
        ln = {"r": role, "who": who, "k": part, "t": _caps(re.sub(r"\s+", " ", text).strip())}
        if shown:
            ln["c"] = shown
        L.append(ln)
    stats = {k: re.sub(r"[^0-9]", "", g(k))[:7] for k in ("renders", "judged", "meshes", "cads")}

    if seg == "explain":
        say("announcer", an, "a", "If you just got here: this is LCDs On Everything, live from one R T X forty ninety at Meatbag Labs.")
        say("analyst", al, "b", "Ten thousand everyday objects with no power and no electronics each get a full color screen. "
            "The G P U draws every one, a vision model judges the render, and the winners become three D models and cad you can download.")
        each = [(k, lab, wr) for k, lab, wr in (("renders", "renders", "renders"), ("meshes", "three D meshes", "3D meshes"), ("cads", "cad models", "CAD models")) if stats[k]]
        tail = "Everything is free for noncommercial use, and the top ideas get built for real."
        say("announcer", an, "c", ("So far: " + ", ".join(f"{speak(stats[k])} {lab}" for k, lab, _ in each) + ". " if each else "") + tail,
            ("So far: " + ", ".join(f"{int(stats[k]):,} {wr}" for k, _, wr in each) + ". " if each else "") + tail)
        return {"item": None, "lines": L}
    if seg == "shameintro":
        say("announcer", an, "a", _pick(seed, "si", ["Hall of shame. Three renders the judges threw out.", "Time for the hall of shame. These did not make it.",
                                                     "Not every render survives. The hall of shame."]))
        return {"item": None, "lines": L}
    if not it:
        return None
    nm, short, rank = name_say(it["name"]), _short(it["name"]), rank_say(it["rank"])
    F = facts(i)

    if seg == "bout":
        kind = g("kind", "image"); kind = kind if kind in ("image", "3d", "cad") else "image"
        ok = g("ok") == "1"; exh = g("exh") == "1"; lite = g("lite") == "1"      # lite: a busy stretch, the intro and the call only
        J = _judge(g("j")) or {"slug": "announcer", "name": "the bench", "quip": ""}
        move = speak(re.sub(r"[^A-Za-z0-9' -]", "", g("mv"))[:48]) or "finisher"
        fn = g("file")
        why, score = _images()["att"].get(fn, ("", 0)) if re.match(r"^\d+_\d+\.webp$", fn or "") else ("", 0)
        why = speak(sentence(why)) or "It did not pass."
        say("announcer", an, "intro", _pick(seed, "in", INTRO["replay" if exh and kind == "image" else kind]).format(rank=rank, name=nm, judge=J["name"]))
        if lite:
            pass
        elif kind == "3d":
            rec = _glb().get(str(i)) or {}
            extra = f"Sculpted from one render in {num(rec['s'])} seconds. " if rec.get("s") and ok else ""
            say("analyst", al, "facts", extra + _fact_lines(it, seed, 1 if extra else 2))
        elif kind == "cad":
            ci = cad_info(i) or {}
            extra = f"{num(ci['n'])} cad query calls, written by {SRC_SAY.get(ci.get('src'), 'a local cad model')}. " if ci.get("n") and ok else ""
            say("analyst", al, "facts", extra + _fact_lines(it, seed, 1))
        else:
            say("analyst", al, "facts", _fact_lines(it, seed, 2))
        if ok:
            if not lite:
                say(J["slug"], J["name"], "verdict", _pick(seed, "ok", PASS[kind]).format(score=num(score or 5), short=short))
            say("announcer", an, "call", _pick(seed, "co", CALL_OK[kind]).format(move=move, judge=J["name"], short=short))
        else:
            quip = J["quip"] or "No."
            if not lite:
                say(J["slug"], J["name"], "verdict", _pick(seed, "no", FAIL[kind]).format(why=why, quip=quip))
            say("announcer", an, "call", _pick(seed, "cn", CALL_NO[kind]).format(move=move, judge=J["name"], short=short))
    elif seg == "mesh":
        rec = _glb().get(str(i)) or {}
        say("announcer", an, "a", _pick(seed, "mi", ["Mesh reveal. From the vault: the {name}, ranked {rank}.", "Three D time. The {name}, number {rank}, all the way around.",
                                                     "One of the finished meshes: the {name}, ranked {rank}."]).format(name=nm, rank=rank))
        say("analyst", al, "b", (f"One render went in, and {num(rec['s'])} seconds later this came out. " if rec.get("s") else "One render in, one textured mesh out. ") + _fact_lines(it, seed, 2))
    elif seg == "cad":
        ci = cad_info(i) or {"n": 0}
        say("announcer", an, "a", _pick(seed, "ci", ["Cad corner. The {name}, ranked {rank}, as a parametric solid.", "Over to the cad corner: number {rank}, the {name}.",
                                                     "This is real cad. The {name}, ranked {rank}."]).format(name=nm, rank=rank))
        say("analyst", al, "b", (f"{num(ci['n'])} cad query calls, written by {SRC_SAY.get(ci.get('src'), 'a local cad model')}. " if ci.get("n") else "") +
            "The code and a step file are free to download and edit. " + _fact_lines(it, seed, 1))
    elif seg == "shame":
        fn = g("file"); why, _ = _images()["att"].get(fn, ("", 0)) if re.match(r"^\d+_\d+\.webp$", fn or "") else ("", 0)
        J = _judge(g("j")) or {"slug": "announcer", "name": an, "quip": ""}
        say(J["slug"], J["name"], "a", f"The {nm}. " + (speak(sentence(why)) or "It did not pass."))
    elif seg == "price":
        say("announcer", an, "a", _pick(seed, "pi", ["Price check. The {name}. What would you pay?", "Price check: the {name}, ranked {rank}. Guess the shelf price.",
                                                     "How much for a {name} with a screen in it? Take a guess."]).format(name=nm, rank=rank))
        say("analyst", al, "b", f"{money(it['retail'])}. {money(it['bom'])} in parts, a {num(it['margin'])} percent margin. " + _fact_lines(it, seed, 1))
    elif seg == "top":
        say("announcer", an, "a", _pick(seed, "ti", ["The top ten. Number {rank} of ten thousand: the {name}.", "Counting down the best ideas in the catalog. At number {rank}, the {name}.",
                                                     "From the top of the rankings, number {rank}: the {name}."]).format(name=nm, rank=num(it["rank"])))
        say("analyst", al, "b", _fact_lines(it, seed, 3, first="screen") + " These are the ones that get built first.")
    else:
        return None
    return {"item": F, "lines": L}
