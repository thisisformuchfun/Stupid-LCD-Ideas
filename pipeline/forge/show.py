"""The show on top of the live view: what the booth says, what the side panel shows, and what plays when nothing is live.

Used by the dashboard server (forge/dash.py) for the broadcast view (/?broadcast=1) and /?show=1:
  facts(id)     one item's card for the side panel: rank, name, what the screen shows, the 8 hand scores, the money numbers
  vault()       things to show while the GPU has nothing new: finished meshes, CAD solids, failed renders (hall of shame),
                the top 10, and items for the price check. Only ids that have their files on disk.
  beat(q)       the spoken lines for one segment (a verdict in the arena, a mesh reveal, the CAD corner, ...): who says what.
                Every line is built here from the catalog and the verdict, never from text a browser sends.
Live work always goes first: the page only asks for vault segments while no fresh verdict, mesh or CAD model is waiting.

Three voices: Vic Voltage (announcer) calls each item in, Qwen 4 says its one short line, the one it wrote when it judged that
idea (ideajudge.py), render (qa.py) or CAD model (b3d.py), and then Vic and Penny Pixel (analyst) get one quick exchange: written
(history) Since Dec 5 the two announcers only say what is happening and what the agent is working on; see beat().
"""
import hashlib, json, os, random, re, threading, time
from .util import cfg, out, ROOT
from . import grade as G

DIM_NAMES = {"U": "Useful", "W": "Wow", "F": "Feasible", "M": "Market", "A": "Plunger factor", "S": "Safety", "R": "Recurring", "N": "Novelty"}
DIM_SAY = {"U": "usefulness", "W": "wow factor", "F": "feasibility", "M": "market size", "A": "smart plunger factor", "S": "safety", "R": "recurring revenue", "N": "novelty"}
SRC = {"reasoner": "CADReasoner 2B, from the 3D mesh", "mesh": "CAD-Coder 13B, from a render of the 3D mesh", "img": "CAD-Coder 13B, from the product render",
       "stepcad": "StepCAD, from the 3D mesh", "qwen4": "Qwen 4, in build123d, from the product render"}
SRC_SAY = {"reasoner": "cad reasoner, working from the three D mesh", "mesh": "cad coder, working from a render of the mesh", "img": "cad coder, working from the product render",
           "stepcad": "step cad, searching for the program that best fills the three D mesh", "qwen4": "Qwen four, in build one two three D"}


def conf():
    return cfg().get("show") or {}


def _p(*parts):
    """A path under out/ for looking only (util.out also makes folders, which a request must never do)."""
    return os.path.join(ROOT, cfg().get("out_dir", "out"), *parts)


QWEN = "Qwen 4"


def booth_names():
    from . import booth
    return booth.names()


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
         (r"\b4090\b", "forty ninety"), (r"\bCadQuery\b", "cad query"), (r"\bCADReasoner\b", "cad reasoner"), (r"\bCAD-Coder\b", "cad coder"), (r"\bStepCAD\b", "step cad"), (r"\bbuild123d\b", "build one two three D"), (r"\bQwen ?4\b", "Qwen four"),
         (r"\bHz\b", "hertz"), (r"\bgal\b", "gallon"), (r"\b3 D\b", "three D"), (r"\bUV\b", "U V"), (r"\bvs\.?\b", "versus"), (r"\bmin\b", "minutes"), (r"\btemp\b", "temperature"),
         (r"\bw/\s*", "with "), (r"%", " percent"), (r"#", "number "), (r"\+", " plus "), (r"=", " equals "), (r"\s/\s", " or "), (r"/", " or ")]


def speak(text):
    """Any catalog or verdict text as something Kokoro reads well: no symbols, numbers as words, plain ASCII."""
    s = str(text or "").encode("ascii", "ignore").decode()
    s = re.sub(r"\$(\d+(?:\.\d\d?)?)", lambda m: money(m.group(1)), s)
    s = re.sub(r"\b(\d)/(\d)\b", lambda m: num(m.group(1)) + " " + {"2": "half", "3": "third", "4": "quarter", "8": "eighth"}.get(m.group(2), "over " + num(m.group(2))), s)
    s = re.sub(r"\b3D\b", "three D", s)
    s = re.sub(r"(?<=\d),(?=\d{3}\b)", "", s)                  # 10,000 -> 10000
    s = re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)
    for a, b in WORDS:
        s = re.sub(a, b, s)
    s = re.sub(r"(\d+)\.(\d+)", lambda m: num(m.group(1)) + " point " + " ".join(ONES[int(c)] for c in m.group(2)), s)
    s = re.sub(r"\d+", lambda m: num(m.group(0)) if len(m.group(0)) < 7 else " ".join(ONES[int(c)] for c in m.group(0)), s)
    s = re.sub(r"[()\[\]{}<>\"*_|\\^~`]", " ", s)
    s = re.sub(r"\s+([,.!?;:])", r"\1", re.sub(r"\s+", " ", s)).strip()
    if len(s) > 400:
        s = s[:400].rsplit(" ", 1)[0]
    return s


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
        self.path, self.fn, self.m, self.v, self.lock = path, fn, None, None, threading.Lock()

    def get(self):
        try:
            m = os.path.getmtime(self.path)
        except OSError:
            return self.v
        if m != self.m:
            with self.lock:
                try:
                    m2 = os.path.getmtime(self.path)
                    if m2 != self.m:
                        self.v = self.fn(self.path); self.m = m2
                except Exception:
                    pass
        return self.v


def _jl(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


_ITEMS = _GLB = _CAD = _IMG = _REV = None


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


def _review():
    global _REV
    if _REV is None:
        _REV = _Cache(out("review.json"), _jl)
    return _REV.get() or {}


def _images():
    """Per attempt file: the judge's full reason and score. Per item: whether a final render exists, and whether the
    final render failed the image judge (kept only because every attempt failed)."""
    global _IMG

    def load(p):
        fails, final, att, failed, said = [], set(), {}, set(), {}
        for k, e in _jl(p).items():
            if not isinstance(e, dict):
                continue
            if e.get("final") or e.get("kept"):
                final.add(int(k))
                b = next((a for a in e.get("att", []) if a.get("a") == e.get("best")), None)
                if b is not None and b.get("qa") is not None and not b.get("pass"):
                    failed.add(int(k))
            for a in e.get("att", []):
                q = a.get("qa") or {}
                prob = str(q.get("problem") or "")
                if a.get("retired"):
                    att[a["file"]] = ("The screen is not a full-color display.", 1)
                elif q:
                    att[a["file"]] = (prob, int(q.get("score") or 0)); said[a["file"]] = q.get("line") or ""
                    if not a.get("pass") and len(prob) > 12:
                        fails.append((int(k), a["file"], prob))
        return {"fails": fails, "final": final, "att": att, "failed": failed, "said": said}
    if _IMG is None:
        _IMG = _Cache(out("images.json"), load)
    return _IMG.get() or {"fails": [], "final": set(), "att": {}, "failed": set()}


def progress(i):
    """How far an item really got: render, mesh, CAD grade (grade.py), and the first stage where it broke."""
    k = str(int(i)); im = _images()
    rp = False if int(i) in im["failed"] else (True if int(i) in im["final"] else None)
    gl = _glb().get(k); rec = _cad().get(k); rv = _review().get(k)
    rv = G.usable(rv, cfg())                             # only a trusted reviewer's verdict is shown
    cur = rv if (rv and rec and G.same_cad(rec, rv) and "cad_ok" in rv) else None
    return {"render": rp, "mesh": (bool(gl.get("ok")) if isinstance(gl, dict) else None), "ops": (rec or {}).get("ops") if isinstance(rec, dict) else None,
            "mesh_ok": (rv or {}).get("mesh_ok"), "cad": G.grade(rec, rv, cfg()) if isinstance(rec, dict) else None,
            "brk": G.first_break(rp, rec if isinstance(rec, dict) else None, rv, cfg()),
            "missing": (cur or {}).get("missing") or "", "score": (cur or {}).get("score"), "screen": (cur or {}).get("screen_spot")}


def facts(i):
    it = items().get(int(i))
    if not it:
        return None
    return {"id": it["id"], "rank": it["rank"], "name": it["name"], "concept": it["concept"], "cat": it.get("cat"), "room": it.get("room"),
            "batch": it.get("batch"), "freq": it.get("freqLabel"), "size": it.get("sizeLabel"), "env": it.get("envLabel"),
            "dims": [[k, DIM_NAMES[k], int(it.get(k) or 0)] for k in DIM_NAMES], "score": it.get("score"), "bom": it.get("bom"),
            "retail": it.get("retail"), "margin": it.get("margin"), "proto": it.get("proto"), "battery": it.get("battery"), "viral": it.get("viral"),
            "img": int(it["id"]) in _images()["final"], "pipe": progress(it["id"])}


def cad_info(i):
    """The CadQuery program for an item: who wrote it, how many CadQuery calls it makes, and its first lines (for the CAD corner)."""
    p = _p("cad", str(int(i)), "best.py")
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            src = f.read(6000)
    except OSError:
        return None
    lines = [ln for ln in src.splitlines() if ln.strip()]
    m = re.match(r"^#\s*CAD by (.+?)\s*\(lcd-forge\)", lines[0]) if lines else None
    rec = _cad().get(str(int(i))) or {}
    return {"by": m.group(1) if m else SRC.get(rec.get("src"), "a local CAD model"), "src": rec.get("src"), "n": len(re.findall(r"\.[A-Za-z_]+\(", src)),
            "code": "\n".join(ln[:160] for ln in lines[:14])[:1500], "pipe": progress(i)}


_VAULT = [0, None]
_VAULT_LOCK = threading.Lock()
_MONO_RE = re.compile(r"monochrome|full-color|full color|segment", re.I)


def vault():
    """Reshuffled every 10 minutes. Only things whose files exist."""
    if _VAULT[1] is not None and time.time() - _VAULT[0] < 600:
        return _VAULT[1]
    with _VAULT_LOCK:
        if _VAULT[1] is not None and time.time() - _VAULT[0] < 600:
            return _VAULT[1]
        rnd = random.Random(int(time.time() // 600)); its = items(); im = _images()
        glb = _glb(); cads = _cad()
        mesh = [int(k) for k, v in glb.items() if isinstance(v, dict) and v.get("ok") and v.get("web", True) and int(k) in its]
        rnd.shuffle(mesh)
        mesh = [i for i in mesh[:120] if os.path.exists(_p("glb", f"{i}.glb"))][:40]
        cad = [int(k) for k, v in cads.items() if isinstance(v, dict) and v.get("ok") and int(k) in its]
        rnd.shuffle(cad)
        cad = [i for i in cad[:120] if os.path.exists(_p("cad", "glb", f"{i}.glb")) and os.path.exists(_p("cad", str(i), "best.py"))][:40]
        plain, mono = [], []
        for f in im["fails"]:
            (mono if _MONO_RE.search(f[2]) else plain).append(f)
        rnd.shuffle(plain); rnd.shuffle(mono)
        shame = [{"id": i, "file": fn} for i, fn, _ in (plain[:48] + mono[:12]) if i in its and os.path.exists(_p("img", "att", fn))]
        rnd.shuffle(shame)
        ranked = sorted((it for it in its.values() if int(it["id"]) in im["final"]), key=lambda it: it["rank"])
        top = [it["id"] for it in ranked[:10]]
        pool = [it["id"] for it in ranked[10:2000]]
        rnd.shuffle(pool)
        wins = [it["id"] for it in ranked if int(it["id"]) not in im["failed"]]      # drawn and passed: the winners shown between the fights
        rnd.shuffle(wins)
        rev = [int(k) for k, v in _review().items() if isinstance(v, dict) and G.same_cad(cads.get(k), v)
               and int(k) in its and os.path.exists(_p("cad", k, "views.jpg"))]      # Qwen 4's look at the CAD it has now
        rnd.shuffle(rev)
        from . import ideajudge
        vs = [v for v in ideajudge.verdicts().values() if v.get("style") == 2 and v.get("line")]     # only hearings in the current voice
        rnd.shuffle(vs)
        vs.sort(key=lambda v: (not v.get("changed"), -abs(int(v.get("first") or 5) - 5.5)))      # the rewritten ones first, then the strongest feelings
        ideas = vs[:60]; rnd.shuffle(ideas)
        _VAULT[0] = time.time()
        _VAULT[1] = {"ideas": ideas[:30], "mesh": [{"id": i, "mb": (glb.get(str(i)) or {}).get("mb"), "s": (glb.get(str(i)) or {}).get("s")} for i in mesh],
                     "cad": cad, "shame": shame[:45], "top": top, "wins": [{"id": i, "name": its[i]["name"], "concept": its[i]["concept"]} for i in wins[:60]], "price": pool[:40], "review": rev[:40]}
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
    order = [first or "screen"]
    rest = [k for k in pool if k not in order]
    random.Random(str(seed) + "facts").shuffle(rest)
    return " ".join(pool[k] for k in (order + rest)[:n])


def _caps(s):
    return re.sub(r"(^|[.!?]\s+)([a-z])", lambda m: m.group(1) + m.group(2).upper(), s)


WRITTEN = [(r"\bbuild one two three D\b", "build123d"), (r"\bR T X forty ninety\b", "RTX 4090"), (r"\bG P U\b", "GPU"), (r"\bthree D\b", "3D"), (r"\bcad query\b", "CadQuery"), (r"\bcad reasoner\b", "CADReasoner"),
           (r"\bcad coder\b", "CAD-Coder"), (r"\bstep cad\b", "StepCAD"), (r"\bQwen four\b", "Qwen 4"), (r"\b[Cc]ad\b", "CAD"), (r"\bQ A\b", "QA"), (r"\bU V\b", "UV")]


def caption(spoken):
    """The line as it is written on screen: the spoken text with GPU, 3D, CAD and friends spelled the usual way."""
    s = spoken
    for a, b in WRITTEN:
        s = re.sub(a, b, s)
    return s


def banter(seed, short):
    """Retired Dec 5: the announcers no longer fill silences."""
    return None


def _short(name):
    """The item's last word or two, for the second mention: 'hospital wheelchair' -> 'wheelchair'."""
    w = name_say(name).split(",")[0].split()
    return " ".join(w[-2:]) if len(w) > 2 and len(w[-1]) < 5 else (w[-1] if w else "item")


def _sh(short):
    """{short} and {a_short} for the line templates: wheelchair, a wheelchair; organizer, an organizer."""
    an = re.match(r"(?!uni|use|usb|uti|eu|one)[aeiou]|hour|heir", short, re.I)
    return {"short": short, "a_short": ("an " if an else "a ") + short}


def _judge(slug):
    from . import judges
    for j in judges.ROSTER:
        if j[0] == slug:
            return {"slug": j[0], "name": j[1], "quip": j[7]}
    return None


def own(x, cap=200):
    """One of Qwen 4's own written lines, cleaned for air ("" when it can not go out)."""
    from .ideajudge import clean_line
    return clean_line(x, cap)


def beat(q):
    """q: the page's request (seg, id, judge slug, ok, kind, file, a counter). Returns {"item": facts, "lines": [...]} or None.
    Since Dec 5: two announcers who say in a few words what is happening and what the agent is working on, and Qwen 4's own
    verdicts. Nothing is written to be funny. Parts ("k"): intro = first announcer, line = Qwen's verdict, b = second announcer."""
    g = lambda k, d="": (q.get(k) or [d])[0]
    seg = g("seg", "bout")
    try:
        i = int(g("id", "0") or 0)
    except ValueError:
        return None
    it = items().get(i) if i else None
    seed = f"{seg}|{i}|{g('n', '0')[:8]}"
    L = []
    def say(role, who, part, text, shown=None):
        ln = {"r": role, "who": who, "k": part, "t": _caps(re.sub(r"\s+", " ", text).strip())}
        if shown:
            ln["c"] = shown
        L.append(ln)
    def one(text, shown=None):
        if text:
            say("qwen", QWEN, "line", text, shown or caption(_caps(re.sub(r"\s+", " ", text).strip())))
    def mine(x):                                           # Qwen's written line: said with the spoken spellings, shown as written
        x = own(x)
        if x:
            say("qwen", QWEN, "line", speak(x), x)
        return bool(x)
    an, al = booth_names()
    A = lambda part, t: say("announcer", an, part, speak(t), t)
    B = lambda part, t: say("analyst", al, part, speak(t), t)
    if seg == "explain":
        A("a", "This is LCDs On Everything: 10,000 everyday objects, each designed with a built-in color screen.")
        B("b", "One AI, Qwen 4, does it live on one graphics card: brief, picture, verdict, motion clip, then real CAD.")
        A("c", "One product at a time, best ranked first. Every file is free to download.")
        return {"item": None, "lines": L}
    if seg == "shameintro":
        A("a", "Renders the judge sent back, and why.")
        return {"item": None, "lines": L}
    if seg.startswith("bench"):
        return bench_beat(seg, g, seed, say, L)
    if seg in ("idea", "ideaintro"):
        return idea_beat(seg, g, seed, say, L, i)
    if seg == "build":
        return build_beat(g, say, L)
    if seg == "host":                                      # what the announcers say to the host (forge/host.py wrote it)
        return host_beat(g, say, L)
    if seg == "call":                                      # what is happening right now (forge/booth.py)
        from . import booth
        x = booth.call(g)
        if not x:
            return None
        for n, (role, t) in enumerate(x):
            say(role if role in ("announcer", "analyst") else "announcer", an if role != "analyst" else al, "c" + str(n), speak(t), caption(t))
        return {"item": F0 if (F0 := facts(i)) else None, "lines": L}
    if seg in ("cadintro", "cadround", "cadverdict"):
        return cad_beat(seg, g, seed, say, L, i)
    if not it:
        return None
    nm = it["name"]
    F = facts(i)
    rec = _cad().get(str(i)) or {}
    rv = _review().get(str(i)) or {}
    rv = rv if G.same_cad(rec, rv) else {}
    cs = G.ten(rv)
    if seg == "bout":
        kind = g("kind", "image"); kind = kind if kind in ("image", "3d", "cad") else "image"
        ok = g("ok") == "1"
        fn = g("file") if re.match(r"^\d+_\d+\.webp\Z", g("file") or "") else ""
        why, score = _images()["att"].get(fn, ("", 0)) if fn else ("", 0)
        if kind == "cad":
            A("intro", f"The CAD model of the {nm}, rank {it['rank']}.")
            if not mine(rv.get("line")):
                one(f"{num(cs)} out of ten." if cs else "It builds. Not checked against the picture yet." if rec.get("ok") else "No valid solid yet.")
        elif kind == "3d":
            A("intro", f"The {nm}, as a 3D model.")
        else:
            A("intro", f"A render of the {nm}, rank {it['rank']}." if g("exh") != "1" else f"An earlier render of the {nm}.")
            if not mine((_images().get("said") or {}).get(fn)):
                why = speak(sentence(why, 90)).rstrip(".")
                one((f"{num(score)} out of ten. It passes." if ok else (f"{num(score)} out of ten. {why}." if why else f"{num(score)} out of ten. It is drawn again.")) if score else
                    ("It passes." if ok else "It does not pass."))
    elif seg == "mesh":
        A("intro", f"The {nm}, all the way around.")
        B("b", _fact_lines(it, seed, 1))
    elif seg == "cad":
        A("intro", f"The {nm} as CAD, written by Qwen 4 in build123d.")
        if not mine(rv.get("line")):
            one(f"{num(cs)} out of ten against the picture." if cs else "Not checked against the picture yet.")
    elif seg == "review":
        A("intro", f"The {nm}: render on the left, CAD on the right.")
        if not mine(rv.get("line")):
            one(f"{num(cs)} out of ten." if cs else "Not judged yet.")
    elif seg == "shame":
        fn = g("file"); why, _ = _images()["att"].get(fn, ("", 0)) if re.match(r"^\d+_\d+\.webp\Z", fn or "") else ("", 0)
        reason = speak(sentence(why, 90)) or "It did not pass."
        if not mine((_images().get("said") or {}).get(fn)):
            one(f"The {speak(nm)}. " + reason)
        return {"item": F, "lines": L, "reason": caption(_caps(reason))}
    elif seg == "price":
        A("intro", f"The {nm}: what would it cost?")           # the page counts down five seconds between the question and the answer
        say("analyst", al, "b", f"{money(it['retail'])} at retail, {money(it['bom'])} in parts.", f"${it['retail']} at retail, ${it['bom']} in parts.")
    elif seg == "top":
        A("intro", f"Rank {it['rank']} of 10,000: the {nm}.")
        B("b", f"Its screen shows: {sentence(it['concept'], 110)}")
    else:
        return None
    return {"item": F, "lines": L}


def host_beat(g, say, L):
    """One line the announcers (or Qwen 4) say to the host: entry k of out/host/talk.json, written by forge/host.py."""
    d = _jl(_p("host", "talk.json")) or {}
    try:
        k = int(g("k", "-1"))
    except ValueError:
        return None
    T = d.get("talk") or []
    x = next((t for t in T if int(t.get("n", -1)) == k), None)
    if not x:
        return None
    t = own(x.get("t"), 220); an, al = booth_names(); r = x.get("r")
    if t:
        say(r if r in ("announcer", "analyst") else "qwen", an if r == "announcer" else al if r == "analyst" else QWEN, "line", speak(t), t)
    return {"item": None, "lines": L}



# ---------------------------------------------------------------- SteveBench on the stream (forge/stevebench.py)
BENCH_WORDS = [(r"\bmm\b", "millimeter"), (r"\bRAM\b", "ram"), (r"\bCRC\b", "C R C"), (r"\bSteveBench\b", "Steve Bench"), (r"\bR&D\b", "R and D"),
               (r"\bI/O\b", "I O"), (r"\bADC\b", "A D C"), (r"\bkB\b", "kilobytes"), (r"\.py\b", " dot pie"), (r"\.json\b", " dot jason"), (r"\.c\b", " dot C")]


def bsay(text):
    s = str(text or "")
    for a, b in BENCH_WORDS:
        s = re.sub(a, b, s)
    return speak(s)


BENCH_WRITTEN = [(r"\bSteve Bench\b", "SteveBench"), (r"\bR and D\b", "R&D"), (r"\bn gram\b", "n-gram"), (r"\bUbuntu\b", "Ubuntu")]


def bwrite(template):
    """The caption of a bench line: its template with GPU, RTX 4090 and friends written the usual way."""
    s = caption(template)
    for a, b in BENCH_WRITTEN:
        s = re.sub(a, b, s)
    return s


def two(template, **vals):
    """(spoken, written) for one line: values are spoken through bsay() and written as they are."""
    return _caps(template.format(**{k: bsay(v) for k, v in vals.items()})), bwrite(_caps(template.format(**{k: str(v) for k, v in vals.items()})))


def model_say(name):
    """'Qwen4 35B-A3B' -> 'Qwen four, thirty five B, A three B'."""
    n = str(name or "the model")
    m = re.match(r"^(Qwen)\s*(\d+(?:\.\d+)?)\s+(\d+)B(?:-A(\d+)B)?(.*)$", n)
    if m:
        v = m.group(2).replace(".", " point ")
        return speak(f"{m.group(1)} {v}, {m.group(3)} B" + (f", A {m.group(4)} B" if m.group(4) else "") + m.group(5))
    return speak(n.replace("-", " "))


def _bench():
    try:
        from . import stevebench
        return stevebench.public(full=True)
    except Exception:
        return None


def _board_line(board, seed, written=False):
    """One sentence on the published leaderboard (the best entry), for after a verdict; written=True gives the caption."""
    if not board:
        return ""
    top = board[0]
    if top["resolved"] == 0:
        return _pick(seed, "bz", ["Nobody on the board has resolved a single design yet.", "On the published board, every model so far is at zero."])
    t = _pick(seed, "bb", ["The board leader, {m}, resolved {k} of {n}.", "For reference: {m} resolved {k} of {n} on this card."])
    if written:
        return t.format(m=top["name"], k=top["resolved"], n=top["of"])
    return t.format(m=model_say(top["name"]), k=num(top["resolved"]), n=num(top["of"]))


def bench_beat(seg, g, seed, say, L):
    an, al = booth_names()
    B = _bench()
    if not B:
        return None
    d = B.get("live") or {}
    model = model_say(d.get("model") or B.get("name"))
    if seg == "benchintro":
        if not d.get("title"):
            return None
        n, of = int(d.get("n") or 1), int(d.get("of") or 6)
        t = _pick(seed, "bi", [
            "Steve Bench: one prototype brief, one shot, eight minutes, no help.",
            "Over to the bench. One brief, one shot, eight minutes on the clock, and nobody helps.",
            "Steve Bench, live. A local model gets one prototype brief and has to come back with something that can be built."])
        say("announcer", an, "a", t, bwrite(t))
        say("analyst", al, "b", f"On the bench: {model}, on one R T X forty ninety. Brief {num(n)} of {num(of)}: {bsay(d.get('title'))}. " + bsay(d.get("tests") or ""),
            f"On the bench: {d.get('model')}, on one RTX 4090. Brief {n} of {of}: {d.get('title')}. {d.get('tests') or ''}")
        return {"item": None, "lines": L}
    if seg == "benchload":
        t = _pick(seed, "bl", [
            "Loading the model. Twenty gigabytes of weights go onto the G P U, and the n gram table stays in system memory.",
            "The weights are loading now. Three billion active parameters out of thirty five, so it should be quick on its feet.",
            "While it loads: the grader runs the submission in an offline Ubuntu sandbox and checks five things. Every check has to pass."])
        say("analyst", al, "a", t, bwrite(t).replace("Twenty gigabytes", "20 GB").replace("Three billion active parameters out of thirty five", "3 billion active parameters out of 35"))
        return {"item": None, "lines": L}
    if seg == "benchtool":
        try:
            i = int(g("i", "-1"))
        except ValueError:
            return None
        tools = d.get("tools") or []
        if not 0 <= i < len(tools):
            return None
        t = tools[i]
        what = str(t.get("what") or "")
        fname = os.path.basename(what) if t.get("tool") in ("write", "edit", "read") else ""
        if t.get("tool") == "write":
            txt = _pick(seed, "tw", ["It is writing {f}.", "There goes {f}.", "First draft of {f}, saved."])
        elif t.get("tool") == "edit":
            txt = _pick(seed, "te", ["A fix to {f}.", "It is editing {f}."])
        elif t.get("tool") == "read":
            txt = _pick(seed, "tr", ["It is reading {f} again.", "Back to {f} for another look."])
        elif t.get("tool") == "bash":
            if not t.get("ok"):
                txt = _pick(seed, "tf", ["That command failed.", "An error in the sandbox. The clock keeps running."])
            elif re.search(r"\b(test|check|assert|verify)", what, re.I) or re.search(r"python3?\s", what):
                txt = _pick(seed, "tt", ["It is testing its own work in the sandbox.", "It runs its own check before it submits.", "A test run in the sandbox."])
            elif re.search(r"\b(cc|gcc)\b", what):
                txt = _pick(seed, "tc", ["It compiles the C.", "Into the compiler."])
            else:
                txt = _pick(seed, "tb", ["A command in the sandbox.", "It pokes around in the workspace."])
        else:
            return None
        sp, wr = two(txt, f=fname or {"write": "a file", "edit": "the file", "read": "the brief"}.get(t.get("tool"), "")) if "{f}" in txt else (txt, bwrite(txt))
        say("announcer" if i % 2 else "analyst", an if i % 2 else al, "a", sp, wr)
        return {"item": None, "lines": L}
    if seg == "benchclock":
        try:
            m = int(g("m", "0"))
        except ValueError:
            return None
        if m not in (1, 2, 4, 6):
            return None
        say("announcer", an, "a", (f"{num(m)} minutes left on the clock." if m > 1 else "One minute left. Whatever is saved is the submission."),
            f"{m} minutes left on the clock." if m > 1 else "One minute left. Whatever is saved is the submission.")
        return {"item": None, "lines": L}
    if seg == "benchend":
        r = d.get("result") or {}
        if d.get("phase") != "done" or not r:
            return None
        checks = r.get("checks") or {}
        k = int(r.get("passed") or 0)
        failed = [c for c, v in checks.items() if not v]
        if r.get("status") == "resolved":
            t = _pick(seed, "br", ["All five checks pass. Resolved!", "Five for five. That design is resolved!", "Every check green. {m} resolves it!"])
            say("announcer", an, "a", t.format(m=model), t.format(m=d.get("model") or ""))
        else:
            low = lambda c: c if re.match(r"^[A-Z]{2,}", c) else c[:1].lower() + c[1:]
            def joined(xs):
                xs = list(xs)
                return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
            more = len(failed) > 3
            fl_s = joined([bsay(low(c)) for c in failed[:3]]) + (", and more" if more else "")
            fl_w = joined([low(c) for c in failed[:3]]) + (", and more" if more else "")
            say("announcer", an, "a", (f"{num(k)} of five checks. " if k else "Zero of five. ") + (f"It missed {fl_s}." if failed else ""),
                (f"{k} of 5 checks. " if k else "0 of 5. ") + (f"It missed {fl_w}." if failed else ""))
        stop = r.get("stop")
        why = {"time limit": "It used the full eight minutes.", "request limit": "It spent all twelve requests.",
               "output limit": "It ran out of output room mid answer.", "finished": "It finished with time to spare."}.get(stop, "")
        ty = d.get("tally") or {}
        own = d.get("kind") == "workshop"                      # the show's own briefs: no comparing with the leaderboard
        when = "of our own briefs" if own else "this round"
        tl = f" That makes {num(ty.get('resolved', 0))} resolved of {num(ty.get('done', 0))} {when}." if ty.get("done") else ""
        tlw = f" That makes {ty.get('resolved', 0)} resolved of {ty.get('done', 0)} {when}." if ty.get("done") else ""
        if own:
            say("analyst", al, "b", (why + tl).strip(), (why + tlw).strip())
            return {"item": None, "lines": L}
        say("analyst", al, "b", why + tl + " " + _board_line(B.get("board"), seed), why + tlw + " " + _board_line(B.get("board"), seed, True))
        return {"item": None, "lines": L}
    if seg == "benchreplay":
        hist = B.get("history") or []
        try:
            j = int(g("h", "0"))
        except ValueError:
            return None
        if not 0 <= j < len(hist):
            return None
        h = hist[j]
        k = int(h.get("passed") or 0)
        t = _pick(seed, "rp", ["From the bench: {m} against brief {n}, {t}.", "Earlier on Steve Bench: {t}, with {m} at the controls."])
        say("announcer", an, "a", t.format(m=model_say(h.get("model")), n=num(h.get("n") or 1), t=bsay(h.get("title"))),
            bwrite(t.format(m=h.get("model") or "", n=h.get("n") or 1, t=h.get("title") or "")))
        verdict = "Resolved, all five checks." if h.get("status") == "resolved" else f"{num(k)} of five checks."
        say("analyst", al, "b", verdict + " " + _pick(seed, "rq", ["It used {r} requests and about {s} seconds.", "{r} requests, {s} seconds on the clock."]).format(
            r=num(h.get("requests") or 0), s=num(int(h.get("seconds") or 0))),
            ("Resolved, all five checks." if h.get("status") == "resolved" else f"{k} of 5 checks.") + f" {h.get('requests') or 0} requests, {int(h.get('seconds') or 0)} seconds.")
        return {"item": None, "lines": L}
    return None


# ---------------- Qwen 4 drafting CAD, live (forge/b3d.py writes out/qwen/live.json) ----------------
def _rounds(n):
    n = int(n or 0)
    return "one round" if n == 1 else f"{num(n)} rounds" if n else "its rounds"


def _qlive():
    try:
        return _jl(_p("qwen", "live.json")) or {}
    except Exception:
        return {}


def cad_beat(seg, g, seed, say, L, i):
    from . import b3d
    d = _qlive()
    if not i or (seg != "cadverdict" and (int(d.get("id") or 0) != int(i) or d.get("kind") not in ("cad", "cadlook", "cadpack"))):
        return None
    it = items().get(int(i))
    if not it:
        return None
    nm = name_say(it["name"])
    need = int(b3d.conf()["good_score"])
    one = lambda t: say("qwen", QWEN, "line", t, caption(_caps(t)))
    if seg == "cadintro":
        old = _cad().get(str(int(i))) or {}
        if old.get("ok") and old.get("scale") == 10 and old.get("score"):
            one(f"Back to the {nm}. Last time it got {num(old['score'])} out of ten; it needs {num(need)}.")
        else:
            one(f"Writing the {nm} in build one two three D. Up to {num(int(b3d.conf()['rounds']))} rounds.")
        return {"item": facts(i), "lines": L}
    rs = d.get("rounds") or []
    if seg == "cadround":
        try:
            r = int(g("r", "0"))
        except ValueError:
            return None
        x = next((z for z in rs if int(z.get("r") or 0) == r), None)
        if not x:
            return None
        if not x.get("ok"):
            err = str(x.get("err") or "")
            short = re.sub(r"\(line \d+:.*\)$", "", err).split(":", 1)[0].strip() or "an error"
            one(f"Round {num(r)} does not build: {speak(short)}. Fixing it.")
        else:
            sc = x.get("score")
            miss = own(sentence(str(x.get("missing") or ""), 90)).rstrip(".")
            todo = f" Still wrong: {miss[:1].lower() + miss[1:]}. Fixing it." if miss and miss.lower() not in ("none", "nothing") and sc and sc < need and r < int(d.get("of") or 3) else ""
            one((f"Round {num(r)}: {num(sc)} out of ten." if sc else f"Round {num(r)} builds.") + todo)
        return {"item": None, "lines": L}
    if seg == "cadverdict":                               # from cad.json, so it still works once the next item has started
        rec = _cad().get(str(int(i)))
        if not isinstance(rec, dict):
            return None
        rv = _review().get(str(int(i))) or {}
        rv = rv if G.same_cad(rec, rv) else {}
        if rec.get("ok"):
            x = own(rv.get("line"))
            if x:
                say("qwen", QWEN, "line", speak(x), x)
            else:
                sc = G.ten(rv)
                one(f"{num(sc)} out of ten." + ("" if (sc or 0) >= need else " It goes again later.") if sc else "Done.")
        else:
            one("No valid solid this time. It goes again later.")
        return {"item": None, "lines": L}
    return None


# ---------------- one idea built live, start to finish (forge/showcase.py) ----------------
def build_beat(g, say, L):
    """One thing said during the live build: entry k of out/showcase_live.json's "talk" (or c of its "code"), already written by Qwen 4."""
    d = _jl(_p("showcase_live.json")) or {}
    try:
        n, k, c = int(g("n", "0")), int(g("k", "-1")), int(g("c", "-1"))
    except ValueError:
        return None
    if g("b"):                                             # silences are not filled any more
        return None
    T = d.get("talk") or []
    if c >= 0:                                             # while it writes the CAD
        T = [{"r": "qwen", "t": x} for x in d.get("code") or []]; k = c
    if d.get("n") != n or not 0 <= k < len(T):
        return None
    x = own(T[k].get("t"), 260); an, al = booth_names(); r = T[k].get("r")
    if x:
        say(r if r in ("announcer", "analyst") else "qwen", an if r == "announcer" else al if r == "analyst" else QWEN, "line", speak(x), x)
    return {"item": facts(int(d["id"])) if d.get("id") else None, "lines": L}


# ---------------- Qwen 4 judges the ideas as text, before anything is drawn (forge/ideajudge.py) ----------------
_SEED = {"v": None}


def idea_facts(v, after=False):
    """The item card for an idea in its hearing: as it came in, or as Qwen rewrote it."""
    from . import scoring, ideajudge
    if _SEED["v"] is None:
        from .ideas import seed_items
        _SEED["v"] = {int(x["id"]): x for x in seed_items()}
    i = int(v["id"])
    x = dict(_SEED["v"].get(i) or items().get(i) or {})
    if not x:
        return None
    if after and v.get("item"):
        x.update({k: v["item"][k] for k in ("name", "concept", "room", "env", "freq", "size", *scoring.DIMS)})
    if after or v.get("v") == "keep":
        x["qwen"] = {"score": v["score"]}
    scoring.derive(x); ideajudge.weigh([x])
    return {"id": i, "rank": v.get("rank"), "name": x["name"], "concept": x["concept"], "cat": x.get("cat"), "room": x.get("room"), "batch": x.get("batch"),
            "freq": x.get("freqLabel"), "size": x.get("sizeLabel"), "env": x.get("envLabel"), "dims": [[k, DIM_NAMES[k], int(x.get(k) or 0)] for k in DIM_NAMES],
            "score": x.get("score"), "bom": x.get("bom"), "retail": x.get("retail"), "margin": x.get("margin"), "proto": x.get("proto"),
            "battery": x.get("battery"), "viral": x.get("viral"), "img": False, "pipe": progress(i)}


def idea_beat(seg, g, seed, say, L, i):
    """The idea hearing was retired on Dec 5 (the list is rewritten by hand now, data/ideas_v4.jsonl)."""
    return None
