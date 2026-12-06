r"""Chatterbox Nano worker for the two booth voices (forge/voice.py starts it; it runs in .venv-voice2).

CPU only. Speaks any line in the voice of a short reference clip (data/voices/vic.wav, data/voices/penny.wav).
  python clone_worker.py <model dir> [threads]
One JSON job per line on stdin, one JSON answer per line on stdout, as in voice_worker.py:
  {"id": 7, "text": "...", "ref": "C:\...\vic.wav", "tempo": 1.06, "tight": 0.18, "temp": 0.8, "out": "C:\...\ab12.wav"}
  -> {"id": 7, "ok": true, "dur": 3.41, "took": 1.9}
A take that is far too long or too short for its text (the model rambled or stopped early) is made again, twice at most.
The WAV is 24 kHz mono 16-bit, written to a .part file and renamed.
"""
import copy, json, os, re, sys, time, wave

real, sys.stdout = sys.stdout, open(os.devnull, "w")           # the packages print a line per line: only answers may go to the real stdout


def put(d):
    real.write(json.dumps(d) + "\n"); real.flush()


def main():
    os.environ.setdefault("CUDA_VISIBLE_DEVICES", "-1"); os.environ.setdefault("HF_HUB_OFFLINE", "1"); os.environ.setdefault("TQDM_DISABLE", "1")
    threads = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    os.environ["OMP_NUM_THREADS"] = str(threads)
    import numpy as np
    import torch
    torch.set_num_threads(threads); torch.set_grad_enabled(False)
    from chatterbox.tts_turbo import ChatterboxTurboTTS
    m = ChatterboxTurboTTS.from_local(sys.argv[1], "cpu", nano=True)
    import torch.nn as nn
    from transformers.pytorch_utils import Conv1D

    def linear(mod):                                       # GPT-2's Conv1D layers are plain matrices: as 8-bit Linear layers the voice is 3 times faster
        for n, c in list(mod.named_children()):
            if isinstance(c, Conv1D):
                x = nn.Linear(*c.weight.shape); x.weight = nn.Parameter(c.weight.data.t().contiguous()); x.bias = nn.Parameter(c.bias.data); setattr(mod, n, x)
            else:
                linear(c)
    linear(m.t3.tfmr); m.t3 = torch.ao.quantization.quantize_dynamic(m.t3, {nn.Linear}, dtype=torch.qint8)
    conds = {}

    read = {}; m.DEC_COND_LEN = int(6 * 24000)                     # the last step needs 6 s of the clip, not 10
    t3 = m.t3; stop = t3.hp.stop_speech_token

    def speech(t3_cond, text_tokens, temperature=0.8, top_k=1000, top_p=0.95, repetition_penalty=1.2, **_):
        """ChatterboxTurboTTS's own loop with one thing added: no line may end before it can have said all its words
        (a shout like "Crikey!" used to end the whole line), and none may run on for ever."""
        start = t3.hp.start_speech_token * torch.ones_like(text_tokens[:, :1])
        emb, _ = t3.prepare_input_embeds(t3_cond=t3_cond, text_tokens=text_tokens, speech_tokens=start, cfg_weight=0.0)
        n = emb.shape[1] - text_tokens.shape[1] - 1; key = id(t3_cond)      # the reference clip is read once per voice, not once per line
        if key not in read:
            read[key] = t3.tfmr(inputs_embeds=emb[:, :n], use_cache=True).past_key_values
        o = t3.tfmr(inputs_embeds=emb[:, n:], past_key_values=copy.deepcopy(read[key]), use_cache=True); seen = torch.zeros(t3.hp.speech_tokens_dict_size, dtype=torch.bool); out = []; lo, hi = limits
        while len(out) < hi:
            g = t3.speech_head(o[0][:, -1:])[0, -1].float() / temperature
            if len(out) < lo:
                g[stop] = -float("inf")
            g = torch.where(seen[:g.numel()], torch.where(g < 0, g * repetition_penalty, g / repetition_penalty), g)
            v, ix = torch.topk(g, top_k); p = torch.softmax(v, -1); c = torch.cumsum(p, -1)
            p[(c - p) > top_p] = 0; k = int(ix[torch.multinomial(p, 1)])
            if k == stop:
                break
            out.append(k); seen[k] = True
            o = t3.tfmr(inputs_embeds=t3.speech_emb(torch.tensor([[k]])), past_key_values=o.past_key_values, use_cache=True)
        return torch.tensor([out])
    t3.inference_turbo = speech; limits = [0, 1000]

    def clean(t):
        t = re.sub(r"\[(?!laugh\]|chuckle\]|gasp\]|sigh\])[^\]]*\]", " ", t)
        t = re.sub(r"(\d),(?=\d{3})", r"\1", t).replace("%", " percent").replace("&", " and ")
        t = re.sub(r"\b([A-Z]{2,})\b", lambda x: " ".join(x[1]) if x[1] in ("AI", "CAD", "LCD", "GPU", "STL", "USB", "LED", "OK") else x[1].capitalize() if len(x[1]) > 3 else x[1], t)
        return " ".join(t.split())

    def tighten(x, sr, mx):
        h = int(sr * 0.01); n = len(x) // h
        if not n:
            return x
        loud = np.abs(x[:n * h]).reshape(n, h).max(1) > 0.015 * max(1e-3, float(np.abs(x).max()))
        if not loud.any():
            return x
        a, b = int(np.argmax(loud)), n - int(np.argmax(loud[::-1])); keep = []; q = 0
        for i in range(max(0, a - 3), min(n, b + 8)):          # no silence before the line, a short tail after it
            q = 0 if loud[i] else q + 1
            if q * 0.01 <= mx:
                keep.append(x[i * h:(i + 1) * h])
        return np.concatenate(keep)

    def faster(x, sr, r):
        """Plays the line r times as fast at the same pitch (WSOLA: 30 ms pieces put where they fit best)."""
        if abs(r - 1) < 0.015 or len(x) < sr // 4:
            return x
        n = int(sr * 0.03); hs = n // 2; w = np.hanning(n + 1)[:n].astype(np.float32); s = int(sr * 0.008)
        N = int((len(x) - n - 2 * s) / (hs * r)); y = np.zeros(N * hs + n, np.float32); g = np.zeros_like(y); prev = 0
        for i in range(N):
            c = int(i * hs * r)
            if i:
                t = x[prev + hs:prev + hs + n]; z = x[max(0, c - s):c + s + n]
                if len(t) == n and len(z) > n:
                    c = max(0, c - s) + int(np.argmax(np.correlate(z, t, "valid")))
            f = x[c:c + n]
            if len(f) < n:
                break
            y[i * hs:i * hs + n] += f * w; g[i * hs:i * hs + n] += w; prev = c
        return y / np.maximum(g, 0.1)

    def say(job):
        ref = job["ref"]; key = (ref, os.path.getmtime(ref)); t0 = time.time()
        if key not in conds:
            m.prepare_conditionals(ref); conds[key] = m.conds
        m.conds = conds[key]; t = clean(job["text"]); words = max(1, len(t.split())); best = None
        limits[:] = [int(words * 5.2), int(words * 16 + 60)]          # 25 sound tokens are a second
        for k in range(3):
            x = m.generate(t, temperature=float(job.get("temp") or 0.8)).squeeze(0).numpy().astype(np.float32).reshape(-1)
            x = tighten(x, m.sr, float(job.get("tight") or 0.2)); per = len(x) / m.sr / words; off = abs(np.log(max(per, 1e-3) / 0.33))
            if best is None or off < best[0]:
                best = (off, x)
            if 0.15 <= per <= 0.75 or (words < 4 and 0.15 <= per <= 1.3):
                break
        x = faster(best[1], m.sr, float(job.get("tempo") or 1.0))
        pk = float(np.abs(x).max()) or 1.0; rms = float(np.sqrt((x ** 2).mean())) or 1e-3
        x = np.tanh(x * min(0.13 / rms, 2.2 / pk)) * 0.97        # as loud as Kokoro's lines, peaks rounded off
        f = int(m.sr * 0.006); x[:f] *= np.linspace(0, 1, f); x[-f:] *= np.linspace(1, 0, f)
        tmp = job["out"] + ".part"
        with wave.open(tmp, "wb") as o:
            o.setnchannels(1); o.setsampwidth(2); o.setframerate(m.sr); o.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        os.replace(tmp, job["out"])
        return {"dur": round(len(x) / m.sr, 2), "took": round(time.time() - t0, 2), "takes": k + 1}

    put({"ready": True})
    for ln in sys.stdin:
        try:
            job = json.loads(ln)
        except Exception:
            continue
        try:
            put(dict({"id": job.get("id"), "ok": True}, **say(job)))
        except Exception as e:
            put({"id": job.get("id"), "ok": False, "err": repr(e)[:300]})


if __name__ == "__main__":
    main()
