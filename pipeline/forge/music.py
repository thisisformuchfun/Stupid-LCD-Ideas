"""The stream's music, made on this PC (LCDs On Everything, Meatbag Labs).

data/music/songbook.json lists every track of the four playlists: the radio (Takeoff FM: songs with words, scene "radio"),
the fights (battle), the benchmark (boss) and the background (epic = the live build, build = the CAD turn, menu = the
vault). A track is data/music/<id>.ogg; the page finds whatever is there (/api/music) and plays it by scene.

A few minutes before a turn, while tracks are still missing, the run makes some (rotation.music minutes, forge/rotation.py):
Qwen 4 steps off the card, ComfyUI starts with ACE-Step 1.5 turbo (MIT, its output may be used commercially; checkpoint
ComfyUI/models/checkpoints/ace_step_1.5_turbo_aio.safetensors), each track is made music.takes times, the steadier take is
kept (tools/music_pick.py in .venv-voice2, which has librosa), trimmed, set to -16 LUFS and written as Ogg. ComfyUI is
stopped again before the turn starts. Nothing is downloaded: every word, title and band name in the songbook was written
for this stream, so there is nothing in it for a rights holder to claim.

python run.py music             make what is missing now (stop the run first: this takes the card from Qwen 4)
python run.py music --limit 3   only three tracks (--limit 0: only say what is there)
Every track also gets a lossless copy for release (data/music/masters/<id>.flac, 16-bit 44.1 kHz, -14 LUFS; music.masters: false turns that off).
State: out/music/state.json (tries, seconds, which take). Takes: out/music/takes. Log lines start with "music:"."""
import json, os, shutil, subprocess, time, urllib.request, urllib.error
from .util import ROOT, cfg, log, out, data, jload, jsave

CKPT = "ace_step_1.5_turbo_aio.safetensors"
NOWIN = 0x08000000 if os.name == "nt" else 0


def conf():
    c = {"enabled": True, "takes": 2, "port": 8190, "max_tries": 3}
    c.update(cfg().get("music") or {})
    return c


def book():
    return jload(data("music", "songbook.json"), None) or {"tracks": [], "idents": [], "station": ""}


def ogg(tid):
    return data("music", tid + ".ogg")


def master(tid):
    """The lossless copy of a track (16-bit 44.1 kHz FLAC, -14 LUFS): what goes to a distributor for Spotify, YouTube Music and the rest."""
    return data("music", "masters", tid + ".flac")


def _state():
    return jload(out("music", "state.json"), None) or {}


def pending():
    """Tracks of the songbook that are not in data/music yet (and have not failed music.max_tries times)."""
    c = conf()
    if not c.get("enabled", True):
        return []
    st = _state()
    return [t for t in book()["tracks"] if not os.path.exists(ogg(t["id"])) and int((st.get(t["id"]) or {}).get("tries", 0)) < int(c["max_tries"])]


def pending_masters():
    """Tracks that play on the stream but have no lossless copy yet. Their take is made again from its seed (the takes are not kept)."""
    c = conf()
    if not c.get("enabled", True) or not c.get("masters", True):
        return []
    st = _state()
    return [t for t in book()["tracks"] if os.path.exists(ogg(t["id"])) and not os.path.exists(master(t["id"]))
            and (st.get(t["id"]) or {}).get("take") and int((st.get(t["id"]) or {}).get("mtries", 0)) < 2]


def lyrics(t):
    """The words as ACE-Step wants them: section tags, the chorus three times."""
    if not t.get("ch"):
        return "[Instrumental]"
    parts = ["[Intro]", "[Verse 1]\n" + t["v1"], "[Chorus]\n" + t["ch"], "[Verse 2]\n" + t["v2"], "[Chorus]\n" + t["ch"]]
    if t.get("br"):
        parts.append("[Bridge]\n" + t["br"])
    parts += ["[Chorus]\n" + t["ch"], "[Outro]"]
    return "\n\n".join(parts)


def graph(t, seed):
    sec = float(t.get("sec", 120))
    return {"1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": CKPT}},
            "2": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {"clip": ["1", 1], "tags": t["tags"], "lyrics": lyrics(t), "seed": seed, "bpm": int(t.get("bpm", 120)),
                  "duration": sec, "timesignature": str(t.get("timesig", "4")), "language": "en", "keyscale": t.get("key", "C major"),
                  "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0, "min_p": 0.0}},
            "3": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["2", 0]}},
            "4": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": sec, "batch_size": 1}},
            "5": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
            "6": {"class_type": "KSampler", "inputs": {"model": ["5", 0], "seed": seed, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
                  "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0], "denoise": 1.0}},
            "7": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["6", 0], "vae": ["1", 2]}},
            "8": {"class_type": "SaveAudio", "inputs": {"audio": ["7", 0], "filename_prefix": "audio/mus"}}}


# ---------------------------------------------------------------- ComfyUI, only while tracks are being made
def _py():
    for p in (os.path.join(ROOT, "ComfyUI", ".venv", "Scripts", "python.exe"), os.path.join(ROOT, "ComfyUI", ".venv", "bin", "python"),
              os.path.join(ROOT, ".venv-comfy", "Scripts", "python.exe")):
        if os.path.exists(p):
            return p
    return None


def ready():
    """None when tracks can be made here, else what is missing."""
    if not _py():
        return "no ComfyUI environment (ComfyUI/.venv)"
    if not os.path.exists(os.path.join(ROOT, "ComfyUI", "models", "checkpoints", CKPT)):
        return "no ACE-Step checkpoint (ComfyUI/models/checkpoints/" + CKPT + ")"
    return None


def _url():
    return "http://127.0.0.1:%d" % int(conf()["port"])


def _req(p, d=None, timeout=30):
    r = urllib.request.Request(_url() + p, json.dumps(d).encode() if d is not None else None, {"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as f:
        return json.load(f)


def _kill(pid):
    from .stevebench import _kill_tree
    _kill_tree(pid)


def stop():
    """Nothing of the music stays on the GPU: stop the ComfyUI this module started (any process may call this)."""
    p = out("music", "comfy.json")
    s = jload(p, None) or {}
    if s.get("pid"):
        _kill(s["pid"])
        log("music: ComfyUI stopped")
    try:
        os.remove(p)
    except OSError:
        pass


def _start(wait_s=240):
    stop()                                                 # a leftover from a run that was cut off
    os.makedirs(out("music", "takes"), exist_ok=True)
    lf = open(out("music", "comfy.log"), "w", encoding="utf-8", errors="replace")
    pr = subprocess.Popen([_py(), "main.py", "--port", str(int(conf()["port"])), "--listen", "127.0.0.1", "--disable-auto-launch", "--output-directory", out("music", "takes")],
                          cwd=os.path.join(ROOT, "ComfyUI"), stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NOWIN)
    jsave(out("music", "comfy.json"), {"pid": pr.pid, "t": time.time()})
    t0 = time.time()
    while time.time() - t0 < wait_s:
        if pr.poll() is not None:
            raise RuntimeError("ComfyUI stopped while starting (out/music/comfy.log)")
        try:
            _req("/system_stats", timeout=3)
            log(f"music: ComfyUI up in {time.time() - t0:.0f} s")
            return pr
        except Exception:
            time.sleep(1.5)
    _kill(pr.pid)
    raise RuntimeError(f"ComfyUI did not answer in {wait_s} s (out/music/comfy.log)")


def _take(pr, t, k, tries):
    """One take of one track as out/music/takes/<id>_t<k>.flac. Returns seconds."""
    f = out("music", "takes", f"{t['id']}_t{k}.flac")
    if os.path.exists(f) and os.path.getsize(f) > 100000:
        return 0.0
    try:
        from . import thermal_lite
        thermal_lite.wait_cool()
    except Exception:
        pass
    t0 = time.time()
    seed = 1000 * k + sum(map(ord, t["id"])) + 7919 * tries
    try:
        r = _req("/prompt", {"prompt": graph(t, seed)})
    except urllib.error.HTTPError as e:
        raise RuntimeError("ComfyUI refused the job: " + e.read().decode("utf-8", "replace")[:600])
    while True:
        h = _req("/history/" + r["prompt_id"]).get(r["prompt_id"])
        if h:
            break
        if pr.poll() is not None:
            raise RuntimeError("ComfyUI stopped (out/music/comfy.log)")
        if time.time() - t0 > 600:
            raise RuntimeError("a take ran over 10 minutes")
        time.sleep(0.5)
    a = [x for o in h.get("outputs", {}).values() for x in o.get("audio", [])]
    if not a:
        raise RuntimeError("no audio: " + json.dumps(h.get("status"))[-500:])
    os.replace(os.path.join(out("music", "takes"), a[0].get("subfolder", ""), a[0]["filename"]), f)
    return time.time() - t0


def _pick(files):
    """The steadier take (tools/music_pick.py: gaps, tempo drift, clipping), by the Python that has librosa. First take when that is missing."""
    if len(files) < 2:
        return files[0], None
    py = os.path.join(ROOT, ".venv-voice2", "Scripts" if os.name == "nt" else "bin", "python.exe" if os.name == "nt" else "python")
    try:
        if os.path.exists(py):
            r = subprocess.run([py, os.path.join(ROOT, "tools", "music_pick.py"), *files], capture_output=True, text=True, timeout=300, creationflags=NOWIN)
            d = json.loads(r.stdout.strip().splitlines()[-1])
            return d["best"], d.get("scores")
    except Exception as e:
        log(f"music: could not compare takes ({str(e)[:100]}); keeping the first")
    return files[0], None


def _master(src, dst, vocal, lossless=False):
    """Trim the silence, fade the end, then -16 LUFS Ogg for the stream, or -14 LUFS 16-bit 44.1 kHz FLAC for release."""
    from .clips import ffmpeg
    trim = "silenceremove=start_periods=1:start_threshold=-45dB"
    loud = "loudnorm=I=-14:TP=-1.0:LRA=11" if lossless else "loudnorm=I=-16:TP=-1.5:LRA=11"
    af = f"{trim},areverse,{trim},afade=t=in:d={3.0 if vocal else 2.0},areverse,{loud},aresample=44100"
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst[:-4] + (".tmp.flac" if lossless else ".tmp.ogg")
    enc = ["-c:a", "flac", "-sample_fmt", "s16", "-ac", "2"] if lossless else ["-c:a", "libvorbis", "-q:a", "5"]
    r = subprocess.run([ffmpeg(), "-y", "-v", "error", "-i", src, "-af", af, *enc, tmp], capture_output=True, text=True, timeout=300, creationflags=NOWIN)
    if r.returncode != 0 or not os.path.exists(tmp) or os.path.getsize(tmp) < 50000:
        raise RuntimeError("ffmpeg: " + (r.stderr or "")[-300:])
    os.replace(tmp, dst)


def run(until=None, limit=None):
    """Make missing tracks until `until` (a started track is finished). Returns how many were written."""
    todo = pending()
    if not todo and not pending_masters():
        return 0
    miss = ready()
    if miss:
        log("music: " + miss + "; no new tracks")
        return 0
    c = conf(); takes = max(1, int(c["takes"])); n = 0; per = 60.0
    try:
        from . import qwen
        qwen.stop("the music needs the card")
    except Exception:
        pass
    pr = _start()
    try:
        for t in todo:
            if limit is not None and n >= limit:
                break
            if until is not None and time.time() + per > until:
                break
            st = _state(); me = st.get(t["id"]) or {}; tries = int(me.get("tries", 0))
            t0 = time.time()
            try:
                files = []
                for k in range(1, takes + 1):
                    _take(pr, t, k, tries)
                    files.append(out("music", "takes", f"{t['id']}_t{k}.flac"))
                best, scores = _pick(files)
                _master(best, ogg(t["id"]), bool(t.get("ch")))
                mok = False
                if c.get("masters", True):
                    try:
                        _master(best, master(t["id"]), bool(t.get("ch")), lossless=True); mok = True
                    except Exception as e:
                        log(f"music: {t['id']} no lossless copy: {str(e)[:120]}")
                per = max(per, time.time() - t0)
                st = _state(); st[t["id"]] = {"tries": tries + 1, "ok": True, "take": os.path.basename(best), "s": round(time.time() - t0, 1), "scores": scores, "t": round(time.time()), "master": mok}
                jsave(out("music", "state.json"), st)
                for f in files:
                    try:
                        os.remove(f)
                    except OSError:
                        pass
                n += 1
                log(f"music: {t['id']}" + (f" \"{t['title']}\"" if t.get("title") else "") + f" in {time.time() - t0:.0f} s ({len(pending())} to go)")
            except Exception as e:
                st = _state(); st[t["id"]] = {"tries": tries + 1, "ok": False, "err": str(e)[:300], "t": round(time.time())}
                jsave(out("music", "state.json"), st)
                log(f"music: {t['id']} failed: {str(e)[:200]}")
                if pr.poll() is not None:
                    break
        m = 0                                              # lossless copies of tracks made before those were kept: the same take again, from its seed
        for t in pending_masters():
            if pr.poll() is not None or (limit is not None and n + m >= limit) or (until is not None and time.time() + 40 > until):
                break
            st = _state(); me = st.get(t["id"]) or {}
            try:
                k = int(str(me.get("take", "")).rsplit("_t", 1)[1].split(".")[0])
                _take(pr, t, k, max(0, int(me.get("tries", 1)) - 1))
                f = out("music", "takes", f"{t['id']}_t{k}.flac")
                _master(f, master(t["id"]), bool(t.get("ch")), lossless=True)
                os.remove(f)
                me["master"] = True; m += 1
            except Exception as e:
                log(f"music: {t['id']} lossless copy failed: {str(e)[:160]}")
            me["mtries"] = int(me.get("mtries", 0)) + 1
            st = _state(); st[t["id"]] = dict(st.get(t["id"]) or {}, **me); jsave(out("music", "state.json"), st)
        if m:
            log(f"music: {m} lossless copies made ({len(pending_masters())} to go)")
        n += m
    finally:
        stop()
        shutil.rmtree(out("music", "takes", "audio"), ignore_errors=True)
    return n


# ---------------------------------------------------------------- what the page needs
def radio():
    """{file name: {t: title, a: band}} for the radio songs that exist, and the station's name."""
    b = book()
    return {"station": b.get("station") or "", "songs": {t["id"] + ".ogg": {"t": t.get("title", ""), "a": t.get("artist", "")}
                                                         for t in b["tracks"] if t.get("scene") == "radio" and os.path.exists(ogg(t["id"]))}}


def dj_line(fn, n=0):
    """What the station says before a song: one of its idents, then the song."""
    b = book()
    t = next((x for x in b["tracks"] if x["id"] + ".ogg" == fn and x.get("scene") == "radio"), None)
    if not t:
        return None
    ids = b.get("idents") or [""]
    return (ids[int(n) % len(ids)] + " " + t["title"] + ", by " + t["artist"] + ".").strip()


def status():
    b = book(); st = _state()
    have = [t["id"] for t in b["tracks"] if os.path.exists(ogg(t["id"]))]
    return {"book": len(b["tracks"]), "have": len(have), "masters": sum(1 for t in b["tracks"] if os.path.exists(master(t["id"]))), "pending": len(pending()), "failed": sorted(k for k, v in st.items() if not v.get("ok")), "ready": ready()}
