"""Which take of a track is steadier. python tools/music_pick.py a.flac b.flac ...  -> one JSON line {"best": path, "scores": {...}}
Lower is better: silent gaps, tempo drift, a loud half and a quiet half, clipping, noise. Needs numpy and librosa (.venv-voice2)."""
import json, os, sys
import numpy as np, librosa


def look(f):
    y, sr = librosa.load(f, sr=22050, mono=True); y = librosa.effects.trim(y, top_db=45)[0]; n = len(y) / sr
    r = librosa.feature.rms(y=y, hop_length=2205)[0]; db = 20 * np.log10(r + 1e-6); md = np.median(db)
    gap = float((db < md - 22).mean()); on = librosa.onset.onset_strength(y=y, sr=sr); t, bt = librosa.beat.beat_track(onset_envelope=on, sr=sr)
    iv = np.diff(bt) if len(bt) > 4 else np.array([1, 5]); steady = float(np.std(iv) / np.mean(iv)); flat = float(np.median(librosa.feature.spectral_flatness(y=y)))
    clip = float((np.abs(y) > .995).mean()); half = abs(float(np.mean(db[:len(db) // 2]) - np.mean(db[len(db) // 2:])))
    short = 1.0 if n < 45 else 0.0
    return round(gap * 4 + steady + half / 12 + clip * 50 + flat * 4 + short * 5, 3)


sc = {}
for f in sys.argv[1:]:
    try:
        sc[f] = look(f)
    except Exception as e:
        sc[f] = 99.0
best = min(sc, key=sc.get)
print(json.dumps({"best": best, "scores": {os.path.basename(k): v for k, v in sc.items()}}))
