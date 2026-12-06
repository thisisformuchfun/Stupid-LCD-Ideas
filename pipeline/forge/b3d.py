"""Stage: cad. Qwen 4 drafts every item as real CAD in build123d, live on the stream.

For each item with a render that passed the judge (best ranks first):
  1. Qwen 4 looks at the product render and the brief and writes a build123d program: body (the object) and lcd (the screen).
  2. The program runs in .venv-b3d (forge/b3d_worker.py): checks (valid solids, screen on the body, sensible size), then
     STEP, STL and GLB files and a sheet of four views.
  3. Qwen 4 looks at its own views next to the render and grades them (looks like the product, screen right, 1-5, what is
     missing). It gets the views, the checks or the error, and fixes its program. Up to cad.b3d.rounds rounds.
The best round is kept: out/cad/<id>/best.py best.step best.stl views.jpg rounds.json, out/cad/glb/<id>.glb, cad.json, and
its last look as the design review in review.json (grade.py reads both). The GLB from the solid is the item's 3D model.
Everything streams through forge/qwen.py: the code as it is written, the views as they come back, the verdict.

.venv-b3d is made the first time (python -m forge.b3d --setup, detached, about 3 minutes): build123d needs a newer
OpenCascade than .venv-cad's CadQuery, so they do not share an environment."""
import hashlib, json, os, queue, re, shutil, subprocess, sys, threading, time
from .util import cfg, log, out, jload, jsave, event
from . import build, qwen

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENV = os.path.join(ROOT, ".venv-b3d")
PKGS = ["build123d==0.13.0", "pyvista", "trimesh", "pillow", "numpy"]
HOW = "Qwen 4, build123d"


def conf():
    c = dict((cfg().get("cad") or {}).get("b3d") or {})
    c.setdefault("rounds", 3); c.setdefault("exec_timeout_s", 90); c.setdefault("max_tokens", 7000); c.setdefault("effort", "low")
    c.setdefault("good_score", 9); c.setdefault("side", 768)
    return c


def enabled():
    return (cfg().get("cad") or {}).get("engine", "b3d") == "b3d" and bool((cfg().get("cad") or {}).get("enabled", True))


# ---------------------------------------------------------------- the environment
def py():
    if conf().get("python"):                              # tests: a build123d Python somewhere else
        return conf()["python"]
    return os.path.join(VENV, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV, "bin", "python")


def env_ok():
    if conf().get("python"):
        return os.path.exists(py())
    return os.path.exists(py()) and os.path.exists(os.path.join(VENV, "forge_ok.txt"))


def env_state():
    return jload(out("cad", "b3d_env.json"), None) or {}


def ensure_env():
    """True when .venv-b3d is ready. Otherwise starts its setup in the background (once) and returns False."""
    if env_ok():
        return True
    st = env_state()
    from .stevebench import _pid_alive
    if _pid_alive(st.get("pid")) and time.time() - float(st.get("t") or 0) < 1800:
        return False
    if st.get("state") == "error" and time.time() - float(st.get("t") or 0) < 1800:
        return False                                      # failed recently: try again in half an hour
    os.makedirs(out("cad"), exist_ok=True)
    with open(out("cad", "b3d_setup.log"), "ab") as lf:
        flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0           # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        p = subprocess.Popen([sys.executable, "-m", "forge.b3d", "--setup"], cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True)
    jsave(out("cad", "b3d_env.json"), {"state": "installing", "pid": p.pid, "t": time.time()})
    log(f"cad: setting up .venv-b3d for build123d in the background (pid {p.pid}, out\\cad\\b3d_setup.log)")
    return False


def setup():
    """python -m forge.b3d --setup: make .venv-b3d and install build123d + pyvista, then prove it can build and draw a part."""
    def st(state, note=""):
        jsave(out("cad", "b3d_env.json"), {"state": state, "pid": os.getpid(), "t": time.time(), "note": note[:300]})
    def sh(args, timeout):
        print("$ " + " ".join(args), flush=True)
        r = subprocess.run(args, cwd=ROOT, timeout=timeout, creationflags=0x08000000 if os.name == "nt" else 0)
        if r.returncode:
            raise RuntimeError(f"{os.path.basename(args[0])} {' '.join(args[1:3])} exited {r.returncode}")
    try:
        st("installing", "making the environment")
        if not os.path.exists(py()):
            sh([sys.executable, "-m", "venv", VENV], 600)
        st("installing", "pip install " + " ".join(PKGS))
        try:
            sh([py(), "-m", "pip", "install", "--upgrade", "pip"], 900)
        except Exception as e:
            print(f"pip upgrade skipped: {e}", flush=True)
        sh([py(), "-m", "pip", "install", *PKGS], 2400)
        st("installing", "test build")
        t = out("cad", "b3d_selftest"); os.makedirs(t, exist_ok=True)
        res = selftest(t)
        if not res.get("ok"):
            raise RuntimeError("test build failed: " + str(res.get("err"))[:200])
        with open(os.path.join(VENV, "forge_ok.txt"), "w") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + " " + json.dumps({k: res.get(k) for k in ("dims", "faces", "s")}))
        st("ok", f"test build in {res.get('s')} s")
        print("ok", flush=True)
        return 0
    except Exception as e:
        st("error", str(e))
        print(f"setup failed: {e!r}", flush=True)
        return 1


SELFTEST = """from build123d import *
with BuildPart() as p:
    Box(80, 50, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))
    fillet(p.edges().filter_by(Axis.Z), 5)
body = p.part
with BuildPart() as s:
    with Locations((0, 0, 30)):
        Box(40, 24, 1.2, align=(Align.CENTER, Align.CENTER, Align.MIN))
lcd = s.part
body_material = "wood"
body_color = "#a9774a"
"""


def selftest(where):
    w = Worker()
    try:
        w.start()
        return w.run(SELFTEST, where, 120)
    finally:
        w.close()


# ---------------------------------------------------------------- the worker process
class Worker:
    def __init__(self):
        self.p = None
        self.q = None

    def start(self):
        os.makedirs(out("cad"), exist_ok=True)
        self.err = open(out("cad", "b3d_worker.log"), "ab")
        self.p = subprocess.Popen([py(), os.path.join(ROOT, "forge", "b3d_worker.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, text=True, encoding="utf-8", cwd=out("cad"),
                                  creationflags=0x08000000 if os.name == "nt" else 0)
        self.q = queue.Queue()
        p, q = self.p, self.q

        def reader():
            for ln in p.stdout:
                q.put(ln)
            q.put(None)
        threading.Thread(target=reader, daemon=True).start()
        ln = self._line(120)
        if not ln or not json.loads(ln).get("ready"):
            raise RuntimeError("the build123d worker did not start; see out/cad/b3d_worker.log")

    def _line(self, timeout):
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def run(self, code, outdir, timeout, screen=None):
        if self.p is None or self.p.poll() is not None:
            self.start()
        self.p.stdin.write(json.dumps({"code": code, "out": os.path.abspath(outdir), "views": True, "screen": screen}) + "\n")
        self.p.stdin.flush()
        ln = self._line(timeout)
        if ln is None:
            self.close(kill=True)
            return {"ok": False, "err": f"the program ran over {timeout} s and was stopped (too many operations, or a loop that never ends)"}
        try:
            return json.loads(ln)
        except ValueError:
            return {"ok": False, "err": "the worker sent something that is not a result"}

    def close(self, kill=False):
        p = self.p; self.p = None
        if not p:
            return
        try:
            if not kill and p.poll() is None:
                p.stdin.write('{"quit": 1}\n'); p.stdin.flush()
                p.wait(timeout=10)
        except Exception:
            pass
        if p.poll() is None:
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, creationflags=0x08000000)
                else:
                    p.kill()
            except Exception:
                pass
        try:
            self.err.close()
        except Exception:
            pass


_W = {"w": None}


def stop_worker():
    w = _W.get("w"); _W["w"] = None
    if w:
        w.close()


# ---------------------------------------------------------------- talking to Qwen 4
SYSTEM = """You are a mechanical CAD engineer. You write build123d (Python) programs that model everyday objects as clean solids.

Rules:
- Units are millimeters. Z is up. The object stands on the XY plane (lowest point at Z = 0), centered on the origin, at its real size.
  Its front faces -Y (the FRONT view looks at it from -Y).
- Begin with: from build123d import *
  Only build123d and math may be imported. No files, no export or import calls, no printing.
- Leave exactly two parts in two variables:
    body = the object itself (one solid; fuse pieces with +)
    lcd  = its built-in screen: a thin slab 0.8 to 2 mm thick, the size of a small display, on or set slightly into an outer
           surface of the body where the brief says, facing outward. It must touch the body.
- Model what makes the object recognizable: main masses, handles, lids, legs, openings, the screen's housing. Real proportions.
  Skip text, threads, logos and tiny details.
- Say what it is made of, so the 3D model gets real materials (three more variables, plain strings):
    body_material = one of: plastic, glossy plastic, rubber, silicone, steel, aluminum, brass, copper, cast iron, wood, bamboo, glass,
                    ceramic, fabric, leather, paper, cardboard, stone, concrete, wax, foam
    body_color    = the product's main color as "#rrggbb"
  Optional, and worth doing when the product clearly has a second material (a handle, a lid, a cap, a grip, feet, a strap):
    trim          = those pieces as one more part (fuse them with +), NOT fused into body, touching the body
    trim_material, trim_color = as above, for the trim
- Reliable tools:
    with BuildPart() as p:  Box(l, w, h), Cylinder(r, h), Cone(r_bottom, r_top, h), Sphere(r), Torus(R, r)
    align=(Align.CENTER, Align.CENTER, Align.MIN) stands a primitive on its base
    with Locations((x, y, z)):   or   with Locations(Location((x, y, z), (rx, ry, rz))):   to place the next primitives
    Pos(x, y, z) * part, Rot(rx, ry, rz) * part   to move or turn a finished part
    mode=Mode.SUBTRACT cuts, mode=Mode.INTERSECT intersects;   a + b fuses, a - b cuts
    with BuildSketch(Plane.XZ) as s: (Rectangle, Circle, Polygon, ...) then revolve(axis=Axis.Z) for turned shapes
    with BuildSketch(): ... then extrude(amount=d) for prisms;  offset(amount=-t, openings=...) shells a solid
    fillet(p.edges().filter_by(Axis.Z), r) and chamfer(edges, d): small radii only, or skip them. A failed fillet breaks the program.
- Reply with one python code block and nothing after it."""

LOOK_SYS = "You check CAD models against product photos. Answer only with the JSON asked for."
LOOK_SCHEMA = {"type": "object", "properties": {
    "looks_like": {"type": "boolean"}, "lcd_ok": {"type": "boolean"}, "score": {"type": "integer", "minimum": 1, "maximum": 10},
    "missing": {"type": "string"}, "fix": {"type": "string"}, "line": {"type": "string"}},
    "required": ["looks_like", "lcd_ok", "score", "missing", "fix", "line"]}

CHECK_WORDS = {"lcd_on_body": "the screen does not touch the body", "lcd_size": "the screen is the wrong size for the object",
               "lcd_shows": "the screen is buried inside the body", "size_sane": "the object is not a believable real-world size"}


def brief(it, spec):
    s = spec or {}
    try:
        from . import host
        hn = host.notes("cad")
    except Exception:
        hn = []
    house = ("\nThe producer's standing notes about CAD, follow them: " + " ".join(f"({k + 1}) {x}" for k, x in enumerate(hn))) if hn else ""
    return (f"Item: {it['name']} (rank {it['rank']} of 10,000).\n"
            f"What it looks like: {s.get('object') or it['name']}.\n"
            + (f"The real object it is built on: {s['real']}\n" if s.get("real") else "")
            + f"Where the screen goes: {s.get('where') or 'on the front'}" + (f" ({s['size']})" if s.get("size") else "") + ".\n"
            f"What the screen is for: {it.get('concept') or ''}\n"
            "The first picture is the product render. Model the object in it, with its screen." + house)


def extract(txt):
    t = txt or ""
    m = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)```", t, re.S)
    if m:
        return max(m, key=len).strip()
    m = re.search(r"```(?:python|py)?[ \t]*\n(.*)", t, re.S)            # cut off before the closing fence
    if m:
        return m.group(1).strip()
    return t.strip() if ("BuildPart" in t or "build123d" in t) else ""


def count_ops(code):
    return len(re.findall(r"\b(?:Box|Cylinder|Cone|Sphere|Torus|Wedge|extrude|revolve|loft|sweep|fillet|chamfer|offset|mirror|Hole|"
                          r"CounterBoreHole|Rectangle|RectangleRounded|Circle|Ellipse|Polygon|RegularPolygon|SlotOverall|Polyline|Spline|"
                          r"ThreePointArc|Line|split|make_face)\s*\(", code or ""))


def look(it, img, views, code, rnd, of, live, kind="cadlook", task=None):
    user = ("Picture 1 is the product photo. Picture 2 is a CAD model of it in four views (ISO, FRONT, RIGHT, TOP): the body gray, "
            f"the screen blue.\nThe product: {it['name']}.\n"
            "looks_like: would someone recognize the CAD as this product (overall shape, main parts, proportions)?\n"
            "lcd_ok: is the blue screen on the object where the photo's screen is, about the right size, facing out?\n"
            "score: 1 to 10, how good is this CAD as a model of the product with its screen? Be a hard judge: 9-10 only if it is clearly "
            "this product, every main part there, real proportions, the screen in the right place. 7-8: recognizable, something missing. "
            "5-6: the general shape only. 1-4: not this product.\n"
            "missing: the main parts that are missing or wrong, a few words, or empty.\n"
            "fix: one sentence, the most important change to make next.\n"
            + __import__("forge.ideajudge", fromlist=["line_brief"]).line_brief())
    return qwen.ask_json(LOOK_SYS, user, LOOK_SCHEMA, images=[img, views], kind=kind, task=task or f"Checking its CAD, round {rnd}: {it['name']}",
                         temperature=0.1, max_tokens=400, retries=2, live=live, side=896)


def refit(it):
    """The product got a new picture (showcase.py, second pass): is its CAD still a model of it? Qwen 4 looks at the CAD's four
    views next to the new picture. The record and the review take the new verdict, so a later pass is measured against what
    the CAD is worth now and starts from the right fix. Returns the look, or None when there is no CAD to check."""
    i = it["id"]; base = out("cad", str(i)); vp = os.path.join(base, "views.jpg"); img = out("img", f"{i}.webp")
    rec = (jload(out("cad.json"), {}) or {}).get(str(i)) or {}
    if not (rec.get("ok") and os.path.exists(vp) and os.path.exists(os.path.join(base, "best.py")) and os.path.exists(img)):
        return None
    lk = look(it, img, vp, "", 0, int(conf()["rounds"]), {"id": i, "name": it["name"], "rank": it["rank"], "img": f"/img/{i}.webp"},
              kind="refit", task=f"Does its CAD still fit the new picture: {it['name']}")      # not a "cad" kind: the page keeps the product view
    lk["line"] = __import__("forge.ideajudge", fromlist=["clean_line"]).clean_line(lk.get("line"), 200)
    cst = jload(out("cad.json"), {}) or {}; rec = cst.get(str(i)) or rec
    if "score_first" not in rec:
        rec["score_first"] = rec.get("score")              # what it scored against the picture it was built from
    rec.update(score=lk.get("score"), looks=lk.get("looks_like"), scale=10, refit=time.time(),
               below=int(lk.get("score") or 0) < int(conf()["good_score"]))
    cst[str(i)] = rec; jsave(out("cad.json"), cst)
    rvs = jload(out("review.json"), {}) or {}; rv = rvs.get(str(i)) or {"model": qwen.alias(), "src": "qwen4", "rev": rec.get("rev"), "mesh_ok": True}
    rv.update(cad_ok=lk.get("looks_like"), lcd_ok=lk.get("lcd_ok"), score=lk.get("score"), missing=lk.get("missing") or "", fix=lk.get("fix") or "",
              line=lk.get("line") or "", scale=10, t=time.time())
    rvs[str(i)] = rv; jsave(out("review.json"), rvs)
    log(f"cad {i} {it['name']}: against the new picture {lk.get('score')}/10, looks {lk.get('looks_like')}, screen {lk.get('lcd_ok')}")
    return lk


def _url(i, rnd):
    return f"/cadview/{int(i)}/{int(rnd)}.jpg"


def make(it, spec, img, W, n, of, prior=None, note=""):
    """All rounds for one item. prior: (code, record, review) of its best CAD so far, when this is another pass at it.
    Returns (best round or None, rounds, tokens)."""
    c = conf(); R = max(1, int(c["rounds"])); i = it["id"]
    base = out("cad", str(i)); os.makedirs(base, exist_ok=True)
    text = brief(it, spec)
    if prior and prior[0]:
        pc, pr, pv = prior
        text += (f"\n\nYour best program for it so far scored {pr.get('score')} of 10 and it needs {c['good_score']}."
                 + (f" Missing or wrong: {pv.get('missing')}." if pv.get("missing") else "") + (f" Most important fix: {pv.get('fix')}" if pv.get("fix") else "")
                 + "\nHere it is. Improve it and send the whole program:\n```python\n" + pc.strip() + "\n```")
    if note:
        text += "\n\nThe producer looked at it and said: " + str(note)[:300] + "\nDo that."
    msgs = [{"role": "system", "content": SYSTEM},
            {"role": "user", "content": [qwen.image_part(img, int(c["side"])), {"type": "text", "text": text}]}]
    rounds, best, tok, summ = [], None, 0, []
    common = {"id": i, "name": it["name"], "rank": it["rank"], "img": f"/img/{i}.webp", "of": R, "n": n, "items": of, "rounds": summ}
    try:                                                   # what the booth says about this one while it works (about 6 s)
        from . import booth
        old = (prior or (None, {}, {}))[1] or {}
        booth.pack_item(it, f"Qwen 4 is about to write {it['name']} as a real CAD model in Python code, live, from its product photo. Up to {R} rounds; it needs {c['good_score']} of 10 from its own look.",
                        dict(common, round=1), extra=(f"It tried this one before and only got {old['score']} of 10. This is the comeback." if old.get("score") else ""))
    except Exception as e:
        log(f"  cad {i}: no commentary ({str(e)[:100]})")
    for rnd in range(1, R + 1):
        prev = rounds[-1] if rounds else {}
        live = dict(common, round=rnd, views=prev.get("views_url"), checks=prev.get("checks"), score=(prev.get("look") or {}).get("score"))
        r = qwen.chat(msgs, kind="cad", task=f"Writing build123d, round {rnd} of {R}: {it['name']}", effort=c["effort"],
                      max_tokens=int(c["max_tokens"]), temperature=0.6, top_p=0.95, timeout=900, live=live, text_tail=6000)
        tok += int(r.get("tok") or 0)
        code = extract(r["text"])
        rec = {"round": rnd, "code": code, "tok": r.get("tok"), "s": round(r.get("s") or 0, 1)}
        msgs.append({"role": "assistant", "content": "```python\n" + code + "\n```" if code else (r["text"] or "")[-4000:]})
        if not code:
            rec.update(ok=False, err="no program in the reply")
            rounds.append(rec)
            summ.append({"r": rnd, "ok": False, "err": "no program in the reply"})
            msgs.append({"role": "user", "content": "There was no python code block in your reply. Send the whole build123d program in one code block."})
            continue
        qwen.LIVE.set(busy=True, kind="cad", phase="building", task=f"Building round {rnd}: {it['name']}", code=code[-6000:], **live)
        qwen.LIVE.write(force=True)
        rd = os.path.join(base, f"r{rnd}")
        shutil.rmtree(rd, ignore_errors=True)
        res = W.run(code, rd, int(c["exec_timeout_s"]), screen={"text": (spec or {}).get("shows") or "", "title": it["name"],
                                                                "font": os.path.join(ROOT, "data", "fonts", "Archivo_wght_800_.ttf")})
        rec.update(ok=bool(res.get("ok")), err=res.get("err") or "", checks=res.get("checks"), dims=res.get("dims"), faces=res.get("faces"),
                   run_s=res.get("s"), gap=res.get("gap"), ratio=res.get("ratio"), mat=res.get("mat"), notes=res.get("notes"))
        if not res.get("ok"):
            rounds.append(rec)
            summ.append({"r": rnd, "ok": False, "err": rec["err"][:240]})
            qwen.LIVE.set(busy=True, phase="error", err=rec["err"][:300], code=code[-6000:], **live); qwen.LIVE.write(force=True)
            event("cadround", id=i, name=it["name"], r=rnd, ok=False, err=rec["err"][:160])
            msgs.append({"role": "user", "content": f"Your program failed:\n{rec['err']}\nFix it and send the whole program again."})
            continue
        rec["views_url"] = _url(i, rnd)
        fails = [CHECK_WORDS[k] for k, v in (res.get("checks") or {}).items() if not v and k in CHECK_WORDS]
        qwen.LIVE.set(busy=True, phase="looking", views=rec["views_url"], checks=res.get("checks"), err="", code=code[-6000:],
                      dims=res.get("dims"), **{k: v for k, v in live.items() if k not in ("views", "checks")})
        qwen.LIVE.write(force=True)
        try:
            lk = look(it, img, res["files"]["views"], code, rnd, R, dict(live, views=rec["views_url"], checks=res.get("checks"), code=code[-6000:]))
        except Exception as e:
            lk = None
            log(f"  cad {i}: the look failed: {str(e)[:160]}")
        rec["look"] = lk
        rec["files"] = res.get("files")
        rounds.append(rec)
        if lk:
            lk["line"] = __import__("forge.ideajudge", fromlist=["clean_line"]).clean_line(lk.get("line"), 200)
        summ.append({"r": rnd, "ok": True, "score": (lk or {}).get("score"), "looks": (lk or {}).get("looks_like"), "lcd": (lk or {}).get("lcd_ok"), "line": (lk or {}).get("line") or "",
                     "missing": (lk or {}).get("missing") or "", "fix": (lk or {}).get("fix") or "", "fails": fails, "views": rec["views_url"]})
        qwen.LIVE.set(rounds=summ); qwen.LIVE.write(force=True)
        event("cadround", id=i, name=it["name"], r=rnd, ok=True, score=(lk or {}).get("score"), looks=(lk or {}).get("looks_like"),
              lcd=(lk or {}).get("lcd_ok"), checks=res.get("checks"))
        if best is None or key(rec) > key(best):
            best = rec
        good = lk and lk.get("looks_like") and lk.get("lcd_ok") and int(lk.get("score") or 0) >= int(c["good_score"]) and not fails
        if good or rnd == R:
            break
        say = ["This is what your program made (picture: four views, ISO, FRONT, RIGHT, TOP; body gray, screen blue)."]
        if fails:
            say.append("Checks that failed: " + "; ".join(fails) + ".")
        if lk:
            say.append(f"Compared with the product photo it scores {lk.get('score')} of 10; it needs {c['good_score']}." + (f" Missing or wrong: {lk.get('missing')}." if lk.get("missing") else "")
                       + (f" Most important fix: {lk.get('fix')}" if lk.get("fix") else ""))
        say.append(f"Its size is {' x '.join(str(x) for x in (res.get('dims') or []))} mm. Improve the model and send the whole program again.")
        msgs.append({"role": "user", "content": [qwen.image_part(res["files"]["views"], 1024), {"type": "text", "text": " ".join(say)}]})
    return best, rounds, tok


def key(rec):
    lk = rec.get("look") or {}
    ch = rec.get("checks") or {}
    return (bool(rec.get("ok")), all(ch.values()) if ch else False, bool(lk.get("looks_like")), bool(lk.get("lcd_ok")), int(lk.get("score") or 0), -rec["round"])


def install(it, best, rounds, tok, t0):
    """Keep the best round as the item's CAD."""
    i = it["id"]; base = out("cad", str(i)); f = best["files"]
    hdr = (f"# CAD by {qwen.name()} in build123d (lcd-forge)\n# {it['name']}, rank {it['rank']} of 10,000. Round {best['round']} of {len(rounds)}.\n"
           "# Units mm, Z up. body = the object, lcd = its screen. Free for noncommercial use (Meatbag Labs).\n"
           "# To get files: export_step(Compound(children=[body, lcd]), 'item.step')\n\n")
    with open(os.path.join(base, "best.py"), "w", encoding="utf-8") as fh:
        fh.write(hdr + best["code"].rstrip() + "\n")
    for k in ("step", "stl"):
        shutil.copyfile(f[k], os.path.join(base, f"best.{k}"))
    shutil.copyfile(f["views"], os.path.join(base, "views.jpg"))
    os.makedirs(out("cad", "glb"), exist_ok=True)
    shutil.copyfile(f["glb"], out("cad", "glb", f"{i}.glb"))
    for r in rounds:                                     # keep each round's views for replays, drop its heavy files
        rd = os.path.join(base, f"r{r['round']}")
        for k in ("step", "stl", "glb"):
            try:
                os.remove(os.path.join(rd, f"best.{k}"))
            except OSError:
                pass
    lk = best.get("look") or {}
    ch = best.get("checks") or {}
    rev = hashlib.sha1(best["code"].encode()).hexdigest()[:10]
    rec = {"ok": True, "src": "qwen4", "how": HOW, "model": qwen.alias(), "rev": rev, "rounds": len(rounds), "best_round": best["round"],
           "score": lk.get("score"), "looks": lk.get("looks_like"), "lcd": bool(ch.get("lcd_on_body") and ch.get("lcd_size") and ch.get("lcd_shows")),
           "checks": ch, "dims": best.get("dims"), "faces": best.get("faces"), "ops": count_ops(best["code"]), "t": time.time(),
           "s": round(time.time() - t0), "tok": tok, "v": 4, "scale": 10, "below": int(lk.get("score") or 0) < int(conf()["good_score"]),
           "mat": best.get("mat") or {}}
    rv = {"model": qwen.alias(), "src": "qwen4", "rev": rev, "cad_ok": lk.get("looks_like"), "lcd_ok": lk.get("lcd_ok"), "mesh_ok": True,
          "score": lk.get("score"), "missing": lk.get("missing") or "", "fix": lk.get("fix") or "", "line": lk.get("line") or "", "scale": 10,
          "t": time.time()} if lk else None
    return rec, rv


def s10(r):
    """A CAD score out of 10. Records from before the 10-point judge (scale missing) count as 0: they get a pass under it."""
    return int((r or {}).get("score") or 0) if (r or {}).get("scale") == 10 else 0


def todo_items(limit=None):
    """Renders that passed and have no CAD yet, best ranks first; then the ones whose CAD is not at cad.b3d.good_score of 10 yet
    (or did not build), fewest passes first: Qwen 4 keeps going at them until they are."""
    from . import images
    st = images.state() if hasattr(images, "state") else (jload(out("images.json"), {}) or {})
    cst = jload(out("cad.json"), {}) or {}
    need = int(conf()["good_score"])
    new, again = [], []
    for it in sorted(build.items(), key=lambda x: x["rank"]):
        e = st.get(str(it["id"])) or {}
        if not e.get("final") or not os.path.exists(out("img", f"{it['id']}.webp")):
            continue
        b = next((a for a in e.get("att", []) if a.get("a") == e.get("best")), None)
        if not (b and b.get("pass")):
            continue
        c = cst.get(str(it["id"]))
        if not c:
            new.append(it)
        elif not c.get("ok") or s10(c) < need:
            again.append((int(c.get("passes") or 1), it["rank"], it))
    L = new + [x[2] for x in sorted(again, key=lambda x: x[:2])]
    return L[:limit] if limit else L


def run(limit=None, until=None, only=None, note=""):
    if not enabled():
        return 0
    if not ensure_env():
        log("cad: .venv-b3d is still being set up; CAD waits"); return 0
    if not qwen.ready():
        log(f"cad: Qwen 4 is not set up yet (missing {qwen.missing()})"); return 0
    todo = todo_items(limit) if only is None else [it for it in build.items() if int(it["id"]) == int(only)]     # only: the live build, even when its picture is under the bar
    log(f"cad: {len(todo)} items waiting for Qwen 4 CAD")
    event("stage", s="cad", todo=len(todo))
    if not todo:
        return 0
    sp = jload(out("specs.json"), {}) or {}
    W = _W["w"] = Worker()
    done = 0
    try:
        for n, it in enumerate(todo):
            if until and time.time() > until - 45:
                break
            i = it["id"]; t0 = time.time()
            cst0 = jload(out("cad.json"), {}) or {}
            old = cst0.get(str(i)) or {}
            prior = None
            if old.get("ok") and os.path.exists(os.path.join(out("cad"), str(i), "best.py")):
                with open(os.path.join(out("cad"), str(i), "best.py"), encoding="utf-8") as fh:
                    prior = (fh.read().split("\n\n", 1)[-1], old, (jload(out("review.json"), {}) or {}).get(str(i)) or {})
            try:
                best, rounds, tok = make(it, sp.get(str(i)), out("img", f"{i}.webp"), W, n + 1, len(todo), prior=prior, note=note)
            except Exception as e:
                log(f"cad {i}: {str(e)[:240]}")
                if "Qwen 4" in str(e) and ("load" in str(e) or "not set up" in str(e)):
                    break
                best, rounds, tok = None, [{"round": 1, "ok": False, "err": str(e)[:300]}], 0
            cst = jload(out("cad.json"), {}) or {}
            rvs = jload(out("review.json"), {}) or {}
            prev = cst.get(str(i)) or {}
            jsave(os.path.join(out("cad", str(i)), "rounds.json"), [{k: v for k, v in r.items() if k != "files"} for r in rounds])
            passes = int(prev.get("passes") or (1 if prev else 0)) + 1
            keep_old = False; this = best
            if best and prev.get("ok") and prev.get("scale") == 10 and int(((best.get("look") or {}).get("score")) or 0) <= s10(prev):
                prev["passes"] = passes; prev["t_try"] = time.time()          # this pass did not beat the CAD it has: keep that one
                cst[str(i)] = prev; rec = prev
                best = None; keep_old = True
            elif best:
                rec, rv = install(it, best, rounds, tok, t0)
                rec["passes"] = passes
                cst[str(i)] = rec
                if rv:
                    rvs[str(i)] = rv
                jsave(out("review.json"), rvs)
            elif prev.get("ok") and prev.get("scale") == 10:
                prev["passes"] = passes; prev["t_try"] = time.time()
                cst[str(i)] = prev; rec = prev; keep_old = True
            else:
                err = next((r.get("err") for r in reversed(rounds) if r.get("err")), "no valid solid")
                cst[str(i)] = {"ok": False, "src": "qwen4", "err": err[:300], "rounds": len(rounds), "tries": int(prev.get("tries") or 0) + 1,
                               "passes": passes, "t": time.time(), "s": round(time.time() - t0), "tok": tok, "v": 3}
                rec = cst[str(i)]
            jsave(out("cad.json"), cst)
            lk = (best or {}).get("look") or {}
            if keep_old:
                lk = (this or {}).get("look") or {}
                task = f"Not better than the {prev.get('score')} of 10 it has; keeping that: {it['name']}"
            else:
                task = f"CAD done: {it['name']}" if best else f"No solid this time: {it['name']}"
            qwen.LIVE.set(busy=False, kind="cad", phase="verdict", id=i, name=it["name"], rank=it["rank"], round=len(rounds), task=task,
                          verdict={"ok": bool(best), "score": lk.get("score"), "looks": lk.get("looks_like"), "lcd": lk.get("lcd_ok"),
                                   "missing": lk.get("missing"), "err": None if best else rec.get("err"), "rounds": len(rounds),
                                   "glb": f"/cadglb/{i}.glb" if best else None, "ops": rec.get("ops"), "dims": rec.get("dims")},
                          views=_url(i, best["round"]) if best else None, code=(best or {}).get("code", "")[-6000:])
            qwen.LIVE.write(force=True)
            event("cad", id=i, src="qwen4", name=it["name"], rank=it["rank"], how=HOW, glb=bool(best), ok=bool(best), score=lk.get("score"),
                  looks=lk.get("looks_like"), lcd=rec.get("lcd"), rounds=len(rounds), err=None if best else rec.get("err", "")[:160],
                  s=round(time.time() - t0), n=n + 1, of=len(todo))
            log(f"cad {i} {it['name']} pass {passes}: " + (f"round {best['round']} of {len(rounds)}, score {lk.get('score')}/10, looks {lk.get('looks_like')}, "
                                              f"screen {lk.get('lcd_ok')}" if best else
                                              f"best this pass {lk.get('score')}/10, not above the {prev.get('score')}/10 it has, kept that" if keep_old else
                                              f"no solid after {len(rounds)} rounds ({rec.get('err', '')[:120]})")
                + f", {round(time.time() - t0)} s, {tok} tokens")
            done += 1
            if done % 5 == 0:
                try:
                    from . import site
                    site.maybe_refresh()
                except Exception:
                    pass
            time.sleep(8)                                  # a beat for the stream to show the verdict before the next item starts
    finally:
        stop_worker()
    return done


if __name__ == "__main__":
    os.chdir(ROOT)
    if "--setup" in sys.argv:
        from . import util
        util.load_config(None)
        sys.exit(setup())
