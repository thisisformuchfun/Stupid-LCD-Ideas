"""CAD worker. Runs inside .venv-cad (transformers 4.50.3, cadquery, pyvista).
Model: CADReasoner (kulibinai/cadreasoner, Apache-2.0, Qwen2-VL 2B). It looks at multi-view renders of a target mesh
and writes CadQuery code; each next iteration it sees the target and its own last attempt overlaid, and edits the code.
Every attempt is executed, meshed and scored by chamfer distance to the target; the best one wins.

usage: python cad_worker.py --jobs jobs.json --out DIR [--iters 3] [--samples 3] [--top 2] [--batch 8]
jobs.json: [{"id": 123, "stl": "C:/.../target.stl"}, ...]
output per id: DIR/<id>/best.py best.stl best.step result.json
"""
import argparse, ast, json, math, multiprocessing as mp, os, queue, shutil, sys, tempfile, time, traceback, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor", "cadreasoner"))
sys.path.insert(0, HERE)
import tokens                                           # token counter for the stream (stdlib only)
import thermal_lite                                     # GPU temperature guard (stdlib only)

_ALLOWED_IMPORTS = {"cadquery", "math"}
_FORBIDDEN_ATTRS = {"exporters", "system", "popen", "remove", "unlink", "rmdir"}


def _check_ast(code):
    tree = ast.parse(code, "<cad>")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in _ALLOWED_IMPORTS:
                    raise ValueError(f"blocked import: {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in _ALLOWED_IMPORTS:
                raise ValueError(f"blocked import: {node.module}")
        elif isinstance(node, ast.Attribute):
            if (node.attr.startswith("__") and node.attr.endswith("__")) or node.attr in _FORBIDDEN_ATTRS:
                raise ValueError(f"blocked attribute: {node.attr}")
    return tree


def _safe_builtins():
    src = __builtins__ if isinstance(__builtins__, dict) else __builtins__.__dict__
    keep = ("abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float",
            "int", "isinstance", "len", "list", "map", "max", "min", "pow", "range",
            "round", "set", "sorted", "str", "sum", "tuple", "zip", "True", "False", "None")
    b = {k: src[k] for k in keep if k in src}
    def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.split(".")[0] not in _ALLOWED_IMPORTS:
            raise ImportError(f"blocked import: {name}")
        return __import__(name, globals, locals, fromlist, level)
    b["__import__"] = _safe_import
    return b


# ---------------- code execution in worker processes (CadQuery can hang or crash) ----------------
def _exec_worker(inq, outq):
    import cadquery as cq
    sb = _safe_builtins()
    while True:
        task = inq.get()
        if task is None:
            return
        tid, code, stl_path, step_path = task
        ok, err = False, ""
        try:
            tree = _check_ast(code)
            ns = {"__builtins__": sb, "cq": cq, "cadquery": cq, "math": math}
            with tempfile.TemporaryDirectory() as tmpd:
                old_cwd = os.getcwd()
                try:
                    os.chdir(tmpd)
                    exec(compile(tree, "<cad>", "exec"), ns)
                finally:
                    os.chdir(old_cwd)
            r = ns["r"]
            shape = r.val() if hasattr(r, "val") else r
            if hasattr(r, "vals") and len(r.vals()) > 1:
                shape = cq.Compound.makeCompound([v for v in r.vals() if hasattr(v, "wrapped")])
            if not shape.Faces() or not (abs(shape.Volume()) > 1e-9):
                raise ValueError("degenerate shape")
            if stl_path:
                try:
                    shape.export(stl_path, tolerance=0.001, angularTolerance=0.1)
                except Exception:
                    shape.exportStl(stl_path, tolerance=0.001, angularTolerance=0.1)
            if step_path:
                cq.exporters.export(r if hasattr(r, "val") else cq.Workplane().add(shape), step_path)
            ok = True
        except Exception as e:
            err = str(e)[:200]
        outq.put((tid, ok, err))


class ExecPool:
    def __init__(self, n, timeout):
        self.n, self.timeout = max(1, n), timeout
        self.ctx = mp.get_context("spawn")
        self.outq = self.ctx.Queue()
        self.workers = [self._spawn() for _ in range(self.n)]

    def _spawn(self):
        inq = self.ctx.Queue()
        p = self.ctx.Process(target=_exec_worker, args=(inq, self.outq), daemon=True)
        p.start()
        return {"p": p, "inq": inq, "task": None, "t0": 0.0}

    def run(self, tasks):
        """tasks: list of (code, stl_path, step_path). returns list of (ok, err) in order."""
        pending = list(enumerate(tasks)); res = [None] * len(tasks)
        while pending or any(w["task"] is not None for w in self.workers):
            for i, w in enumerate(self.workers):
                if w["task"] is None and pending:
                    tid, t = pending.pop(0)
                    w["task"], w["t0"] = tid, time.time()
                    w["inq"].put((tid, *t))
            try:
                tid, ok, err = self.outq.get(timeout=0.2)
                if res[tid] is None:
                    res[tid] = (ok, err)
                for w in self.workers:
                    if w["task"] == tid:
                        w["task"] = None
            except queue.Empty:
                pass
            for i, w in enumerate(self.workers):
                if w["task"] is not None and (time.time() - w["t0"] > self.timeout or not w["p"].is_alive()):
                    res[w["task"]] = (False, "timeout" if w["p"].is_alive() else "crashed")
                    try:
                        w["p"].kill()
                        w["p"].join(timeout=2)
                    except Exception:
                        pass
                    try:
                        w["inq"].close()
                    except Exception:
                        pass
                    self.workers[i] = self._spawn()
        return res

    def close(self):
        for w in self.workers:
            try:
                w["inq"].put(None)
            except Exception:
                pass
        for w in self.workers:
            w["p"].join(timeout=3)
            if w["p"].is_alive():
                w["p"].kill()
                w["p"].join(timeout=2)
            try:
                w["inq"].close()
            except Exception:
                pass


# ---------------- scoring ----------------
_GT_CACHE = {}


def chamfer(gt_path, pred_path, n=8192):
    import numpy as np, trimesh
    from scipy.spatial import cKDTree

    def norm(m):
        m.apply_translation(-(m.bounds[0] + m.bounds[1]) / 2)
        e = float(max(m.extents)) or 1.0
        m.apply_scale(1.0 / e)
        return m
    cached = _GT_CACHE.get((gt_path, n))
    if cached is None:
        g = norm(trimesh.load_mesh(gt_path, force="mesh"))
        gp, _ = trimesh.sample.sample_surface(g, n, seed=1)
        cached = (gp, cKDTree(gp))
        _GT_CACHE[(gt_path, n)] = cached
    gp, tree_g = cached
    p = norm(trimesh.load_mesh(pred_path, force="mesh"))
    pp, _ = trimesh.sample.sample_surface(p, n, seed=2)
    d1, _ = tree_g.query(pp, k=1); d2, _ = cKDTree(pp).query(gp, k=1)
    return float(np.mean(d1 ** 2) + np.mean(d2 ** 2))


# ---------------- model ----------------
def patch_vision_attention():
    """transformers 4.50's Qwen2-VL vision attention (sdpa) builds one boolean mask over every image patch in the batch
    (seq x seq) and lets SDPA fall back to the full math path: 8 mesh grids at once asked for 81 GB. Each image only
    attends to itself, so run SDPA per image (cu_seqlens segments) with no mask: same result, linear memory."""
    import torch
    import torch.nn.functional as F
    from transformers.models.qwen2_vl import modeling_qwen2_vl as mq

    def forward(self, hidden_states, cu_seqlens, rotary_pos_emb=None, position_embeddings=None):
        seq_length = hidden_states.shape[0]
        q, k, v = self.qkv(hidden_states).reshape(seq_length, 3, self.num_heads, -1).permute(1, 0, 2, 3).unbind(0)
        if position_embeddings is None:
            emb = torch.cat((rotary_pos_emb, rotary_pos_emb), dim=-1)
            cos, sin = emb.cos(), emb.sin()
        else:
            cos, sin = position_embeddings
        q, k = mq.apply_rotary_pos_emb_vision(q, k, cos, sin)
        q, k, v = q.transpose(0, 1), k.transpose(0, 1), v.transpose(0, 1)
        bounds = cu_seqlens.tolist()
        outs = [F.scaled_dot_product_attention(q[None, :, s:e], k[None, :, s:e], v[None, :, s:e], dropout_p=0.0)[0]
                for s, e in zip(bounds[:-1], bounds[1:]) if e > s]
        attn_output = torch.cat(outs, dim=1).transpose(0, 1).reshape(seq_length, -1)
        return self.proj(attn_output)

    mq.VisionSdpaAttention.forward = forward


def load_model(name, device, cpu_bf16=False):
    import torch
    from transformers import AutoProcessor, Qwen2VLForConditionalGeneration
    patch_vision_attention()
    proc = AutoProcessor.from_pretrained(name, padding_side="left", use_fast=True)
    dt = torch.bfloat16 if (device == "cuda" or cpu_bf16) else torch.float32
    model = Qwen2VLForConditionalGeneration.from_pretrained(name, torch_dtype=dt, attn_implementation="sdpa", low_cpu_mem_usage=True).to(device)
    model.eval()
    return model, proc


def generate(model, proc, items, max_new, greedy, temperature):
    """items: list of (PIL image, code text). returns list of code strings."""
    import torch
    from qwen_vl_utils import process_vision_info
    msgs = [[{"role": "user", "content": [{"type": "image", "image": img}, {"type": "text", "text": code}]}] for img, code in items]
    texts = [proc.apply_chat_template(m, tokenize=False, add_generation_prompt=True) for m in msgs]
    vis, vid = process_vision_info(msgs)
    inp = proc(text=texts, images=vis, videos=vid, return_tensors="pt", padding=True).to(model.device)
    kw = dict(max_new_tokens=max_new)
    if greedy:
        kw.update(do_sample=False, temperature=None, top_p=None, top_k=None)
    else:
        kw.update(do_sample=True, temperature=temperature, top_p=0.95, top_k=1000)
    with torch.no_grad():
        out = model.generate(**inp, **kw)
    trimmed = [o[len(i):] for i, o in zip(inp["input_ids"], out)]
    try:
        pad = proc.tokenizer.pad_token_id
        tokens.add("CADReasoner 2B", int(inp["attention_mask"].sum()), sum(int((t != pad).sum()) for t in trimmed), len(items))
    except Exception:
        pass
    return proc.batch_decode(trimmed, skip_special_tokens=True, clean_up_tokenization_spaces=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--model", default="kulibinai/cadreasoner")
    ap.add_argument("--iters", type=int, default=3); ap.add_argument("--samples", type=int, default=3)
    ap.add_argument("--top", type=int, default=2); ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--max-new", type=int, default=1500); ap.add_argument("--temperature", type=float, default=1.2)
    ap.add_argument("--exec-workers", type=int, default=0); ap.add_argument("--timeout", type=float, default=30)
    ap.add_argument("--cpu-bf16", action="store_true", help="test on a CPU box with little RAM")
    ap.add_argument("--until", type=float, default=0, help="rotation: start no refinement round that would end past this time")
    a = ap.parse_args()
    import torch
    from visualization import Plotter
    jobs = json.load(open(a.jobs, encoding="utf-8"))
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.time()
    model, proc = load_model(a.model, dev, a.cpu_bf16)
    print(f"cad: model on {dev} in {time.time() - t0:.0f}s, {len(jobs)} jobs", flush=True)
    plot = Plotter(scale_gt=True, scale_pred=False)
    pool = ExecPool(a.exec_workers or max(1, (os.cpu_count() or 4) - 2), a.timeout)
    cands = {j["id"]: [] for j in jobs}          # id -> list of dict(code, stl, cd)
    try:
        last = 0.0
        for it in range(1, a.iters + 1):
            if it > 1 and a.until and time.time() + last * 1.1 > a.until:
                print(f"cad: slice nearly over, keeping the best of {it - 1} round(s)", flush=True)
                break
            ti = time.time()
            work = []                              # (job, prev cand or None, greedy)
            for j in jobs:
                if it == 1:
                    work += [(j, None, s == 0) for s in range(a.samples)]
                else:
                    best = sorted([c for c in cands[j["id"]] if c["cd"] is not None], key=lambda c: c["cd"])[: a.top]
                    for b in best:
                        work += [(j, b, s == 0) for s in range(a.samples)]
            if not work:
                break
            # render inputs (cache per unique (gt, prev_stl) pair — cuts PyVista renders 3x)
            inputs = []
            img_cache = {}
            for j, prev, g in work:
                prev_stl = prev["stl"] if prev else None
                key = (j["stl"], prev_stl)
                fell_back = False
                if key in img_cache:
                    img, fell_back = img_cache[key]
                else:
                    try:
                        img = plot.get_img(j["stl"], prev_stl)
                    except Exception:
                        plot.reload()
                        img = plot.get_img(j["stl"], None)
                        fell_back = prev is not None
                    img_cache[key] = (img, fell_back)
                if prev and not fell_back:
                    with open(prev["py"], encoding="utf-8") as f:
                        code = f.read()[:1500]
                else:
                    code = "import cadquery as cq\n"
                inputs.append((img, code, g))
            # generate (greedy and sampled in separate batches)
            codes = [None] * len(work)
            for g in (True, False):
                idx = [k for k, x in enumerate(inputs) if x[2] == g]
                for b in range(0, len(idx), a.batch):
                    sl = idx[b:b + a.batch]
                    w = thermal_lite.wait_cool()
                    if w:
                        print(f"cad_worker: cooled the GPU for {w:.0f}s", flush=True)
                    outs = generate(model, proc, [(inputs[k][0], inputs[k][1]) for k in sl], a.max_new, g, a.temperature)
                    for k, o in zip(sl, outs):
                        codes[k] = o
            # execute
            tasks, metas = [], []
            for (j, prev, g), code in zip(work, codes):
                d = os.path.join(a.out, str(j["id"]), str(it)); os.makedirs(d, exist_ok=True)
                stem = os.path.join(d, uuid.uuid4().hex[:8])
                open(stem + ".py", "w", encoding="utf-8").write(code)
                tasks.append((code, stem + ".stl", None)); metas.append((j, stem))
            res = pool.run(tasks)
            ok_n = 0
            for (j, stem), (ok, err) in zip(metas, res):
                cd = None
                if ok and os.path.exists(stem + ".stl"):
                    try:
                        cd = chamfer(j["stl"], stem + ".stl"); ok_n += 1
                    except Exception:
                        cd = None
                cands[j["id"]].append({"py": stem + ".py", "stl": stem + ".stl", "cd": cd, "iter": it})
            print(f"cad: iter {it}: {ok_n}/{len(tasks)} attempts produced valid solids ({time.time() - t0:.0f}s)", flush=True)
            last = (time.time() - ti) * (2.2 if it == 1 else 1.0)   # rounds after the first carry about twice the attempts
        # finalize: best per id, copy winning STL and export STEP before writing result.json
        fin = []; fin_meta = []; results = {}
        for j in jobs:
            d = os.path.join(a.out, str(j["id"]))
            os.makedirs(d, exist_ok=True)
            good = sorted([c for c in cands[j["id"]] if c["cd"] is not None], key=lambda c: c["cd"])
            r = {"id": j["id"], "ok": bool(good), "attempts": len(cands[j["id"]]), "valid": len(good)}
            if good:
                b = good[0]
                with open(b["py"], encoding="utf-8") as f:
                    code = f.read()
                with open(os.path.join(d, "best.py"), "w", encoding="utf-8") as f:
                    f.write(code)
                if os.path.exists(b["stl"]):
                    shutil.copyfile(b["stl"], os.path.join(d, "best.stl"))
                    fin.append((code, None, os.path.join(d, "best.step")))
                else:
                    fin.append((code, os.path.join(d, "best.stl"), os.path.join(d, "best.step")))
                fin_meta.append((j["id"], d))
                r.update(cd=b["cd"], iter=b["iter"])
            results[j["id"]] = (d, r)
        if fin:
            fres = pool.run(fin)
            for (jid, d), (ok, err) in zip(fin_meta, fres):
                if not os.path.exists(os.path.join(d, "best.stl")):
                    results[jid][1]["ok"] = False
                    results[jid][1]["err"] = err or "export failed"
        for d, r in results.values():
            with open(os.path.join(d, "result.json"), "w", encoding="utf-8") as f:
                json.dump(r, f)
    finally:
        pool.close()
    print(f"cad: done {len(jobs)} jobs in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    try:
        main()
    finally:
        tokens.flush()                                 # the last few calls of the run
