"""CAD-Coder worker: image -> CadQuery code with a 13B vision-language model fine-tuned for CAD.
Runs inside .venv-cad (transformers 4.50.3 + bitsandbytes).

Model: CADCODER/CAD-Coder (MIT DeCoDE lab; LLaVA-1.5 13B, Vicuna-13B base, fine-tuned end to end on 163k
CAD image / CadQuery pairs; best open model on single-image input in CADBench, 2026). It is shipped in the original
LLaVA format, so --convert rewrites it once into the Hugging Face Llava layout (key renames only, shard by shard),
and inference runs it 4-bit (nf4) on the GPU with the vision tower and projector kept in bf16.

usage:
  python cadcoder_worker.py --convert DST                 one-time: download + convert (about 27 GB each)
  python cadcoder_worker.py --model DST --jobs J --out D  jobs: [{"id", "key", "image", "ref"?, "others"?}]
     image  : picture to read (product render, or a gray render of the 3D mesh)
     ref    : optional target mesh (STL); every result is scored against it with a rotation-invariant chamfer distance
     others : optional {name: stl} of candidates from other models, scored the same way so the caller can compare
  writes D/<id>/<key>.py .stl .step and D/<id>/<key>.json
"""
import argparse, itertools, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import tokens                                           # token counter for the stream (stdlib only)
import thermal_lite                                     # GPU temperature guard (stdlib only)

REPO = "CADCODER/CAD-Coder"
SYSTEM = ("A chat between a curious user and an artificial intelligence assistant. "
          "The assistant gives helpful, detailed, and polite answers to the user's questions.")
QUESTION = "Generate the CADQuery code needed to create the CAD for the provided image. Just the code, no other words."
IMAGE_TOKEN, PAD_TOKEN = "<image>", "<pad>"
N_IMG = 576                                     # (336 / 14) ** 2 patches, CLS dropped
CLIP_MEAN = [0.48145466, 0.4578275, 0.40821073]
CLIP_STD = [0.26862954, 0.26130258, 0.27577711]


# ---------------- conversion: original LLaVA checkpoint -> transformers Llava ----------------
def map_key(k):
    if k.startswith("model.vision_tower.vision_tower."):
        return "vision_tower." + k[len("model.vision_tower.vision_tower."):]
    if k.startswith("model.mm_projector.0."):
        return "multi_modal_projector.linear_1." + k[len("model.mm_projector.0."):]
    if k.startswith("model.mm_projector.2."):
        return "multi_modal_projector.linear_2." + k[len("model.mm_projector.2."):]
    if k.startswith("model."):
        return "language_model." + k
    if k.startswith("lm_head."):
        return "language_model." + k
    raise KeyError(k)


def hf_config(src_cfg, vocab):
    from transformers import LlavaConfig, LlamaConfig, CLIPVisionConfig
    s = src_cfg
    tc = LlamaConfig(vocab_size=vocab, hidden_size=s["hidden_size"], intermediate_size=s["intermediate_size"],
                     num_hidden_layers=s["num_hidden_layers"], num_attention_heads=s["num_attention_heads"],
                     num_key_value_heads=s.get("num_key_value_heads", s["num_attention_heads"]),
                     max_position_embeddings=s.get("max_position_embeddings", 4096), rms_norm_eps=s.get("rms_norm_eps", 1e-5),
                     rope_theta=s.get("rope_theta", 10000.0), bos_token_id=1, eos_token_id=2, pad_token_id=vocab_pad_id(),
                     torch_dtype="bfloat16")
    vc = CLIPVisionConfig(hidden_size=1024, intermediate_size=4096, num_hidden_layers=24, num_attention_heads=16,
                          image_size=336, patch_size=14, projection_dim=768, hidden_act="quick_gelu", layer_norm_eps=1e-5)
    return LlavaConfig(text_config=tc, vision_config=vc, image_token_index=32000, projector_hidden_act="gelu",
                       vision_feature_select_strategy="default", vision_feature_layer=s.get("mm_vision_select_layer", -2),
                       pad_token_id=vocab_pad_id(), torch_dtype="bfloat16")


def vocab_pad_id():
    return 32001


def convert(dst, src=None, repo=REPO):
    """Shard-by-shard rewrite: rename keys, add rows for <image> and <pad> (mean-initialised, padded to 32064).
    The downloaded original is removed from the Hugging Face cache afterwards (it is only needed once)."""
    import torch
    from huggingface_hub import snapshot_download
    from safetensors.torch import load_file, save_file
    from transformers import AutoTokenizer, AddedToken
    downloaded = src is None
    if src is None:
        import threading
        def progress():                                # tqdm only moves when a whole 5 GB file is done: report bytes too
            try:
                from huggingface_hub import constants
                root = os.path.join(constants.HF_HUB_CACHE, "models--" + repo.replace("/", "--"))
                while not os.path.exists(os.path.join(dst, "lcd_forge.json")):
                    n = 0
                    for dp, _, fs in os.walk(root):
                        for f in fs:
                            try:
                                n += os.path.getsize(os.path.join(dp, f))
                            except OSError:
                                pass
                    print(f"download: {n / 1e9:.1f} GB in {root}", flush=True)
                    time.sleep(60)
            except Exception as e:
                print(f"download: progress report stopped ({e})", flush=True)
        threading.Thread(target=progress, daemon=True).start()
        for attempt in range(6):                       # a dropped download resumes where it stopped
            try:
                src = snapshot_download(repo, allow_patterns=["*.json", "*.safetensors", "tokenizer.model"], max_workers=4)
                break
            except Exception as e:
                print(f"convert: download try {attempt + 1} failed: {str(e)[:300]}", flush=True)
                if attempt == 5:
                    raise
                time.sleep(20 * (attempt + 1))
    os.makedirs(dst, exist_ok=True)
    scfg = json.load(open(os.path.join(src, "config.json")))
    idx = json.load(open(os.path.join(src, "model.safetensors.index.json")))
    old_vocab = scfg.get("vocab_size", 32000); new_vocab = 32064
    shards = sorted(set(idx["weight_map"].values())); new_map = {}
    for sh in shards:
        t0 = time.time()
        sd = load_file(os.path.join(src, sh))
        out = {}
        for k, v in sd.items():
            nk = map_key(k)
            if nk in ("language_model.model.embed_tokens.weight", "language_model.lm_head.weight") and v.shape[0] == old_vocab:
                extra = v.float().mean(0, keepdim=True).to(v.dtype).repeat(new_vocab - old_vocab, 1)
                v = torch.cat([v, extra], 0)
            out[nk] = v.contiguous()
            new_map[nk] = sh
        save_file(out, os.path.join(dst, sh), metadata={"format": "pt"})
        del sd, out
        print(f"convert: {sh} in {time.time() - t0:.0f}s", flush=True)
    json.dump({"metadata": idx.get("metadata", {}), "weight_map": new_map}, open(os.path.join(dst, "model.safetensors.index.json"), "w"), indent=1)
    hf_config(scfg, new_vocab).save_pretrained(dst)
    tok = AutoTokenizer.from_pretrained(src, use_fast=False)
    tok.add_tokens([AddedToken(IMAGE_TOKEN, special=True, normalized=False)], special_tokens=True)
    tok.add_special_tokens({"pad_token": PAD_TOKEN})
    assert tok.convert_tokens_to_ids(IMAGE_TOKEN) == 32000 and tok.pad_token_id == 32001, "unexpected token ids"
    tok.save_pretrained(dst)
    json.dump({"source": repo, "format": "transformers Llava, converted by lcd-forge"}, open(os.path.join(dst, "lcd_forge.json"), "w"))
    print(f"convert: done -> {dst}", flush=True)
    if downloaded:
        try:
            from huggingface_hub import scan_cache_dir
            info = scan_cache_dir()
            for r in info.repos:
                if r.repo_id == repo and r.repo_type == "model":
                    info.delete_revisions(*[v.commit_hash for v in r.revisions]).execute()
                    print(f"convert: removed the original from the cache ({r.size_on_disk / 2 ** 30:.1f} GB)", flush=True)
        except Exception as e:
            print(f"convert: could not clean the cache: {e}", flush=True)


def render_mesh(stl, png, size=448):
    """Gray, flat-shaded isometric view with black feature edges on white: the look of CAD-Coder's training images."""
    import pyvista as pv
    m = pv.read(stl).triangulate()
    if m.n_cells > 120000:
        m = m.decimate(1 - 120000 / m.n_cells)
    m = m.rotate_x(90, inplace=False)                  # glTF meshes are Y-up, CAD is Z-up
    pl = pv.Plotter(off_screen=True, window_size=(size, size))
    pl.set_background("white")
    pl.add_mesh(m, color=(0.62, 0.63, 0.62), smooth_shading=False, ambient=0.3, diffuse=0.7, specular=0.05)
    e = m.extract_feature_edges(feature_angle=35, boundary_edges=True, non_manifold_edges=False, manifold_edges=False)
    if e.n_cells:
        pl.add_mesh(e, color="black", line_width=1.2)
    pl.view_isometric(); pl.reset_camera(); pl.camera.zoom(0.9)
    pl.screenshot(png)
    pl.close()


# ---------------- inference ----------------
def load(model_dir, quant="nf4", device="cuda"):
    import torch
    from transformers import AutoTokenizer, LlavaForConditionalGeneration, BitsAndBytesConfig
    tok = AutoTokenizer.from_pretrained(model_dir, use_fast=False)
    kw = dict(torch_dtype=torch.bfloat16 if device == "cuda" else torch.float32, low_cpu_mem_usage=True)
    if device == "cuda" and quant in ("nf4", "8bit"):
        skip = ["vision_tower", "multi_modal_projector", "lm_head"]
        kw["quantization_config"] = (BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_use_double_quant=True,
                                                        bnb_4bit_compute_dtype=torch.bfloat16, llm_int8_skip_modules=skip)
                                     if quant == "nf4" else BitsAndBytesConfig(load_in_8bit=True, llm_int8_skip_modules=skip))
        kw["device_map"] = {"": 0}
    model = LlavaForConditionalGeneration.from_pretrained(model_dir, **kw)
    if device != "cuda":
        model.to(device)
    model.eval()
    return model, tok


def prompt_ids(tok):
    """Exactly what LLaVA's tokenizer_image_token builds for the vicuna_v1 template: text chunks tokenized on their own
    (BOS only at the start) with the image placeholder in between, here expanded to the 576 patch positions."""
    prompt = f"{SYSTEM} USER: {IMAGE_TOKEN}\n{QUESTION} ASSISTANT:"
    a, b = prompt.split(IMAGE_TOKEN)
    ia = tok(a, add_special_tokens=True).input_ids
    ib = tok(b, add_special_tokens=True).input_ids
    if ib and ib[0] == tok.bos_token_id:
        ib = ib[1:]
    return ia + [tok.convert_tokens_to_ids(IMAGE_TOKEN)] * N_IMG + ib


def pixels(path):
    """LLaVA 'pad' preprocessing: pad to a square with the CLIP mean colour, resize to 336, normalise."""
    import numpy as np, torch
    from PIL import Image
    im = Image.open(path).convert("RGB")
    w, h = im.size; s = max(w, h)
    sq = Image.new("RGB", (s, s), tuple(int(x * 255) for x in CLIP_MEAN))
    sq.paste(im, ((s - w) // 2, (s - h) // 2))
    sq = sq.resize((336, 336), Image.BICUBIC)
    a = (np.asarray(sq, dtype=np.float32) / 255.0 - np.array(CLIP_MEAN, dtype=np.float32)) / np.array(CLIP_STD, dtype=np.float32)
    return torch.from_numpy(a.transpose(2, 0, 1).copy())


def generate(model, tok, images, max_new, sample=False, temperature=0.7):
    import torch
    base = prompt_ids(tok); n = len(base)
    ids = torch.tensor([base] * len(images)); att = torch.ones_like(ids)
    pix = torch.stack([pixels(p) for p in images]).to(model.device, dtype=model.vision_tower.dtype if hasattr(model.vision_tower, "dtype") else torch.bfloat16)
    kw = dict(max_new_tokens=max_new, pad_token_id=tok.pad_token_id, eos_token_id=tok.eos_token_id)
    kw.update(dict(do_sample=True, temperature=temperature, top_p=0.95) if sample else dict(do_sample=False))
    t0 = time.time()
    if torch.cuda.is_available():
        from transformers import StoppingCriteria, StoppingCriteriaList

        class Progress(StoppingCriteria):
            def __init__(self):
                self.n, self.last = 0, time.time()

            def __call__(self, input_ids, scores, **k):
                self.n += 1
                if self.n == 1 or self.n % 512 == 0 or time.time() - self.last > 60:
                    self.last = time.time()
                    free, total = torch.cuda.mem_get_info()
                    print(f"cadcoder:   token {self.n} at {time.time() - t0:.0f}s, prompt {ids.shape[1]}, torch "
                          f"{torch.cuda.memory_allocated() / 2 ** 30:.1f}/{torch.cuda.memory_reserved() / 2 ** 30:.1f} GB, "
                          f"GPU free {free / 2 ** 30:.1f} GB", flush=True)
                return False
        kw["stopping_criteria"] = StoppingCriteriaList([Progress()])
    with torch.inference_mode():
        out = model.generate(input_ids=ids.to(model.device), attention_mask=att.to(model.device), pixel_values=pix, **kw)
    try:
        gen = out[:, ids.shape[1]:] if out.shape[1] > ids.shape[1] else out
        tokens.add("CAD-Coder 13B", int(att.sum()), int((gen != tok.pad_token_id).sum()), len(images))
    except Exception:
        pass
    if torch.cuda.is_available():
        new = int(out.shape[1] - ids.shape[1]) if out.shape[1] > ids.shape[1] else int(out.shape[1])
        dt = time.time() - t0
        print(f"cadcoder: batch of {len(images)}: {new} new tokens in {dt:.0f}s ({new / max(dt, 1e-3):.1f} tok/s), "
              f"peak {torch.cuda.max_memory_allocated() / 2 ** 30:.1f} GB", flush=True)
        torch.cuda.empty_cache()                       # the growing cache leaves ~6 GB reserved but unused after each program
    return [tok.decode(o[n:], skip_special_tokens=True).strip() for o in out]


def clean(code):
    """Strip any chat or markdown wrapping and make the result available as `r` for the shared executor."""
    if "```" in code:
        parts = code.split("```")
        code = max(parts[1::2] or [code], key=len)
        if code.startswith("python"):
            code = code[6:]
    if "import cadquery" not in code:
        code = "import cadquery as cq\n" + code
    return salvage(code).rstrip() + "\n\nr = solid\n"


def salvage(code):
    """A program cut off at the token limit (usually the model repeating sketch layers) keeps every complete step:
    cut back to the last `solid = ...` line that leaves valid Python."""
    try:
        compile(code, "<cad>", "exec")
        return code
    except SyntaxError:
        pass
    lines = code.rstrip().split("\n")
    for i in range(len(lines) - 1, 0, -1):
        if re.match(r"solid\s*=", lines[i]):
            c = "\n".join(lines[:i + 1])
            try:
                compile(c, "<cad>", "exec")
                print(f"cadcoder: cut-off program kept to line {i + 1} of {len(lines)}", flush=True)
                return c
            except SyntaxError:
                continue
    return code


# ---------------- scoring ----------------
def _rotations():
    import numpy as np
    out = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for i, (p, s) in enumerate(zip(perm, signs)):
                m[i, p] = s
            if round(np.linalg.det(m)) == 1:
                out.append(m)
    return out                                       # the 24 axis-aligned rotations


ROTS = None


def chamfer_rot(gt_path, pred_path, n=4096):
    """Chamfer distance after centring and scaling both to a unit box, minimised over the 24 axis-aligned rotations
    (CAD-Coder picks its own axes; the mesh models keep the mesh's frame)."""
    global ROTS
    import numpy as np, trimesh
    from scipy.spatial import cKDTree
    ROTS = ROTS or _rotations()

    def pts(p):
        m = trimesh.load_mesh(p, force="mesh")
        m.apply_translation(-(m.bounds[0] + m.bounds[1]) / 2)
        m.apply_scale(1.0 / (float(max(m.extents)) or 1.0))
        return trimesh.sample.sample_surface(m, n)[0]
    g = pts(gt_path); p = pts(pred_path); tg = cKDTree(g)
    best = None
    for R in ROTS:
        q = p @ R.T
        d1, _ = tg.query(q, k=1); d2, _ = cKDTree(q).query(g, k=1)
        cd = float(np.mean(d1 ** 2) + np.mean(d2 ** 2))
        best = cd if best is None else min(best, cd)
    return best


# ---------------- main ----------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--convert", metavar="DST"); ap.add_argument("--src"); ap.add_argument("--src-repo", default=REPO)
    ap.add_argument("--model"); ap.add_argument("--jobs"); ap.add_argument("--out")
    ap.add_argument("--quant", default="nf4", choices=["nf4", "8bit", "none"])
    ap.add_argument("--batch", type=int, default=4); ap.add_argument("--max-new", type=int, default=1792)
    ap.add_argument("--retries", type=int, default=2, help="sampled tries when the greedy program fails")
    ap.add_argument("--exec-workers", type=int, default=0); ap.add_argument("--timeout", type=float, default=30)
    ap.add_argument("--until", type=float, default=0, help="unix time: start no new batch after it (the run's rotation slice ends)")
    a = ap.parse_args()
    if a.convert:
        convert(a.convert, a.src, a.src_repo); return
    import torch
    from cad_worker import ExecPool
    jobs = json.load(open(a.jobs, encoding="utf-8"))
    dev = "cuda" if torch.cuda.is_available() else "cpu"
    t0 = time.time()
    model, tok = load(a.model, a.quant, dev)
    print(f"cadcoder: model on {dev} ({a.quant}) in {time.time() - t0:.0f}s, {len(jobs)} jobs", flush=True)
    if dev == "cuda":
        fp = model.get_memory_footprint() / 2 ** 30
        free, total = torch.cuda.mem_get_info()
        print(f"cadcoder: weights {fp:.1f} GB (4-bit: {bool(getattr(model, 'is_loaded_in_4bit', False))}), torch allocated "
              f"{torch.cuda.memory_allocated() / 2 ** 30:.1f} GB, GPU free {free / 2 ** 30:.1f} of {total / 2 ** 30:.0f} GB", flush=True)
    pool = ExecPool(a.exec_workers or max(1, (os.cpu_count() or 4) - 2), a.timeout)
    for j in jobs:                                     # mesh jobs: make the gray CAD-style picture first
        if not j.get("image") and j.get("render"):
            d = os.path.join(a.out, str(j["id"])); os.makedirs(d, exist_ok=True)
            png = os.path.join(d, j["key"] + "_in.png")
            try:
                render_mesh(j["render"], png); j["image"] = png
            except Exception as e:
                json.dump({"id": j["id"], "key": j["key"], "ok": False, "err": f"render: {e}"[:200]}, open(os.path.join(d, j["key"] + ".json"), "w"))
    jobs = [j for j in jobs if j.get("image")]
    left = list(jobs); tries = 0
    try:
        while left and tries <= a.retries:
            sample = tries > 0; nxt = []
            for b in range(0, len(left), a.batch):
                if a.until and time.time() > a.until:
                    print("cadcoder: slice over, stopping (the rest stays queued)", flush=True)
                    nxt = []; break
                chunk = left[b:b + a.batch]
                w = thermal_lite.wait_cool()
                if w:
                    print(f"cadcoder: cooled the GPU for {w:.0f}s", flush=True)
                try:
                    codes = generate(model, tok, [j["image"] for j in chunk], a.max_new, sample=sample)
                except torch.cuda.OutOfMemoryError:
                    torch.cuda.empty_cache()
                    codes = []
                    for j in chunk:
                        codes += generate(model, tok, [j["image"]], a.max_new, sample=sample)
                tasks = []
                for j, c in zip(chunk, codes):
                    d = os.path.join(a.out, str(j["id"])); os.makedirs(d, exist_ok=True)
                    stem = os.path.join(d, j["key"])
                    code = clean(c)
                    open(stem + ".py", "w", encoding="utf-8").write(code)
                    tasks.append((code, stem + ".stl", stem + ".step"))
                for j, (ok, err), (code, stl, step) in zip(chunk, pool.run(tasks), tasks):
                    r = {"id": j["id"], "key": j["key"], "ok": bool(ok and os.path.exists(stl)), "try": tries, "err": err}
                    if r["ok"] and j.get("ref"):
                        try:
                            r["cd"] = chamfer_rot(j["ref"], stl)
                        except Exception as e:
                            r["cd"] = None; r["score_err"] = str(e)[:200]
                    if tries == 0 and j.get("others") and j.get("ref"):
                        oth = {}
                        for name, p in j["others"].items():
                            try:
                                oth[name] = chamfer_rot(j["ref"], p)
                            except Exception:
                                oth[name] = None
                        json.dump(oth, open(os.path.join(a.out, str(j["id"]), "others.json"), "w"))
                    if not r["ok"] and tries < a.retries:
                        nxt.append(j)
                    json.dump(r, open(os.path.join(a.out, str(j["id"]), j["key"] + ".json"), "w"))
                print(f"cadcoder: try {tries}: {b + len(chunk)}/{len(left)} ({time.time() - t0:.0f}s)", flush=True)
            left = nxt; tries += 1
    finally:
        pool.close()
    print(f"cadcoder: done {len(jobs)} jobs in {time.time() - t0:.0f}s", flush=True)


if __name__ == "__main__":
    try:
        main()
    finally:
        tokens.flush()                                 # the last few calls of the run
