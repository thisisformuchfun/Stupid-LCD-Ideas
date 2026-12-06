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
    return {int(f[:-5]) for f in os.listdir(d) if f.endswith(".webp") and f[:-5].isdigit() and int(f[:-5]) <= n}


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
    """State with kept images entered and the RGB migration applied; saved only if anything changed."""
    st = state()
    changed = False
    for k, e in list(st.items()):
        if isinstance(e, dict) and e.get("kept") and not e.get("att"):
            del st[k]; changed = True                  # old-form kept entry, re-entered below as attempt 0
    before = len(st)
    n_att0 = sum(len(e.get("att", [])) for e in st.values() if isinstance(e, dict))
    n_ret0 = sum(1 for e in st.values() if isinstance(e, dict) for a in e.get("att", []) if a.get("retired"))
    n_fin0 = sum(1 for e in st.values() if isinstance(e, dict) and e.get("final"))
    n_qa0 = sum(1 for e in st.values() if isinstance(e, dict) for a in e.get("att", []) if a.get("qa") is None)
    install_kept(st); migrate_rgb(st)
    if (changed or len(st) != before
            or sum(len(e.get("att", [])) for e in st.values() if isinstance(e, dict)) != n_att0
            or sum(1 for e in st.values() if isinstance(e, dict) for a in e.get("att", []) if a.get("retired")) != n_ret0
            or sum(1 for e in st.values() if isinstance(e, dict) and e.get("final")) != n_fin0
            or sum(1 for e in st.values() if isinstance(e, dict) for a in e.get("att", []) if a.get("qa") is None) != n_qa0):
        save_state(st)
    return st


def budget(e, max_att):
    """Attempts an item may have by now: qa.max_attempts per round. A round with no pass ends with the best one shown
    (final); again() opens another round once there is room, and so on until one passes."""
    return max_att * (1 + int(e.get("rounds", 0)))


def needs_work(e, max_att, qa_on):
    att = live(e)
    if not att:
        return True
    if not qa_on:
        return False
    if any(a.get("qa") is None for a in att):
        return False          # waiting for QA
    if any(a.get("pass") for a in att):
        return False
    return len(att) < budget(e, max_att)


def again(e, max_att, qa_on):
    """A finished round with nothing at the bar: it may have another round."""
    if not qa_on or not e.get("final"):
        return False
    att = live(e)
    return bool(att) and not any(a.get("pass") or a.get("qa") is None for a in att) and len(att) >= budget(e, max_att)


def finalize(st, i):
    """Pick the best live attempt (pass first, then score) and copy it to out/img/<id>.webp."""
    e = st[str(i)]
    att = live(e)
    if not att:
        return
    best = max(att, key=lambda a: (bool(a.get("pass")), a.get("score", 0), -a["a"]))
    pick = next((a for a in att if a.get("host") == "pick"), None)     # the host chose this one himself (showcase.py): it stands
    best = pick or best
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

    def gen_one(self, prompt, seed, w, h):
        S = self.size; im = Image.new("RGB", (S, S), (236, 236, 230)); d = ImageDraw.Draw(im)
        d.rounded_rectangle([S * .18, S * .2, S * .82, S * .8], radius=S // 12, fill=(120 + int(seed) % 90, 110, 100))
        d.text((S / 2, S * .9), "THE ORIGINAL", font=self.f1, fill=(30, 30, 30), anchor="mm")
        return im

    def gen_from(self, src, prompt, seed, strength=0.75, embeds=None):
        with Image.open(src) as im0:
            im = im0.convert("RGB").resize((self.size, self.size))
        S = self.size; d = ImageDraw.Draw(im)
        d.rectangle([S * .32, S * .4, S * .68, S * .52], fill=(25, 30, 25)); d.rectangle([S * .335, S * .41, S * .665, S * .51], fill=(60, 120, 220))
        d.text((S / 2, S * .46), "FROM IT", font=self.f2, fill=(255, 255, 255), anchor="mm")
        return im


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
            try:                                           # from the copy on disk, no network: an online check once hung here for 17 minutes
                self.pipe = diffusers.ZImagePipeline.from_pretrained(ic["zimage_repo"], torch_dtype=dt, local_files_only=True)
            except (OSError, ValueError) as e:             # not downloaded yet, or not all of it
                log(f"images: {ic['zimage_repo']} is not complete on disk ({str(e)[:80]}), asking Hugging Face")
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

    def gen_from(self, src, prompt, seed, strength=0.75, embeds=None):
        """One picture drawn from another (image to image): the object's form and the framing come from `src`, the prompt
        adds the rest. Z-Image only, with the pipeline's own weights (no second copy on the card). Raises when this
        diffusers has no ZImageImg2ImgPipeline; the caller then draws from text as before."""
        if self.kind != "zimage":
            raise RuntimeError("image to image is only wired for Z-Image")
        import diffusers
        torch = self.torch
        if getattr(self, "i2i", None) is None:
            self.i2i = diffusers.ZImageImg2ImgPipeline(**self.pipe.components)
            try:
                self.i2i.set_progress_bar_config(disable=True)
            except Exception:
                pass
        strength = min(0.95, max(0.3, float(strength)))
        side = max(256, int(self.size) // 16 * 16)
        with Image.open(src) as im0:
            init = im0.convert("RGB").resize((side, side), Image.LANCZOS)
        if embeds is None and self.split:
            embeds = self.encode([prompt])
        if embeds is not None and not self.split:
            embeds = None
        steps = max(self.steps, int(round(self.steps / strength)))     # so about self.steps denoising steps really run
        kw = dict(image=init, strength=strength, height=side, width=side, num_inference_steps=steps, guidance_scale=self.guidance,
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
            im = self.i2i(**kw).images[0]
        if im.size[0] != cfg()["images"]["size"]:
            im = im.resize((cfg()["images"]["size"],) * 2, Image.LANCZOS)
        return im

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
        self.i2i = None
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


def has_pending_side():
    q = out("side", "queue")
    if not os.path.isdir(q):
        return False
    dd = out("side", "done")
    for fn in os.listdir(q):
        if not fn.endswith(".json"):
            continue
        name = fn[:-5]
        if not os.path.exists(os.path.join(dd, name + ".png")) and not os.path.exists(os.path.join(dd, name + ".err")):
            return True
    return False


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
FROM = {}                                                  # {"id", "image", "strength"}: the next picture of this id is drawn from that image (showcase.py)


def ref_path(i):
    """The original of item i: the plain object as it is sold today, no screen (out/img/ref/<id>.webp)."""
    return out("img", "ref", f"{int(i)}.webp")


def ref_info(i):
    """What is known about the original of item i: {"ok": the judge's verdict or None, "bad": times it was sent back, "problem"}."""
    return jload(ref_path(i)[:-5] + ".json", {}) or {}


def ref_mark(i, ok, problem=""):
    """The judge looked at the original (qa.ref_check). A bad one is set aside and drawn again at the next round."""
    d = ref_info(i); d["ok"] = bool(ok)
    if not ok:
        d["bad"] = int(d.get("bad") or 0) + 1; d["problem"] = str(problem or "")[:160]
        try:
            os.replace(ref_path(i), ref_path(i)[:-5] + f".bad{d['bad']}.webp")
        except OSError:
            pass
    jsave(ref_path(i)[:-5] + ".json", d)
    return d


def draw_ref(it, spec, keep=True, redo=False):
    """Draw the original with the loaded image model. Every candidate of the line is compared with it (qa.py) and some
    candidates of each round are drawn from it. Returns the file path, or None when it could not be drawn."""
    p = ref_path(it["id"])
    if os.path.exists(p) and not redo:
        return p
    os.makedirs(os.path.dirname(p), exist_ok=True)
    _free_gpu()
    if keep and _BE["be"] is not None:
        be = _BE["be"]
        if hasattr(be, "unpark"):
            be.unpark()
    else:
        release()
        be = backend()
    try:
        size = int(cfg()["images"]["size"]); t0 = time.time()
        bad = int(ref_info(it["id"]).get("bad") or 0)      # sent back by the judge before: another seed this time
        im = be.gen_one(specmod.ref_prompt(it, spec), stable_int(it["id"], 10 ** 6) + 4242 + 1009 * bad, size, size)
        tmp = p + ".tmp"; im.convert("RGB").save(tmp, "WEBP", quality=92, method=4); os.replace(tmp, p)
        info = ref_info(it["id"])
        if "ok" in info:                                   # a new original: the judge looks at it again
            info.pop("ok"); jsave(p[:-5] + ".json", info)
        log(f"images: the original of {it['name']} in {time.time() - t0:.1f}s")
        return p
    except Exception as e:
        log(f"images: the original of {it['name']} failed: {str(e)[:200]}")
        return None
    finally:
        if keep:
            _BE["be"] = be
            if hasattr(be, "park"):
                be.park()
        elif hasattr(be, "close"):
            be.close(); _BE["be"] = None


def _ram_gb():
    try:
        if os.name == "nt":
            import ctypes

            class MS(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + [(n, ctypes.c_ulonglong) for n in
                            ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual")]
            m = MS(); m.dwLength = ctypes.sizeof(MS)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
            return m.ullTotalPhys / 2 ** 30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2 ** 30
    except Exception:
        return None


_KEPT = {"said": False}


def keep_parked():
    """End of a rotation turn: keep the image model's weights in system RAM (about 20 GB) for the next turn instead of
    dropping them. Loading them from disk a second time in the same run took 27 to 31 minutes on the 4090 PC, every
    turn (the first load takes about 2), so each images turn overran and drew nothing. Returns False (caller releases)
    when it is switched off (images.keep_parked) or the PC has under images.keep_parked_min_ram_gb of RAM."""
    be = _BE["be"]; ic = cfg()["images"]
    if be is None or not hasattr(be, "park") or not ic.get("keep_parked", True):
        return False
    gb = _ram_gb()
    if gb is not None and gb < float(ic.get("keep_parked_min_ram_gb", 48)):
        if not _KEPT["said"]:
            _KEPT["said"] = True; log(f"images: {gb:.0f} GB of RAM is too little to keep the image model parked between turns; it reloads each turn")
        return False
    be.park()
    if not _KEPT["said"]:
        _KEPT["said"] = True; log("images: keeping the image model parked in system RAM between turns (no reload from disk next turn)")
    return True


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


def _free_gpu():
    """Z-Image needs the card: Qwen 4 (the brief writer and judge) steps off it. It reloads in about 15 s when the judge needs it."""
    try:
        from . import qwen
        qwen.stop("Z-Image needs the GPU")
    except Exception as e:
        log(f"images: could not stop Qwen 4: {str(e)[:160]}")


def run(limit=None, kind=None, keep=False, until=None, only=None):
    """keep=True (interleaved runs): reuse the model from the last call and park it in system RAM afterwards,
    so the QA model can have the GPU without reloading either one from disk.
    only: one more picture of this id and nothing else (showcase.py)."""
    ic = cfg()["images"]; qa_on = cfg()["qa"]["enabled"]; max_att = int(cfg()["qa"]["max_attempts"]) if qa_on else 1
    items = sorted(build.items(), key=lambda x: x["rank"])
    sp = jload(out("specs.json"), {}) or {}
    st = prepare()
    for it in items:
        st.setdefault(str(it["id"]), {"att": []})
    todo = [it for it in items if needs_work(st[str(it["id"])], max_att, qa_on)]
    from . import ideajudge
    ok = ideajudge.cleared()                               # nothing is drawn before Qwen 4 has judged the idea as text
    if only is not None:
        todo = [it for it in items if int(it["id"]) == int(only)]
    elif ok is not None:
        todo = [it for it in todo if int(it["id"]) in ok]
    if limit:
        todo = todo[:limit]
    room = (limit or 10 ** 9) - len(todo) if only is None else 0
    if room > 0:                                           # nothing new left to fill the batch: another round for the ones still under the bar
        more = [it for it in items if again(st[str(it["id"])], max_att, qa_on) and (ok is None or int(it["id"]) in ok)][:room]
        for it in more:
            st[str(it["id"])]["rounds"] = int(st[str(it["id"])].get("rounds", 0)) + 1
        if more:
            log(f"images: {len(more)} items get another round (none of their renders reached {cfg()['qa'].get('min_score')} of 10 yet)")
            save_state(st)
            try:
                specmod.rebrief(more, st)                  # Qwen 4 rewrites their briefs with what it disliked about the last round
                sp = jload(out("specs.json"), {}) or {}
            except Exception as e:
                log(f"images: rewriting briefs failed: {str(e)[:160]}")
        todo += more
    waiting = sum(1 for it in items if not st[str(it["id"])].get("final") and any(a.get("qa") is None for a in live(st[str(it["id"])])))
    log(f"images: {len(todo)} to generate, {waiting} waiting for QA, {sum(1 for e in st.values() if e.get('final'))} final")
    event("stage", s="images", todo=len(todo))
    if not todo:
        if has_pending_side():
            _free_gpu()
            be = _BE["be"] if (keep and _BE["be"] is not None) else backend(kind)
            if hasattr(be, "unpark"):
                be.unpark()
            done_side = 0
            try:
                done_side = side_jobs(be) or 0
            finally:
                if keep:
                    _BE["be"] = be
                    if hasattr(be, "park"):
                        be.park()
                elif hasattr(be, "close"):
                    be.close(); _BE["be"] = None
            return done_side
        if _BE["be"] is not None and hasattr(_BE["be"], "park"):
            if waiting:
                _BE["be"].park()
            else:
                release()                                # nothing left to draw and nothing waiting for the judge: give the RAM back
                log("images: nothing left to draw, image model released")
        return 0
    os.makedirs(out("img", "att"), exist_ok=True)
    LAST["files"] = []
    _free_gpu()
    if keep and _BE["be"] is not None:
        be = _BE["be"]
        if hasattr(be, "unpark"):
            be.unpark()
    else:
        release()
        be = backend(kind)
    B = max(1, int(ic.get("batch", 4))); t0 = time.time(); done = 0; nb = 0
    SUP = max(B, (256 // B) * B)                       # prompts encoded together (Z-Image split mode)
    try:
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
          ims = None; via = ""
          if len(chunk) == 1 and FROM.get("id") == chunk[0]["id"] and hasattr(be, "gen_from") and os.path.exists(str(FROM.get("image") or "")):
              try:                                           # built on the original: its form and framing, plus the screen
                  ims = [be.gen_from(FROM["image"], ps[0], seeds[0], float(FROM.get("strength") or 0.75), embeds=embs[b:b + 1] if embs else None)]
                  via = "original"
              except Exception as e:
                  log(f"images: drawing from the original failed ({str(e)[:200]}); drawing from the brief instead")
                  FROM["off"] = True; ims = None
              FROM.pop("id", None)
          if ims is None:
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
              stl = specmod.real_style(it, a) if (sp.get(str(it["id"])) or {}).get("g") else specmod.style(it, a)
              e["att"].append({"a": a, "file": fn, "seed": s, "qa": None, "backend": getattr(be, "kind", "mock"), "style": stl})
              if via:
                  e["att"][-1]["from"] = via
              LAST["files"].append(fn)
              event("render", id=it["id"], rank=it["rank"], name=it["name"], file=fn, a=a, shows=it.get("_shows") or "",
                    style=stl.split(",")[0], n=done + j + 1, of=len(todo), sec=round(per, 1))
              if not qa_on:
                  finalize(st, it["id"])
          done += len(chunk); nb += 1
          if nb % 10 == 1 or done == len(todo):
              save_state(st)
              if only is None:
                  from . import site
                  site.maybe_refresh()
              r = done / max(1e-6, time.time() - t0)
              log(f"  images {done}/{len(todo)}  {r * 60:.1f}/min  eta {(len(todo) - done) / max(r, 1e-6) / 60:.0f} min")
    finally:
        if done:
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
