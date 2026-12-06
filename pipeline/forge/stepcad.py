"""StepCAD (MIT DeCoDE Lab, arXiv 2610.03799): mesh -> CadQuery program. A 1.5B policy writes the program one operation
at a time (128 rollouts on the GPU), then a geometry search on the CPU edits the best programs toward the mesh.
It needs vLLM, which is Linux only, so on Windows it runs inside a WSL2 distro: this module finds one, sets StepCAD up
there once (its own folder ~/lcd-stepcad with a private Python from uv, about 12 GB with the weights), and runs batches.
Nothing here imports StepCAD; it is driven through wsl.exe. State: out/cad/stepcad.json, logs: out/cad/stepcad*.log"""
import json, os, shlex, shutil, subprocess, time
from .util import cfg, log, out, jload, jsave, ROOT

COMMIT = "f2e40c2344a11f6e14ba5a3495f7158beb092a78"      # github.com/ghadinehme/StepCAD, pinned
MARK = COMMIT + ":2"                                    # setup revision: bump to make every PC run the setup again
BUDGET = {"1min": 60, "3min": 180, "10min": 600}
NOWIN = 0x08000000 if os.name == "nt" else 0


def conf():
    c = dict(cfg()["cad"].get("stepcad") or {})
    c.setdefault("enabled", True); c.setdefault("mode", "1min"); c.setdefault("gpu_mem", 0.5); c.setdefault("per_slice", 12)
    c.setdefault("deep_top", 0); c.setdefault("deep_mode", "3min")
    return c


def sfile():
    return out("cad", "stepcad.json")


def state():
    return jload(sfile(), {}) or {}


def _save(**kw):
    s = state(); s.update(kw, t=time.time())
    os.makedirs(out("cad"), exist_ok=True)
    jsave(sfile(), s)
    return s


def wslpath(p):
    p = os.path.abspath(p)
    if len(p) > 2 and p[1] == ":":
        return "/mnt/" + p[0].lower() + p[2:].replace("\\", "/")
    return p.replace("\\", "/")


def _wsl(args, timeout=60):
    env = dict(os.environ, WSL_UTF8="1")
    r = subprocess.run(["wsl.exe"] + args, capture_output=True, timeout=timeout, env=env, creationflags=NOWIN)
    txt = (r.stdout or b"").replace(b"\x00", b"").decode("utf-8", "replace") + (r.stderr or b"").replace(b"\x00", b"").decode("utf-8", "replace")
    return r.returncode, txt.strip()


def probe():
    """Find a WSL2 distro that sees the GPU. Returns the state dict (state: ok | no_wsl | no_distro | no_gpu)."""
    if os.name != "nt":
        return _save(state="no_wsl", detail="StepCAD is wired for Windows + WSL2 only in this build")
    if not shutil.which("wsl.exe"):
        return _save(state="no_wsl", detail="wsl.exe not found")
    try:
        rc, txt = _wsl(["-l", "-q"], 30)
    except Exception as e:
        return _save(state="no_wsl", detail=f"wsl -l failed: {e}"[:200])
    names = [x.strip() for x in txt.splitlines() if x.strip() and " " not in x.strip()]
    usable = [n for n in names if not n.lower().startswith(("docker-desktop", "rancher", "podman"))]
    want = (conf().get("distro") or "").strip()
    if want:
        usable = [n for n in usable if n.lower() == want.lower()]
    if rc != 0 or not usable:
        return _save(state="no_distro", detail=f"WSL distros seen: {names or txt[:160]}", distros=names)
    for d in usable:
        try:
            rc, info = _wsl(["-d", d, "--", "bash", "-lc",
                             "nvidia-smi -L 2>&1 | head -2; echo USER=$(id -un); echo KERNEL=$(uname -r); "
                             "echo FREE=$(df -BG --output=avail ~ | tail -1); echo CPUS=$(nproc); "
                             "echo MEM=$(free -g | awk '/Mem:/{print $2}'); . /etc/os-release; echo OS=$ID $VERSION_ID"], 90)
        except Exception as e:
            info = f"probe failed: {e}"
        if "GPU 0" in info:
            return _save(state="ok", distro=d, detail=info[:600], distros=names)
        last = info
    return _save(state="no_gpu", detail=f"{usable}: {last[:400]}", distros=names)


ROOT_SH = r"""#!/bin/bash
# runs as root inside the distro: system libraries CadQuery and pymeshlab need, then the user part
U="$1"; SH="$2"
need=0
command -v curl >/dev/null || need=1
ldconfig -p | grep -q 'libGL.so.1' || need=1
ldconfig -p | grep -q 'libgomp.so.1' || need=1
ldconfig -p | grep -q 'libglib-2.0.so.0' || need=1
ldconfig -p | grep -q 'libOpenGL.so.0' || need=1        # pymeshlab's meshing filters
ls /usr/include/python3*/Python.h >/dev/null 2>&1 || need=1   # torch.compile builds a small C helper at first start
command -v gcc >/dev/null || need=1
if [ $need = 1 ] && command -v apt-get >/dev/null; then
  echo "[setup] installing system libraries (curl, libgl1, libopengl0, libgomp1, libglib2.0-0, python3-dev, gcc)"
  apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq curl ca-certificates libgl1 libopengl0 libgomp1 libglib2.0-0 python3-dev gcc || echo "[setup] apt failed, going on"
fi
if [ "$U" = "root" ]; then exec bash "$SH"; else exec su - "$U" -c "bash '$SH'"; fi
"""

USER_SH = r"""#!/bin/bash
set -e
export PATH="$HOME/.local/bin:$PATH" HF_HUB_DISABLE_XET=1 HF_HUB_DOWNLOAD_TIMEOUT=60 UV_LINK_MODE=copy
D="$HOME/lcd-stepcad"; C="__COMMIT__"; M="__MARK__"
mkdir -p "$D"; cd "$D"
echo "[setup] $(date) start in $D"
if ! command -v uv >/dev/null; then
  echo "[setup] installing uv (Python package tool, into ~/.local/bin)"
  curl -LsSf https://astral.sh/uv/install.sh | sh
fi
if [ ! -f "StepCAD/.lcd_commit" ] || [ "$(cat StepCAD/.lcd_commit)" != "$C" ]; then
  echo "[setup] fetching StepCAD $C"
  rm -rf StepCAD "StepCAD-$C"
  if curl -LsSf "https://github.com/ghadinehme/StepCAD/archive/$C.tar.gz" | tar xz; then
    mv "StepCAD-$C" StepCAD
  else
    git clone https://github.com/ghadinehme/StepCAD StepCAD && git -C StepCAD checkout -q "$C"
  fi
  echo "$C" > StepCAD/.lcd_commit
fi
[ -x venv/bin/python ] || uv venv --python 3.12 venv
echo "[setup] installing packages (vLLM, torch, CadQuery ...), several GB"
uv pip install --python venv/bin/python -r StepCAD/requirements.txt
echo "[setup] downloading the weights (3.3 GB)"
venv/bin/python -c "from huggingface_hub import snapshot_download; print(snapshot_download('DeCoDELab/StepCAD'))"
venv/bin/python -c "import torch, vllm, cadquery, pymeshlab, igl; assert torch.cuda.is_available(), 'no CUDA in WSL'; print('[setup] torch', torch.__version__, 'vllm', vllm.__version__, torch.cuda.get_device_name(0))"
echo "$M" > "$D/ready"
echo "[setup] $(date) done"
"""


def _alive(pid):
    from .cad import _alive as a
    return a(pid)


def _marker(d):
    try:
        rc, txt = _wsl(["-d", d, "--", "bash", "-lc", "cat ~/lcd-stepcad/ready 2>/dev/null"], 60)
        return MARK in txt
    except Exception:
        return False


def ready(start=True):
    """True once StepCAD is installed in WSL. The first call probes WSL and starts the one-time setup in the
    background (progress: out/cad/stepcad_setup.log); the rotation keeps going meanwhile."""
    c = conf()
    if not c.get("enabled") or cfg()["cad"].get("mock"):
        return False
    s = state()
    if s.get("state") == "ready" and s.get("commit") == MARK:
        if s.get("off_until", 0) > time.time():
            return False
        return True
    if s.get("state") == "setup" and _alive(s.get("pid")):
        return False
    if s.get("state") in ("no_wsl", "no_distro", "no_gpu", "failed") and time.time() - float(s.get("t", 0)) < 6 * 3600:
        return False                                     # asked recently; look again in a few hours
    tries = int(s.get("tries", 0))
    if s.get("state") not in ("setup", "ready"):
        p = probe()
        if p.get("state") != "ok":
            log(f"cad: StepCAD cannot run yet ({p.get('state')}): {str(p.get('detail'))[:200]}")
            return False
        s = p; tries = 0
        log(f"cad: StepCAD will run in WSL distro {s['distro']}: {str(s.get('detail')).splitlines()[0][:120]}")
    d = s["distro"]
    if _marker(d):
        _save(state="ready", commit=MARK, fails=0, off_until=0)
        log("cad: StepCAD is set up and ready")
        return True
    if not start:
        return False
    if tries >= 3:
        _save(state="failed", detail="setup failed three times, see out/cad/stepcad_setup.log", tries=0)
        log("cad: StepCAD setup failed three times (out/cad/stepcad_setup.log); trying again in a few hours")
        return False
    sd = out("cad", "stepcad"); os.makedirs(sd, exist_ok=True)
    with open(os.path.join(sd, "setup_root.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(ROOT_SH)
    with open(os.path.join(sd, "setup.sh"), "w", encoding="utf-8", newline="\n") as f:
        f.write(USER_SH.replace("__COMMIT__", COMMIT).replace("__MARK__", MARK))
    user = "root"
    for ln in str(s.get("detail", "")).splitlines():
        if ln.startswith("USER="):
            user = ln[5:].strip() or "root"
    flags = (0x08000000 | 0x00000200) if os.name == "nt" else 0
    with open(out("cad", "stepcad_setup.log"), "a", encoding="utf-8") as lf:
        p = subprocess.Popen(["wsl.exe", "-d", d, "-u", "root", "--", "bash", wslpath(os.path.join(sd, "setup_root.sh")), user,
                              wslpath(os.path.join(sd, "setup.sh"))], stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             env=dict(os.environ, WSL_UTF8="1"), creationflags=flags)
    _save(state="setup", pid=p.pid, tries=tries + 1)
    log("cad: setting up StepCAD inside WSL in the background (once, about 12 GB). Progress: out/cad/stepcad_setup.log")
    return False


def fits(until, mode=None):
    """How many shapes a StepCAD run can finish before `until` (it writes its results only at the end)."""
    c = conf(); s = state()
    m = mode or c["mode"]
    over_key = "over_" + m
    over = float(s.get(over_key, s.get("over_per", 15)))
    per = BUDGET.get(m, 60) + over
    start = float(s.get("startup_s", 80))
    n = int((until - time.time() - start - 45) / per) if until else int(c["per_slice"])
    return max(0, min(n, int(c["per_slice"])))


def kill():
    s = state()
    if os.name != "nt" or not s.get("distro"):
        return
    try:
        cmd = ("if [ -f /tmp/lcd_stepcad.pgid ]; then PG=$(cat /tmp/lcd_stepcad.pgid 2>/dev/null); "
               "[ -n \"$PG\" ] && kill -9 -- -$PG 2>/dev/null; rm -f /tmp/lcd_stepcad.pgid; fi; "
               "pkill -9 -f 'VLLM::EngineCore|_refine_main|stepcad\\.fast_infer|infer\\.py --input|lcd-stepcad/venv' 2>/dev/null; true")
        _wsl(["-d", s["distro"], "--", "bash", "-lc", cmd], 30)
    except Exception:
        pass


_STAGE_PY = r"""
import glob, os, shutil, sys
import manifold3d, numpy as np, pymeshlab, trimesh
src_dir, dst_dir = sys.argv[1], sys.argv[2]
os.makedirs(dst_dir, exist_ok=True)
for p in sorted(glob.glob(os.path.join(src_dir, '*.stl'))):
    out_p = os.path.join(dst_dir, os.path.basename(p))
    try:
        m = trimesh.load(p, force='mesh')
        if len(m.faces) > 30000:
            ms = pymeshlab.MeshSet(); ms.add_mesh(pymeshlab.Mesh(m.vertices, m.faces))
            ms.meshing_decimation_quadric_edge_collapse(targetfacenum=20000, preserveboundary=True, preservenormal=True, preservetopology=True)
            pm = ms.current_mesh()
            m2 = trimesh.Trimesh(pm.vertex_matrix(), pm.face_matrix(), process=False)
            mm2 = manifold3d.Manifold(manifold3d.Mesh(np.asarray(m2.vertices, np.float32), np.asarray(m2.faces, np.uint32)))
            if m2.is_watertight and mm2.status() == manifold3d.Error.NoError and len(m2.faces) >= 100:
                m2.export(out_p); continue
    except Exception:
        pass
    shutil.copyfile(p, out_p)
"""


def _salvage_jsonl(jsonl_path, outd, stls):
    """If StepCAD was killed mid-batch before infer.py emitted <id>.py, salvage already-completed shapes from rank0.jsonl."""
    if not os.path.exists(jsonl_path):
        return {}
    res = {}
    try:
        with open(jsonl_path, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    row = json.loads(ln)
                except Exception:
                    continue
                sid = str(row.get("id") or row.get("name") or "")
                m = sid.split("__")[-1] if "__" in sid else sid
                if not m.isdigit():
                    continue
                i = int(m)
                if i not in stls:
                    continue
                code = row.get("code") or row.get("program") or row.get("py") or ""
                if len(code) > 20:
                    py = os.path.join(outd, f"{i}.py")
                    mj = os.path.join(outd, f"{i}.json")
                    if not os.path.exists(py):
                        with open(py, "w", encoding="utf-8") as fo:
                            fo.write(code)
                    if not os.path.exists(mj):
                        meta = {k: row[k] for k in ("scale", "centre", "seconds") if k in row}
                        with open(mj, "w", encoding="utf-8") as fo:
                            json.dump(meta, fo)
                    res[i] = (py, mj)
    except Exception:
        pass
    return res


def run(stls, runner, until=None, mode=None):
    """stls: {id: path to STL}. Runs one StepCAD batch on native WSL ext4 (/tmp) for fast I/O + 20k watertight decimation.
    Returns ({id: (program.py, frame.json)}, finished) where finished is False when the run died before writing results."""
    c = conf(); s = state(); d = s["distro"]
    if mode in BUDGET:
        c["mode"] = mode
    base = out("cad", "stepcad")
    ind = os.path.join(base, "in"); outd = os.path.join(base, "out")
    for x in (ind, outd):
        shutil.rmtree(x, ignore_errors=True); os.makedirs(x, exist_ok=True)
    for i, p in stls.items():
        shutil.copyfile(p, os.path.join(ind, f"{i}.stl"))
    stage_py = os.path.join(base, "_stage.py")
    with open(stage_py, "w", encoding="utf-8", newline="\n") as f:
        f.write(_STAGE_PY)
    n = len(stls); budget = BUDGET.get(c["mode"], 60)
    limit = int(n * (budget + 30) + 600)
    cpus = int(c.get("cpus") or 0)
    w_in = shlex.quote(wslpath(ind)); w_out = shlex.quote(wslpath(outd)); w_st = shlex.quote(wslpath(stage_py))
    run_sh = os.path.join(base, "_run.sh")
    cpu_arg = f" --cpus {cpus}" if cpus else ""
    sh = (
        "#!/bin/bash\n"
        "set -o pipefail\n"
        "W=/tmp/lcd_stepcad_run\n"
        'rm -rf "$W"\n'
        'mkdir -p "$W/in" "$W/out"\n'
        f'~/lcd-stepcad/venv/bin/python {w_st} {w_in} "$W/in" || cp {w_in}/*.stl "$W/in/"\n'
        "cd ~/lcd-stepcad/StepCAD\n"
        "export HF_HUB_OFFLINE=1 HF_HUB_DISABLE_XET=1\n"
        f"setsid bash -c 'echo $$ > /tmp/lcd_stepcad.pgid; exec timeout -s KILL {limit} "
        f"~/lcd-stepcad/venv/bin/python -u infer.py --input /tmp/lcd_stepcad_run/in --out /tmp/lcd_stepcad_run/out "
        f"--mode {shlex.quote(str(c['mode']))} --gpu_mem {float(c['gpu_mem'])}{cpu_arg}'\n"
        "RC=$?\n"
        "rm -f /tmp/lcd_stepcad.pgid\n"
        f'cp -r "$W/out"/. {w_out}/ 2>/dev/null || true\n'
        'rm -rf "$W"\n'
        "exit $RC\n"
    )
    with open(run_sh, "w", encoding="utf-8", newline="\n") as f:
        f.write(sh)
    t0 = time.time()
    rc = runner(["wsl.exe", "-d", d, "--", "bash", wslpath(run_sh)], "stepcad.log")
    dt = time.time() - t0
    res = {}
    for i in stls:
        py = os.path.join(outd, f"{i}.py")
        if os.path.exists(py) and os.path.getsize(py) > 20:
            res[i] = (py, os.path.join(outd, f"{i}.json"))
    jsonl = os.path.join(outd, ".work", "rank0.jsonl")
    if len(res) < len(stls) and os.path.exists(jsonl):
        salv = _salvage_jsonl(jsonl, outd, stls)
        for i, pair in salv.items():
            res.setdefault(i, pair)
    finished = rc == 0 and (bool(res) or os.path.exists(jsonl))
    if res:
        secs = []
        for i, (py, mj) in res.items():
            try:
                secs.append(float((jload(mj, {}) or {}).get("seconds") or budget))
            except Exception:
                secs.append(budget)
        start = max(30.0, dt - sum(secs) - 5.0 * (n - len(res)))
        avg_over = max(2.0, (sum(secs) / len(secs)) - budget)
        over_key = "over_" + c["mode"]
        prev_over = float(s.get(over_key, 15.0))
        ema_over = round(0.6 * prev_over + 0.4 * avg_over, 1)
        _save(fails=0, startup_s=round(min(start, 900), 1), last_n=n, last_ok=len(res), last_s=round(dt),
              **{over_key: ema_over, "over_per": ema_over})
    else:
        f = int(s.get("fails", 0)) + 1
        kw = {"fails": f, "last_n": n, "last_ok": 0, "last_s": round(dt), "last_rc": rc}
        if f >= 3:
            kw.update(off_until=time.time() + 6 * 3600, fails=0)
            log("cad: StepCAD failed three runs in a row (out/cad/stepcad.log); pausing it for six hours")
        _save(**kw)
    return res, finished
