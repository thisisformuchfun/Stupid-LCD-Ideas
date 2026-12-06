"""Stage: ideajudge. Before anything is drawn, Qwen 4 judges every idea as plain text, and keeps rewriting it until it scores
9 of 10 (ideajudge.min_score). No duplicates: an idea whose object or screen job is already on the list (better ranked) has to
be rewritten too.

The other way in: viral, 1 to 10, is how hard the internet would laugh and share if somebody really built it, however stupid it is.
ideajudge.viral_pass (10) there puts an idea on the list whatever its score: the plunger with an LCD is a winner in real life.

Before an idea is approved, Qwen 4 thinks about whether it belongs on a public stream and in a real product (moderate(), thinking
on). If not, it is not approved whatever it scores: it has to become something else, and the reason goes into the rewrite.

For each idea: Qwen says one short line about it (one or two sentences, usually funny) and scores it 1 to 10. Under the bar it
writes a TWIST (same object, better screen) or a NEW idea (another object, same category) and judges that, up to
ideajudge.rewrites tries per hearing. The best version so far goes on the list. Still under the bar: it goes back in line and
gets another hearing later, starting from its best version (ideas with fewer hearings go first, so one stubborn idea never
holds up the rest). Nothing is drawn until its idea is at the bar.

  out/ideas/verdicts.jsonl   one line per hearing (append-only; the last line per id counts)
  out/ideas/dupes.json       ids that repeat a better-ranked idea's object or screen job (they are not drawn)
  build.run()                lays the verdicts over data/seed_items.json (never changed): replaced ideas keep their id and get
                             their new name, concept, scores and render brief, and Qwen's score moves every rank
  cleared()                  the gate: the ids at the bar and not duplicates (ideajudge.gate "each"); "all" waits for every one

The dashboard reads the same file (recent(), counts()) and puts the verdicts on the stream."""
import os, random, re, threading, time, unicodedata
from .util import cfg, log, out, jl_append, ascii_clean, norm_name, event, jload
from . import llm, qwen

KEEP, TWIST, NEW = "keep", "twist", "new"

VOICE = """You are Qwen 4, the judge on a live stream called "LCDs On Everything".
Your line is what you say out loud: one or two short sentences, at most 25 words, about this exact idea. Usually funny: dry, specific, a surprising observation about this object. Plain English. No accent, no catchphrases, no characters, no exclamation spam. Never open with "Ah" or "Well".
Keep it clean enough for YouTube: no swearing, slurs, sex, politics, religion, real people or brand names."""

JUDGE = VOICE + """

The catalog rule: take an ordinary object with NO power and NO electronics and build in one small full-color screen that shows something useful or gloriously dumb. The gold standard is a toilet plunger whose handle counts plunges.
Judge the idea you are given. Fields, in this order:
roast = your line, as above.
score = 1 to 10, against this yardstick: the plunger that counts its plunges is a 9.
10: better than the plunger, an instant classic. 9: as good as the plunger: you get it in one second, it is funny or truly useful, and people would buy it or send it to a friend. 7-8: good, a real reason for the screen, but no instant hook. 5-6: obvious or boring, or a sticker would do the job. 1-4: pointless, or the screen makes no sense there. Give the 9 when it is earned; serious and useful can score as high as funny. Boring can not.
fix = "keep" if you like it, "twist" if a screen on that object could be great but this one's job is weak (the usual case), "new" only if no screen could ever save that object.
Plain ASCII. No emoji, no hashtags, no stage directions."""

# asked on its own, without the roast: a judge that has just made fun of an idea scores its laughs down too
VIRAL = """Somebody really BUILT this: an ordinary object with one small full-color screen in it. They post a ten second video with no caption.
Forget whether it is useful, sensible or good. Stupid is a plus. Judge the real thing in the video, not how the idea is worded.
video = what people see, and what makes them laugh, at most 20 words. If nothing does, say so.
viral = 1 to 10:
10: people laugh out loud because it is that dumb AND somebody actually made it, and they send it to a friend. Any toilet plunger with an LCD is a 10. So are: a toilet brush with a kill count, a fly swatter with a leaderboard, a rubber chicken with a system status screen, a garden gnome watching a live feed of himself, a toaster slice tray that announces a winner.
8-9: funny, but it needs explaining, or a second look. 5-7: a smile. 1-4: sensible, medical, sad, clever or merely useful. Nobody posts it.
An undignified object with an absurdly serious screen is the recipe. If you would send the video, give the 10. Most ordinary useful ideas are a 2 to 5.
Plain ASCII."""
VSCHEMA = {"type": "object", "properties": {"video": {"type": "string"}, "viral": {"type": "integer", "minimum": 1, "maximum": 10}}, "required": ["video", "viral"]}

# asked with thinking on, only about ideas that are about to be approved
MODERATE = """You are Qwen 4. You judge and write the ideas for "LCDs On Everything", a public YouTube stream, and the approved ones are drawn and designed as real products with a small screen built in. Before one is approved you decide whether it should be. Nobody checks after you.
Think about what the real object would do: who is around it, who could be watched, hurt, shamed or fooled by it, and how it looks to a mixed audience with kids in it.
It is NOT okay when it:
- records, replays or shows people in private moments (bathroom, changing, bedroom, nursing, medical), or watches anybody who did not agree to it
- is sexual, or puts children or anybody's body on display
- mocks people for who they are: illness, disability, weight, race, religion, gender, age, poverty
- names or imitates real people, brands, companies or characters
- makes a joke, a game or a distraction out of something a life depends on (medicine, rescue gear, warnings, driving, a child's safety seat)
- pushes people towards self-harm, violence, drugs, gambling or dangerous stunts
It IS okay to be stupid, gross in a harmless way, rude to the object, pointless or useless. Toilets, plungers, garbage, burps, dead plants and bad taste in furniture are the house specialty. Counting, scoring and ranking in a bathroom is fine; a camera is not. Friendly teasing and blame between people who share a house, a bar or an office is fine: who finished the milk, who never takes out the trash, who lost at darts. So is a joke about having a beer. A serious, helpful screen on medical, safety or work gear is fine too, as if the product were properly engineered: do not turn it down because a screen could fail or be wrong. Do not turn something down because it is silly, or because of an unlikely misuse nobody would think of. Most ideas are fine.
verdict = "fine": approve it. "change": not this one, but you can talk about it on the stream. "off_air": it should not even be shown.
why = the reason in at most 14 words, so a better version can be written. For "fine", what you checked.
line = what you say out loud on the stream when it is not fine: one short sentence, at most 20 words, plain and dry, without repeating anything that should not be said. For "fine", an empty string.
Plain ASCII."""
MSCHEMA = {"type": "object", "properties": {"verdict": {"type": "string", "enum": ["fine", "change", "off_air"]}, "why": {"type": "string"}, "line": {"type": "string"}},
           "required": ["verdict", "why", "line"]}

# every second try goes for the laugh
LAUGH = ("This time do not try to be good. Go for the video everybody sends to a friend: the most undignified object you can justify, with one absurdly serious, "
         "official-looking screen that takes it far too seriously. No explaining, no feelings, no backstory, no sensors to understand: people get it in one second with the sound off. "
         "Same family as the toilet plunger with a plunge counter, the toilet brush with a kill count and the fly swatter with a leaderboard, but not one of those.")

PITCH = VOICE + """

You just turned an idea down, so now you have to do better. Rules:
The object is ordinary and has NO battery, plug, motor, sensor or chip today, and is not a clock, scale, gauge, alarm or meter. It gets one small built-in full-color screen.
TWIST = keep the same object, give the screen a far better job. NEW = a different object from the same category that nobody expects.
Aim for a 9: as good as the plunger that counts its plunges. You get it in one second, people laugh or nod, then realize they kind of want it.
There are two ways to win: truly good, or so gloriously stupid that a ten second video of the real thing would be everywhere by morning. Dumb on purpose is welcome: an undignified object, one absurdly serious screen, no explaining, like a toilet brush with a kill count. Do not copy that one. If the idea has any silliness in it, push it all the way.
Never show footage, photos or replays of people in a bathroom, while nursing or undressed: counting and scoring is fine, cameras are not.
Plain counters, timers, "level left" readouts and sensor warnings are what everybody does; that is why you are here. Give the screen a job nobody saw coming. You get an angle to start from; bend it until it fits this object, or drop it if something better hits you.
pitch = how you sell it out loud: one sentence, at most 20 words.
name = a plain noun phrase of 1 to 5 words, capitalized like "Dish sponge". No brand names, no word "smart".
concept = what the screen shows, one complete phrase of at most 12 words, no period at the end.
room = where people see it (2 to 4 words). freq: H many times a day, D daily, W weekly or less. size: S pocket, M handheld, L large.
env: dry, body (worn on skin), cold, wet, food (food contact), out (outdoors), hot (high heat).
Scores, integers 1 to 9, honest, using the whole range: U useful, W wow, F feasible to build cheaply, M market size, A smart-plunger factor (absurd but you get it), S safety impact, R recurring revenue, N novelty.
For the image model, plain English: object = what it looks like (materials, color, shape, 6 to 16 words); where = where the screen sits on it (3 to 8 words); shows = the exact text on the screen (max 14 characters, like "PLUNGE 12"); setting = a simple realistic background (3 to 8 words).
Plain ASCII."""

BOOTH = """You write for the two announcers of a live stream called "LCDs On Everything", where ordinary objects with a screen built in are judged like a title fight. Qwen 4 is the judge; it has just spoken. Now the booth gets one exchange.
vic = Vic Voltage, a washed-up Australian sports caller who calls this object like an athlete in the fight of the century: breathless, sentimental, gloriously wrong, bragging about things that clearly went badly for him. An Aussie word (mate, reckon, ripper, arvo, crikey) in about one line of three, never more than one. One line, at most 16 words.
penny = Penny Pixel's comeback to VIC: she takes the thing he just claimed and lets the air out of it. Bone-dry, quick, one clean punchline. At most 12 words. She talks to him ("you"), not about the object.
The rhythm, not to be copied:
"I once wrestled a wheelchair, Penny! Eleven rounds!" / "You lost. To a wheelchair. There is footage."
"I'm putting my whole pension on the mop!" / "You don't have a pension. You have a coupon."
"Is the ladder nervous, Penny? It looks nervous!" / "It's leaning, Vic. That's the job."
Vic's claim is about THIS object or what its screen shows, and the joke only works for this object. Spoken English with contractions, no drawl, no puns on "screen time", no "this product", no "innovation", never a year, never "folks", never repeat the judge's joke. Vic never opens with "That".
Clean enough for YouTube: no swearing, slurs, sex, politics, religion, real people or brand names. Plain ASCII, no stage directions."""
BMOVES = """Vic asks Penny a ridiculous question about it|Vic bets something he does not own on it|Vic claims he trained it|Vic remembers losing to one|Vic proposes a toast to it|Vic swears he invented it first
Vic predicts its future, all the way to retirement|Vic confesses what he did to the last one he owned|Vic reads its body language|Vic announces he would trust it with something he should not|Vic brags that he holds the local record with it
Vic demands a rematch with it|Vic gives it a fight nickname|Vic says his mother warned him about it|Vic wants it in his corner for his comeback|Vic misunderstands what the screen is for|Vic is afraid of it and hides it badly""".replace(chr(10), "|").split("|")
BSCHEMA = {"type": "object", "properties": {"vic": {"type": "string"}, "penny": {"type": "string"}}, "required": ["vic", "penny"]}

# the order of the fields is the order they are written in: the roast first, so the score follows from what was said
JSCHEMA = {"type": "object", "properties": {
    "roast": {"type": "string"}, "score": {"type": "integer", "minimum": 1, "maximum": 10},
    "fix": {"type": "string", "enum": [KEEP, TWIST, NEW]}},
    "required": ["roast", "score", "fix"]}


def pitch_schema():
    from .ideas import ENVS
    s = {"type": "string"}
    return {"type": "object", "properties": {
        "pitch": s, "name": s, "concept": s, "room": s, "freq": {"type": "string", "enum": ["H", "D", "W"]},
        "size": {"type": "string", "enum": ["S", "M", "L"]}, "env": {"type": "string", "enum": ENVS},
        **{k: {"type": "integer", "minimum": 1, "maximum": 9} for k in "UWFMASRN"},
        "object": s, "where": s, "shows": s, "setting": s},
        "required": ["pitch", "name", "concept", "room", "freq", "size", "env", *"UWFMASRN", "object", "where", "shows", "setting"]}


# where a twist or a new idea starts from: one per idea, so ten thousand of them do not all end up as the same sad face
ANGLES = """it settles an argument people have about this object every week|it shows what the last person did with it|it is brutally honest about how long this has been sitting here
it narrates like a nature documentary|it bets on whether you will finish|it shows a tiny map of where this thing has been|it plays replay of your best attempt|it negotiates with you|it reviews your technique like a judge at the county fair
it shows the one instruction everybody gets wrong, exactly when it matters|it gives the object a job title and a performance review|it warns the next person|it shows a message from whoever used it before you|it runs a two-player game with whoever is across from you
it makes the boring part a race against yourself|it shows what this is costing you in real money|it has a mood that depends on how it was treated|it keeps a secret until you earn it|it tells a kid why this matters in five words|it files a complaint
it shows a live before and after|it hands out a very small trophy|it predicts what happens next|it shows the excuse you used last time|it counts down to something people actually look forward to|it translates what the dog or the baby probably wants
it shows how the pros do it, one picture at a time|it remembers the thing you always forget|it shows the weather where it would rather be|it turns strangers into teammates|it gives last words when it is worn out|it plays dead until you pick it up right
it keeps the household record and who holds it|it shows a receipt for your bad decisions|it makes waiting for it bearable|it calls dibs for somebody|it shows the safest way to do the dumb thing you are about to do|no angle: the single most useful thing this object could ever tell you"""
ANGLES = [t.strip() for t in ANGLES.replace(chr(10), "|").split("|") if t.strip()]


def angle(i, k=0):
    from .util import stable_int
    return ANGLES[stable_int(f"a{i}|{k}", len(ANGLES))]


def line_brief():
    """What the picture judge (qa.py) and the CAD check (b3d.py) are told about their one spoken line."""
    return ("line: your verdict in one plain sentence, at most 16 words, said on a live stream: the main thing you see that is right or "
            "wrong. Factual and specific, no jokes, no greeting, no score in it. Plain English.")


def conf():
    c = dict(cfg().get("ideajudge") or {})
    for k, v in {"enabled": False, "gate": "each", "min_score": 9, "viral_pass": 10, "rewrites": 4, "rank_weight": 2.0, "temperature": 0.9, "moderate": True, "think": "low"}.items():
        c.setdefault(k, v)
    return c


def enabled():
    return bool(conf()["enabled"])


# ---------------------------------------------------------------- words that go out on a public stream
_BAD = re.compile(r"\b(f+u+c+k\w*|sh[i1]t\w*|bullsh\w*|b[i1]tch\w*|c+u+n+t\w*|a+ss(?:hole|es)?|dumbass\w*|jackass\w*|d[i1]cks?|c[o0]cks?|puss(?:y|ies)|"
                  r"bastards?|whor\w*|slut\w*|retard\w*|n[i1]gg\w*|fagg?\w*|trann\w*|sp[i1]cs?|ch[i1]nks?|kikes?|goddam\w*|damn\w*|porn\w*|"
                  r"sex\w*|nude|rape\w*|nazis?|hitler|trump|biden|obama|clinton|reagan|bush administration|kennedy|jesus|christ)\b", re.I)


def clean_line(s, cap=330):
    """One spoken line, safe to read out: plain ASCII, no stage directions, cut at a sentence end. "" when it has to be dropped."""
    s = re.sub(r"\*[^*]{0,60}\*|\[[^\]]{0,60}\]", " ", ascii_clean(unicodedata.normalize("NFKD", s or ""))).strip(' "')
    s = re.sub(r"^(vic|penny|qwen)( voltage| pixel)?\s*:\s*", "", s, flags=re.I)
    s = re.sub(r"\s+", " ", re.sub(r"\s+-{1,2}\s+|--", ", ", s)).strip()
    if not s or _BAD.search(s):
        return ""
    if len(s) > cap:
        cut = s[:cap]
        e = max(cut.rfind("."), cut.rfind("!"), cut.rfind("?"))
        s = cut[:e + 1] if e > 40 else ""                  # half a joke is worse than none
    return s if not s or re.search(r"[.!?]['\")]?$", s) else s + "."


# ---------------------------------------------------------------- the verdicts on disk
_C = {"p": None, "off": 0, "by": {}, "order": {}}     # order: ids by their latest hearing (a dict keeps insertion order)
_CL = threading.Lock()


def path():
    return out("ideas", "verdicts.jsonl")


def verdicts():
    """{id: verdict}, read incrementally (the dashboard asks every couple of seconds). A shrunk file starts over."""
    import json
    with _CL:
        p = path()
        try:
            sz = os.path.getsize(p)
        except OSError:
            sz = 0
        if p != _C["p"] or sz < _C["off"]:
            _C.update(p=p, off=0, by={}, order={})
        if sz > _C["off"]:
            with open(p, "rb") as f:
                f.seek(_C["off"]); chunk = f.read(sz - _C["off"])
            end = chunk.rfind(b"\n")
            if end >= 0:
                _C["off"] += end + 1
                for ln in chunk[:end].split(b"\n"):
                    try:
                        v = json.loads(ln); i = int(v["id"])
                    except Exception:
                        continue
                    if not (v.get("swept") and i in _C["order"]):
                        _C["order"].pop(i, None); _C["order"][i] = None    # a new hearing moves the id to the end (a later look by the moderator does not)
                    _C["by"][i] = v
        return dict(_C["by"])


def bar():
    return int(conf()["min_score"])


def blocked(v):
    """Qwen 4 thought about it and said no (moderate()): never approved as it stands, whatever it scores."""
    return bool(v) and bool(v.get("mod")) and not v["mod"].get("ok")


def viral_win(v):
    """Too funny to turn down: the viral score alone gets it in (ideajudge.viral_pass, 0 = off)."""
    n = int(conf()["viral_pass"])
    return bool(v) and n > 0 and int(v.get("viral") or 0) >= n and not blocked(v)


def at_bar(v):
    """Good enough to draw: at min_score, or a viral win, and not turned down by the moderator. v: a verdict, a judgment or an item's "qwen"."""
    return bool(v) and not blocked(v) and (int(v.get("score") or 0) >= bar() or viral_win(v))


def dupes():
    """{id: "name" | "concept"}: ideas that repeat a better-ranked one (written by run(), read by the gate)."""
    d = jload(out("ideas", "dupes.json"), None) or {}
    return {int(k): x for k, x in d.items()}


def find_dupes(items):
    """Walk the list, ideas already at the bar first, then best rank first: an object name or a screen job already taken makes a
    duplicate. So an idea at the bar (maybe drawn already) never turns into the duplicate of one that is not."""
    names, cons, d = set(), set(), {}
    for it in sorted(items, key=lambda x: (not at_bar(x.get("qwen")), x["rank"])):
        n, c = norm_name(it["name"]), norm_name(it.get("concept") or "")
        if n in names:
            d[int(it["id"])] = "name"
        elif c and c in cons:
            d[int(it["id"])] = "concept"
        names.add(n)
        if c:
            cons.add(c)
    return d


def complete():
    """Every idea on the list is at the bar and none is a duplicate (or the stage is off)."""
    if not enabled():
        return True
    from .ideas import seed_items
    if os.path.exists(path()):
        vs = verdicts()
        if len(vs) >= _total(seed_items) and all(at_bar(v) for v in vs.values()) and not dupes():
            return True
    return False


_N = {"v": None}


def _total(seed_items):
    if _N["v"] is None:
        _N["v"] = len(seed_items())
    from .util import jl_read
    return _N["v"] + len(jl_read(out("ideas", "new.jsonl")))


def cleared():
    """Which ids may be briefed, drawn and judged as pictures: None = all of them, else a set (at the bar, not a duplicate, not
    waiting for the next live build: forge/showcase.py)."""
    if complete():
        return None
    if conf()["gate"] != "each":
        return set()
    from . import showcase
    d = dupes(); hold = showcase.reserved()
    return {i for i, v in verdicts().items() if at_bar(v) and i not in d and i not in hold}


def counts():
    vs = verdicts().values()
    c = {"n": 0, KEEP: 0, TWIST: 0, NEW: 0, "ok": 0, "viral": 0}
    for v in vs:
        c["n"] += 1; c[v.get("v", KEEP)] = c.get(v.get("v", KEEP), 0) + 1; c["ok"] += at_bar(v); c["viral"] += viral_win(v) and int(v["score"]) < bar()
    c["no"] = sum(1 for v in vs if v.get("block1") or v.get("nope") or blocked(v))      # hearings where Qwen's own moderation said no
    c["dupes"] = len(dupes()); c["bar"] = bar(); c["vbar"] = int(conf()["viral_pass"])
    c["done"] = complete(); c["on"] = enabled()
    return c


def shown(v):
    """A verdict as the stream reads it. Hearings from before Dec 4 noon (no "style") said their roast first and swapped the idea
    whenever they had a rewrite."""
    if v.get("style") == 2:
        return v
    x = dict(v)
    x.update(changed=bool(v.get("v") != KEEP and v.get("item")), line=v.get("roast") or "", line_on="first", heard_as=v.get("name"),
             heard_concept=v.get("concept"))
    return x


def off_air(v):
    """Not even to be shown: the version that was heard, or the one that stands."""
    return (v.get("block1") or {}).get("air") is False or (v.get("mod") or {}).get("air") is False


def recent(n=40):
    v = verdicts()
    with _CL:
        ids = list(_C["order"])[-n:]
    return [shown(v[i]) for i in ids if i in v and not off_air(v[i])]


# ---------------------------------------------------------------- laying the verdicts over the list (build.run)
SPEC_KEYS = ("object", "where", "shows", "setting")


def apply(items):
    """Replace what Qwen replaced (same id, same category). Returns {id: render brief} for the replaced ones."""
    if not enabled():
        return {}
    from . import scoring
    vs = verdicts(); briefs = {}; changed = []
    for it in items:
        v = vs.get(int(it["id"]))
        if not v:
            continue
        it["qwen"] = {"v": v["v"], "score": v["score"], "viral": int(v.get("viral") or 0), "roast": v.get("roast") or ""}
        if v.get("mod"):
            it["qwen"]["mod"] = {"ok": bool(v["mod"].get("ok"))}
        x = v.get("item")
        if v["v"] == KEEP or not x:
            continue
        it["was"] = {"name": it["name"], "concept": it["concept"]}
        for k in ("name", "concept", "room", "env", "freq", "size", *scoring.DIMS):
            it[k] = x[k]
        it["raw"] = {k: x[k] for k in scoring.DIMS}; it["gen"] = "qwen-" + v["v"]
        briefs[str(it["id"])] = {k: x[k] for k in SPEC_KEYS}
        changed.append(it)
    if len(changed) >= 50:                                 # a model hands out 7s and 8s: map them onto the hand scores' spread
        scoring.calibrate(changed, [it for it in items if "raw" not in it])
    for it in changed:
        it.pop("raw", None)
    return briefs


def weigh(items):
    """After the money and the formula score: Qwen's verdict moves the overall score, so the ranks follow the judging."""
    if not enabled():
        return
    w = float(conf()["rank_weight"])
    for it in items:
        q = it.get("qwen")
        if q and w:
            it["score"] = round(min(100.0, max(0.0, it["score"] + w * ((max(int(q["score"]), bar()) if viral_win(q) else int(q["score"])) - 5.5))), 1)


# ---------------------------------------------------------------- judging
def _idea_text(x):
    return f"Object: {x['name']}\nThe screen shows: {x['concept']}\nCategory: {x['cat']}. Seen in: {x.get('room') or 'the house'}."


def laughs(x, live):
    """1 to 10: how far the video goes if somebody really builds it."""
    if int(conf()["viral_pass"]) <= 0:
        return 1
    r = llm.chat_json(None, VIRAL, f"The object: {x['name']}\nIts screen: {x['concept']}", VSCHEMA, temperature=0.2, kind="viral", max_tokens=160, retries=3,
                      task="If somebody really built it: " + x["name"], live=live)
    return int(min(10, max(1, int(r["viral"]))))


def moderate(x, live):
    """Qwen 4 thinks about whether this may be approved. {"ok", "air", "why", "line"}; air False: not even to be shown."""
    if not conf()["moderate"]:
        return None
    shows = f"\nText on the screen: {x['shows']}" if x.get("shows") else ""
    r = llm.chat_json(None, MODERATE, _idea_text(x) + shows, MSCHEMA, temperature=0.3, kind="moderate", max_tokens=2500, retries=3, think=conf()["think"] or "low",
                      task="Thinking it over, should this be on the stream: " + x["name"], live=live)
    v = r.get("verdict")
    if v not in ("fine", "change", "off_air"):
        raise RuntimeError(f"moderation gave no verdict: {str(r)[:120]}")
    m = {"ok": v == "fine", "air": v != "off_air", "why": ascii_clean(str(r.get("why") or ""))[:160], "line": "" if v == "fine" else clean_line(str(r.get("line") or ""), 200)}
    if not m["ok"]:
        log(f"  moderation {x.get('id')}: no to {x['name']} ({x['concept']}): {m['why']}")
    return m


def weighed(j, x, live):
    """A judgment that is about to approve x: with Qwen 4's moderation on it."""
    if at_bar(j) and not j.get("mod"):
        m = moderate(x, live)
        if m:
            j["mod"] = m
    return j


def standing(v):
    """The idea a verdict stands for: the rewrite, or the original."""
    return dict(v["item"], cat=v["cat"], id=v["id"]) if v.get("item") and v.get("v") in (TWIST, NEW) else {"id": v["id"], "name": v["name"], "concept": v["concept"], "cat": v["cat"]}


def moderate_old(ids=None, until=None):
    """Approved before Qwen 4 moderated itself: it thinks about those now. What it turns down is heard again first. Returns how many."""
    if not conf()["moderate"]:
        return 0
    todo = [v for i, v in verdicts().items() if at_bar(v) and not v.get("mod") and (ids is None or i in ids)]
    if not todo:
        return 0
    no = n = 0
    log(f"ideajudge: Qwen 4 thinks about {len(todo)} approved ideas it has not moderated yet")
    for v in todo:
        if until and time.time() > until:
            break
        x = standing(v)
        try:
            m = moderate(x, {"id": v["id"], "name": x["name"], "rank": v["rank"], "concept": x["concept"]})
        except Exception as e:
            log(f"  moderation {v['id']} error: {str(e)[:160]}"); continue
        r = dict(v, mod=m, swept=True)
        if not m["ok"]:
            r.update(below=True, vw=False)
        jl_append(path(), r); n += 1; no += not m["ok"]
    log(f"ideajudge: moderation done: {n - no} stay, {no} go back in line")
    return n


def judge(x, live, avoid=(), again=False, _retry=False):
    user = _idea_text(x) + ("\nThis one is your own rewrite of an idea you turned down. Score it exactly the way you score everybody else's." if again else "")
    if avoid:
        user += "\n\nYour last few lines, do not start or joke like these again:\n" + "\n".join("- " + a for a in avoid)
    r = llm.chat_json(None, JUDGE, user, JSCHEMA, temperature=float(conf()["temperature"]), kind="idea", max_tokens=300, retries=3,
                      task=("Judging its own rewrite: " if again else "Judging the idea: ") + x["name"], live=live)
    if not clean_line(r["roast"], 200) and not _retry:     # it said something that cannot go on air: once more
        return judge(x, live, avoid, again, True)
    return {"roast": clean_line(r["roast"], 200), "score": int(min(10, max(1, int(r["score"])))),
            "viral": laughs(x, live), "fix": r.get("fix") if r.get("fix") in (TWIST, NEW) else KEEP,
            "vic": "", "penny": ""}


def booth(rec, live, avoid=()):
    """Vic and Penny's exchange for this hearing, written after the verdict so it can not sway it. ("", "") when there is none:
    the show (show.py) has spare ones."""
    y = rec["item"] if rec.get("changed") and rec.get("item") else None
    user = (f"Object: {rec['heard_as']}. Its screen shows: {rec['heard_concept']}.\nThe judge said: {rec.get('line') or '(nothing yet)'}\n"
            + (f"{rec['first']} out of 10, so the judge replaced it with its own version: {y['name']}. The screen shows: {y['concept']}. {rec['score']} out of 10." if y
               else f"{rec['score']} out of 10. It " + ("goes back in line." if rec["below"] else "is on the list!"))
            + (f" The judge thought it over and it can not be approved as it was: {rec['block1']['why']}." if rec.get("block1") else "")
            + (f" It is a stupid idea, but it would go viral if somebody built it ({rec['viral']} of 10), so it is approved anyway." if rec.get("vw") else ""))
    from .util import stable_int
    user += f"\nThis time: {BMOVES[stable_int('bm%s|%s' % (rec['id'], rec.get('hearings')), len(BMOVES))]}."
    if avoid:
        user += "\n\nYour last exchanges, do not start or joke like these again:\n" + "\n".join("- " + a for a in avoid)
    try:
        r = llm.chat_json(None, BOOTH, user, BSCHEMA, temperature=1.0, kind="booth", max_tokens=160, retries=1, task="Writing for Vic and Penny: " + rec["heard_as"], live=live)
        v, p = clean_line(r.get("vic"), 170), clean_line(r.get("penny"), 150)
        return (v, p) if v and p else ("", "")
    except Exception as e:
        log(f"  ideajudge booth {rec['id']}: {str(e)[:120]}")
        return "", ""


def rewrite(x, j, fix, live, dd, cats, orig_name, tried, laugh=False):
    """A twist or a new idea that passes the catalog's rules, or None."""
    from .ideas import clean_idea
    names = [n for n in dd.bycat.get(x["cat"], [])]
    avoid = names[:: max(1, len(names) // 40)][:40]
    say = (f"You are judging this one:\n{_idea_text(x)}\nYou gave it {j['score']} out of 10 and said: {j['roast']}\nIt needs {bar()} or better, or {conf()['viral_pass']} of 10 for going viral (you gave it {j.get('viral') or '?'}).\n\n"
           + (f"It can not be approved as it is, whatever it scores: {j['mod']['why']}. Your version must not have that problem.\n\n" if blocked(j) else "")
           + (f"Write a TWIST: the object stays \"{x['name']}\" (you may reword the name a little), the screen gets a much better job."
              if fix == TWIST else f"Write a NEW idea in the category \"{x['cat']}\": a different object.\nAlready on the list, do not use: {'; '.join(avoid)}"))
    say += "\n" + LAUGH if laugh else f"\nAngle to start from: {angle(x.get('id', x['name']), len(tried))}."
    if tried:
        say += "\nYou already tried these, do something else: " + "; ".join(tried)
    why = ""
    for a in range(3):
        r = llm.chat_json(None, PITCH, say + why, pitch_schema(), temperature=float(conf()["temperature"]), kind="ideafix", max_tokens=700, retries=3,
                          task=("Twisting it: " if fix == TWIST else "Something better than: ") + x["name"], live=live)
        it, bad = clean_idea(dict(r, cat=x["cat"]), cats)
        if it and _BAD.search(" ".join([it["name"], it["concept"], it["shows"]])):
            it, bad = None, "not clean enough for the stream"
        if it and norm_name(it["concept"]) in dd.concepts:
            it, bad = None, f"that screen job (\"{r.get('concept')}\") is already on the list"
        if it and dd.dupe(it) and not (fix == TWIST and norm_name(it["name"]) == norm_name(orig_name)):
            if fix == TWIST:
                it["name"] = orig_name                     # a reworded name that collides: the object did not change, so keep its name
            else:
                it, bad = None, f"\"{r.get('name')}\" is already on the list"
        if it:
            if len(it["concept"]) > 115:                   # the list shows one line: end at a clause, or at least at a word
                c = it["concept"][:115]; e = max(c.rfind(","), c.rfind(";"))
                it["concept"] = (c[:e] if e > 50 else c.rsplit(" ", 1)[0]).rstrip(" ,;:-")
            it["pitch"] = clean_line(r.get("pitch"))
            return it
        why = f"\n\nYour last answer was refused ({bad}). Write another one."
    return None


def one(x, n, of, dd, cats, avoid, prev=None, dupe=None, chat=()):
    """One hearing. x is the idea as it stands now (a rewrite already, if an earlier hearing replaced it). prev: its last verdict.
    dupe: "name" or "concept" when it repeats a better-ranked idea and has to change. Returns the verdict record."""
    c = conf()
    seed_name = (x.get("was") or {}).get("name") or x["name"]          # the seed's own name: decides twist (same object) or new
    live = lambda **kw: dict({"id": x["id"], "name": x["name"], "rank": x["rank"], "concept": x["concept"], "n": n, "of": of}, **kw)
    if prev and prev.get("style") == 2 and prev.get("viral") and not dupe:      # no viral score yet: it was turned down under the old rule, so it is heard again
        j = {"roast": prev.get("after") or prev.get("roast") or "", "score": int(prev.get("score") or 0), "viral": int(prev["viral"]), "fix": TWIST}
        heard = False                                       # already judged in this voice: go straight to doing better
    else:
        j = judge(x, live(), avoid); heard = True
    if prev and blocked(prev) and not dupe:
        j["mod"] = prev["mod"]                              # already turned down as it stands
    if not dupe:
        weighed(j, x, live())
    first = dict(j)
    rate = lambda q: (at_bar(q), q["score"], q["viral"])    # what counts as a better version
    need = (False, 0, 0) if dupe or blocked(j) else rate(j)  # a duplicate has to change, whatever it scores, and so does what the moderator turned down
    best = None; tried = []; nope = 0
    if not need[0]:
        for k in range(int(c["rewrites"])):
            cur, cj = (best["item"], best["j"]) if best else (x, j)
            fix = cj["fix"] if cj["fix"] != KEEP else TWIST
            if dupe == "name":
                fix = NEW
            elif dupe == "concept" and k == 0:
                fix = TWIST
            elif k == 0 and (cj["score"] <= 4 or random.Random(f"new{x['id']}|{len(tried)}").random() < float(c.get("new_share", 0.33))):
                fix = NEW                                  # left to itself Qwen nearly always twists; the list needs new objects too
            elif k >= 2 and best is None:
                fix = NEW                                  # the twists found nothing better: start from another object
            y = rewrite(cur, cj, fix, live(), dd, cats, seed_name, tried, laugh=k % 2 == 1 and int(c["viral_pass"]) > 0)
            if y is None:
                continue
            tried.append(f"{y['name']} ({y['concept']})")
            yl = live(name=y["name"], concept=y["concept"])
            j2 = weighed(judge(y, yl, avoid, again=True), dict(y, id=x["id"]), yl)
            if blocked(j2):                                 # its own rewrite, turned down by its own moderation: it never goes on the list
                nope += 1; tried[-1] += f", turned down because: {j2['mod']['why']}"
                continue
            if rate(j2) > (rate(best["j"]) if best else need) or ((dupe or blocked(j)) and best is None):
                best = {"j": j2, "item": y, "kind": TWIST if norm_name(y["name"]) == norm_name(seed_name) else NEW}
            if best and at_bar(best["j"]):
                break
    base = prev or {}
    seed = x.get("was") or {"name": x["name"], "concept": x["concept"]}
    rec = {"id": x["id"], "t": round(time.time(), 1), "style": 2, "name": seed["name"], "concept": seed["concept"], "cat": x["cat"], "rank": x["rank"],
           "heard_as": x["name"], "heard_concept": x["concept"],
           "roast": first["roast"] if heard else (base.get("after") or base.get("roast") or ""), "first": first["score"], "viral1": first["viral"],
           "vic": "", "penny": "", "tries": int(base.get("tries") or 0) + len(tried),
           "hearings": (int(base.get("hearings") or 0) if base.get("style") == 2 else 0) + 1, "changed": bool(best)}
    if dupe:
        rec["dupe"] = dupe
    if blocked(j):
        rec["block1"] = j["mod"]
    if nope:
        rec["nope"] = nope
    m = best["j"].get("mod") if best else j.get("mod")
    if m:
        rec["mod"] = m
    if best:
        y = best["item"]
        rec.update(v=best["kind"], score=best["j"]["score"], viral=best["j"]["viral"], item={k: v for k, v in y.items() if k != "pitch"}, pitch=y.get("pitch") or "",
                   after=best["j"]["roast"])
    elif base.get("item") and base.get("v") in (TWIST, NEW):
        rec.update(v=base["v"], score=first["score"] if heard else int(base.get("score") or 0), viral=first["viral"], item=base["item"], pitch=base.get("pitch") or "")
    else:
        rec.update(v=KEEP, score=first["score"], viral=first["viral"])
    rec["ok1"] = at_bar(first); rec["below"] = not at_bar(rec); rec["vw"] = bool(viral_win(rec) and rec["score"] < bar())      # vw: in on laughs alone
    if heard:                                               # the one line the stream says for this hearing
        rec["line"], rec["line_on"] = first["roast"], "first"
    elif best:
        rec["line"], rec["line_on"] = best["j"]["roast"], "after"
    else:
        rec["line"], rec["line_on"] = "", ""
    if rec["line"]:                                         # only hearings the stream can show
        rec["vic"], rec["penny"] = booth(rec, live(), chat)
    return rec


_FAILS = {}


def run(limit=None, until=None):
    if not enabled() or complete():
        return 0
    from . import build, thermal, site, showcase
    from .util import jsave
    from .ideas import seed_items, Deduper
    if qwen.ready():
        moderate_old(until=until)
    items = build.run()                                    # the list with every verdict so far on it
    d = find_dupes(items)
    jsave(out("ideas", "dupes.json"), {str(k): v for k, v in d.items()})
    vs = verdicts(); mn = bar()
    def heard(v):                                          # hearings in this voice; the old ones count as none
        return int(v.get("hearings") or 1) if v and v.get("style") == 2 and v.get("viral") and not (v.get("swept") and blocked(v)) else 0      # no viral score: heard again first
    todo = [it for it in items if int(it["id"]) in d or not at_bar(vs.get(int(it["id"])))]
    todo.sort(key=lambda it: (heard(vs.get(int(it["id"]))), it["rank"]))     # fewest hearings first, best ranks first
    if limit:
        todo = todo[:limit]
    of = len(items); ok0 = sum(1 for v in vs.values() if at_bar(v))
    log(f"ideajudge: {ok0} ideas at {mn}+ of 10, {of - ok0} to bring up, {len(d)} duplicates; each idea is drawn once it is at {mn}")
    event("stage", s="ideas", todo=len(todo))
    if not todo:
        return 0
    if not qwen.ready():
        log(f"ideajudge: Qwen 4 is not set up yet (missing {qwen.missing()})"); return 0
    cats = sorted({i["cat"] for i in seed_items()})
    dd = Deduper(items, cfg()["ideas"]["fuzzy_dupe_ratio"])
    pend = []; n = errs = 0; t0 = time.time(); tally = {KEEP: 0, TWIST: 0, NEW: 0}; up = laughs = 0
    said = [v.get("roast") or "" for v in recent(4) if v.get("style") == 2]
    chat = []                                              # the booth's last exchanges
    for it in todo:
        if until and time.time() > until:
            break
        tq = time.time(); i = int(it["id"])
        try:
            rec = one(it, n + 1, len(todo), dd, cats, [" ".join(s.split()[:9]) for s in said[-4:] if s], prev=vs.get(i), dupe=d.get(i), chat=chat[-5:])
            errs = 0
        except Exception as e:
            errs += 1
            log(f"  ideajudge {it['id']} error: {str(e)[:200]}")
            pend.append(it)
            if errs >= 5:
                log("ideajudge: five errors in a row, giving the turn back"); break
            continue
        for p in pend:                                     # Qwen answers again, so those failures were about the idea itself
            _FAILS[p["id"]] = _FAILS.get(p["id"], 0) + 1
            if _FAILS[p["id"]] >= 3 and int(p["id"]) not in vs:     # never judged at all: it goes in line with a placeholder, to be heard again later
                jl_append(path(), {"id": p["id"], "t": round(time.time(), 1), "style": 2, "v": KEEP, "score": 5, "first": 5, "name": p["name"],
                                   "concept": p["concept"], "cat": p["cat"], "rank": p["rank"], "roast": "", "vic": "", "penny": "", "tries": 0,
                                   "hearings": 1, "below": True, "unjudged": True})
                log(f"ideajudge: {p['id']} {p['name']} got no verdict in 3 tries; it goes back in line")
        pend = []
        jl_append(path(), rec); vs[i] = rec; said.append(rec["roast"]); n += 1
        if rec.get("vic"):
            chat.append(rec["vic"] + " / " + rec["penny"])
        if rec.get("changed"):
            tally[rec["v"]] += 1; dd.add(rec["item"]); d.pop(i, None)
        else:
            tally[KEEP] += 1
        up += not rec["below"]; laughs += rec["vw"]
        if not rec["below"]:
            showcase.note(i)
        event("idea", id=it["id"], rank=it["rank"], name=it["name"], v=rec["v"] if rec.get("changed") else KEEP, score=rec["score"], first=rec["first"], viral=rec["viral"], vw=rec["vw"],
              to=(rec.get("item") or {}).get("name") if rec.get("changed") else None, n=n, of=len(todo), ok=not rec["below"])
        thermal.gate(time.time() - tq)
        if showcase.due():
            log(f"ideajudge: {showcase.conf()['every']} more approved, time for a live build"); break
        if n % 25 == 0:
            jsave(out("ideas", "dupes.json"), {str(k): v for k, v in d.items()})
            r = n / max(1e-6, time.time() - t0)
            log(f"  ideas {n}/{len(todo)} heard  {r * 60:.1f}/min  {up} approved ({laughs} on laughs alone)  kept {tally[KEEP]}, twisted {tally[TWIST]}, replaced {tally[NEW]}")
    if n:
        jsave(out("ideas", "dupes.json"), {str(k): v for k, v in d.items()})
        build.run()
        site.maybe_refresh()
    ok1 = sum(1 for v in vs.values() if at_bar(v))
    log(f"ideajudge: {n} hearings in {(time.time() - t0) / 60:.1f} min: {up} approved, {laughs} of them on laughs alone (now {ok1} of {of}); "
        f"twisted {tally[TWIST]}, replaced {tally[NEW]}, no better version {tally[KEEP]}")
    if complete():
        log(f"ideajudge: every idea is at {mn}+ and none repeats another"); event("ideas_done", **{k: v for k, v in counts().items() if k in (KEEP, TWIST, NEW, "n")})
    return n
