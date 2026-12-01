"""CAD worker. Runs inside .venv-cad (transformers 4.50.3, cadquery, pyvista).
Model: CADReasoner (kulibinai/cadreasoner, Apache-2.0, Qwen2-VL 2B). It looks at multi-view renders of a target mesh
and writes CadQuery code; each next iteration it sees the target and its own last attempt overlaid, and edits the code.
Every attempt is executed, meshed and scored by chamfer distance to the target; the best one wins.

usage: python cad_worker.py --jobs jobs.json --out DIR [--iters 3] [--samples 3] [--top 2] [--batch 8]
jobs.json: [{"id": 123, "stl": "C:/.../target.stl"}, ...]
output per id: DIR/<id>/best.py best.stl best.step result.json
"""
import argparse, json, multiprocessing as mp, os, queue, sys, time, traceback, uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor", "cadreasoner"))
sys.path.insert(0, HERE)
import thermal_lite                                     # GPU temperature guard (stdlib only)


# ---------------- code execution in worker processes (CadQuery can hang or crash) ----------------
def _exec_worker(inq, outq):
    import cadquery as cq  # noqa: F401  (import once per worker)
    while True:
        task = inq.get()
        if task is None:
            return
        tid, code, stl_path, step_path = task
        ok, err = False, ""
        try:
            ns = {}
            exec(code, ns)
            r = ns["r"]
            shape = r.val() if hasattr(r, "val") else r
            if len(shape.Faces()) <= 2:
                raise ValueError("degenerate shape")
            if stl_path:
                try:
                    shape.export(stl_path, tolerance=0.001, angularTolerance=0.1)
                except Exception:
                    shape.exportStl(stl_path, tolerance=0.001, angularTolerance=0.1)
            if step_path:
                import cadquery as cq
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


# ---------------- scoring ----------------
def chamfer(gt_path, pred_path, n=8192):
    import numpy as np, trimesh
    from scipy.spatial import cKDTree

    def norm(m):
        m.apply_translation(-(m.bounds[0] + m.bounds[1]) / 2)
        e = float(max(m.extents)) or 1.0
        m.apply_scale(1.0 / e)
        return m
    g = norm(trimesh.load_mesh(gt_path, force="mesh")); p = norm(trimesh.load_mesh(pred_path, force="mesh"))
    gp, _ = trimesh.sample.sample_surface(g, n); pp, _ = trimesh.sample.sample_surface(p, n)
    d1, _ = cKDTree(gp).query(pp, k=1); d2, _ = cKDTree(pp).query(gp, k=1)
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
        kw.update(do_sample=False)
    else:
        kw.update(do_sample=True, temperature=temperature, top_p=0.95, top_k=1000)
    with torch.no_grad():
        out = model.generate(**inp, **kw)
    trimmed = [o[len(i):] for i, o in zip(inp["input_ids"], out)]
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
            # render inputs
            inputs = []
            for j, prev, g in work:
                try:
                    img = plot.get_img(j["stl"], prev["stl"] if prev else None)
                except Exception as e:
                    plot.reload()
                    img = plot.get_img(j["stl"], None)
                code = (open(prev["py"], encoding="utf-8").read()[:1500] if prev else "import cadquery as cq\n")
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
        # finalize: best per id, re-export STEP
        fin = []
        for j in jobs:
            d = os.path.join(a.out, str(j["id"]))
            good = sorted([c for c in cands[j["id"]] if c["cd"] is not None], key=lambda c: c["cd"])
            r = {"id": j["id"], "ok": bool(good), "attempts": len(cands[j["id"]]), "valid": len(good)}
            if good:
                b = good[0]
                code = open(b["py"], encoding="utf-8").read()
                open(os.path.join(d, "best.py"), "w", encoding="utf-8").write(code)
                fin.append((code, os.path.join(d, "best.stl"), os.path.join(d, "best.step")))
                r.update(cd=b["cd"], iter=b["iter"])
            json.dump(r, open(os.path.join(d, "result.json"), "w"))
        if fin:
            pool.run(fin)
    finally:
        pool.close()
    print(f"cad: done {len(jobs)} jobs in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    main()
