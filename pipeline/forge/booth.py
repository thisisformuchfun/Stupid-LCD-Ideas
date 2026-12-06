"""The announcers: two voices that say, in a few words, what is happening on the stream and what the agent is working on.

Since Dec 5 nothing here is written to be funny, and nothing is said just to fill a silence. The page (forge/_dash.html)
asks for the next line when the booth has been quiet for a few seconds: /api/beat?seg=call&c=<scene>&id=<item>&k=<counter>.
A line comes back only when there is something to say:

  now     what Qwen 4 is doing this second: thinking, the build123d operation it just wrote (and what that operation is),
          building, checking its own views, an error it is fixing, the score of the last round
  reset   one sentence for whoever just tuned in, at most every 90 seconds
  facts   a number from the run, at most once a minute: products through the line, valid CAD models, the power bill

The first announcer (show.announcer, "Vic") says what is happening; the second (show.analyst, "Penny") explains it.
While the host is talking or has just spoken (forge/host.py, the chime-in app) the booth stays out of his way: the page
holds its lines, and what the announcers say to him comes from host.py, not from here.
"""
import os, re, threading, time
from .util import cfg, out, jload, log, ROOT


def names():
    c = cfg().get("show") or {}
    return str(c.get("announcer") or "Vic"), str(c.get("analyst") or "Penny")


AN, AL = "Vic", "Penny"


def pack_item(it, what, live=None, n=8, extra=""):
    """Retired Dec 5 (Qwen 4 used to write jokes about each object here). Kept so older callers do not break."""
    return 0


def pack_show(turn, n=10):
    return 0


# ---------------- what is true right now ----------------
_F = [0.0, None]


def facts():
    if _F[1] and time.time() - _F[0] < 20:
        return _F[1]
    from . import show
    o = lambda *p: os.path.join(ROOT, cfg().get("out_dir", "out"), *p)
    e = jload(o("energy.json"), {}) or {}
    usd = float(e.get("wh") or 0) / 1000 * float((cfg().get("electricity") or {}).get("usd_per_kwh", 0.25))
    s = jload(o("showcase.json"), {}) or {}
    cad = show._cad()
    done = s.get("done") or []
    _F[0] = time.time()
    _F[1] = {"built": len(done), "renders": len(show._images()["final"]), "cad": sum(1 for x in cad.values() if isinstance(x, dict) and x.get("ok")),
             "usd": usd, "total": len(show.items()) or 10000,
             "avg": (sum(int(x.get("s") or 0) for x in done[-20:]) / max(1, len(done[-20:]))) if done else 0}
    return _F[1]


# ---------------- the code as it is written: which operation, and what it is ----------------
# (pattern, what is happening, what that operation is). One of the two is said, in turn.
OPS = [
    (r"\blcd\s*=|\bscreen\s*=", "It is placing the screen now.", "The screen is a thin slab set into the surface, checked afterwards to touch the body."),
    (r"\btrim\s*=", "It is adding the trim parts: handles, lids, caps.", "Trim is a second part with its own material, so the model is not one gray block."),
    (r"\bbody_material\s*=|\btrim_material\s*=", "It is choosing the materials.", "The material and color it names here become the textures on the finished model."),
    (r"\bfillet\s*\(", "It is rounding the edges with a fillet.", "Fillets fail more often than any other step, so it keeps the radius small."),
    (r"\bchamfer\s*\(", "It is cutting a chamfer on the edges.", "A chamfer is a flat bevel, usually forty five degrees."),
    (r"\brevolve\s*\(", "It is revolving a profile around the axis.", "A revolve makes turned shapes: bottles, cups, knobs."),
    (r"\bloft\s*\(", "It is lofting between two outlines.", "A loft stretches a surface from one cross section to another."),
    (r"\bsweep\s*\(", "It is sweeping a profile along a path.", "A sweep makes handles, tubes and anything that bends."),
    (r"\bextrude\s*\(", "It is extruding a sketch into a solid.", "An extrude pulls a flat drawing to a set depth."),
    (r"\boffset\s*\(|openings\s*=", "It is hollowing the body into a shell.", "A shell leaves walls only, which is where electronics would go."),
    (r"\bPolarLocations\s*\(", "It is repeating a feature around a circle.", "A polar pattern: one feature, copied at equal angles."),
    (r"\bGridLocations\s*\(", "It is repeating a feature on a grid.", "A grid pattern: one feature, copied in rows and columns."),
    (r"\bmirror\s*\(", "It is mirroring half the shape.", "Mirroring guarantees the two sides are symmetric."),
    (r"\bTorus\s*\(", "It is adding a torus, a ring shape.", "A torus takes two radii: the ring and the tube."),
    (r"\bSphere\s*\(", "It is adding a sphere.", "A sphere is the simplest solid: one radius."),
    (r"\bCone\s*\(", "It is adding a cone.", "A cone takes two radii and a height; a taper is a cone with both."),
    (r"\bCylinder\s*\(", "It is adding a cylinder.", "A cylinder is a radius and a height; most round parts start as one."),
    (r"\bBox\s*\(", "It is blocking out the shape with a box.", "Most models start as a box that is then cut and rounded."),
    (r"Mode\.SUBTRACT|(?<!=)\s-=\s", "It is cutting material away.", "A cut models the hole as a solid and subtracts it."),
    (r"\bBuildSketch\b", "It is drawing a flat sketch first.", "The sketch gets its third dimension in the next step."),
]
_OPS = [(re.compile(a), b, c) for a, b, c in OPS]


def _live():
    return jload(os.path.join(ROOT, cfg().get("out_dir", "out"), "qwen", "live.json"), {}) or {}


_POS = {}                                                  # (item, round) -> how much of its program has been called already
_ONCE = {}                                                 # things said once per item, round and phase


def _once(key):
    if key in _ONCE:
        return False
    _ONCE[key] = time.time()
    while len(_ONCE) > 600:
        _ONCE.pop(next(iter(_ONCE)))
    return True


def _code_call(d):
    """The newest operation in the code Qwen 4 is writing, as (what, why) pairs, newest first."""
    code = re.sub(r"^[\s\S]*?```(?:python|py)?[ \t]*\n", "", str(d.get("text") or "")).split("```")[0] if d.get("phase") == "writing" else ""
    if len(code) < 40:
        return []
    key = (d.get("id"), d.get("round")); tok = int(d.get("tok") or 0); p0 = _POS.get(key, 0)
    new = code[-max(300, min(len(code), (tok - p0) * 5)):] if p0 else code[-900:]      # about four characters a token
    _POS[key] = tok
    while len(_POS) > 60:
        _POS.pop(next(iter(_POS)))
    hit = []
    for rx, what, why in _OPS:
        m = None
        for m in rx.finditer(new):
            pass
        if m:
            hit.append((m.start(), what, why))
    return [(w, y) for _, w, y in sorted(hit, key=lambda h: -h[0])]


def _n(x):
    from .show import num
    return num(int(x))


def _now_cad(d, nm):
    """What Qwen 4 is doing on this item right now: [(role, text)], most pressing first. Each thing is said once."""
    L = []; i = d.get("id"); ph = d.get("phase"); r, of = int(d.get("round") or 1), int(d.get("of") or 3)
    rs = d.get("rounds") or []
    if rs:
        x = rs[-1]; rk = (i, "res", x.get("r"))
        if x.get("ok") and x.get("score") and _once(rk):
            miss = str(x.get("missing") or "").strip().rstrip(".")
            L.append(("announcer", f"Round {_n(x['r'])} built. Qwen 4 scores its own model {_n(x['score'])} out of ten."))
            if miss and miss.lower() not in ("none", "nothing"):
                L.append(("analyst", f"What it found missing: {miss[:90].lower()}."))
        elif not x.get("ok") and _once(rk):
            err = re.sub(r"\(line \d+:.*\)$", "", str(x.get("err") or "")).split(":", 1)[0].strip() or "an error"
            L.append(("announcer", f"Round {_n(x['r'])} did not build: {err[:60]}. It reads the error and rewrites that part."))
    if ph == "thinking" and _once((i, r, "think")):
        L.append(("announcer", f"Qwen 4 is planning the {nm}: sizes in millimeters, the main shapes, where the screen goes."))
    if ph == "writing":
        if _once((i, r, "write")):
            L.append(("announcer", f"It is writing the build123d program now, round {_n(r)} of {_n(of)}. The code on screen is live."))
        for what, why in _code_call(d):
            k = (i, r, what)
            if _once(k):
                L.append(("announcer", what))
                if _once(("why", what)) or _once((i, "why", what)):
                    L.append(("analyst", why))
                break
    if ph == "building" and _once((i, r, "build")):
        L.append(("announcer", "The program is running. Either a valid solid comes out, or an error."))
        L.append(("analyst", "Four checks follow: valid solids, screen touching the body, screen size, overall size."))
    if ph == "looking" and _once((i, r, "look")):
        L.append(("announcer", "It built. Qwen 4 now compares four views of its model with the product picture."))
    return L


RESET = {"cad": "If you just joined: an AI is engineering the {nm} as a real CAD model, live. The code is on screen.",
         "build": "If you just joined: one AI takes the {nm} from a sentence to a finished 3D model, live.",
         "bench": "If you just joined: this is SteveBench. The model has eight minutes to solve an engineering brief, with no help.",
         "": "If you just joined: ten thousand everyday objects, each designed with a built-in screen by one AI on one graphics card."}


def _facts_lines(f):
    from .show import money
    L = []
    if f["built"]:
        L.append(("analyst", f"{_n(f['built'])} products are through the line so far, {_n(f['cad'])} with a valid CAD model."))
        if f["avg"] > 30:
            L.append(("analyst", f"A product takes about {_n(max(1, round(f['avg'] / 60)))} minutes from brief to model."))
    if f["usd"] >= 0.5:
        L.append(("analyst", f"Electricity for the graphics card so far: {money(round(f['usd'], 2))}."))
    L.append(("analyst", "One RTX 4090 does all of it: Qwen 4 judges and engineers, Z-Image draws."))
    L.append(("analyst", "Every model ends up as a STEP file and code that anyone can download."))
    return L


# ---------------- which one is next ----------------
_LOCK = threading.Lock()
_ANS = {}                                                  # request -> answer, so the same request gets the same one
_LAST = {"reset": 0.0, "facts": 0.0, "fi": 0}


def call(g):
    """The next thing the booth has to say: [(role, text)] with one or two short lines, or None when there is nothing new."""
    from . import show
    scene = g("c", "")
    try:
        i, k = int(g("id", "0") or 0), max(0, int(g("k", "0") or 0))
    except ValueError:
        return None
    key = (scene, i, k, g("s", "")[:12])
    with _LOCK:
        if key in _ANS:
            return _ANS[key]
        it = show.items().get(i) or {}
        nm = show.name_say(it["name"]) if it else "next product"
        d = _live(); d = d if int(d.get("id") or 0) == i else {}
        now = time.time(); ans = None
        if d and scene in ("cad", "build") and str(d.get("kind") or "").startswith("cad"):
            L = _now_cad(d, nm)
            if L:
                ans = L[:2]
        if ans is None and now - _LAST["reset"] > 90:
            t = RESET.get(scene if (it or scene == "bench") else "", RESET[""]) if scene in RESET else RESET[""]
            if "{nm}" in t and not it:
                t = RESET[""]
            _LAST["reset"] = now; ans = [("announcer", t.format(nm=nm))]
        if ans is None and now - _LAST["facts"] > 60 and scene != "bench":
            F = _facts_lines(facts())
            if F:
                _LAST["facts"] = now; ans = [F[_LAST["fi"] % len(F)]]; _LAST["fi"] += 1
        _ANS[key] = ans
        while len(_ANS) > 400:
            _ANS.pop(next(iter(_ANS)))
        return ans
