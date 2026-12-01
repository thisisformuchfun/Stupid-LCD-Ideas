"""Stage: 3d. Real image-to-3D for the top N through a local ComfyUI running the built-in
"Pixal3D & TRELLIS.2: Image to Model" template (MIT licensed models, no compiled extensions).
You export that workflow once in API format to workflows/trellis2_api.json. This stage then patches the image,
seed and filename for each item, queues it, waits, downloads the GLB and shrinks it if needed."""
import copy, json, os, shutil, subprocess, time, urllib.parse, urllib.request, uuid
from .util import cfg, log, out, jload, jsave, ROOT, stable_int, event
from . import build


def _url(p):
    return cfg()["model3d"]["comfy_url"].rstrip("/") + p


def _get(p, timeout=30):
    with urllib.request.urlopen(_url(p), timeout=timeout) as r:
        return r.read()


def _post_json(p, obj):
    req = urllib.request.Request(_url(p), data=json.dumps(obj).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())


def upload(path, name):
    bnd = uuid.uuid4().hex
    body = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"image\"; filename=\"{name}\"\r\nContent-Type: image/png\r\n\r\n").encode()
    body += open(path, "rb").read() + f"\r\n--{bnd}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n--{bnd}--\r\n".encode()
    req = urllib.request.Request(_url("/upload/image"), data=body, headers={"Content-Type": f"multipart/form-data; boundary={bnd}"}, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())["name"]


def free():
    """Ask ComfyUI to drop its models from VRAM so the CAD model and Ollama get the GPU."""
    try:
        _post_json("/free", {"unload_models": True, "free_memory": True})
    except Exception:
        pass


def interrupt():
    """Stop the mesh ComfyUI is working on and drop its queue (the run is pausing; ComfyUI is a separate process)."""
    for p, body in (("/queue", {"clear": True}), ("/interrupt", {})):
        try:
            _post_json(p, body)
        except Exception:
            pass
    free()


def setup_models():
    """Download the template's models into ComfyUI/models (about 12 GB once). Uses workflows/trellis2_models.json."""
    import urllib.request
    mc = cfg()["model3d"]
    lst = json.load(open(os.path.join(ROOT, "workflows", "trellis2_models.json"), encoding="utf-8"))
    base = os.path.join(ROOT, mc.get("comfy_dir", "ComfyUI"), "models")
    if not os.path.isdir(os.path.dirname(base)):
        log(f"3d: ComfyUI folder not found at {os.path.dirname(base)} (run setup with -With3D)"); return False
    for m in lst:
        dst = os.path.join(base, m["directory"], m["name"])
        if os.path.exists(dst) and os.path.getsize(dst) > 1000:
            continue
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        log(f"3d: downloading {m['name']} -> models/{m['directory']}")
        tmp = dst + ".part"
        req = urllib.request.Request(m["url"], headers={"User-Agent": "lcd-forge"})
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
            while True:
                b = r.read(1 << 22)
                if not b:
                    break
                f.write(b)
        os.replace(tmp, dst)
    log("3d: models ready")
    return True


def ready():
    try:
        json.loads(_get("/system_stats", 5)); return True
    except Exception:
        return False


def load_workflow():
    p = os.path.join(ROOT, cfg()["model3d"]["workflow_api"])
    if not os.path.exists(p):
        return None, f"missing {p} (see README, step 3D)"
    wf = json.load(open(p, encoding="utf-8"))
    if "nodes" in wf and "links" in wf:
        return None, "that file is the UI format; in ComfyUI use Workflow > Export (API) instead"
    loads = [k for k, n in wf.items() if n.get("class_type") in ("LoadImage", "LoadImageOutput")]
    if not loads:
        return None, "no LoadImage node in the workflow"
    return wf, None


PREVIEWS = {"PreviewImage", "MaskPreview", "Preview3DAdvanced", "Preview3D", "PreviewAny"}


def patch(wf, image_name, prefix, seed):
    """Point the workflow at this item's image, set seed and output name, drop preview-only outputs, apply speed overrides."""
    mc = cfg()["model3d"]
    w = copy.deepcopy(wf)
    use_t2 = bool(mc.get("use_trellis2", False))
    used = {str(v[0]) for n in w.values() for v in n.get("inputs", {}).values() if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int)}
    for k in [k for k, n in w.items() if n.get("class_type") in PREVIEWS and k not in used]:   # some previews pass their image on
        del w[k]
    overrides = mc.get("set") or {}
    for k, n in w.items():
        ins = n.get("inputs", {}); ct = n.get("class_type", ""); title = (n.get("_meta", {}) or {}).get("title", "")
        if ct in ("LoadImage", "LoadImageOutput"):
            ins["image"] = image_name
        for sk in ("seed", "noise_seed"):
            if sk in ins and not isinstance(ins[sk], list):
                ins[sk] = seed
        if "filename_prefix" in ins and not isinstance(ins["filename_prefix"], list):
            ins["filename_prefix"] = prefix
        if "trellis" in title.lower() and "value" in ins and isinstance(ins["value"], bool):
            ins["value"] = use_t2
        for key, val in overrides.items():
            who, _, inp = key.rpartition(".")
            if who in (title, ct) and inp in ins and not isinstance(ins[inp], list):
                ins[inp] = val
    return w


def find_files(obj, exts=(".glb", ".gltf")):
    res = []
    if isinstance(obj, dict):
        fn = obj.get("filename")
        if isinstance(fn, str) and fn.lower().endswith(exts):
            res.append(obj)
        for v in obj.values():
            res += find_files(v, exts)
    elif isinstance(obj, list):
        for v in obj:
            res += find_files(v, exts)
    return res


def shrink(src, dst, max_mb):
    """Keep GLBs small for the web: gltf-transform (Node) if present, else keep as is when under the cap."""
    mb = os.path.getsize(src) / 1e6
    npx = shutil.which("npx")
    if npx:
        try:
            mc = cfg()["model3d"]
            subprocess.run([npx, "--yes", "@gltf-transform/cli", "optimize", src, dst, "--texture-compress", "webp",
                            "--texture-size", str(mc.get("texture_px", 512)), "--simplify-ratio", str(mc.get("simplify_ratio", 0.5)),
                            "--compress", "meshopt"],
                           check=True, capture_output=True, timeout=600)
            if os.path.getsize(dst) / 1e6 <= max_mb:
                return True
        except Exception as e:
            log(f"  gltf-transform failed: {str(e)[:120]}")
    if mb <= max_mb:
        shutil.copyfile(src, dst); return True
    return False


def _comfy_python():
    for p in (os.path.join(ROOT, "ComfyUI", ".venv", "Scripts", "python.exe"), os.path.join(ROOT, "ComfyUI", ".venv", "bin", "python")):
        if os.path.exists(p):
            return p
    return None


def ensure_server(wait_s=300):
    """Start ComfyUI if it is not answering. It runs from its own environment (ComfyUI/.venv, where comfy install put
    torch and ComfyUI's packages), started by the run itself so it is up before the first 3D turn, and stopped again
    when the run pauses (stop_server) so the PC is clean when Steve uses it."""
    if ready():
        return True
    py, main = _comfy_python(), os.path.join(ROOT, "ComfyUI", "main.py")
    if not py or not os.path.exists(main):
        log("3d: ComfyUI is not installed (no ComfyUI/.venv); run setup_windows.ps1 -With3D")
        return False
    port = urllib.parse.urlparse(cfg()["model3d"]["comfy_url"]).port or 8188
    log("3d: starting ComfyUI (first start after a while takes a minute or two)")
    lf = open(out("comfyui.log"), "a", encoding="utf-8", errors="replace")
    flags = 0x08000000 | 0x00000200 if os.name == "nt" else 0        # no window, own process group
    p = subprocess.Popen([py, main, "--port", str(port), "--listen", "127.0.0.1"], cwd=os.path.join(ROOT, "ComfyUI"),
                         stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
    jsave(out("comfyui.pid"), {"pid": p.pid, "t": time.time()})
    t0 = time.time()
    while time.time() - t0 < wait_s:
        if p.poll() is not None:
            log(f"3d: ComfyUI exited with code {p.returncode} while starting, see out/comfyui.log"); return False
        if ready():
            log(f"3d: ComfyUI up in {time.time() - t0:.0f}s"); return True
        time.sleep(3)
    log(f"3d: ComfyUI did not answer within {wait_s}s, see out/comfyui.log")
    return False


def stop_server():
    """Stop the ComfyUI this run started (the run is pausing or done)."""
    info = jload(out("comfyui.pid"), None) or {}
    if not info.get("pid"):
        return
    try:
        if os.name == "nt":
            # only if that process is still a Python (a process number can be reused by something else after a reboot)
            r = subprocess.run(["tasklist", "/FI", f"PID eq {int(info['pid'])}", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                               timeout=20, creationflags=0x08000000)
            if "python" in (r.stdout or "").lower():
                subprocess.run(["taskkill", "/PID", str(info["pid"]), "/T", "/F"], capture_output=True, timeout=20, creationflags=0x08000000)
        else:
            import signal
            os.kill(int(info["pid"]), signal.SIGTERM)
    except Exception:
        pass
    try:
        os.remove(out("comfyui.pid"))
    except OSError:
        pass


def run(limit=None, until=None):
    mc = cfg()["model3d"]
    if not mc["enabled"]:
        log("3d: disabled"); return 0
    if not ensure_server():
        log(f"3d: ComfyUI not reachable at {mc['comfy_url']}, skipping (start ComfyUI and rerun: python run.py 3d)"); return 0
    wf, err = load_workflow()
    if err:
        log("3d: " + err + ", skipping"); return 0
    if mc.get("auto_models", True) and os.path.exists(os.path.join(ROOT, mc.get("comfy_dir", "ComfyUI"))):
        try:
            setup_models()
        except Exception as e:
            log(f"3d: model download failed: {e}"); return 0
    items = sorted(build.items(), key=lambda x: x["rank"])[: int(mc["top_n"])]
    st = jload(out("glb.json"), {}) or {}
    todo = [it for it in items if os.path.exists(out("img", f"{it['id']}.webp"))
            and not st.get(str(it["id"]), {}).get("ok") and st.get(str(it["id"]), {}).get("tries", 0) < 2]
    if limit:
        todo = todo[:limit]
    log(f"3d: {len(todo)} to make in this pass")
    event("stage", s="3d", todo=len(todo))
    if not todo:
        return 0
    os.makedirs(out("glb", "raw"), exist_ok=True)
    cid = uuid.uuid4().hex
    from . import thermal
    made = 0
    for n, it in enumerate(todo):
        if until and time.time() > until:
            break                                      # rotation: this slice is over (a mesh is never cut off midway)
        thermal.gate(long=True)                        # a mesh cannot pause midway: start it cool
        made += 1
        i = it["id"]; t0 = time.time()
        try:
            from PIL import Image
            png = out("glb", "raw", f"{i}.png"); Image.open(out("img", f"{i}.webp")).convert("RGB").save(png)
            name = upload(png, f"lcd_{i}.png")
            pid = _post_json("/prompt", {"prompt": patch(wf, name, f"lcd3d/{i}", stable_int(i, 2 ** 31)), "client_id": cid})["prompt_id"]
            h = None
            while time.time() - t0 < mc["timeout_s"]:
                time.sleep(3)
                hist = json.loads(_get(f"/history/{pid}"))
                if pid in hist:
                    h = hist[pid]
                    if h.get("status", {}).get("completed") or h.get("outputs"):
                        break
            if not h:
                raise RuntimeError("timed out")
            if h.get("status", {}).get("status_str") == "error":
                raise RuntimeError("ComfyUI reported an error: " + json.dumps(h["status"].get("messages", ""))[:300])
            fs = find_files(h.get("outputs", {}))
            if not fs:
                raise RuntimeError("no .glb in the outputs (is a Save GLB node in the workflow?)")
            mine = [x for x in fs if x.get("type", "output") == "output" and f"lcd3d" in (x.get("subfolder", "") + "/" + x["filename"])]
            f = (mine or [x for x in fs if x.get("type", "output") == "output"] or fs)[-1]
            q = urllib.parse.urlencode({"filename": f["filename"], "subfolder": f.get("subfolder", ""), "type": f.get("type", "output")})
            raw = out("glb", "raw", f"{i}.glb")
            with open(raw, "wb") as fo:
                fo.write(_get("/view?" + q, 300))
            # the mesh counts once it is saved (CAD works from the raw file); the small web copy is a bonus for the site
            web = shrink(raw, out("glb", f"{i}.glb"), float(mc["max_glb_mb"]))
            st[str(i)] = {"ok": True, "web": web, "mb": round(os.path.getsize(out("glb", f"{i}.glb")) / 1e6, 2) if web else None,
                          "raw_mb": round(os.path.getsize(raw) / 1e6, 1), "s": round(time.time() - t0),
                          "tries": st.get(str(i), {}).get("tries", 0) + 1}
        except Exception as e:
            st[str(i)] = {"ok": False, "err": str(e)[:300], "tries": st.get(str(i), {}).get("tries", 0) + 1}
            log(f"  3d {i} failed: {e}")
        jsave(out("glb.json"), st)
        log(f"  3d {n + 1}/{len(todo)} #{it['rank']} {it['name']}: {'ok' if st[str(i)]['ok'] else 'failed'} in {time.time() - t0:.0f}s")
        event("mesh", id=i, rank=it["rank"], name=it["name"], ok=bool(st[str(i)]["ok"]), s=round(time.time() - t0), n=n + 1, of=len(todo),
              glb=bool(st[str(i)].get("web")))
    return made
