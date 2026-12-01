"""Stage: images. Generates attempts for every item that has no passing image yet. Every screen style is a full-color RGB display.
State lives in out/images.json; files in out/img/att/<id>_<attempt>.webp; the chosen one is copied to out/img/<id>.webp.
Order: best ranks first, so if you stop early the top of the list is done."""
import json, os, shutil, time
from PIL import Image, ImageDraw, ImageFont
from .util import cfg, log, out, data, jload, jsave, stable_int, ROOT, event
from . import build, specs as specmod, thermal, thermal_lite

BACKENDS = {
    "zimage": dict(steps=8, guidance=0.0),
    "flux2klein": dict(steps=4, guidance=1.0),
    "sdturbo": dict(steps=2, guidance=0.0),
    "mock": dict(steps=0, guidance=0.0),
}


def state():
    return jload(out("images.json"), {}) or {}


def save_state(st):
    jsave(out("images.json"), st, compact=True)


def kept_ids():
    n = int(cfg()["images"].get("keep_top_n", 200))
    d = data("keep_images")
    if n <= 0 or not os.path.isdir(d):
        return set()
    return {int(f.split(".")[0]) for f in os.listdir(d) if f.endswith(".webp") and int(f.split(".")[0]) <= n}


# The screen styles used before Nov 29. Only index 3 was a full-color screen; every other one is retired by migrate_rgb.
OLD_STYLES = ["reflective gray-green segment LCD with crisp black digits", "backlit blue segment LCD with white digits",
              "amber backlit character LCD", "small full-color LCD with simple icons", "e-paper display with sharp black text",
              "green backlit dot-matrix LCD"]


def live(e):
    """Attempts that still count: everything except the ones retired for a non-RGB screen."""
    return [a for a in e.get("att", []) if not a.get("retired")]


def install_kept(st=None):
    """Ids 1-200 start from the hand-prompted SDXL images, entered as attempt 0 so QA checks them like any render
    (and the ones without a full-color screen get redrawn)."""
    st = state() if st is None else st; n = 0
    for i in kept_ids():
        e = st.get(str(i))
        if e and e.get("att"):
            continue
        fn = f"{i}_0.webp"
        shutil.copyfile(data("keep_images", f"{i}.webp"), out("img", "att", fn))
        st[str(i)] = {"att": [{"a": 0, "file": fn, "seed": 0, "qa": None, "backend": "sdxl-kept", "style": "hand-prompted"}]}
        n += 1
    if n:
        log(f"images: {n} hand-prompted SDXL images entered for QA")
    return st


def migrate_rgb(st):
    """Nov 29: every screen must be a full-color RGB display. Attempts made with a segment / character / dot-matrix /
    one-color / e-paper style are retired (kept on disk, never picked); the old full-color ones go back to QA for the new
    RGB check. Items left with nothing that passes lose their final pick, so the images stage draws new ones. Idempotent."""
    retired = recheck = unfinal = 0
    for k, e in st.items():
        if not isinstance(e, dict):
            continue
        if e.get("kept") and not e.get("att"):
            continue                                   # old-form kept entry: install_kept converts it
        for a in e.get("att", []):
            if "style" not in a:
                idx = (stable_int(int(k), 997) + a["a"]) % len(OLD_STYLES)
                a["style"] = OLD_STYLES[idx]
                if idx != 3:
                    a["retired"] = "not rgb"; retired += 1
            if not a.get("retired") and a.get("qa") is not None and "rgb_screen" not in a["qa"]:
                a["qa_old"] = a["qa"]; a["qa"] = None; a.pop("pass", None); a.pop("score", None); recheck += 1
        if e.get("final"):
            best = next((a for a in e.get("att", []) if a["a"] == e.get("best")), None)
            if e.get("att") and (best is None or best.get("retired") or best.get("qa") is None):
                e.pop("final", None); e.pop("best", None); unfinal += 1      # picked under the old rule: pick again
    if retired or recheck or unfinal:
        log(f"images: RGB-only rule: retired {retired} non-RGB attempts, {recheck} back to QA, {unfinal} items need a new render")
    return st


def prepare():
    """State with kept images entered and the RGB migration applied; saved if anything changed."""
    st = state()
    for k, e in list(st.items()):
        if isinstance(e, dict) and e.get("kept") and not e.get("att"):
            del st[k]                                  # old-form kept entry, re-entered below as attempt 0
    install_kept(st); migrate_rgb(st); save_state(st)
    return st


def needs_work(e, max_att, qa_on):
    if e.get("final"):
        return False
    att = live(e)
    if not att:
        return True
    if not qa_on:
        return False
    if any(a.get("qa") is None for a in att):
        return False          # waiting for QA
    if any(a.get("pass") for a in att):
        return False
    return len(att) < max_att


def finalize(st, i):
    """Pick the best live attempt (pass first, then score) and copy it to out/img/<id>.webp."""
    e = st[str(i)]
    att = live(e)
    if not att:
        return
    best = max(att, key=lambda a: (bool(a.get("pass")), a.get("score", 0), -a["a"]))
    shutil.copyfile(out("img", "att", best["file"]), out("img", f"{i}.webp"))
    e["final"] = f"img/{i}.webp"; e["best"] = best["a"]


# ---------------- backends ----------------
class Mock:
    name = "mock"

    def __init__(self, size):
        self.size = size
        fp = data("fonts", "Archivo_wght_800_.ttf")
        self.f1 = ImageFont.truetype(fp, max(14, size // 18)) if os.path.exists(fp) else ImageFont.load_default()
        self.f2 = ImageFont.truetype(data("fonts", "VT323_.ttf"), max(14, size // 12)) if os.path.exists(data("fonts", "VT323_.ttf")) else self.f1

    def gen(self, prompts, seeds, items):
        outl = []
        for p, s, it in zip(prompts, seeds, items):
            S = self.size; h = s % 360
            im = Image.new("HSV", (S, S), (h * 255 // 360, 60, 235)).convert("RGB"); d = ImageDraw.Draw(im)
            d.rounded_rectangle([S * .18, S * .2, S * .82, S * .8], radius=S // 12, fill=(120 + s % 90, 110, 100))
            d.rectangle([S * .32, S * .4, S * .68, S * .52], fill=(25, 30, 25)); d.rectangle([S * .335, S * .41, S * .665, S * .51], fill=(170, 200, 140))
            d.text((S / 2, S * .46), (it.get("_shows") or "LCD")[:12], font=self.f2, fill=(20, 30, 15), anchor="mm")
            d.text((S / 2, S * .88), it["name"][:28], font=self.f1, fill=(30, 30, 30), anchor="mm")
            outl.append(im)
        return outl


class Diffusers:
    def __init__(self, kind, size):
        import torch, diffusers
        self.torch = torch; self.kind = kind; self.size = size
        ic = cfg()["images"]
        d = BACKENDS[kind]
        self.steps = int(ic.get("steps") or d["steps"]); self.guidance = float(ic.get("guidance", d["guidance"]) if ic.get("guidance") is not None else d["guidance"])
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        self.dev = dev
        dt = torch.bfloat16 if dev == "cuda" else torch.float32
        t0 = time.time()
        if kind == "zimage":
            self.pipe = diffusers.ZImagePipeline.from_pretrained(ic["zimage_repo"], torch_dtype=dt)
        elif kind == "flux2klein":
            self.pipe = diffusers.Flux2KleinPipeline.from_pretrained(ic["flux2klein_repo"], torch_dtype=dt)
        else:
            self.pipe = diffusers.AutoPipelineForText2Image.from_pretrained("stabilityai/sd-turbo", torch_dtype=torch.float16 if dev == "cuda" else torch.float32)
            self.size = min(size, 512)
        self.offload = False
        # Z-Image: the 4B text encoder (8 GB) stays in system RAM and visits the GPU only to encode a few hundred
        # prompts at a time, so the 6B transformer has the card to itself (24 GB cards otherwise spill into shared memory)
        self.split = kind == "zimage" and dev == "cuda" and bool(ic.get("split_text_encoder", True))
        if dev == "cuda":
            try:
                if self.split:
                    self.pipe.vae.to("cuda"); self.pipe.transformer.to("cuda")
                else:
                    self.pipe.to("cuda")
            except torch.cuda.OutOfMemoryError:
                self.split = False
                self._to_offload()
        else:
            self.pipe.to("cpu")
        try:
            self.pipe.set_progress_bar_config(disable=True)
        except Exception:
            pass
        log(f"images: loaded {kind} on {dev}{' (cpu offload)' if self.offload else ''}{' (text encoder in RAM between batches)' if self.split else ''} in {time.time() - t0:.0f}s, {self.steps} steps, {self.size}px")
        self.vram("after load")
        self.first = True

    def vram(self, tag):
        if self.dev != "cuda":
            return
        try:
            f, t = self.torch.cuda.mem_get_info()
            log(f"images: VRAM {tag}: {(t - f) / 2 ** 30:.1f} of {t / 2 ** 30:.1f} GB in use, torch peak {self.torch.cuda.max_memory_allocated() / 2 ** 30:.1f} GB")
        except Exception:
            pass

    def encode(self, prompts):
        """Z-Image split mode: text encoder onto the GPU, encode all prompts, back to RAM. Returns CPU embeddings,
        or None (then gen() encodes the normal way) if anything goes wrong."""
        if not self.split:
            return None
        torch = self.torch; p = self.pipe
        try:
            p.transformer.to("cpu"); torch.cuda.empty_cache()
            p.text_encoder.to("cuda")
            embs = []
            with torch.inference_mode():
                for i in range(0, len(prompts), 16):
                    embs += [e.to("cpu") for e in p._encode_prompt(list(prompts[i:i + 16]), device=torch.device("cuda"), max_sequence_length=512)]
            p.text_encoder.to("cpu"); torch.cuda.empty_cache()
            p.transformer.to("cuda")
            return embs
        except Exception as e:
            log(f"images: split text encoder failed ({str(e)[:200]}); keeping the whole pipeline on the GPU")
            self.split = False
            try:
                torch.cuda.empty_cache(); p.to("cuda")
            except torch.cuda.OutOfMemoryError:
                self._to_offload()
            return None

    def _to_offload(self):
        torch = self.torch
        self.pipe.to("cpu"); torch.cuda.empty_cache()
        self.pipe.enable_model_cpu_offload(); self.offload = True
        log("images: not enough VRAM for the whole pipeline, using model cpu offload")

    def gen(self, prompts, seeds, items, embeds=None):
        torch = self.torch
        if embeds is None and self.split:
            embeds = self.encode(prompts)
        if embeds is not None and not self.split:
            embeds = None
        gens = [torch.Generator("cpu").manual_seed(int(s)) for s in seeds]
        kw = dict(height=self.size, width=self.size, num_inference_steps=self.steps, guidance_scale=self.guidance, generator=gens)
        self._install_limiter()
        if self._step_cb_ok():
            self._tstep = time.time()
            kw["callback_on_step_end"] = self._cool
        if embeds is not None:
            kw.update(prompt=None, prompt_embeds=[e.to(self.dev) for e in embeds])
        else:
            kw.update(prompt=list(prompts))
        try:
            with torch.inference_mode():
                ims = self.pipe(**kw).images
        except torch.cuda.OutOfMemoryError:
            torch.cuda.empty_cache()
            if self.split:                             # give up the split before going to offload
                self.split = False; embeds = None
                kw.pop("prompt_embeds", None); kw.update(prompt=list(prompts))
                try:
                    self.pipe.to("cuda")
                except torch.cuda.OutOfMemoryError:
                    self._to_offload()
            elif not self.offload:
                self._to_offload()
            ims = []
            for p, g in zip(prompts, gens):            # one at a time from here on
                kw.update(prompt=[p], generator=[g])
                with torch.inference_mode():
                    ims += self.pipe(**kw).images
            cfg()["images"]["batch"] = 1
        if self.first:
            self.first = False; self.vram("after first batch")
        if self.size != cfg()["images"]["size"]:
            ims = [im.resize((cfg()["images"]["size"],) * 2, Image.LANCZOS) for im in ims]
        return ims

    def gen_one(self, prompt, seed, w, h):
        """One picture at any size with the loaded model (side jobs such as the fighters' character sheets)."""
        torch = self.torch
        w = max(256, int(w) // 32 * 32); h = max(256, int(h) // 32 * 32)
        embeds = self.encode([prompt]) if self.split else None
        kw = dict(height=h, width=w, num_inference_steps=self.steps, guidance_scale=self.guidance,
                  generator=[torch.Generator("cpu").manual_seed(int(seed))])
        self._install_limiter()
        if self._step_cb_ok():
            self._tstep = time.time()
            kw["callback_on_step_end"] = self._cool
        if embeds is not None:
            kw.update(prompt=None, prompt_embeds=[e.to(self.dev) for e in embeds])
        else:
            kw.update(prompt=[prompt])
        with torch.inference_mode():
            return self.pipe(**kw).images[0]

    def _step_cb_ok(self):
        """Can the pipeline call us after every denoising step? (Then the thermal guard works in ~0.5 s slices.)"""
        if not hasattr(self, "_cb"):
            try:
                import inspect
                self._cb = "callback_on_step_end" in inspect.signature(self.pipe.__call__).parameters
            except Exception:
                self._cb = False
            log(f"images: thermal guard runs {'between denoising steps' if self._cb else 'between batches'}")
        return self._cb

    def _cool(self, pipe, i, t, kwargs):
        now = time.time()
        try:
            thermal.gate(None if getattr(self, "_lim", None) else now - self._tstep)   # with the limiter: ceiling backstop only
        except Exception:
            pass
        self._tstep = time.time()
        return kwargs

    def _install_limiter(self):
        """Software power limiter (no admin): a tiny sleep before each transformer block, sized so the GPU averages
        (1 - f) of full power. f follows the temperature 5 times a second (integral control toward thermal.target_c),
        so peaks follow the average instead of jumping 7 C a second at full power."""
        if getattr(self, "_lim", None) is not None or self.dev != "cuda" or not (cfg().get("thermal") or {}).get("enabled", True):
            return
        try:
            import torch.nn as nn
            blocks, best = None, 0
            for _, m in self.pipe.transformer.named_modules():
                if isinstance(m, nn.ModuleList) and len(m) > best:
                    blocks, best = m, len(m)
            if blocks is None or best < 4:
                self._lim = False; return
            L = self._lim = {"f": float((cfg().get("thermal") or {}).get("start_duty", 0.35)), "last": None, "tr": 0.0}   # start partly on: no cold-start spike
            torch = self.torch

            def pre(mod, args):
                now = time.time()
                if now - L["tr"] > 0.2:
                    L["tr"] = now
                    t, _ = thermal_lite.read()
                    if t is not None:
                        on, tmax, target = thermal._cfg()
                        L["f"] = min(0.8, max(0.0, L["f"] + 0.01 * (t - target) + (0.1 if t >= tmax - 1 else 0.0)))
                        thermal.report(L["f"], t)
                if L["f"] > 0.005:
                    torch.cuda.synchronize()
                    w = time.time() - L["last"] if L["last"] else 0.0
                    if 0 < w < 1:
                        time.sleep(w * L["f"] / (1 - L["f"]))
                L["last"] = time.time()
            for b in blocks:
                b.register_forward_pre_hook(pre)
            nv = 0
            dec = getattr(getattr(self.pipe, "vae", None), "decoder", None)    # the image decoder runs at full power too
            if dec is not None:
                for _, m in dec.named_modules():
                    if m.__class__.__name__.endswith(("ResnetBlock2D", "UpDecoderBlock2D", "UNetMidBlock2D")):
                        m.register_forward_pre_hook(pre); nv += 1
            log(f"images: software power limiter on {best} transformer blocks and {nv} decoder blocks")
        except Exception as e:
            self._lim = False; log(f"images: power limiter not available ({str(e)[:120]})")

    def park(self):
        """Step aside for the QA model: weights to system RAM, GPU memory freed. unpark() brings them back in seconds,
        far faster than loading from disk again."""
        if self.dev != "cuda" or self.offload or getattr(self, "parked", False):
            return
        t0 = time.time(); p = self.pipe
        p.transformer.to("cpu"); p.vae.to("cpu")
        if not self.split:
            p.text_encoder.to("cpu")
        self.torch.cuda.empty_cache(); self.parked = True
        log(f"images: parked {self.kind} in system RAM in {time.time() - t0:.1f}s")

    def unpark(self):
        if not getattr(self, "parked", False):
            return
        t0 = time.time(); p = self.pipe
        while time.time() - t0 < 15:                   # let Ollama finish handing the memory back
            try:
                if self.torch.cuda.mem_get_info()[0] > 14 * 2 ** 30:
                    break
            except Exception:
                break
            time.sleep(0.5)
        p.vae.to("cuda"); p.transformer.to("cuda")
        if not self.split:
            p.text_encoder.to("cuda")
        self.parked = False
        log(f"images: {self.kind} back on the GPU in {time.time() - t0:.1f}s")

    def close(self):
        del self.pipe
        try:
            import gc; gc.collect(); self.torch.cuda.empty_cache()
        except Exception:
            pass


def backend(kind=None):
    kind = kind or cfg()["images"]["backend"]
    size = int(cfg()["images"]["size"])
    return Mock(size) if kind == "mock" else Diffusers(kind, size)


_PACE = {"base": [], "slow": 0, "warned": 0}


def pace(per, B, be):
    """Seconds per image, batch by batch. When it runs 3.5x slower than this run's normal for 4 batches in a row,
    something else is using GPU memory (a browser, a game) and the model is spilling into system RAM: say so, free the
    cache and halve the batch so the model fits again."""
    P = _PACE
    if len(P["base"]) < 8:
        P["base"].append(per)
        return B
    base = sorted(P["base"][1:])[len(P["base"][1:]) // 2]          # median, skipping the warm-up batch
    try:                                                            # remember the best normal seen, so a run that
        pj = out("pace.json"); best = (jload(pj, {}) or {}).get(str(B))  # starts out slow is still caught
        if best is None or base < best:
            jsave(pj, dict(jload(pj, {}) or {}, **{str(B): round(base, 2)}))
        else:
            base = min(base, best)
    except Exception:
        pass
    P["slow"] = P["slow"] + 1 if per > 3.5 * base else 0
    if P["slow"] >= 4:
        P["slow"] = 0
        msg = f"rendering slowed to {per:.1f} s per image (normal {base:.1f} s): GPU memory is tight, likely another program on the GPU"
        if time.time() - P["warned"] > 600:
            log("images: " + msg); event("warn", msg=msg); P["warned"] = time.time()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass
        if B > 1:
            B = max(1, B // 2); log(f"images: batch lowered to {B} to make room")
    return B


_BE = {"be": None}


def side_jobs(be, limit=2):
    """Extra pictures other parts ask for (the fighters' character sheets), drawn with the model that is already loaded,
    a couple at a time between batches. A job is out/side/queue/<name>.json {"prompt", "w", "h", "seed"}; the picture
    lands in out/side/done/<name>.png (or <name>.err). Never stops the run."""
    q = out("side", "queue")
    if not hasattr(be, "gen_one") or not os.path.isdir(q):
        return 0
    dd = out("side", "done"); n = 0
    for fn in sorted(os.listdir(q)):
        if n >= limit:
            break
        if not fn.endswith(".json"):
            continue
        name = fn[:-5]; dst = os.path.join(dd, name + ".png")
        if os.path.exists(dst) or os.path.exists(os.path.join(dd, name + ".err")):
            continue
        os.makedirs(dd, exist_ok=True); n += 1
        try:
            j = json.load(open(os.path.join(q, fn), encoding="utf-8"))
            tb = time.time()
            im = be.gen_one(j["prompt"], int(j.get("seed", 1)), int(j.get("w", 1536)), int(j.get("h", 640)))
            tmp = os.path.join(dd, name + ".tmp.png"); im.save(tmp); os.replace(tmp, dst)
            log(f"images: side job {name} in {time.time() - tb:.1f}s")
            event("side", name=name, sec=round(time.time() - tb, 1))
        except Exception as e:
            log(f"images: side job {name} failed: {str(e)[:200]}")
            try:
                open(os.path.join(dd, name + ".err"), "w").write(str(e)[:2000])
            except OSError:
                pass
    return n
LAST = {"files": []}


def release():
    """End of an interleaved run: drop the parked model."""
    be = _BE["be"]; _BE["be"] = None
    if be is not None and hasattr(be, "close"):
        be.close()
        try:
            import torch
            torch.cuda.empty_cache()
        except Exception:
            pass


def run(limit=None, kind=None, keep=False, until=None):
    """keep=True (interleaved runs): reuse the model from the last call and park it in system RAM afterwards,
    so the QA model can have the GPU without reloading either one from disk."""
    ic = cfg()["images"]; qa_on = cfg()["qa"]["enabled"]; max_att = int(cfg()["qa"]["max_attempts"]) if qa_on else 1
    items = sorted(build.items(), key=lambda x: x["rank"])
    sp = jload(out("specs.json"), {}) or {}
    st = prepare()
    for it in items:
        st.setdefault(str(it["id"]), {"att": []})
    todo = [it for it in items if needs_work(st[str(it["id"])], max_att, qa_on)]
    if limit:
        todo = todo[:limit]
    waiting = sum(1 for it in items if not st[str(it["id"])].get("final") and any(a.get("qa") is None for a in live(st[str(it["id"])])))
    log(f"images: {len(todo)} to generate, {waiting} waiting for QA, {sum(1 for e in st.values() if e.get('final'))} final")
    event("stage", s="images", todo=len(todo))
    if not todo:
        if _BE["be"] is not None and hasattr(_BE["be"], "park"):
            _BE["be"].park()
        return 0
    os.makedirs(out("img", "att"), exist_ok=True)
    LAST["files"] = []
    if keep and _BE["be"] is not None:
        be = _BE["be"]
        if hasattr(be, "unpark"):
            be.unpark()
    else:
        release()
        be = backend(kind)
    B = max(1, int(ic.get("batch", 4))); t0 = time.time(); done = 0; nb = 0
    SUP = max(B, (256 // B) * B)                       # prompts encoded together (Z-Image split mode)
    for s0 in range(0, len(todo), SUP):
      if until and time.time() > until:
          break
      sup = todo[s0:s0 + SUP]
      allp, alls = [], []
      for it in sup:
          a = len(st[str(it["id"])]["att"])
          spec = sp.get(str(it["id"]))
          it["_shows"] = (spec or {}).get("shows")
          allp.append(specmod.prompt(it, spec, a)); alls.append(stable_int(it["id"], 10 ** 6) + a * 7919)
      embs = be.encode(allp) if hasattr(be, "encode") else None
      b = 0
      while b < len(sup):
        if until and time.time() > until:
            break                                          # rotation: this slice is over
        chunk = sup[b:b + B]; ps = allp[b:b + B]; seeds = alls[b:b + B]
        event("easel", items=[{"id": it["id"], "name": it["name"], "rank": it["rank"]} for it in chunk])
        tb = time.time()
        ims = be.gen(ps, seeds, chunk, embeds=embs[b:b + len(chunk)]) if embs else be.gen(ps, seeds, chunk)
        per = (time.time() - tb) / max(1, len(chunk))
        B = pace(per, B, be)
        if not getattr(be, "_cb", False):
            thermal.gate(time.time() - tb)
        b += len(chunk)
        try:
            side_jobs(be)
        except Exception:
            pass
        for j, (it, im, p, s) in enumerate(zip(chunk, ims, ps, seeds)):
            e = st[str(it["id"])]; a = len(e["att"])
            fn = f"{it['id']}_{a}.webp"
            im.convert("RGB").save(out("img", "att", fn), "WEBP", quality=92, method=4)
            e["att"].append({"a": a, "file": fn, "seed": s, "qa": None, "backend": getattr(be, "kind", "mock"), "style": specmod.style(it, a)})
            LAST["files"].append(fn)
            event("render", id=it["id"], rank=it["rank"], name=it["name"], file=fn, a=a, shows=it.get("_shows") or "",
                  style=specmod.style(it, a).split(",")[0], n=done + j + 1, of=len(todo), sec=round(per, 1))
            if not qa_on:
                finalize(st, it["id"])
        done += len(chunk); nb += 1
        if nb % 10 == 1 or done == len(todo):
            save_state(st)
            from . import site
            site.maybe_refresh()
            r = done / max(1e-6, time.time() - t0)
            log(f"  images {done}/{len(todo)}  {r * 60:.1f}/min  eta {(len(todo) - done) / max(r, 1e-6) / 60:.0f} min")
    save_state(st)
    if keep:
        _BE["be"] = be
        if hasattr(be, "park"):
            be.park()
    elif hasattr(be, "close"):
        be.close(); _BE["be"] = None
    return done


def bench(kinds=None):
    """Try each backend on the same 6 items; writes out/bench/<backend>.webp contact sheets and prints seconds per image."""
    items = sorted(build.items(), key=lambda x: x["rank"])
    pick = [items[i] for i in (0, 5, 40, 300, 2500, len(items) - 1) if i < len(items)]
    sp = jload(out("specs.json"), {}) or {}
    os.makedirs(out("bench"), exist_ok=True)
    for k in kinds or ["zimage", "flux2klein"]:
        try:
            be = backend(k)
        except Exception as e:
            log(f"bench {k}: could not load ({e})"); continue
        ps = [specmod.prompt(it, sp.get(str(it["id"]))) for it in pick]
        be.gen(ps[:1], [1], pick[:1])                       # warm up
        t0 = time.time(); ims = []
        for p, it in zip(ps, pick):
            ims += be.gen([p], [stable_int(it["id"], 10 ** 6)], [it])
        dt = (time.time() - t0) / len(ims)
        S = 384; sheet = Image.new("RGB", (S * 3, S * 2), "white")
        for n, im in enumerate(ims):
            sheet.paste(im.resize((S, S)), ((n % 3) * S, (n // 3) * S))
        sheet.save(out("bench", f"{k}.webp"), quality=88)
        log(f"bench {k}: {dt:.2f} s per image -> {out('bench', k + '.webp')}  (10,000 images about {dt * 10000 / 3600:.1f} h)")
        if hasattr(be, "close"):
            be.close()
