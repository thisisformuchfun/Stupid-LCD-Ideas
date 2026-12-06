"""Scene music with ACE-Step 1.5 turbo through ComfyUI (port 8190). python tools/mkmusic.py <takes dir> [name ...]

Makes two takes of each track as <name>_t1.flac and <name>_t2.flac; tools/master_music.py then picks one and writes data/music.
Needs the checkpoint ComfyUI/models/checkpoints/ace_step_1.5_turbo_aio.safetensors and a Python that runs ComfyUI
(COMFY_PY, default .venv-comfy). Without the comfyui-frontend-package pip package, set COMFY_ARGS="--front-end-root <any folder>".
Pause the run first (out/hold.flag): Qwen needs the whole graphics card. 14 tracks take about 10 minutes on an RTX 4090."""
import json, os, subprocess, sys, time, urllib.request
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); U = "http://127.0.0.1:8190"; OUT = sys.argv[1]; only = sys.argv[2:]
PY = os.environ.get("COMFY_PY") or R + r"\.venv-comfy\Scripts\python.exe"; EXTRA = os.environ.get("COMFY_ARGS", "").split()
J = "1990s Japanese role-playing video game soundtrack, instrumental, original composition, "
T = {   # tags, bpm, seconds, key
 "battle_1": (J + "fast battle theme, driving slap bass intro riff, brass stabs, racing strings, distorted synth lead melody, rock drums, heroic and urgent, 16-bit samples meets live orchestra", 168, 110, "A minor"),
 "battle_2": (J + "random encounter battle theme, galloping snare, pizzicato and staccato strings, trumpet melody, electric guitar, playful and tense, catchy hook", 156, 105, "D minor"),
 "battle_3": (J + "duel battle theme, flamenco guitar, castanets, pounding toms, string ostinato, brass fanfare accents, swaggering", 148, 105, "E minor"),
 "menu_1": (J + "title and menu theme, gentle harp arpeggios, soft strings, crystal bells, warm flute melody, wonder and calm, nostalgic", 84, 110, "C major"),
 "menu_2": (J + "shop and town theme, cosy, accordion, pizzicato strings, marimba, light brushed drums, whistling ocarina lead, cheerful and funny", 108, 100, "G major"),
 "menu_3": (J + "overworld theme, sweeping strings, french horns, harp, steady march snare, hopeful adventure melody", 104, 110, "D major"),
 "build_1": (J + "airship workshop theme, busy crafting music, clockwork percussion, hammer and anvil hits, bouncing bassoon, xylophone, bright brass melody, optimistic", 126, 105, "F major"),
 "build_2": (J + "mechanical factory theme, sequenced synth arpeggio, funky electric bass, tight drums, piano riff, strings swell, focused momentum", 122, 110, "B minor"),
 "epic_1": (J + "climactic orchestral theme, live choir ahs, full brass, timpani, racing strings, soaring hero melody, triumphant", 138, 110, "C minor"),
 "epic_2": (J + "airship flight theme, soaring strings and brass melody, driving drums, harp glissandi, exhilarating, wide open sky", 140, 105, "E major"),
 "boss_1": (J + "final boss theme, pipe organ, menacing latin-style choir vowels, double bass drums, heavy guitar riffs, chromatic brass, dread and spectacle", 160, 115, "C minor"),
 "boss_2": (J + "boss battle theme, progressive rock organ solo, odd accents, distorted bass, frantic drums, string stabs, intense", 172, 110, "F# minor"),
 "fanfare_1": (J + "short victory fanfare, bright trumpets and snare, triumphant brass, level complete jingle, then a happy bouncy vamp", 140, 12, "C major"),
 "fanfare_2": (J + "short victory jingle, trumpets, glockenspiel, cymbal swell, joyful resolution", 132, 12, "Bb major"),
}
def req(p, d=None):
    return json.load(urllib.request.urlopen(urllib.request.Request(U + p, json.dumps(d).encode() if d is not None else None, {"Content-Type": "application/json"}), timeout=30))
def graph(tags, bpm, sec, key, seed):
    return {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "ace_step_1.5_turbo_aio.safetensors"}},
     "2": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {"clip": ["1", 1], "tags": tags, "lyrics": "[Instrumental]", "seed": seed, "bpm": bpm, "duration": float(sec), "timesignature": "4", "language": "en", "keyscale": key,
            "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0, "min_p": 0.0}},
     "3": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}},
     "4": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": float(sec), "batch_size": 1}},
     "5": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
     "6": {"class_type": "KSampler", "inputs": {"model": ["5", 0], "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0], "denoise": 1.0}},
     "7": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
     "8": {"class_type": "SaveAudio", "inputs": {"audio": ["7", 0], "filename_prefix": "audio/mus"}}}
os.makedirs(OUT, exist_ok=True)
pr = subprocess.Popen([PY, "main.py", *EXTRA, "--port", "8190", "--disable-auto-launch", "--output-directory", OUT], cwd=R + r"\ComfyUI", stdout=open(OUT + r"\comfy.log", "w"), stderr=subprocess.STDOUT, creationflags=0x08000000)
try:
    for _ in range(120):
        try:
            req("/system_stats"); break
        except Exception:
            if pr.poll() is not None: raise SystemExit("ComfyUI stopped, see comfy.log")
            time.sleep(1)
    else: raise SystemExit("ComfyUI did not answer in two minutes, see comfy.log")
    SEC = float(os.environ.get("MUSIC_SECONDS", 0)); TAKES = int(os.environ.get("MUSIC_TAKES", 2))
    for n in (only or list(T)):
        tags, bpm, sec, key = T[n]; sec = min(sec, SEC) if SEC and not n.startswith("fanfare") else sec
        for take in range(1, TAKES + 1):
            f = os.path.join(OUT, f"{n}_t{take}.flac")
            if os.path.exists(f): continue
            t0 = time.time()
            try:
                r = req("/prompt", {"prompt": graph(tags, bpm, sec, key, 1000 * take + sum(map(ord, n)))})
            except urllib.error.HTTPError as e:
                print(n, e.read().decode()[:1500]); raise SystemExit(1)
            while True:
                h = req("/history/" + r["prompt_id"]).get(r["prompt_id"])
                if h: break
                if pr.poll() is not None: raise SystemExit("ComfyUI stopped, see comfy.log")
                time.sleep(0.5)
            a = [x for o in h["outputs"].values() for x in o.get("audio", [])]
            if not a: print(n, "FAILED", json.dumps(h["status"])[-900:]); raise SystemExit(1)
            os.replace(os.path.join(OUT, a[0]["subfolder"], a[0]["filename"]), f); print(n, take, round(time.time() - t0, 1), "s", flush=True)
finally:
    pr.kill()
