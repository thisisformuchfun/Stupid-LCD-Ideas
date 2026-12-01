"""Kokoro text-to-speech worker for the live show's voice booth (forge/voice.py starts it; it runs in .venv-voice).

CPU only (onnxruntime's CPU provider), so it never touches the GPU the pipeline uses.
  python voice_worker.py <kokoro-v1.0.onnx> <voices-v1.0.bin> [threads]
One JSON job per line on stdin, one JSON answer per line on stdout:
  {"id": 7, "text": "...", "voice": "am_onyx:0.6+am_fenrir:0.4", "speed": 0.97, "pitch": 1.0, "lang": "en-us", "out": "C:\\...\\ab12.wav"}
  -> {"id": 7, "ok": true, "dur": 3.41}
voice is one Kokoro voice name or a weighted blend. pitch above 1 raises the voice (the line is spoken slower and then
resampled, so its length stays the same). The WAV is 24 kHz mono 16-bit, written to a .part file and renamed.
"""
import json, os, sys, wave


def main():
    model, voices = sys.argv[1], sys.argv[2]
    threads = int(sys.argv[3]) if len(sys.argv) > 3 else 4
    import numpy as np
    import onnxruntime as ort
    from kokoro_onnx import Kokoro
    so = ort.SessionOptions(); so.intra_op_num_threads = max(1, threads); so.inter_op_num_threads = 1
    k = Kokoro.from_session(ort.InferenceSession(model, sess_options=so, providers=["CPUExecutionProvider"]), voices)
    names = set(k.get_voices()); styles = {}

    def style(spec):
        if spec in styles:
            return styles[spec]
        parts = []
        for p in spec.split("+"):
            n, _, w = p.partition(":")
            if n not in names:
                raise ValueError("no such voice: " + n)
            parts.append((n, float(w) if w else 1.0))
        tot = sum(w for _, w in parts) or 1.0
        v = sum(k.get_voice_style(n) * (w / tot) for n, w in parts)
        styles[spec] = v
        return v

    def say(job):
        pitch = min(1.35, max(0.75, float(job.get("pitch") or 1.0)))
        speed = min(1.5, max(0.6, float(job.get("speed") or 1.0) / pitch))
        x, sr = k.create(job["text"], voice=style(job["voice"]), speed=speed, lang=job.get("lang") or "en-us")
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        if abs(pitch - 1.0) > 0.01 and len(x) > 8:        # resample: shorter and higher (or longer and lower)
            pos = np.arange(0, len(x) - 1, pitch, dtype=np.float64)
            i = pos.astype(np.int64); f = (pos - i).astype(np.float32)
            x = x[i] * (1 - f) + x[i + 1] * f
        loud = np.flatnonzero(np.abs(x) > 0.01)             # trim the silence at both ends, keep 60 ms
        if len(loud):
            pad = int(sr * 0.06)
            x = x[max(0, loud[0] - pad):min(len(x), loud[-1] + pad)]
        peak = float(np.abs(x).max()) if len(x) else 0.0
        if peak > 0:
            x = x * (0.89 / peak)
        n = min(len(x) // 2, int(sr * 0.008))
        if n:
            ramp = np.linspace(0, 1, n, dtype=np.float32); x[:n] *= ramp; x[-n:] *= ramp[::-1]
        tmp = job["out"] + ".part"
        with wave.open(tmp, "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(int(sr))
            w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
        os.replace(tmp, job["out"])
        return round(len(x) / sr, 2)

    sys.stdout.write(json.dumps({"ready": True, "voices": len(names)}) + "\n"); sys.stdout.flush()
    for ln in sys.stdin:
        ln = ln.strip()
        if not ln:
            continue
        try:
            job = json.loads(ln)
        except Exception:
            continue
        try:
            ans = {"id": job.get("id"), "ok": True, "dur": say(job)}
        except Exception as e:
            ans = {"id": job.get("id"), "ok": False, "err": str(e)[:200]}
        sys.stdout.write(json.dumps(ans) + "\n"); sys.stdout.flush()


if __name__ == "__main__":
    main()
