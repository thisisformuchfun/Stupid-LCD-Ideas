"""Stage: cad. Real parametric CAD (CadQuery code + STEP) for every item, from two local CAD models:
  CAD-Coder 13B (CADCODER/CAD-Coder, LLaVA-1.5 13B fine-tuned on 163k CAD image/code pairs) reads a picture and writes
    CadQuery. run_image() gives every item a first CAD from its final product render, right after the images are done.
  CADReasoner 2B (kulibinai/cadreasoner, Apache-2.0) reverse-engineers the TRELLIS.2 mesh with geometric feedback.
Once an item has a 3D mesh, run() makes three candidates (CADReasoner from the mesh, CAD-Coder from a gray CAD-style render
of the mesh, and the CAD-Coder result from the product render), scores each against the mesh with a rotation-invariant chamfer
distance, and keeps the closest. Workers run in .venv-cad as subprocesses, never sharing the GPU with ComfyUI or Ollama.
Outputs: out/cad/<id>/best.py best.step best.stl (+ coder_img.*), out/cad/glb/<id>.glb, state in out/cad.json"""
import json, os, shutil, subprocess, sys, time
from .util import cfg, log, out, jload, jsave, ROOT, event
from . import build

SRC = {"reasoner": "CADReasoner 2B, from the 3D mesh", "mesh": "CAD-Coder 13B, from a render of the 3D mesh",
       "img": "CAD-Coder 13B, from the product render"}
CHILD = []                                             # running worker processes (killed by the run.py watchdog)
_CODER_FAILED = False


def kill_children():
    for p in list(CHILD):
        try:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)
            else:
                p.kill()
        except Exception:
            pass


def kill_orphans():
    """Stop CAD workers left over from an earlier run (a restart or crash can leave one holding 10+ GB of the GPU).
    Matches only python processes whose command line runs this folder's cad_worker.py or cadcoder_worker.py, and never
    this run's own workers or the background CAD-Coder download (--convert). Returns the process numbers stopped."""
    if os.name != "nt":
        return []
    mine = {p.pid for p in CHILD}
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=60, creationflags=0x08000000)
        rows = json.loads(r.stdout or "[]")
    except Exception:
        return []
    if isinstance(rows, dict):
        rows = [rows]
    here = os.path.join(ROOT, "forge").replace("/", "\\").lower()
    killed = []
    for row in rows:
        cl = (row.get("CommandLine") or "").replace("/", "\\").lower(); pid = row.get("ProcessId")
        if not pid or pid in mine or pid == os.getpid() or "--convert" in cl:
            continue
        if here in cl and ("cadcoder_worker.py" in cl or "cad_worker.py" in cl):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, creationflags=0x08000000)
            killed.append(pid)
    if killed:
        log(f"cad: stopped {len(killed)} leftover CAD worker(s) from an earlier run: {killed}")
    return killed


def run_worker(cmd, logname):
    from . import thermal
    thermal._cfg()                                     # LCD_TMAX / LCD_TTARGET for the worker's own guard
    thermal.gate(long=True)
    # model downloads: the Xet backend of huggingface_hub dies without a word on this PC; plain HTTP resumes fine
    env = dict(os.environ, HF_HUB_DISABLE_XET="1", HF_HUB_DOWNLOAD_TIMEOUT="60", HF_HUB_DISABLE_SYMLINKS_WARNING="1")
    with open(out("cad", logname), "a", encoding="utf-8") as lf:
        p = subprocess.Popen(cmd, stdout=lf, stderr=subprocess.STDOUT, env=env)
        CHILD.append(p)
        try:
            return p.wait()
        finally:
            CHILD.remove(p)


def worker_python():
    c = cfg()["cad"]
    if c.get("python"):
        return c["python"]
    p = os.path.join(ROOT, ".venv-cad", "Scripts", "python.exe") if os.name == "nt" else os.path.join(ROOT, ".venv-cad", "bin", "python")
    return p if os.path.exists(p) else None


def state():
    return jload(out("cad.json"), {}) or {}


def glb_to_stl(src, dst):
    import trimesh
    m = trimesh.load(src, force="mesh")
    if m.is_empty:
        raise ValueError("empty mesh")
    m.export(dst)


def stl_to_glb(src, dst):
    import numpy as np, trimesh
    m = trimesh.load(src, force="mesh")
    # one material colour, not face colours: trimesh turns face colours into vertex colours with scipy, which the run's venv lacks
    m.visual = trimesh.visual.TextureVisuals(material=trimesh.visual.material.PBRMaterial(
        baseColorFactor=[176, 186, 196, 255], metallicFactor=0.1, roughnessFactor=0.6))
    trimesh.Scene(m).export(dst)
    npx = shutil.which("npx")
    if npx and os.path.getsize(dst) > 300_000:          # simple solids are small already; skip the slow npx start
        tmp = dst + ".opt.glb"
        try:
            subprocess.run([npx, "--yes", "@gltf-transform/cli", "optimize", dst, tmp, "--compress", "meshopt", "--simplify", "false"],
                           check=True, capture_output=True, timeout=300)
            if os.path.getsize(tmp) < os.path.getsize(dst):
                os.replace(tmp, dst)
        except Exception:
            pass
        if os.path.exists(tmp):
            os.remove(tmp)


def mock_worker(jobs, wdir):
    """Dry runs: a box sized to the target's bounds, as fake CadQuery code."""
    import trimesh
    for j in jobs:
        d = os.path.join(wdir, str(j["id"])); os.makedirs(d, exist_ok=True)
        m = trimesh.load(j["stl"], force="mesh"); e = m.extents
        code = f"import cadquery as cq\nr = cq.Workplane('XY').box({e[0]:.1f}, {e[1]:.1f}, {e[2]:.1f}).faces('>Z').workplane().rect({e[0] * .5:.1f}, {e[1] * .25:.1f}).cutBlind(-{e[2] * .1:.2f})\n"
        open(os.path.join(d, "best.py"), "w").write(code)
        trimesh.creation.box(extents=e).export(os.path.join(d, "best.stl"))
        open(os.path.join(d, "best.step"), "w").write("ISO-10303-21; mock\n")
        json.dump({"id": j["id"], "ok": True, "cd": 0.001, "valid": 1, "attempts": 1}, open(os.path.join(d, "result.json"), "w"))


def mesh_done(e):
    return bool(e) and "mesh" in e          # older CADReasoner-only entries get the three-way pass too


# ---------------- CAD-Coder ----------------
def coder_dir():
    d = cfg()["cad"].get("coder_dir", "models/cad-coder-hf")
    return d if os.path.isabs(d) else os.path.join(ROOT, d)


def _alive(pid):
    if not pid:
        return False
    if os.name == "nt":                                 # never os.kill(pid, 0) on Windows: signal 0 is CTRL_C_EVENT
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        code = ctypes.c_ulong()
        ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code)); ctypes.windll.kernel32.CloseHandle(h)
        return code.value == 259
    try:
        os.kill(int(pid), 0); return True
    except Exception:
        return False


def coder_ready():
    """CAD-Coder converted and its packages present. On first use it downloads (about 27 GB) and converts (about 27 GB
    more) in a background process, so the rotation keeps going; CAD uses CADReasoner alone until it is done.
    Progress: out/cad/coder.log. The background process is not stopped by pauses (it uses the network and, at the end,
    a few minutes of CPU, never the GPU); a dropped download resumes on the next start."""
    c = cfg()["cad"]
    if not c.get("coder", True) or c.get("mock"):
        return False
    if os.path.exists(os.path.join(coder_dir(), "lcd_forge.json")):
        return True
    py = worker_python()
    if not py:
        return False
    info = jload(out("cad", "convert.json"), {}) or {}
    if _alive(info.get("pid")):
        return False                                   # still downloading or converting
    if info.get("t") and time.time() - float(info["t"]) < 1800 and info.get("tries", 0) >= 3:
        return False                                   # failed three times in a row: wait a while before the next go
    tries = info.get("tries", 0) + 1 if info.get("pid") else 1
    log("cad: CAD-Coder 13B is not set up yet: downloading and converting it in the background (once, about 27 GB); "
        "CAD uses CADReasoner alone until then. Progress: out/cad/coder.log")
    subprocess.run([py, "-m", "pip", "install", "-q", "bitsandbytes>=0.46", "sentencepiece", "protobuf"], capture_output=True)
    os.makedirs(out("cad"), exist_ok=True)
    env = dict(os.environ, HF_HUB_DISABLE_XET="1", HF_HUB_DOWNLOAD_TIMEOUT="60", HF_HUB_DISABLE_SYMLINKS_WARNING="1", PYTHONUNBUFFERED="1")
    lf = open(out("cad", "coder.log"), "a", encoding="utf-8")
    flags = (0x08000000 | 0x00000200) if os.name == "nt" else 0      # no window, its own process group
    p = subprocess.Popen([py, os.path.join(ROOT, "forge", "cadcoder_worker.py"), "--convert", coder_dir(),
                          "--src-repo", c.get("coder_model", "CADCODER/CAD-Coder")], stdout=lf, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, env=env, creationflags=flags)
    jsave(out("cad", "convert.json"), {"pid": p.pid, "t": time.time(), "tries": tries})
    return False


def coder_cmd(jp, wdir, until=None):
    c = cfg()["cad"]
    return [worker_python(), os.path.join(ROOT, "forge", "cadcoder_worker.py"), "--model", coder_dir(), "--jobs", jp, "--out", wdir,
            "--quant", str(c.get("coder_quant", "nf4")), "--batch", str(c.get("coder_batch", 1)),
            "--max-new", str(c.get("coder_max_new", 1792)),
            "--retries", str(c.get("coder_retries", 2)), "--timeout", str(c["exec_timeout_s"])] + (["--until", str(until)] if until else [])


_NAMES = {}


def _name(i):
    if not _NAMES:
        _NAMES.update({it["id"]: (it["name"], it["rank"]) for it in build.items()})
    return _NAMES.get(int(i), (f"#{i}", None))


def install(i, src_dir, stem, label, st, extra):
    """Copy a candidate into out/cad/<id>/best.*, label the code, rebuild the viewer GLB, record it."""
    fin = out("cad", str(i)); os.makedirs(fin, exist_ok=True)
    code = open(os.path.join(src_dir, stem + ".py"), encoding="utf-8").read()
    if not code.startswith("# CAD by"):
        code = f"# CAD by {SRC[label]} (lcd-forge)\n" + code
    open(os.path.join(fin, "best.py"), "w", encoding="utf-8").write(code)
    for ext in ("step", "stl"):
        if os.path.exists(os.path.join(src_dir, f"{stem}.{ext}")):
            shutil.copyfile(os.path.join(src_dir, f"{stem}.{ext}"), os.path.join(fin, f"best.{ext}"))
    stl_to_glb(os.path.join(fin, "best.stl"), out("cad", "glb", f"{i}.glb"))
    st[str(i)] = dict({"ok": True, "src": label}, **extra)
    nm, rk = _name(i)
    event("cad", id=i, src=label, name=nm, rank=rk, how=SRC[label], glb=True)


def _env_fail(e):
    """A package missing from the run's own venv (once: scipy for the GLB step) is not the item's fault: try it again."""
    return str((e or {}).get("err", "")).startswith("glb: No module named")


def run_image(limit=None, until=None):
    """First CAD for every item with a final render (after QA): CAD-Coder 13B reads the product render."""
    c = cfg()["cad"]
    if not c.get("enabled", True) or not c.get("coder", True):
        return 0
    st = state()
    items = build.items()
    todo = [it["id"] for it in sorted(items, key=lambda x: x["rank"])
            if os.path.exists(out("img", f"{it['id']}.webp")) and ("img" not in (st.get(str(it["id"])) or {}).get("tried", [])
                                                                   or _env_fail(st.get(str(it["id"]))))]
    lim = int(c.get("image_limit") or 0)                 # 0 = every item
    if lim:
        rk = {it["id"]: it["rank"] for it in items}
        todo = [i for i in todo if rk.get(i, 10 ** 9) <= lim]
    todo = todo[: int(limit or c.get("coder_chunk", 400))]
    if not todo:
        return 0
    os.makedirs(out("cad", "glb"), exist_ok=True)
    mock = bool(c.get("mock"))
    if not mock and not coder_ready():
        return 0
    wdir = out("cad", "work_img"); os.makedirs(wdir, exist_ok=True)
    jobs = [{"id": i, "key": "img", "image": os.path.abspath(out("img", f"{i}.webp"))} for i in todo]
    jp = out("cad", "jobs_img.json"); json.dump(jobs, open(jp, "w"))
    t0 = time.time()
    log(f"cad: {len(jobs)} renders -> CAD-Coder 13B{' (mock)' if mock else ''}")
    event("stage", s="cad", todo=len(jobs), how="CAD-Coder from renders")
    if mock:
        mock_coder(jobs, wdir)
    else:
        rc = run_worker(coder_cmd(jp, wdir, until), "coder.log")
        if rc != 0:
            log(f"cad: CAD-Coder worker exited with {rc}, see out/cad/coder.log"); return 0
    ok = 0; ran = 0
    st = state()                                       # reread: nothing else writes it meanwhile, but keep it fresh
    for j in jobs:
        i = j["id"]; d = os.path.join(wdir, str(i)); e = st.get(str(i)) or {}
        if not os.path.exists(os.path.join(d, "img.json")):
            shutil.rmtree(d, ignore_errors=True); continue   # the slice ended before the worker got to it
        ran += 1
        r = jload(os.path.join(d, "img.json"), {}) or {}
        if not r.get("ok"):
            nm, rk = _name(i)
            event("cad", id=i, src="img", name=nm, rank=rk, ok=False, glb=False, err=(r.get("err") or "no valid solid")[:160])
        e.setdefault("tried", [])
        if "img" not in e["tried"]:
            e["tried"].append("img")
        if r.get("ok") and os.path.exists(os.path.join(d, "img.stl")):
            fin = out("cad", str(i)); os.makedirs(fin, exist_ok=True)
            for ext in ("py", "stl", "step"):
                if os.path.exists(os.path.join(d, f"img.{ext}")):
                    shutil.copyfile(os.path.join(d, f"img.{ext}"), os.path.join(fin, f"coder_img.{ext}"))
            if not e.get("ok"):                        # nothing better yet: show it
                try:
                    install(i, fin, "coder_img", "img", st, {"tried": e["tried"]}); ok += 1; e = st[str(i)]
                except Exception as ex:
                    e.update(ok=False, err=f"glb: {ex}"[:200])
        st[str(i)] = e
        shutil.rmtree(d, ignore_errors=True)
    jsave(out("cad.json"), st)
    log(f"cad: CAD-Coder made {ok}/{ran} CAD models from renders in {time.time() - t0:.0f}s")
    return ran


def mock_coder(jobs, wdir):
    import trimesh
    for j in jobs:
        d = os.path.join(wdir, str(j["id"])); os.makedirs(d, exist_ok=True); k = j["key"]
        open(os.path.join(d, k + ".py"), "w").write("import cadquery as cq\nsolid = cq.Workplane('XY').box(1.5, 1.0, 0.4)\nr = solid\n")
        trimesh.creation.box(extents=(1.5, 1.0, 0.4)).export(os.path.join(d, k + ".stl"))
        open(os.path.join(d, k + ".step"), "w").write("ISO-10303-21; mock\n")
        r = {"id": j["id"], "key": k, "ok": True, "try": 0}
        if j.get("ref"):
            r["cd"] = 0.002
            json.dump({n: 0.001 if n == "reasoner" else 0.003 for n in (j.get("others") or {})}, open(os.path.join(d, "others.json"), "w"))
        json.dump(r, open(os.path.join(d, k + ".json"), "w"))


def run(limit=None, until=None):
    c = cfg()["cad"]
    if not c.get("enabled", True):
        log("cad: disabled"); return 0
    g = jload(out("glb.json"), {}) or {}
    st = state()
    items = {it["id"]: it for it in build.items()}
    todo = sorted([int(k) for k, v in g.items() if v.get("ok") and os.path.exists(out("glb", "raw", f"{k}.glb")) and not mesh_done(st.get(k))],
                  key=lambda i: items.get(i, {}).get("rank", 10 ** 9))
    if limit:
        todo = todo[:limit]
    if not todo:
        return 0
    py = worker_python()
    mock = bool(c.get("mock"))
    if not py and not mock:
        log("cad: .venv-cad not found (run setup), skipping"); return 0
    chunk = int(c.get("rotation_chunk" if until else "chunk", 200)); done = 0
    for b in range(0, len(todo), chunk):
        if until and time.time() > until:
            break                                          # rotation: this slice is over
        ids = todo[b:b + chunk]
        jobs = []
        for i in ids:
            stl = out("cad", "in", f"{i}.stl")
            try:
                if not os.path.exists(stl):
                    glb_to_stl(out("glb", "raw", f"{i}.glb"), stl)
                jobs.append({"id": i, "stl": os.path.abspath(stl)})
            except Exception as e:
                st[str(i)] = dict(st.get(str(i)) or {"ok": False}, mesh=True, mesh_err=f"mesh: {e}"[:200])
        wdir = out("cad", "work"); os.makedirs(wdir, exist_ok=True)
        jp = out("cad", "jobs.json"); json.dump(jobs, open(jp, "w"))
        t0 = time.time()
        event("stage", s="cad", todo=len(jobs), how="CADReasoner + CAD-Coder from meshes")
        log(f"cad: {len(jobs)} meshes -> CADReasoner ({'mock' if mock else 'iters ' + str(c['iters']) + ', samples ' + str(c['samples'])})")
        if mock:
            mock_worker(jobs, wdir)
        else:
            cmd = [py, os.path.join(ROOT, "forge", "cad_worker.py"), "--jobs", jp, "--out", wdir, "--model", c["model"],
                   "--iters", str(c["iters"]), "--samples", str(c["samples"]), "--top", str(c["top"]), "--batch", str(c["batch"]),
                   "--timeout", str(c["exec_timeout_s"])] + [str(x) for x in (c.get("extra_args") or [])] + \
                  (["--until", str(until)] if until else [])
            rc = run_worker(cmd, "worker.log")
            if rc != 0:
                log(f"cad: worker exited with {rc}, see out/cad/worker.log"); jsave(out("cad.json"), st); return done
        # second opinion: CAD-Coder on a gray CAD-style render of each mesh, everything scored against the mesh
        use_coder = mock or coder_ready()
        if use_coder:
            cjobs = []
            for j in jobs:
                i = j["id"]; d = os.path.join(wdir, str(i)); others = {}
                if os.path.exists(os.path.join(d, "best.stl")):
                    others["reasoner"] = os.path.abspath(os.path.join(d, "best.stl"))
                if os.path.exists(out("cad", str(i), "coder_img.stl")):
                    others["img"] = os.path.abspath(out("cad", str(i), "coder_img.stl"))
                cjobs.append({"id": i, "key": "mesh", "render": j["stl"], "ref": j["stl"], "others": others})
            cjp = out("cad", "jobs_mesh.json"); json.dump(cjobs, open(cjp, "w"))
            log(f"cad: {len(cjobs)} meshes -> CAD-Coder 13B (gray renders), then picking the closest of up to 3 candidates")
            if mock:
                mock_coder(cjobs, wdir)
            elif run_worker(coder_cmd(cjp, wdir, until), "coder.log") != 0:
                log("cad: CAD-Coder worker failed on meshes, see out/cad/coder.log (keeping CADReasoner results)")
        ok = 0; wins = {}
        for j in jobs:
            i = j["id"]; d = os.path.join(wdir, str(i)); e = st.get(str(i)) or {}
            r = jload(os.path.join(d, "result.json"), {}) or {}
            cands = {}                                     # label -> (dir, stem, score)
            oth = jload(os.path.join(d, "others.json"), {}) or {}
            if r.get("ok") and os.path.exists(os.path.join(d, "best.stl")):
                cands["reasoner"] = (d, "best", oth.get("reasoner", r.get("cd")))
            m = jload(os.path.join(d, "mesh.json"), {}) or {}
            if m.get("ok") and os.path.exists(os.path.join(d, "mesh.stl")):
                cands["mesh"] = (d, "mesh", m.get("cd"))
            if os.path.exists(out("cad", str(i), "coder_img.stl")) and oth.get("img") is not None:
                cands["img"] = (out("cad", str(i)), "coder_img", oth.get("img"))
            scored = {k: v for k, v in cands.items() if v[2] is not None}
            pick = min(scored, key=lambda k: scored[k][2]) if scored else ("reasoner" if "reasoner" in cands else None)
            extra = {"mesh": True, "tried": sorted(set(e.get("tried", [])) | {"mesh"}),
                     "scores": {k: (round(v[2], 6) if v[2] is not None else None) for k, v in cands.items()},
                     "valid": r.get("valid"), "attempts": r.get("attempts")}
            if pick:
                try:
                    install(i, cands[pick][0], cands[pick][1], pick, st, extra); ok += 1; wins[pick] = wins.get(pick, 0) + 1
                except Exception as ex:
                    st[str(i)] = dict(e, ok=False, err=f"glb: {ex}"[:200], **extra)
            elif e.get("ok"):
                st[str(i)] = dict(e, **extra)              # keep the CAD from the render
            else:
                st[str(i)] = dict({"ok": False, "err": "no valid solid"}, **extra)
            shutil.rmtree(d, ignore_errors=True)        # attempts are big; keep only the winner
        jsave(out("cad.json"), st)
        done += len(jobs)
        log(f"cad: {ok}/{len(jobs)} CAD models in {time.time() - t0:.0f}s, winners: " + ", ".join(f"{k} {v}" for k, v in sorted(wins.items())))
    return done
