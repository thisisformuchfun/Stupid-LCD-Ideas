"""The host on the stream: Steve chimes in from the chime-in app (chime_in.bat, forge/_host.html) with camera and mic, or with
his voice and an avatar, and can take control of the line at any time.

Two processes share this module through files in out/host:
  the dashboard (forge/dash.py) serves the app, takes what it sends (heartbeat, speech, decisions, feedback), recognizes his
      speech (forge/host_stt.py in .venv-host, faster-whisper on the CPU), writes what the announcers answer (talk.json) and
      passes WebRTC signaling between the app and the broadcast page (his picture and voice go straight from one to the other);
  the run (forge/showcase.py) asks him for a decision while he has control (ask.json -> answer.json) and reads what was
      learned from him (learn.json) into Qwen 4's prompts and the picture bar.

  state.json      heartbeat from the app: on air, camera or avatar, speaking right now, has control
  talk.json       what he said (recognized or typed) and what the announcers answered, numbered; the broadcast page plays them
  ask.json        the decision the line is waiting for;  answer.json  his answer
  decisions.jsonl every decision of his next to Qwen 4's suggestion
  learn.json      what was learned: how the announcers should answer him (a bandit over answer styles and who answers, rewarded
                  by his thumbs, by whether he keeps talking with them, punished when he talks over them or tells them to be
                  quiet), the picture score he really accepts, and his standing notes for pictures and CAD

Nothing here is reachable from outside this PC: dash.py only serves /host and /api/host/* to the PC itself.
"""
import json, os, random, re, threading, time, uuid
from .util import cfg, out, jload, jsave, log, jl_append

ARMS = ["ack", "answer", "answer_ask", "answer_now"]       # how an answer is built
WHO = ["announcer", "analyst", "both"]                     # who gives it


def conf():
    c = dict(cfg().get("host") or {})
    for k, v in {"enabled": True, "name": "Steve", "stt_model": "base.en", "ask_timeout": 150, "learn": True}.items():
        c.setdefault(k, v)
    return c


def enabled():
    return bool(conf()["enabled"])


def _p(*a):
    d = out("host"); os.makedirs(d, exist_ok=True)
    return os.path.join(d, *a)


def name():
    return str(conf()["name"])


# ---------------------------------------------------------------- state (written by the dashboard, read by everyone)
def state():
    s = jload(_p("state.json"), None) or {}
    s["on"] = bool(s.get("on")) and time.time() - float(s.get("t") or 0) < 8
    if not s["on"]:
        s["control"] = False; s["speaking"] = False
    return s


def live():
    return enabled() and state()["on"]


def control():
    s = state()
    return enabled() and s["on"] and bool(s.get("control"))


_SL = threading.Lock()


def beat(d):
    """Heartbeat from the app (about once a second, and at once when something changes)."""
    with _SL:
        s = jload(_p("state.json"), None) or {}
        was = bool(s.get("on")) and time.time() - float(s.get("t") or 0) < 8
        s.update(on=bool(d.get("on", True)), t=time.time(), name=name())
        for k in ("cam", "control", "speaking", "mic"):
            if k in d:
                s[k] = bool(d[k])
        if "level" in d:
            try:
                s["level"] = max(0.0, min(1.0, float(d["level"])))
            except (TypeError, ValueError):
                pass
        if d.get("speaking"):
            s["spoke"] = time.time()
        jsave(_p("state.json"), s, compact=True)
    if s["on"] and not was:
        _talk_add("announcer", f"{name()} is joining the stream.", kind="join")
    if was and not s["on"]:
        _talk_add("announcer", f"{name()} has left. Back to the line.", kind="leave")
    return public()


def set_control(on, why="button"):
    with _SL:
        s = jload(_p("state.json"), None) or {}
        was = bool(s.get("control"))
        s["control"] = bool(on); s["t"] = time.time(); s["on"] = True
        jsave(_p("state.json"), s, compact=True)
    if bool(on) != was:
        _talk_add("announcer", f"{name()} takes control of the line. Qwen 4 advises; he decides." if on else f"{name()} hands the line back to Qwen 4.", kind="control")
        if not on:                                         # nothing waits for him any more
            a = jload(_p("ask.json"), None)
            if a and not a.get("done"):
                jsave(_p("answer.json"), {"id": a["id"], "choice": "", "released": True, "t": time.time()})
    return public()


def public(full=False):
    """For /api/state (the broadcast page) and the app."""
    if not enabled():
        return None
    s = state(); T = jload(_p("talk.json"), None) or {}
    a = jload(_p("ask.json"), None) or {}
    ask = None
    if a and not a.get("done") and time.time() < float(a.get("until") or 0):
        ask = {k: a.get(k) for k in ("id", "kind", "item", "name", "options", "suggest", "until")}
    d = {"on": s["on"], "control": bool(s.get("control")) and s["on"], "cam": bool(s.get("cam")), "speaking": bool(s.get("speaking")) and s["on"],
         "level": s.get("level") or 0, "name": name(), "n": int(T.get("n") or 0), "ask": ask,
         "last": (T.get("said") or [{}])[-1].get("t", "") if s["on"] else "", "quiet": float(T.get("quiet") or 0) > time.time(),
         "spoke": s.get("spoke") or 0}
    if full:
        L = learn()
        d["talk"] = (T.get("log") or [])[-30:]
        d["notes"] = L.get("notes") or {}
        d["bar"] = threshold(int(cfg()["qa"]["min_score"]))
        d["agree"] = L.get("agree") or {}
        d["stt"] = STT.status() if STT else {"state": "off"}
        d["arms"] = {k: [round(v[0], 1), round(v[1], 1)] for k, v in (L.get("arms") or {}).items()}
        try:
            from . import showcase
            b = showcase.full()
            d["build"] = {k: b.get(k) for k in ("on", "n", "id", "name", "concept", "step", "img", "qa", "cad", "glb", "cands", "rank")} if b.get("on") else None
            d["next"] = (jload(showcase.path(), None) or {}).get("next") or []
        except Exception:
            d["build"] = None
    return d


# ---------------------------------------------------------------- decisions (the run asks, the app answers)
def ask(kind, it, options, suggest, timeout=None):
    """Called by the run while the host has control: wait for his decision. Returns {"choice", "note"} or None (he let go of
    control, left, or did not answer in time; then Qwen 4's suggestion is used)."""
    t = float(timeout or conf()["ask_timeout"])
    a = {"id": uuid.uuid4().hex[:10], "kind": kind, "item": int(it["id"]), "name": it["name"], "options": options, "suggest": suggest,
         "t": time.time(), "until": time.time() + t}
    try:
        os.remove(_p("answer.json"))
    except OSError:
        pass
    jsave(_p("ask.json"), a)
    try:
        while time.time() < a["until"]:
            r = jload(_p("answer.json"), None)
            if r and r.get("id") == a["id"]:
                return None if r.get("released") or not r.get("choice") else {"choice": str(r["choice"]), "note": str(r.get("note") or "")[:300], "via": r.get("via")}
            if not control():
                return None
            time.sleep(0.4)
        return None
    finally:
        a["done"] = True; jsave(_p("ask.json"), a)


def answer(aid, choice, note="", via="button"):
    """Called by the dashboard: his decision on the open question."""
    a = jload(_p("ask.json"), None) or {}
    if not a or a.get("done") or a.get("id") != aid:
        return False
    ok = {o["k"] for o in a.get("options") or []}
    if choice not in ok:
        return False
    jsave(_p("answer.json"), {"id": aid, "choice": choice, "note": str(note or "")[:300], "via": via, "t": time.time()})
    return True


def decided(kind, it, suggest, ans, scores=None):
    """Called by the run after a decision: keep it, and learn from it."""
    ch = str(ans.get("choice") or ""); note = str(ans.get("note") or "").strip()
    rec = {"t": round(time.time(), 1), "kind": kind, "id": int(it["id"]), "name": it["name"], "suggest": suggest, "choice": ch, "note": note, "scores": scores or {}}
    jl_append(_p("decisions.jsonl"), rec)
    if not conf()["learn"]:
        return
    L = learn()
    ag = L.setdefault("agree", {}).setdefault(kind, [0, 0])           # [agreed with Qwen 4, total]
    same = (kind == "picture" and ch == "pick:" + str(suggest.get("file")) and suggest.get("pass")) or \
           (kind == "cad" and ((ch == "accept") == (bool(suggest.get("ok")) and int(suggest.get("score") or 0) >= 7)))
    ag[0] += int(bool(same)); ag[1] += 1
    if kind == "picture":
        S = L.setdefault("pic", [])                                    # [score, accepted]
        if ch.startswith("pick:") and scores and scores.get(ch[5:]) is not None:
            S.append([int(scores[ch[5:]]), 1])
        elif ch == "redo":
            for v in (scores or {}).values():
                if v is not None:
                    S.append([int(v), 0])
        del S[:-200]
    if note and ch in ("redo", "again"):
        add_note("cad" if kind == "cad" else "picture", note, save=False, L=L)
    jsave(_p("learn.json"), L)


# ---------------------------------------------------------------- what was learned
def learn():
    L = jload(_p("learn.json"), None)
    return L if isinstance(L, dict) else {}


def notes(kind):
    """His standing notes for Qwen 4's prompts ("picture" or "cad"), newest last, at most six."""
    if not enabled():
        return []
    return [str(x.get("t")) for x in ((learn().get("notes") or {}).get(kind) or [])][-6:]


def add_note(kind, text, save=True, L=None):
    text = " ".join(str(text or "").split())[:160]
    if not text:
        return
    L = L if L is not None else learn()
    N = L.setdefault("notes", {}).setdefault(kind, [])
    if not any(x.get("t", "").lower() == text.lower() for x in N):
        N.append({"t": text, "at": round(time.time())}); del N[:-6]
    if save:
        jsave(_p("learn.json"), L)


def drop_note(kind, k):
    L = learn(); N = (L.get("notes") or {}).get(kind) or []
    if 0 <= k < len(N):
        N.pop(k); jsave(_p("learn.json"), L)


def threshold(default):
    """The picture score that passes: the configured bar until he has decided a few, then the bar that best matches what he
    accepted and sent back (never more than two points from the configured one)."""
    if not (enabled() and conf()["learn"]):
        return int(default)
    S = learn().get("pic") or []
    if len(S) < 6 or not any(a for _, a in S) or all(a for _, a in S):
        return int(default)
    best, bt = None, int(default)
    for t in range(max(4, int(default) - 2), min(10, int(default) + 2) + 1):
        ok = sum(1 for s, a in S if (s >= t) == bool(a)) - 0.01 * abs(t - int(default))
        if best is None or ok > best:
            best, bt = ok, t
    return bt


def _arm_key(intent, arm, who):
    return f"{intent}|{arm}|{who}"


def choose(intent):
    """Thompson sampling over (answer style, who answers) for this kind of remark. Returns (arm, who)."""
    L = learn().get("arms") or {}
    if not conf()["learn"]:
        return "answer", "announcer"
    best, pick = -1.0, ("answer", "announcer")
    for arm in ARMS:
        for who in WHO:
            a, b = L.get(_arm_key(intent, arm, who)) or [1.0, 1.0]
            if arm == "answer" and who != "both":                  # a mild prior: a short straight answer from one voice
                a += 0.6
            v = random.betavariate(max(0.05, a), max(0.05, b))
            if v > best:
                best, pick = v, (arm, who)
    return pick


def reward(n, r, why=""):
    """Feedback on answer number n: r in [-1, 1]. Thumbs, being talked over, being told to be quiet, a conversation that goes on."""
    if not conf()["learn"]:
        return
    T = jload(_p("talk.json"), None) or {}
    x = next((t for t in reversed(T.get("log") or []) if t.get("n") == n and t.get("arm")), None)
    if not x:
        return
    k = (why or "x")[:12]
    if k in (x.get("rw") or []):                               # one of each kind per answer
        return
    x.setdefault("rw", []).append(k); _talk_save(T)
    L = learn(); A = L.setdefault("arms", {})
    key = _arm_key(x.get("intent") or "say", x["arm"], x.get("who") or "announcer")
    a, b = A.get(key) or [1.0, 1.0]
    if r > 0:
        a += float(r)
    else:
        b += float(-r)
    A[key] = [round(a, 2), round(b, 2)]
    L.setdefault("log", []).append({"t": round(time.time()), "key": key, "r": r, "why": why}); del L["log"][:-200]
    jsave(_p("learn.json"), L)


# ---------------------------------------------------------------- the conversation
_TL = threading.Lock()


def _talk_save(T):
    jsave(_p("talk.json"), T, compact=True)


def _talk_add(role, text, kind="reply", **more):
    """One more line for the broadcast page to say (and the app to show). Returns its number."""
    with _TL:
        T = jload(_p("talk.json"), None) or {}
        n = int(T.get("n") or 0) + 1; T["n"] = n
        e = dict({"n": n, "r": role, "t": text, "at": round(time.time(), 1), "kind": kind}, **more)
        T.setdefault("talk", []).append(e); del T["talk"][:-40]
        T.setdefault("log", []).append(e); del T["log"][:-120]
        _talk_save(T)
        return n


def _said_add(text, via):
    with _TL:
        T = jload(_p("talk.json"), None) or {}
        e = {"r": "host", "t": text, "at": round(time.time(), 1), "via": via}
        T.setdefault("said", []).append(e); del T["said"][:-40]
        T.setdefault("log", []).append(e); del T["log"][:-120]
        _talk_save(T)


NUMW = {"one": 1, "first": 1, "1": 1, "two": 2, "second": 2, "2": 2, "to": 2, "three": 3, "third": 3, "3": 3, "four": 4, "fourth": 4, "4": 4, "five": 5, "fifth": 5, "5": 5, "six": 6, "sixth": 6, "6": 6}


def intent_of(text, a=None):
    """What he meant, by rule: (intent, argument). Decisions only count while a question is open."""
    t = " " + re.sub(r"[^a-z0-9' ]+", " ", text.lower()).strip() + " "
    has = lambda *w: any((" " + x + " ") in t for x in w)
    if has("be quiet", "shut up", "stop talking", "quiet please", "hush", "zip it", "not now"):
        return "quiet", None
    if has("take control", "taking control", "i'll take it", "i will take it", "my call", "i'm driving", "i am driving", "give me control", "i have control"):
        return "control_on", None
    if has("back to qwen", "qwen take over", "qwen takes over", "release control", "hand it back", "you take it", "auto mode", "back to auto", "qwen's call", "let qwen"):
        return "control_off", None
    m = re.search(r"\b(?:next|do|build|make|queue)\b.*?\bthe ([a-z0-9' ]{3,40}?) (?:next|now|after this)\b", t) or re.search(r"\bnext (?:up )?(?:is |do |build |make )?the ([a-z0-9' ]{3,40})\b", t)
    if m and not a:
        return "next", m.group(1).strip()
    if a:
        opts = a.get("options") or []
        picks = [o for o in opts if str(o.get("k")).startswith("pick:")]
        m = re.search(r"\b(?:candidate|number|option|picture|pick|take|the)\s+(one|two|to|three|four|five|six|first|second|third|fourth|fifth|sixth|[1-6])\b", t)
        if m and picks:
            k = NUMW[m.group(1)]
            if 1 <= k <= len(picks):
                return "decide", picks[k - 1]["k"]
        if has("skip", "skip it", "move on", "next product", "drop it", "forget it"):
            return "decide", "skip"
        if has("redo", "redraw", "draw it again", "draw again", "again", "another pass", "one more pass", "try again", "do it again", "do over", "no", "nope", "not good", "reject"):
            return "decide", ("redo" if a.get("kind") == "picture" else "again")
        if has("pass", "approve", "approved", "accept", "accepted", "keep it", "ship it", "good", "looks good", "yes", "yep", "go with it", "go with that", "agreed", "i agree", "fine", "ok", "okay", "do it"):
            return "decide", ("accept" if a.get("kind") == "cad" else str((a.get("suggest") or {}).get("k") or (picks[0]["k"] if picks else "")))
    if has("from now on", "always", "never", "remember that", "remember to", "going forward", "in future", "every time"):
        return "note", None
    if has("status", "what's going on", "what is going on", "where are we", "what are we looking at", "what is this", "what's this", "what are you doing", "what is it doing", "what's it doing"):
        return "status", None
    if has("score", "scores", "how did it score", "what did it get", "what did it score"):
        return "score", None
    if "?" in text or t.strip().split(" ")[0] in ("what", "why", "how", "when", "where", "who", "is", "are", "can", "does", "do", "did", "will", "should", "which"):
        return "ask", None
    return "say", None


def _now():
    """What is on the line right now, in words, for the answers."""
    try:
        from . import showcase
        b = showcase.full()
    except Exception:
        b = {}
    if not b.get("on"):
        return {"on": False, "text": "The line is between products."}
    step = {"brief": "Qwen 4 is writing the render brief", "draw": "Z-Image is drawing the candidates", "judge": "Qwen 4 is judging the candidates",
            "clip": "the motion clip is rendering", "cad": "Qwen 4 is writing the CAD in build123d", "mesh": "the finished 3D model is on screen"}.get(b.get("step"), "the line is working")
    q = b.get("qa") or {}; c = b.get("cad") or {}
    return {"on": True, "name": b.get("name"), "step": b.get("step"), "text": f"Product {b.get('n')}: {b.get('name')}. Right now {step}.",
            "pic": q.get("score"), "cad": c.get("score"), "n": b.get("n")}


SYS = """You write what two announcers on a live engineering stream say back to the producer, {name}, who just spoke to them on air.
The stream: an AI called Qwen 4 designs 10,000 everyday objects with a built-in screen, one product at a time: brief, pictures, verdict, clip, CAD, 3D model.
vic = the first announcer, says what is happening. penny = the second, explains.
Rules: answer what he said, directly. Serious and plain, no jokes, no flattery, no filler. Use only the facts given; if you do not know, say so in a few words.
Never more than {words} words per line. Leave a line empty ("") when that announcer has nothing to add. Plain ASCII."""
STYLE = {"ack": "Just acknowledge him in a few words. No extra facts.",
         "answer": "Answer him in one short sentence.",
         "answer_ask": "Answer him in one short sentence, then ask him one short, useful question about what he wants.",
         "answer_now": "Answer him in one short sentence, then say in a few words what the agent is doing right now."}


def _llm(user, arm, who, words):
    """Qwen 4 writes the answer, if it is on the card and free. Returns {"vic", "penny"} or None."""
    try:
        from . import qwen
        base = qwen.up()
        if not base:
            return None
        lv = jload(out("qwen", "live.json"), None) or {}
        if lv.get("busy") and str(lv.get("kind") or "") in ("cad", "bench") and lv.get("phase") in ("writing", "thinking"):
            return None                                    # in the middle of a long answer: it would make him wait
        import urllib.request
        sch = {"type": "object", "properties": {"vic": {"type": "string", "maxLength": 160}, "penny": {"type": "string", "maxLength": 160}}, "required": ["vic", "penny"]}
        body = {"model": qwen.alias(), "messages": [{"role": "system", "content": SYS.format(name=name(), words=words) + "\n" + STYLE[arm]
                                                     + ("\nOnly vic speaks." if who == "announcer" else "\nOnly penny speaks." if who == "analyst" else "\nBoth speak, one short line each.")},
                                                    {"role": "user", "content": user}],
                "max_tokens": 140, "temperature": 0.4, "top_p": 0.8, "top_k": 20,
                "response_format": {"type": "json_schema", "json_schema": {"name": "answer", "schema": sch}}}
        if getattr(qwen, "_NO_EFFORT", {}).get("v"):
            body["chat_template_kwargs"] = {"enable_thinking": False}
        else:
            body["reasoning_effort"] = "off"
        req = urllib.request.Request(str(base).rstrip("/") + "/v1/chat/completions", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=7) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        txt = d["choices"][0]["message"]["content"]
        j = json.loads(txt)
        return {"vic": str(j.get("vic") or ""), "penny": str(j.get("penny") or "")}
    except Exception as e:
        log(f"host: no answer from Qwen 4 ({str(e)[:100]})")
        return None


def _clean(s, cap=170):
    try:
        from .ideajudge import clean_line
        return clean_line(s, cap)
    except Exception:
        return " ".join(str(s or "").split())[:cap]


def said(text, via="voice"):
    """He said something (recognized speech, or typed in the app). Acts on it and has the announcers answer.
    Returns what was understood, for the app."""
    text = " ".join(str(text or "").split())[:400]
    if len(text) < 2:
        return {"ok": False}
    _said_add(text, via)
    T = jload(_p("talk.json"), None) or {}
    lastn = next((t for t in reversed(T.get("log") or []) if t.get("arm")), None)
    if lastn and time.time() - float(lastn.get("at") or 0) < 25:  # he kept talking with them after their last answer
        reward(lastn["n"], 0.5, "went on")
    a = jload(_p("ask.json"), None) or {}
    a = a if a and not a.get("done") and time.time() < float(a.get("until") or 0) else None
    intent, arg = intent_of(text, a)
    nm = name(); now = _now(); out_ = {"ok": True, "intent": intent, "arg": arg}
    L = learn(); verb = float(L.get("verbosity", 1.0)); words = 10 if verb < 0.7 else 16 if verb < 1.4 else 22
    if intent == "quiet":
        with _TL:
            T = jload(_p("talk.json"), None) or {}; T["quiet"] = time.time() + 90; _talk_save(T)
        if lastn:
            reward(lastn["n"], -1.0, "quiet")
        L = learn(); L["verbosity"] = max(0.3, float(L.get("verbosity", 1.0)) - 0.25); jsave(_p("learn.json"), L)
        return out_
    if intent == "control_on":
        set_control(True, "voice"); return out_
    if intent == "control_off":
        set_control(False, "voice"); return out_
    if intent == "decide" and a:
        note = ""
        if arg in ("redo", "again"):                       # what he said besides the command is his note
            note = re.sub(r"(?i)\b(redo|redraw|draw it again|draw again|again|another pass|one more pass|try again|do it again|do over|no|nope|reject|please|it|that)\b", " ", text)
            note = " ".join(note.strip(" ,.!").split())
            note = note if len(note) > 8 else ""
        ok = answer(a["id"], arg, note, via)
        out_["decided"] = ok
        return out_
    if intent == "next":
        hit = find(arg, 1)
        if hit:
            queue_next(hit[0]["id"])
            _talk_add("announcer", f"Queued: {hit[0]['name']} is next on the line.", kind="reply", intent=intent)
            out_["queued"] = hit[0]
        else:
            _talk_add("announcer", f"No product on the list matches {arg}.", kind="reply", intent=intent)
        return out_
    if intent == "note":
        kind = "cad" if re.search(r"(?i)\b(cad|model|3d|solid|geometry|mesh)\b", text) else "picture"
        add_note(kind, re.sub(r"(?i)^(ok(ay)?|so|and|hey|vic|penny|qwen)[, ]+", "", text))
        _talk_add("analyst", f"Noted for every {'CAD model' if kind == 'cad' else 'picture'} from here on.", kind="reply", intent=intent)
        return out_
    # an answer from the announcers: the bandit picks how, Qwen 4 writes it when it can, a plain line otherwise
    arm, who = choose(intent)
    facts = now["text"] + (f" Picture score: {now['pic']} of 10." if now.get("pic") else "") + (f" CAD score: {now['cad']} of 10." if now.get("cad") else "")
    if a:
        sg = a.get("suggest") or {}
        facts += f" The line is waiting for {nm}'s decision on the {a.get('kind')}. Qwen 4 suggests: {sg.get('k')}" + (f" ({sg.get('score')} of 10)" if sg.get("score") else "") + "."
    recent = [f"{'He' if x.get('r') == 'host' else 'Announcer'}: {x.get('t')}" for x in (T.get("log") or [])[-5:-1]]
    r = None
    if intent in ("ask", "say"):
        r = _llm(f"Facts: {facts}\n" + ("Earlier:\n" + "\n".join(recent) + "\n" if recent else "") + f"{nm} just said: {text}", arm, who, words)
    lines = []
    if r:
        v, p = _clean(r["vic"]), _clean(r["penny"])
        if who in ("announcer", "both") and v:
            lines.append(("announcer", v))
        if who in ("analyst", "both") and p:
            lines.append(("analyst", p))
        if not lines and (v or p):
            lines.append(("announcer", v) if v else ("analyst", p))
    if not lines:                                           # no model at hand: plain lines from what is known
        if intent == "status":
            lines = [("announcer", now["text"])]
        elif intent == "score":
            lines = [("analyst", (f"The picture scored {now['pic']} of 10." if now.get("pic") else "No picture score yet.") + (f" The CAD scored {now['cad']} of 10." if now.get("cad") else ""))]
        elif intent == "ask":
            lines = [("announcer", "Qwen 4 is busy on the card, so I can not look that up right now. " + (now["text"] if arm == "answer_now" else ""))]
        else:
            lines = [("announcer", {"ack": "Understood.", "answer": f"Understood, {nm}.", "answer_ask": f"Understood, {nm}. Do you want to take control?",
                                    "answer_now": "Understood. " + now["text"]}[arm])]
        if who == "analyst":
            lines = [("analyst", lines[0][1])]
    first = None
    for role, t in lines[:2]:
        n = _talk_add(role, t, kind="reply", intent=intent, arm=arm if first is None else None, who=who, re=text[:80])
        first = first or n
    out_["reply"] = [t for _, t in lines[:2]]; out_["n"] = first; out_["arm"] = arm; out_["who"] = who
    return out_


def talked_over(n):
    """The page reports that he started talking while answer n was being said."""
    reward(n, -0.7, "talked over")


# ---------------------------------------------------------------- picking the next product
_IDX = [0.0, None]


def find(q, limit=8):
    from . import build
    q = " ".join(re.sub(r"[^a-z0-9 ]+", " ", str(q or "").lower()).split())
    if len(q) < 2:
        return []
    if not _IDX[1] or time.time() - _IDX[0] > 300:
        _IDX[1] = [(it["id"], it["name"], it["name"].lower(), it["rank"], it["concept"]) for it in build.items()]; _IDX[0] = time.time()
    try:
        from . import showcase
        s = showcase.load(); gone = {int(x["id"]) for x in s["done"]} | {int(x) for x in s["skip"]}
    except Exception:
        gone = set()
    ws = q.split(); hits = []
    for i, nm, low, rk, con in _IDX[1]:
        if all(w in low for w in ws):
            hits.append((low != q, not low.startswith(ws[0]), rk, {"id": i, "name": nm, "rank": rk, "concept": con, "done": int(i) in gone}))
    hits.sort(key=lambda h: h[:3])
    return [h[3] for h in hits[:limit]]


def queue_next(i):
    from . import showcase
    s = showcase.load()
    if int(i) not in [int(x) for x in s["next"]]:
        s["next"].append(int(i)); jsave(showcase.path(), s)
    return s["next"]


# ---------------------------------------------------------------- speech recognition (the dashboard runs it)
class Stt:
    """faster-whisper on the CPU, in .venv-host, set up the first time the app is opened (about 200 MB with the model)."""
    PKG = "faster-whisper==1.1.1"

    def __init__(self):
        self.state = "off"; self.note = ""; self.proc = None; self.lock = threading.Lock(); self.replies = None; self.t_setup = 0

    def status(self):
        return {"state": self.state, "note": self.note}

    def venv_py(self):
        from .util import ROOT
        c = conf().get("python")
        d = os.path.join(ROOT, ".venv-host")
        return c or (os.path.join(d, "Scripts", "python.exe") if os.name == "nt" else os.path.join(d, "bin", "python"))

    def start(self):
        if self.state in ("setup", "ready") or (self.state == "error" and time.time() - self.t_setup < 1800):
            return
        self.state = "setup"; self.note = "starting"; self.t_setup = time.time()
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        import subprocess, queue
        from .util import ROOT
        from .voice import base_py, NOWIN
        try:
            py = self.venv_py(); logp = _p("stt_setup.log")
            def sh(args, timeout):
                with open(logp, "a", encoding="utf-8") as f:
                    f.write("run: " + " ".join(args) + "\n"); f.flush()
                    return subprocess.run(args, stdout=f, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, timeout=timeout, cwd=ROOT, creationflags=NOWIN).returncode
            has = lambda: subprocess.run([py, "-c", "import faster_whisper, numpy"], capture_output=True, timeout=120, creationflags=NOWIN).returncode == 0
            if not conf().get("python"):
                if not os.path.exists(py):
                    self.note = "making .venv-host"
                    if sh([base_py(), "-m", "venv", os.path.join(ROOT, ".venv-host")], 900) != 0 or not os.path.exists(py):
                        raise RuntimeError("could not make .venv-host")
                if not has():
                    self.note = "installing " + self.PKG
                    sh([py, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", self.PKG], 2400)
                    if not has():
                        raise RuntimeError("faster-whisper did not install (out\\host\\stt_setup.log)")
            self.note = "loading the speech model (first time: a download of about 150 MB)"
            mdir = os.path.join(ROOT, "models", "whisper"); os.makedirs(mdir, exist_ok=True)
            lf = open(_p("stt_worker.log"), "a", encoding="utf-8")
            self.proc = subprocess.Popen([py, os.path.join(os.path.dirname(os.path.abspath(__file__)), "host_stt.py"), str(conf()["stt_model"]), mdir, str(int(conf().get("stt_threads", 4)))],
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=lf, text=True, encoding="utf-8", bufsize=1, cwd=ROOT, creationflags=NOWIN)
            self.replies = queue.Queue(); pr, rq = self.proc, self.replies

            def reader():
                try:
                    for ln in pr.stdout:
                        try:
                            rq.put(json.loads(ln))
                        except Exception:
                            pass
                except Exception:
                    pass
                rq.put({"dead": True})
            threading.Thread(target=reader, daemon=True).start()
            first = rq.get(timeout=900)
            if not first.get("ready"):
                raise RuntimeError("the speech worker did not start (out\\host\\stt_worker.log)")
            self.state = "ready"; self.note = str(conf()["stt_model"])
            log(f"host: speech recognition ready ({conf()['stt_model']}, CPU)")
        except Exception as e:
            self.state = "error"; self.note = str(e)[:200]
            log(f"host: speech recognition is not available: {str(e)[:160]}")

    def hear(self, pcm, rate=16000):
        """16-bit mono PCM of one utterance -> text ("" when nothing was understood, None when not ready)."""
        if self.state != "ready" or not self.proc or self.proc.poll() is not None:
            if self.state == "ready":
                self.state = "error"; self.note = "the speech worker stopped"; self.t_setup = time.time() - 1700
            return None
        import wave
        p = _p(f"utt_{uuid.uuid4().hex[:8]}.wav")
        with wave.open(p, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(rate)); w.writeframes(pcm)
        try:
            with self.lock:
                self.proc.stdin.write(json.dumps({"wav": p}) + "\n"); self.proc.stdin.flush()
                r = self.replies.get(timeout=30)
            if r.get("dead"):
                self.state = "error"; self.note = "the speech worker stopped"; return None
            return str(r.get("text") or "").strip()
        except Exception as e:
            log(f"host: could not recognize that ({str(e)[:100]})"); return None
        finally:
            try:
                os.remove(p)
            except OSError:
                pass


STT = None


def stt():
    global STT
    if STT is None:
        STT = Stt()
    return STT


# ---------------------------------------------------------------- WebRTC signaling between the app and the broadcast page
# Kept in the dashboard's memory: the app posts its offer and candidates, the broadcast page its answer and candidates.
RTC = {"gen": 0, "offer": None, "answer": None, "ice_app": [], "ice_page": [], "t": 0.0}
_RL = threading.Lock()


def rtc_post(side, d):
    with _RL:
        if side == "app" and d.get("offer"):
            RTC.update(gen=RTC["gen"] + 1, offer=d["offer"], answer=None, ice_app=[], ice_page=[], t=time.time())
        elif side == "page" and d.get("answer") and int(d.get("gen") or 0) == RTC["gen"]:
            RTC["answer"] = d["answer"]
        elif d.get("ice") and int(d.get("gen") or 0) == RTC["gen"]:
            RTC["ice_app" if side == "app" else "ice_page"].append(d["ice"])
        elif side == "app" and d.get("bye"):
            RTC.update(gen=RTC["gen"] + 1, offer=None, answer=None, ice_app=[], ice_page=[], t=time.time())
        return {"gen": RTC["gen"]}


def rtc_get(side, a=0, gen=0):
    """What the other side has sent: its description and its candidates from number a on."""
    with _RL:
        if side == "page":
            return {"gen": RTC["gen"], "offer": RTC["offer"], "ice": RTC["ice_app"][int(a):] if int(gen) == RTC["gen"] else RTC["ice_app"]}
        return {"gen": RTC["gen"], "answer": RTC["answer"] if int(gen) == RTC["gen"] else None, "ice": RTC["ice_page"][int(a):] if int(gen) == RTC["gen"] else []}
