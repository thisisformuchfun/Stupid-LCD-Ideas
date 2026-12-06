"""The line: one product at a time, start to finish, live on the stream (since Dec 5).

For each item of the list, best ranks first: Qwen 4 writes the render brief, Z-Image draws showcase.draws candidates, Qwen 4
judges all of them and the best goes on, then the motion clip, the CAD in build123d (code on screen while it is written),
and the finished 3D model with its materials. Then the next product. Two announcers say in a few words what is happening
and what the agent is working on; Qwen 4 itself only states its verdicts. Nothing here is written to be funny.

The pictures start from the real object (showcase.ground, since Dec 5 evening). The brief is a reference first
(specs.ground): what the object looks like as it is sold today, its must-have features, the surfaces a screen may not
touch, whether a display version already exists and what this one does better. Z-Image draws that plain object first,
"the original" (out/img/ref/<id>.webp). Then the candidates with the screen, the last of each round drawn from the
original itself (image to image). Qwen 4 reviews every candidate next to the original (qa.review_ask); one that is not
the true object, puts the screen on a working surface or looks less real than the original fails whatever its score.
When none passes, Qwen 4 rewrites the brief from its own review and Z-Image draws again, showcase.redraws times; the
reference facts stay. After that the best one goes on, marked below the bar.

Second pass (showcase.redo, Dec 5 evening): the products that went through before that review, or failed its first cut,
get their picture made again the new way. "redo" in out/showcase.json is that queue, best ranks first; every
showcase.redo_every-th product on the line comes from it (2 = it alternates with new products, 1 = the queue first,
0 = off). A second pass writes the reference, draws the original and new candidates (the old pictures are retired, not
deleted), remakes the clip, and then asks whether the CAD it has still fits the new picture (b3d.refit): if it does
the model stays, if not Qwen 4 reworks its own program against the new picture. The product keeps its place and
number; its entry in "done" is updated ("redo": 1, "pic_first": the old score).

  out/showcase.json        "done": the products that went through the line (with their scores), "skip": ids the host skipped,
                           "next": ids the host asked for next
  out/showcase_live.json   the product on air right now: its step, its pictures and everything said so far ("talk"); the page
                           (_dash.html, buildLive) polls it and show.py turns each entry of "talk" into a voiced line

When the host has taken control (forge/host.py, the chime-in app) the line stops at each decision and waits for him: which
candidate goes on (or draw again, with his note), whether the CAD is accepted (or another pass, with his note), or skip.
Qwen 4 still judges first; its verdict is shown as a suggestion. Every decision of his is kept and learned from (host.py).

Qwen 4 is off the card while Z-Image draws (about a minute to come back), so the candidates are drawn in one go."""
import os, time, traceback
from .util import cfg, log, out, event, jload, jsave
from . import qwen

STEPS = [("brief", "BRIEF"), ("draw", "DRAW"), ("judge", "JUDGE"), ("clip", "CLIP"), ("cad", "CAD"), ("mesh", "3D MODEL")]


def conf():
    c = dict(cfg().get("showcase") or {})
    for k, v in {"enabled": True, "draws": 3, "redraws": 1, "cad_retry": 1, "ground": True, "from_original": True, "from_original_n": 2, "from_original_strength": 0.75,
                 "redo": True, "redo_every": 2, "redo_redraws": 1, "refit_keep": 7}.items():
        c.setdefault(k, v)
    return c


def enabled():
    return bool(conf()["enabled"])


def path():
    return out("showcase.json")


def live_path():
    return out("showcase_live.json")


def load():
    d = jload(path(), None)
    if not isinstance(d, dict) or "done" not in d:
        d = {"done": [], "skip": [], "next": []}
    d.setdefault("done", []); d.setdefault("skip", []); d.setdefault("next", [])
    return d


V = 2                                                      # the review a product's picture went through (in "done": "v")


def redo_queue(s, c=None):
    """Products whose picture is made again: the ones from before the review against the original, and the ones that failed
    its first cut. Built once, best ranks first; an empty list means the second pass is over."""
    c = c or conf()
    if not (c.get("redo", True) and c.get("ground", True)):
        return []
    if "redo" not in s:
        from . import build
        rank = {int(it["id"]): it["rank"] for it in build.items()}
        s["redo"] = sorted((int(x["id"]) for x in s["done"] if int(x["id"]) in rank and x.get("v") != V and not (x.get("g") and x.get("pass"))),
                           key=lambda i: rank[i])
        log(f"line: second pass set up: {len(s['redo'])} products get their picture made again from the real object")
        jsave(path(), s)
    return [int(x) for x in s["redo"]]


def next_job(s=None, c=None):
    """(item, second pass?) for the line's next turn: a product from the second-pass queue every redo_every-th turn, else a new one."""
    from . import build
    s = s or load(); c = c or conf()
    q = redo_queue(s, c); ev = int(c.get("redo_every", 2) or 0)
    by = {int(it["id"]): it for it in build.items()}
    gone = {int(x["id"]) for x in s["done"]} | {int(x) for x in s["skip"]}
    asked = any(int(i) in by and int(i) not in gone for i in s["next"])       # the host asked for a product: that comes first
    new = next_item(s)
    q = [i for i in q if i in by]
    if q and ev > 0 and not asked and (int(s.get("turn") or 0) % ev == 0 or new is None):
        return by[q[0]], True
    return new, False


def note(i):
    """Kept for the idea hearing (retired Dec 5): nothing waits for approvals any more."""
    return None


def reserved():
    return set()


def next_item(s=None):
    """The product the line takes next: one the host asked for, else the best-ranked one that has not been through yet."""
    from . import build
    s = s or load()
    gone = {int(x["id"]) for x in s["done"]} | {int(x) for x in s["skip"]}
    items = build.items()
    by = {int(it["id"]): it for it in items}
    for i in s["next"]:
        if int(i) in by and int(i) not in gone:
            return by[int(i)]
    for it in sorted(items, key=lambda x: x["rank"]):
        if int(it["id"]) not in gone:
            return it
    return None


def due():
    return enabled() and next_job()[0] is not None


def full():
    """For the page while a product is on air."""
    d = jload(live_path(), None) or {}
    d["on"] = bool(d.get("on")) and time.time() - float(d.get("now") or 0) < 900
    d["steps"] = STEPS
    return d


def public():
    """For /api/state: is a product on air, and how many are through."""
    if not enabled():
        return None
    d = full(); w = jload(path(), None) or {}
    return {"on": d["on"], "n": d.get("n"), "t0": d.get("t0"), "id": d.get("id"), "step": d.get("step"), "wait": 0, "every": 1,
            "built": len(w.get("done") or []), "line": True}


# ---------------------------------------------------------------- what is said while it works
# Two announcers, a few words each: what is happening, what the agent is working on. {n} = this product's number on the line.
def _rot(options, n):
    return options[int(n) % len(options)]


def _nm(it):
    """The name inside a sentence: 'Weekly pill organizer' -> 'weekly pill organizer', 'USB hub' stays."""
    n = str(it["name"])
    return n[0].lower() + n[1:] if len(n) > 1 and n[0].isupper() and not n[1].isupper() else n


def _clip(s, cap=90):
    """Short enough to be said: cut at the end of a clause when there is one in the last third, else at a word."""
    s = " ".join(str(s or "").split()).rstrip(".")
    if len(s) <= cap:
        return s
    cut = s[:cap]
    k = max(cut.rfind(", "), cut.rfind("; "), cut.rfind(" but "), cut.rfind(" and "), cut.rfind(": "))
    return (cut[:k] if k >= cap * 0.6 else cut.rsplit(" ", 1)[0]).rstrip(",;: ")


class Air:
    """What the stream sees of this product."""
    def __init__(self, n, total):
        self.d = {"on": True, "n": n, "every": 1, "total": total, "line": True, "step": "brief", "done": [], "bad": [], "talk": [], "t0": time.time()}
        self.write()

    def write(self):
        self.d["now"] = time.time()
        jsave(live_path(), self.d, compact=True)

    def set(self, **kw):
        self.d.update(kw); self.write()

    def step(self, k):
        self.d["step"] = k; self.write()

    def tick(self, k, ok=True):
        self.d["bad" if not ok else "done"].append(k)
        if ok and k in self.d["bad"]:
            self.d["bad"].remove(k)
        self.write()

    def say(self, text, r="announcer"):
        if text:
            self.d["talk"].append({"r": r, "t": text, "s": self.d["step"]}); self.write()


def _host():
    try:
        from . import host
        return host
    except Exception:
        return None


def _qd(a):
    q = a.get("qa") or {}
    return {"ok": bool(a.get("pass")), "score": q.get("score"), "problem": str(q.get("problem") or "")[:120], "file": a.get("file"),
            "from": a.get("from") or ""}


def _spec(i):
    return (jload(out("specs.json"), {}) or {}).get(str(int(i))) or {}


def _original(it, air):
    """The plain object as it is sold today, drawn first and shown: every candidate is compared with it. Returns its file or None."""
    from . import images
    sp = _spec(it["id"])
    if not sp.get("g"):
        return None
    had = os.path.exists(images.ref_path(it["id"]))
    if not had:
        air.set(step="draw", draw=0)
        air.say("Z-Image draws the original again." if images.ref_info(it["id"]).get("bad") else
                f"Z-Image first draws the original: a plain {_nm(it)}, as sold today.", "announcer")
    ref = images.draw_ref(it, sp)
    if ref:
        air.set(ref=f"/ref/{int(it['id'])}.webp?t={int(os.path.getmtime(ref))}")
        if not had:
            time.sleep(6)                                  # long enough to be seen before the candidates come
    return ref


def _draw_round(it, air, tries, first, c=None):
    """Z-Image draws `tries` candidates of this item, then Qwen 4 comes back and judges each. Returns the new attempts.
    With a brief that starts from the real object, the original is drawn first and the last candidate is drawn from it."""
    from . import images, qa
    i = int(it["id"]); k = str(i); new = []; c = c or conf()
    ref = _original(it, air) if c.get("ground", True) else None
    for n in range(tries):
        air.set(step="draw", draw=n + 1, draws=tries); t = time.time()
        if n == 0:
            air.say(f"Z-Image draws {tries} candidates with the screen. Qwen 4 is off the graphics card meanwhile." if first else
                    f"Z-Image draws {tries} more from the new brief.", "announcer")
        kf = min(tries - 1, max(0, int(c.get("from_original_n", 2)))) if (ref and c.get("from_original", True) and not images.FROM.get("off")) else 0
        if kf and n >= tries - kf:                         # the first comes from the brief alone, the others are built on the original
            images.FROM.update(id=i, image=ref, strength=min(0.92, float(c.get("from_original_strength") or 0.75) + 0.1 * (n - (tries - kf))))
            if first and n == tries - kf:
                air.say("The last one is drawn from the original itself." if kf == 1 else f"The other {({2: 'two', 3: 'three'}).get(kf, kf)} are drawn from the original itself.", "analyst")
        if not images.run(1, keep=True, only=i):
            images.FROM.pop("id", None)
            break
        images.FROM.pop("id", None)
        fn = (images.LAST["files"] or [None])[-1]
        if fn:
            new.append(fn); air.set(img="/att/" + fn, qa=None, cands=[{"file": f} for f in new])
        time.sleep(max(0.0, 6 - (time.time() - t)))        # long enough to be seen
    if not new:
        return []
    air.tick("draw"); air.step("judge")
    air.say("Qwen 4 reloads onto the graphics card and checks each one against the original. About a minute." if ref else
            "Qwen 4 reloads onto the graphics card to judge them. About a minute.", "analyst")
    qwen.ensure()
    sp = _spec(i)
    if ref and images.ref_info(i).get("ok") is None:       # first the original itself: everything is compared with it
        try:
            from PIL import Image
            with Image.open(ref) as im0:
                rc = qa.ask_ref(it, sp, im0.convert("RGB"))
            okr = bool(rc.get("ok")) or int(images.ref_info(i).get("bad") or 0) >= 2     # a third one stands, whatever it looks like
            images.ref_mark(i, okr, rc.get("problem"))
            if not okr:
                ref = None; air.set(ref=None)
                air.say(f"The original itself came out wrong: {_clip(rc.get('problem') or rc.get('sees'), 70)}. It is drawn again next round.", "qwen")
        except Exception as ex:
            log(f"line: checking the original failed: {str(ex)[:140]}")
    got = []
    for n, fn in enumerate(new):
        air.set(img="/att/" + fn, qa=None, look=n + 1); t = time.time()
        qa.run(1, prefer=[fn], only=i)
        e = images.state().get(k) or {}
        a = next((x for x in e.get("att", []) if x.get("file") == fn), None) or {}
        if a.get("qa"):
            q = a["qa"]; got.append(a)
            air.set(qa=_qd(a), cands=[_qd(x) for x in got] + [{"file": f} for f in new[len(got):]])
            air.say(f"Candidate {n + 1}: {q.get('score')} of 10. " + (_clip(q.get("line") or q.get("problem") or ("It passes." if a.get("pass") else "Below the bar.")) + "."), "qwen")
        time.sleep(max(0.0, 7 - (time.time() - t)))
    if len(got) >= 2:                                      # side by side: scores of single pictures run close, so Qwen 4 also names the best one
        try:
            from PIL import Image
            ims = [Image.open(out("img", "att", a["file"])).convert("RGB") for a in got]
            rf = Image.open(ref).convert("RGB") if ref and os.path.exists(ref) else None
            b, why = qa.pick(it, sp, ims, rf, live={"id": it["id"], "name": it["name"], "rank": it["rank"]})
            if b is not None:
                st = images.state(); e = st.get(k) or {}
                for a in e.get("att", []):
                    if a.get("file") == got[b]["file"]:
                        a["pick"] = 1; a["score"] = float(a.get("score") or 0) + 1.5
                images.save_state(st); got[b]["pick"] = 1
                if sum(1 for a in got if a.get("pass")) >= 2:
                    air.say(f"Side by side, Qwen 4 takes candidate {b + 1}." + (f" {_clip(why, 100)}." if why else ""), "qwen")
        except Exception as ex:
            log(f"line: the side by side failed: {str(ex)[:140]}")
    return got


def _picture(it, air, c, fresh=False):
    """The picture this product goes on with: a candidate that passed, else the best after one more round with a rewritten brief.
    With the host in control he picks. fresh: a second pass, nothing drawn before counts. Returns (attempt or None, skipped)."""
    from . import images, specs
    i = int(it["id"]); k = str(i); H = _host()
    st = images.state(); e = st.get(k) or {}
    champ = None
    if c.get("ground", True) and _spec(i).get("g"):        # pictures from before the design review do not count for this product
        if fresh and e.get("att"):                         # a second pass: the picture it went on with the first time is the one to beat
            if "first" not in e:
                pre = [a for a in e["att"] if not (a.get("qa") or {}).get("review") and a.get("retired") in (None, "drawn before the design review")]
                e["first"] = max(pre, key=lambda a: (bool(a.get("pass")), a.get("score", 0), -a["a"]))["a"] if pre else None
            champ = next((a for a in e["att"] if a["a"] == e.get("first")), None)
        old = [a for a in images.live(e) if fresh or not (a.get("qa") or {}).get("review")]
        for a in old:
            a["retired"] = "first pass" if (a.get("qa") or {}).get("review") else "drawn before the design review"
        if old:
            e.pop("final", None); images.save_state(st)
    have = [a for a in images.live(e) if a.get("qa")]
    rounds = 0; host_redo = 0
    while True:
        if not any(a.get("pass") for a in have) or host_redo:
            got = _draw_round(it, air, int(c["draws"]), first=rounds == 0, c=c)
            rounds += 1; air.set(rounds=rounds)
            st = images.state(); e = st.get(k) or {}
            have = [a for a in images.live(e) if a.get("qa")]
            if not got and not have:
                return None, False
            if host_redo and got:                          # he sent the earlier ones back: only the new ones are on the table
                files = {a.get("file") for a in got}
                have = [a for a in have if a.get("file") in files]
        best = max(have, key=lambda a: (bool(a.get("pass")), int((a.get("qa") or {}).get("score") or 0), bool(a.get("pick")), -int(a.get("a") or 0)))
        if H and H.control():                              # the host decides; Qwen's pick is the suggestion
            air.set(cands=[_qd(a) for a in have], ask="picture")
            shown = have[-6:]; bn = (shown.index(best) + 1) if best in shown else 0
            air.say(f"{H.name()}, your call. Qwen 4 suggests " + (f"candidate {bn}" if bn else "its best one") + f" at {(best.get('qa') or {}).get('score')} of 10.", "announcer")
            ans = H.ask("picture", it, options=[{"k": f"pick:{a['file']}", "label": f"Candidate {n + 1}", "img": "/att/" + a["file"], "score": (a.get("qa") or {}).get("score")} for n, a in enumerate(have[-6:])]
                        + [{"k": "redo", "label": "Draw again"}, {"k": "skip", "label": "Skip this product"}],
                        suggest={"k": f"pick:{best['file']}", "score": (best.get("qa") or {}).get("score"), "why": (best.get("qa") or {}).get("problem") or ""})
            air.set(ask=None)
            if ans:
                ch = str(ans.get("choice") or "")
                H.decided("picture", it, {"file": best["file"], "score": (best.get("qa") or {}).get("score"), "pass": bool(best.get("pass"))}, ans,
                          scores={a["file"]: (a.get("qa") or {}).get("score") for a in have})
                if ch == "skip":
                    return None, True
                if ch == "redo" and host_redo < 3:
                    host_redo += 1
                    air.say(f"{H.name()} wants it drawn again." + (f" His note: {_clip(ans.get('note'), 80)}." if ans.get("note") else ""), "announcer")
                    try:
                        specs.rebrief([it], st, note=ans.get("note") or "")
                    except Exception as ex:
                        log(f"line: rebrief failed: {str(ex)[:140]}")
                    continue
                if ch.startswith("pick:"):
                    pick = next((a for a in have if a["file"] == ch[5:]), None)
                    if pick:
                        pn = (shown.index(pick) + 1) if pick in shown else 0
                        air.say(f"{H.name()} picks candidate {pn}. " + ("Same as Qwen 4." if pick is best else f"Qwen 4 had it at {(pick.get('qa') or {}).get('score')} of 10 and preferred another."), "analyst")
                        best = pick; best["pass"] = True; best["host"] = "pick"
                        for a in e.get("att", []):
                            if a.get("file") == pick["file"]:
                                a["pass"] = True; a["host"] = "pick"
                        images.save_state(st)
            elif H.control():
                air.say("No decision in time. Qwen 4's suggestion is used.", "analyst")
            host_redo = 0
            break
        if best.get("pass") or rounds > int(c.get("redo_redraws", 1) if fresh else c["redraws"]):     # a second pass has a picture to fall back on: fewer rounds
            break
        air.say("None passed the review. Qwen 4 rewrites the brief from its own notes and Z-Image draws again.", "announcer")
        try:
            qwen.ensure(); specs.rebrief([it], st)
        except Exception as ex:
            log(f"line: rebrief failed: {str(ex)[:140]}")
    st = images.state(); e = st.get(k) or {}
    if champ is not None and not best.get("pass") and not (H and H.control()):
        # second pass and nothing passed the review: the best new one still has to beat the first picture, side by side
        old = next((a for a in e.get("att", []) if a["a"] == champ["a"]), None); keep = True; why = ""
        try:
            from PIL import Image
            from . import qa
            ims = [Image.open(out("img", "att", old["file"])).convert("RGB"), Image.open(out("img", "att", best["file"])).convert("RGB")]
            rp = images.ref_path(i); rf = Image.open(rp).convert("RGB") if os.path.exists(rp) else None
            b, why = qa.pick(it, _spec(i), ims, rf, live={"id": it["id"], "name": it["name"], "rank": it["rank"]})
            keep = b != 1
        except Exception as ex:
            log(f"line: first picture against the new one failed: {str(ex)[:140]}")
        if keep and old is not None:
            old.pop("retired", None); old["kept"] = 1      # it passed its own judge then, so it is the pick again
            air.say("None passed, and side by side the first picture is still the better one. It stays." + (f" {_clip(why, 90)}." if why else ""), "qwen")
            log(f"line: second pass of {it['name']}: nothing beat the first picture; it stays")
        else:
            air.say("None passed, but side by side the new one beats the first picture." + (f" {_clip(why, 90)}." if why else ""), "qwen")
    if images.live(e):
        images.finalize(st, i)                             # a candidate the host picked himself stands, whatever the scores say
        images.save_state(st); e = st[k]
    best = next((a for a in e.get("att", []) if a.get("a") == e.get("best")), None) or best
    air.set(img="/att/" + best["file"], qa=_qd(best), look=None, cands=None)
    air.tick("judge", bool(best.get("pass")))
    if not images.keep_parked():
        images.release()
    return best, False


def _fresh_list():
    """The rewritten list grew (data/ideas_v4.jsonl is newer than out/items.json): rank again, so the line uses the new text."""
    try:
        from .util import data
        from . import build
        p = data("ideas_v4.jsonl")
        if os.path.exists(p) and os.path.exists(out("items.json")) and os.path.getmtime(p) > os.path.getmtime(out("items.json")):
            build.run(); log("line: the idea list was updated; ranked again")
    except Exception as e:
        log(f"line: could not refresh the list: {str(e)[:140]}")


def run():
    """One product through the line. Returns 1 when something was built."""
    from . import build, specs, clips, b3d, images
    c = conf(); H = _host()
    if not qwen.ready():
        return 0
    _fresh_list()
    s = load()
    it, redo = next_job(s, c)
    if not it:
        return 0
    i = int(it["id"]); t0 = time.time(); total = len(build.items())
    n = (next((k for k, x in enumerate(s["done"]) if int(x["id"]) == i), len(s["done"])) + 1) if redo else len(s["done"]) + 1
    again = bool(redo and (next((x for x in s["done"] if int(x["id"]) == i), None) or {}).get("redo"))     # it had a second pass before: its CAD may follow that picture
    air = None; built = False; skipped = False; q = {}; rec = {}
    try:
        air = Air(n, total)
        air.set(id=i, name=it["name"], concept=it["concept"], rank=it["rank"], of=total, redo=bool(redo))
        log(f"line {n}: {i} {it['name']} ({it['concept']})" + (f" [second pass, {len(s.get('redo') or [])} to go]" if redo else ""))
        event("build", id=i, rank=it["rank"], name=it["name"], n=n)
        if redo:
            air.say(_rot([f"Back to product {n}: the {_nm(it)}. Its picture is made again, this time from the real object.",
                          f"Second pass for product {n}, the {_nm(it)}. It was drawn before the check against the original.",
                          f"Product {n} again: the {_nm(it)}. New picture, built on the real one."], n), "announcer")
        else:
            air.say(_rot([f"Product {n}: {it['name']}. Rank {it['rank']:,} of {total:,}.", f"Next on the line, product {n}: {it['name']}.",
                          f"Product {n:,} of {total:,}: {it['name']}."], n), "announcer")
        air.say(f"Its screen shows: {_clip(it['concept'], 110)}.", "analyst")

        air.step("brief")
        G = bool(c.get("ground", True)); sp = {}
        if G:
            air.say(_rot([f"Qwen 4 starts from the real thing: what a {_nm(it)} looks like today and what already exists.",
                          f"First the reference. Qwen 4 describes the real {_nm(it)} and checks what is already sold.",
                          "Qwen 4 writes the reference: the real object, what exists, where a screen can go."], n), "announcer")
            qwen.ensure()
            sp = specs.ground(it, force=bool(redo)) or {}  # a second pass gets a new reference, whatever brief it had
        if not sp:
            if not G:
                air.say(_rot(["Qwen 4 is writing the render brief: the object, the screen's place, the text on it.",
                              "First the brief. Qwen 4 describes the object and places the screen.", "Qwen 4 writes the brief for the image model."], n), "announcer")
            qwen.ensure()
            specs.run(only=i)
            sp = _spec(i)
        air.set(spec={k: sp.get(k) for k in ("object", "where", "shows", "setting", "real", "exists", "existing", "better", "size") if sp.get(k)})
        air.tick("brief", bool(sp))
        if sp.get("g"):
            if sp.get("exists") in ("some", "common") and sp.get("existing"):
                air.say(f"A display version already exists. {_clip(sp['existing'], 120)}.", "analyst")
                air.say(f"This one has to beat it: {_clip(sp.get('better'), 120)}.", "announcer")
            else:
                air.say(f"Nothing like it is sold yet. The goal: {_clip(sp.get('better'), 120)}.", "analyst")
            air.say(f"The screen goes {_clip(sp.get('where'), 70)}, {_clip(sp.get('size'), 50)}.", "announcer")
        time.sleep(4)

        best, skipped = _picture(it, air, c, fresh=bool(redo))
        if skipped:
            air.say(f"{H.name() if H else 'The host'} skips the {_nm(it)}. Next product.", "announcer"); return 0
        if not best:
            log(f"line {n}: no picture of {it['name']}"); air.say("No picture came back from the image model. The line moves on and returns to this one later.", "announcer"); return 0
        built = True; q = best.get("qa") or {}; first = bool(redo and best.get("kept"))
        if first:
            air.set(kept_first=True)
        air.say(("The product keeps its first picture. Clip and model stay as they are." if first else
                 f"That one goes on at {q.get('score')} of 10. Next, a motion clip from it." if best.get("pass") else
                 f"None passed. The best goes on at {q.get('score')} of 10, marked below the bar."), "announcer")
        qwen.ensure()

        air.step("clip")
        try:
            clips.run(only=i)
        except Exception as e:
            log(f"line: clip failed: {str(e)[:160]}")
        ok = os.path.exists(out("clips", f"{i}.mp4"))
        air.set(clip=f"/clip/{i}.mp4?t={int(time.time())}" if ok else None); air.tick("clip", ok)
        time.sleep(8)

        air.step("cad")
        R = int(b3d.conf()["rounds"])
        note = ""; tries = 0; kept = False; ok = False; lk = None
        if first and not again:                            # the picture did not change: the CAD made from it stands
            kept = True
        elif redo:
            try:
                if (jload(out("cad.json"), {}) or {}).get(str(i), {}).get("ok"):
                    air.say("The CAD from the first pass. Qwen 4 checks whether it still fits the new picture.", "analyst")
                    lk = b3d.refit(it)
            except Exception as e:
                log(f"line: the CAD recheck failed: {str(e)[:140]}")
            if lk is not None:
                kept = bool(lk.get("looks_like") and lk.get("lcd_ok") and int(lk.get("score") or 0) >= int(c.get("refit_keep", 7)))
                air.say((f"It still fits: {lk.get('score')} of 10. The model stays." if kept else
                         f"It no longer fits: {_clip(lk.get('missing') or lk.get('fix') or 'the form changed', 80)}. Qwen 4 reworks its code."), "qwen")
        if kept:
            rec = (jload(out("cad.json"), {}) or {}).get(str(i)) or {}
            ok = bool(rec.get("ok")) and os.path.exists(out("cad", "glb", f"{i}.glb"))
        elif not redo or lk is None:
            air.say(f"Now the CAD. Qwen 4 writes build123d code, builds it, checks it against the picture, fixes it.", "analyst")
        while not kept:
            b3d.run(only=i, note=note)
            rec = (jload(out("cad.json"), {}) or {}).get(str(i)) or {}
            rv = (jload(out("review.json"), {}) or {}).get(str(i)) or {}
            ok = bool(rec.get("ok")) and os.path.exists(out("cad", "glb", f"{i}.glb"))
            tries += 1
            if H and H.control():
                air.set(ask="cad", cad={"ok": ok, "score": rec.get("score"), "rounds": rec.get("rounds")}, glb=f"/cadglb/{i}.glb?t={int(time.time())}" if ok else None)
                air.say(f"{H.name()}, your call on the CAD. " + (f"Qwen 4 scores its own model {rec.get('score')} of 10." if ok else "It did not build into a valid solid."), "announcer")
                ans = H.ask("cad", it, options=[{"k": "accept", "label": "Accept the CAD"}, {"k": "again", "label": "Another pass"}, {"k": "skip", "label": "Move on"}],
                            suggest={"k": "accept" if ok and int(rec.get("score") or 0) >= 7 else "again", "score": rec.get("score"), "why": rv.get("missing") or rec.get("err") or ""})
                air.set(ask=None)
                if ans:
                    H.decided("cad", it, {"score": rec.get("score"), "ok": ok}, ans)
                    if ans.get("choice") == "accept":
                        air.say(f"{H.name()} accepts the CAD.", "analyst")
                    if ans.get("choice") == "again" and tries < 4:
                        note = str(ans.get("note") or "")
                        air.say(f"{H.name()} sends it back for another pass." + (f" His note: {_clip(note, 80)}." if note else ""), "announcer")
                        continue
                break
            if ok or tries > int(c["cad_retry"]):
                break
            air.say("No valid solid in those rounds. Qwen 4 takes one more pass at it.", "announcer")
        air.tick("cad", ok)

        air.step("mesh")
        mat = rec.get("mat") or {}
        air.set(glb=f"/cadglb/{i}.glb?t={int(time.time())}" if ok else None, cad={"ok": ok, "score": rec.get("score"), "rounds": rec.get("rounds"), "dims": rec.get("dims"), "mat": mat},
                py=f"/cadpy/{i}" if ok else None)
        air.tick("mesh", ok)
        if ok:
            d = rec.get("dims") or []
            air.say((f"The model as it was: {rec.get('score')} of 10." if first else f"The model as it was: {rec.get('score')} of 10 against the new picture." if kept else
                     f"The finished model: {rec.get('score')} of 10 after {rec.get('rounds')} round{'s' if rec.get('rounds') != 1 else ''}.")
                    + (f" {round(d[0])} by {round(d[1])} by {round(d[2])} millimeters." if len(d) == 3 else ""), "announcer")
            body = (mat.get("body") or {}).get("m"); trim = (mat.get("trim") or {}).get("m")
            air.say((f"Body in {body}" + (f", trim in {trim}" if trim and trim != body else "") + ". " if body else "") + "STEP, 3D model and code are free to download.", "analyst")
        else:
            air.say("The CAD did not build into a valid solid. The picture and the clip are kept, and the CAD is tried again in a later pass.", "announcer")
        log(f"line {n}: {it['name']} done in {(time.time() - t0) / 60:.1f} min: picture {q.get('score')}/10, clip {'yes' if air.d.get('clip') else 'no'}, "
            f"CAD {str(rec.get('score')) + '/10' if ok else 'no solid'}" + (" (second pass, CAD kept)" if kept else " (second pass)" if redo else ""))
        time.sleep(22)                                     # the stream shows the verdict, then the model turning next to its code
        return 1
    except Exception:
        for ln in traceback.format_exc().rstrip().splitlines():
            log("line ERROR " + ln)
        event("warn", msg="The line hit an error on this product; it moves on (details in forge.log)")
        built = built or bool(q)
        return 0
    finally:
        s = load()
        s["turn"] = int(s.get("turn") or 0) + 1
        s["next"] = [x for x in s["next"] if int(x) != i]
        grounded = bool(air and (air.d.get("spec") or {}).get("real"))
        extra = dict(g=1, v=V, exists=(air.d.get("spec") or {}).get("exists"), rounds=air.d.get("rounds"),
                     via=(air.d.get("qa") or {}).get("from") or "brief") if grounded else {}      # reviewed against the original
        if redo:                                           # a second pass: the product keeps its entry and its place
            ent = next((x for x in s["done"] if int(x["id"]) == i), None)
            if built and ent is not None:
                if "pic_first" not in ent:
                    ent["pic_first"] = ent.get("pic")
                ent.update({"pic": q.get("score"), "pass": bool((air.d.get("qa") or {}).get("ok")) if air else False,
                            "cad": rec.get("score") if rec.get("ok") else None, "t2": round(time.time()), "s2": round(time.time() - t0), "redo": 1}, **extra)
                if air.d.get("kept_first"):                # nothing beat the first picture: it stays, and so does its old verdict
                    ent.update(kept="first", g=None, via=None)
            f = s.setdefault("refail", {})
            if not built and not skipped:
                f[str(i)] = int(f.get(str(i)) or 0) + 1
            if built or skipped or ent is None or int(f.get(str(i)) or 0) >= 2:      # out of the queue; after two tries with nothing it keeps what it has
                s["redo"] = [x for x in (s.get("redo") or []) if int(x) != i]
                if not built and not skipped:
                    log(f"line: the second pass of {it['name']} gave nothing twice; it keeps its first picture")
        elif skipped:
            s["skip"].append(i)
        elif built:                                        # through the line, whatever came out of the CAD
            s["done"].append(dict({"id": i, "name": it["name"], "t": round(time.time()), "pic": q.get("score"), "pass": bool((air.d.get("qa") or {}).get("ok")) if air else False,
                                   "cad": rec.get("score") if rec.get("ok") else None, "s": round(time.time() - t0)}, **extra))
            (s.get("fail") or {}).pop(str(i), None)
        else:                                              # nothing came out (no picture, an error): it stays in line; after three tries it steps aside
            f = s.setdefault("fail", {}); f[str(i)] = int(f.get(str(i)) or 0) + 1
            if f[str(i)] >= 3:
                s["skip"].append(i); log(f"line: {it['name']} failed three times and steps aside")
        jsave(path(), s)
        if air:
            air.set(on=False, step="end")
        try:
            from . import site
            site.maybe_refresh()
        except Exception:
            pass
