"""The move to Qwen 4 (Dec 4), finished by the run itself while the stream shows the construction page.

While out/construction.json says on, run.py runs this instead of the pipeline:
  1. Qwen 4's vision projector (mmproj) comes down next to the weights (forge/bench_fetch.py).
  2. .venv-b3d gets build123d (forge/b3d.py --setup).
  3. StepCAD's folder in WSL (~/lcd-stepcad, about 12 GB, set up by the old CAD stage) is removed.
  4. Qwen 4 is loaded with vision and passes two tests: read a number off a picture (JSON), and write a build123d
     program for a smart plunger that builds, with its screen on the body.
Each step lights up on the construction page. Results: out/qwen/prep.json. When all pass and construction.json has
"auto_live": true, the page flips back to the live show; otherwise the run waits for "on" to be set to false."""
import json, os, shutil, subprocess, time
from .util import cfg, log, out, jload, jsave, event

NOWIN = 0x08000000 if os.name == "nt" else 0


def cons():
    return jload(out("construction.json"), None) or {}


def on():
    return bool(cons().get("on"))


def _update(**kw):
    c = cons()
    if not c:
        return
    c.update(kw)
    jsave(out("construction.json"), c)


def step(k, state=None, note=None):
    c = cons()
    for s in c.get("steps") or []:
        if s.get("k") == k:
            if state:
                s["state"] = state
            if note is not None:
                s["note"] = note
    jsave(out("construction.json"), c)


def crate(name, gone=True):
    c = cons()
    for x in c.get("crates") or []:
        if x.get("name") == name:
            x["gone"] = gone
    jsave(out("construction.json"), c)


def say(text):
    _update(say=text)


def _wait(cond, what, limit_s, every=10, tick=None):
    t0 = time.time()
    while not cond():
        if not on():
            return False
        if time.time() - t0 > limit_s:
            raise TimeoutError(f"{what} did not finish in {limit_s / 60:.0f} min")
        if tick:
            tick()
        time.sleep(every)
    return True


def fetch_vision(res):
    from . import qwen, stevebench
    if qwen.ready():
        res["vision_files"] = "present"; return
    stevebench.ensure_fetch()
    def tick():
        st = jload(out("bench", "fetch.json"), None) or {}
        f = (st.get("files") or {}).get(cfg().get("qwen", {}).get("mmproj", "mmproj-F16.gguf")) or {}
        if f.get("size"):
            pct = int(100 * f.get("done", 0) / f["size"])
            step("teach", note=f"downloading Qwen 4's eyes (vision projector): {pct}%")
        if st.get("state") in ("error", "no space"):
            raise RuntimeError(f"model download: {st.get('state')} {st.get('note', '')}")
    _wait(qwen.ready, "the vision projector download", 3600, 10, tick)
    res["vision_files"] = "downloaded"


def setup_b3d(res):
    from . import b3d
    step("teach", note="installing build123d for Qwen 4's CAD")
    def tick():
        st = b3d.env_state()
        if st.get("state") == "error":
            raise RuntimeError("build123d setup failed: " + str(st.get("note"))[:200])
        if st.get("note"):
            step("teach", note="build123d: " + str(st["note"])[:60])
    b3d.ensure_env()
    _wait(b3d.env_ok, "the build123d setup", 2700, 10, tick)
    res["b3d"] = (b3d.env_state() or {}).get("note") or "ok"


def remove_stepcad(res):
    """StepCAD lived in WSL (~/lcd-stepcad, its own Python, vLLM and weights). The old CAD stage put it there; it goes."""
    if os.name != "nt" or not shutil.which("wsl.exe"):
        res["stepcad"] = "no WSL here"; return
    from .stepcad import _wsl
    try:
        rc, txt = _wsl(["-l", "-q"], 30)
    except Exception as e:
        res["stepcad"] = f"wsl -l failed: {str(e)[:120]}"; return
    names = [x.strip() for x in txt.splitlines() if x.strip() and " " not in x.strip()]
    names = [n for n in names if not n.lower().startswith(("docker-desktop", "rancher", "podman"))]
    gone = []
    for d in names:
        try:
            rc, txt = _wsl(["-d", d, "--", "bash", "-lc",
                            "if [ -d ~/lcd-stepcad ]; then du -sh ~/lcd-stepcad 2>/dev/null | cut -f1; rm -rf ~/lcd-stepcad && echo REMOVED; else echo NONE; fi"], 900)
        except Exception as e:
            res.setdefault("stepcad_err", []).append(f"{d}: {str(e)[:100]}"); continue
        if "REMOVED" in txt:
            size = txt.split()[0] if txt.split() else "?"
            gone.append(f"{d} ({size})")
    res["stepcad"] = ("removed from " + ", ".join(gone)) if gone else "not found"
    log(f"prep: StepCAD {res['stepcad']}")
    crate("StepCAD", True)


def test_vision(res):
    from PIL import Image, ImageDraw, ImageFont
    from . import qwen
    step("teach", note="loading Qwen 4 with vision")
    im = Image.new("RGB", (512, 512), (250, 248, 240))
    d = ImageDraw.Draw(im)
    try:
        f = ImageFont.truetype(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "fonts", "Archivo_wght_800_.ttf"), 300)
    except Exception:
        f = ImageFont.load_default()
    d.rounded_rectangle([60, 60, 452, 452], 40, fill=(30, 110, 255))
    d.text((256, 260), "7", font=f, fill=(255, 255, 255), anchor="mm")
    sch = {"type": "object", "properties": {"number": {"type": "integer"}, "color": {"type": "string"}}, "required": ["number", "color"]}
    t0 = time.time()
    a = qwen.ask_json("Read the picture.", "What number is in the picture, and what color is the square behind it?", sch, images=[im],
                      kind="test", task="Test: can Qwen 4 see?", retries=2)
    res["vision"] = {"answer": a, "ok": int(a.get("number") or 0) == 7, "s": round(time.time() - t0, 1),
                     "load_s": (jload(out("qwen", "server.json"), None) or {}).get("load_s")}
    log(f"prep: vision test {res['vision']}")
    if not res["vision"]["ok"]:
        raise RuntimeError(f"Qwen 4 misread the test picture: {a}")
    step("teach", note=f"Qwen 4 can see: read the 7 in {res['vision']['s']} s")


def test_cad(res):
    from . import b3d, qwen
    step("teach", note="Qwen 4 is drafting a smart plunger in build123d")
    msgs = [{"role": "system", "content": b3d.SYSTEM},
            {"role": "user", "content": "Item: smart plunger. What it looks like: a red rubber suction cup on a long round wooden handle. "
                                        "Where the screen goes: set into the handle, a third of the way down from the top, facing forward. "
                                        "Write the build123d program."}]
    w = b3d.Worker()
    t0 = time.time()
    tries = []
    try:
        for k in range(3):
            r = qwen.chat(msgs, kind="cad", task="Test: build123d smart plunger", effort=b3d.conf()["effort"], max_tokens=6000,
                          temperature=0.6, top_p=0.95, text_tail=6000, live={"name": "smart plunger", "round": k + 1, "of": 3})
            code = b3d.extract(r["text"])
            rr = w.run(code, out("qwen", "selftest", f"r{k + 1}"), 120) if code else {"ok": False, "err": "no code block"}
            tries.append({"ok": rr.get("ok"), "err": rr.get("err"), "checks": rr.get("checks"), "tok": r.get("tok"), "tps": r.get("tps")})
            if rr.get("ok"):
                break
            msgs += [{"role": "assistant", "content": r["text"][-4000:]},
                     {"role": "user", "content": f"Your program failed:\n{rr.get('err')}\nFix it and send the whole program again."}]
    finally:
        w.close()
    ok = bool(tries and tries[-1].get("ok"))
    res["cad"] = {"ok": ok, "tries": tries, "s": round(time.time() - t0, 1)}
    log(f"prep: CAD test {'built' if ok else 'failed'} in {len(tries)} tries, {res['cad']['s']} s")
    if not ok:
        raise RuntimeError("Qwen 4's test plunger did not build: " + str(tries[-1].get("err") if tries else "")[:200])
    tps = [t.get("tps") for t in tries if t.get("tps")]
    say(f"Qwen 4 just built a smart plunger in build123d{', first try' if len(tries) == 1 else ''}"
        + (f", at {round(tps[-1])} tokens a second." if tps else "."))
    step("teach", note=f"plunger built in {len(tries)} {'try' if len(tries) == 1 else 'tries'}; judge, briefs and CAD all on Qwen 4")


def run():
    """Returns True when the system may go on air."""
    res = jload(out("qwen", "prep.json"), None) or {}
    res["t"] = time.time()
    try:
        step("teach", "active")
        crate("CAD-Coder 13B", True)                     # its folder was deleted Dec 1 (config cad.coder: false)
        fetch_vision(res)
        if not on():
            return False
        setup_b3d(res)
        if not on():
            return False
        if not res.get("stepcad", "").startswith("removed"):
            remove_stepcad(res)
        test_vision(res)
        test_cad(res)
        res["ok"] = True
        step("teach", "done")
        step("air", "active", "Qwen 4 does every job now. Starting from item #1")
        jsave(out("qwen", "prep.json"), res)
        event("prep", ok=True)
        if cons().get("auto_live"):
            time.sleep(20)                                 # let the page show the finished checklist
            step("air", "done")
            _update(on=False)
            log("prep: all checks passed; back on air")
        else:
            log("prep: all checks passed; waiting for out/construction.json on: false")
        return True
    except Exception as e:
        res["ok"] = False; res["err"] = str(e)[:400]
        jsave(out("qwen", "prep.json"), res)
        log(f"prep: {str(e)[:300]}")
        step("teach", note="stuck: " + str(e)[:70])
        return False
    finally:
        try:
            from . import qwen
            qwen.stop("prep done")
        except Exception:
            pass
