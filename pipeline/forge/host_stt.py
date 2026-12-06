"""Speech recognition worker for the chime-in app. Runs inside .venv-host (faster-whisper), started by forge/host.py.

One process, one model, on the CPU: one JSON job per line on stdin ({"wav": path of a 16 kHz mono WAV with one utterance}),
one JSON result per line on stdout ({"text": what was said}). The first line out is {"ready": true}.
argv: model name (base.en), the folder the model is kept in, CPU threads."""
import json, sys, time


def main():
    OUT = sys.stdout
    sys.stdout = sys.stderr
    name = sys.argv[1] if len(sys.argv) > 1 else "base.en"
    root = sys.argv[2] if len(sys.argv) > 2 else None
    threads = int(sys.argv[3]) if len(sys.argv) > 3 else 4

    def reply(d):
        OUT.write(json.dumps(d) + "\n"); OUT.flush()
    try:
        from faster_whisper import WhisperModel
        m = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads, download_root=root)
    except Exception as e:
        reply({"ready": False, "err": f"{type(e).__name__}: {e}"[:300]}); return
    reply({"ready": True, "model": name})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            job = json.loads(line)
        except ValueError:
            continue
        if job.get("quit"):
            break
        t0 = time.time()
        try:
            segs, _ = m.transcribe(job["wav"], language="en", beam_size=1, vad_filter=True, condition_on_previous_text=False,
                                   initial_prompt="Qwen 4, CAD, build123d, Z-Image, Vic, Penny, take control, candidate two, redraw, skip.")
            text = " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.6).strip()
            reply({"text": text, "s": round(time.time() - t0, 2)})
        except Exception as e:
            reply({"text": "", "err": f"{type(e).__name__}: {e}"[:200]})


if __name__ == "__main__":
    main()
