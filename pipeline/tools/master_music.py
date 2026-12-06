"""Picks the better take of each track, trims, sets the loudness, writes <out dir>/<name>.ogg.
python tools/master_music.py <takes dir> data/music   (needs numpy, librosa and ffmpeg; .venv-voice2 has them)"""
import sys, os, glob, re, subprocess, json
import numpy as np, librosa
A, B = sys.argv[1:3]; os.makedirs(B, exist_ok=True)
def look(f):
    y, sr = librosa.load(f, sr=22050, mono=True); y = librosa.effects.trim(y, top_db=45)[0]; n = len(y) / sr
    r = librosa.feature.rms(y=y, hop_length=2205)[0]; db = 20 * np.log10(r + 1e-6); md = np.median(db)
    gap = float((db < md - 22).mean()); on = librosa.onset.onset_strength(y=y, sr=sr); t, bt = librosa.beat.beat_track(onset_envelope=on, sr=sr)
    iv = np.diff(bt) if len(bt) > 4 else np.array([1, 5]); steady = float(np.std(iv) / np.mean(iv)); flat = float(np.median(librosa.feature.spectral_flatness(y=y)))
    clip = float((np.abs(y) > .995).mean()); half = abs(float(np.mean(db[:len(db) // 2]) - np.mean(db[len(db) // 2:])))
    return dict(s=round(n, 1), gap=round(gap, 3), steady=round(steady, 3), flat=round(flat, 4), clip=round(clip, 5), half=round(half, 1), bpm=round(float(np.atleast_1d(t)[0])), db=round(float(md), 1))
best = {}
for f in sorted(glob.glob(A + "/*_t*.flac")):
    n, k = re.match(r"(.+)_t(\d)$", os.path.splitext(os.path.basename(f))[0]).groups(); d = look(f); d["bad"] = round(d["gap"] * 4 + d["steady"] + d["half"] / 12 + d["clip"] * 50 + d["flat"] * 4, 3); print(n, k, d, flush=True)
    if n not in best or d["bad"] < best[n][0]: best[n] = (d["bad"], f)
for n, (_, f) in best.items():
    fan = n.startswith("fanfare"); dur = 7.5 if fan else None
    af = "silenceremove=start_periods=1:start_threshold=-45dB,areverse,silenceremove=start_periods=1:start_threshold=-45dB,areverse," + ("" if not fan else "atrim=0:7.5,afade=t=out:st=6:d=1.5,") + "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", f, "-af", af, "-c:a", "libvorbis", "-q:a", "5", f"{B}/{n}.ogg"], check=True); print("wrote", n, os.path.basename(f), os.path.getsize(f"{B}/{n}.ogg") // 1024, "KB")
