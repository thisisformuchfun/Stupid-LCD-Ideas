"""Character sheets for the arena fighters (LCDs On Everything live view, Meatbag Labs).

Each fighter is drawn once as a sheet: the same character four times in a row (stance, attack, victory, hit), so the
poses match. The 4090 draws the sheets between render batches with the model it already has loaded (images.side_jobs),
and cut() splits each sheet into four transparent sprites at one shared scale, feet on the same line.

  queue(slugs)   write the sheet jobs (out/side/queue/sheet_<slug>_<n>.json)
  process()      cut every finished sheet into out/judges/<slug>_<pose>.webp (old art goes to out/judges/old/)
"""
import json, os, shutil, time
from .util import out, log, stable_int

ORDER = ["stance", "attack", "cheer", "hurt"]
W, H = 1536, 640
CANVAS = 512
VERSION = 1


def prompt(j):
    slug, name, title, color, look = j[:5]
    return ("A character sheet for a 2D arcade fighting game: one single character drawn exactly four times side by side in one row, "
            "exactly four separate full figures, never three, "
            "evenly spaced with wide empty white gaps between the four figures, each figure full body from the top of the head "
            "to the feet, all four the same size and fully inside the picture. "
            f"The character is {look}. "
            "From left to right: 1. ready fighting stance with fists raised, facing right. "
            "2. attacking: lunging far to the right and throwing a huge punch with the arm fully extended, fierce yell. "
            "3. victory pose with both arms raised high in triumph, big grin. "
            "4. knocked back by a hit: leaning far backward off balance, arms flung out, mouth open yelling in pain, sweat drops. "
            "Exactly the same face, hair, outfit, colors and proportions in all four. "
            "Polished modern 2D fighting game character art, bold thick dark outlines, cel shading, vivid saturated colors. "
            "Plain flat pure white background, no floor, no ground shadow, no text, no letters, no numbers, no frames, no borders.")


def queue(slugs=None, attempt=1):
    from .judges import ROSTER
    q = out("side", "queue"); os.makedirs(q, exist_ok=True); n = 0
    for j in ROSTER:
        if slugs and j[0] not in slugs:
            continue
        name = f"sheet_{j[0]}_{attempt}"
        p = os.path.join(q, name + ".json")
        if os.path.exists(p):
            continue
        json.dump({"prompt": prompt(j), "w": W, "h": H, "seed": stable_int(j[0], 10 ** 6) + attempt * 7919, "slug": j[0]},
                  open(p, "w", encoding="utf-8"))
        n += 1
    return n


def _mask(im):
    """Foreground = everything not connected to the white border through near-white pixels."""
    import numpy as np
    from PIL import Image, ImageDraw
    a = np.asarray(im.convert("RGB")).astype(np.int16)
    mn, mx = a.min(axis=2), a.max(axis=2)
    white = (mn > 172) & (mx - mn < 24)          # white paper plus the soft gray ground shadows the model likes to add
    m = Image.fromarray(np.where(white, 255, 0).astype(np.uint8), "L")
    pad = Image.new("L", (m.width + 2, m.height + 2), 255); pad.paste(m, (1, 1))
    ImageDraw.floodfill(pad, (0, 0), 128, thresh=0)
    bg = np.asarray(pad)[1:-1, 1:-1] == 128
    return ~bg


def _label(fg, f=2):
    """Connected shapes of the mask (8-neighbor), found on a half-size copy so it stays fast in plain Python."""
    import numpy as np
    from collections import deque
    h, w = fg.shape; hh, ww = h // f, w // f
    sm = fg[:hh * f, :ww * f].reshape(hh, f, ww, f).any(axis=(1, 3)).tolist()
    L = [[0] * ww for _ in range(hh)]; n = 0
    for y in range(hh):
        row, Ly = sm[y], L[y]
        for x in range(ww):
            if row[x] and not Ly[x]:
                n += 1; Ly[x] = n; dq = deque([(y, x)])
                while dq:
                    cy, cx = dq.popleft()
                    for ny in (cy - 1, cy, cy + 1):
                        if 0 <= ny < hh:
                            r, Lr = sm[ny], L[ny]
                            for nx in (cx - 1, cx, cx + 1):
                                if 0 <= nx < ww and r[nx] and not Lr[nx]:
                                    Lr[nx] = n; dq.append((ny, nx))
    lab = np.zeros((h, w), np.int32)
    lab[:hh * f, :ww * f] = np.kron(np.array(L, np.int32), np.ones((f, f), np.int32))
    lab[~fg] = 0
    return lab, n


def _figures(fg):
    """Four masks, left to right: the four biggest shapes are the figures; loose bits (motion lines, a thrown prop,
    juggled letters) join the nearest one; two figures that touch are split at their thinnest column."""
    import numpy as np
    lab, n = _label(fg)
    if n == 0:
        return None, "empty sheet"
    area = np.bincount(lab.ravel(), minlength=n + 1); area[0] = 0
    parts = []
    for k in range(1, n + 1):
        if area[k] < 40:
            continue
        xs = np.where((lab == k).any(axis=0))[0]
        parts.append({"m": lab == k, "a": int(area[k]), "x0": int(xs[0]), "x1": int(xs[-1]) + 1})
    parts.sort(key=lambda p: -p["a"])
    if not parts:
        return None, "only specks"
    big = parts[0]["a"]
    cores = [p for p in parts if p["a"] >= 0.3 * big][:4]
    rest = parts[len(cores):]                          # parts is sorted by size, so the cores are its head
    while len(cores) < 4:
        c = max(cores, key=lambda p: p["x1"] - p["x0"])
        col = c["m"].sum(axis=0); a, b = c["x0"], c["x1"]; w = b - a
        if w < 40:
            return None, f"{len(cores)} figures, not 4"
        lo, hi = a + int(w * 0.3), a + int(w * 0.7)
        x = lo + int(np.argmin(col[lo:hi]))
        nz = col[a:b][col[a:b] > 0]
        if not len(nz) or col[x] > 0.25 * np.median(nz):
            return None, "figures overlap"
        left = c["m"].copy(); left[:, x + 1:] = False
        right = c["m"].copy(); right[:, :x + 1] = False
        lxs = np.where(left.any(axis=0))[0]; rxs = np.where(right.any(axis=0))[0]
        if not len(lxs) or not len(rxs):
            return None, "empty split"
        cores = [p for p in cores if p is not c]
        cores += [{"m": left, "a": int(left.sum()), "x0": int(lxs[0]), "x1": int(lxs[-1]) + 1},
                  {"m": right, "a": int(right.sum()), "x0": int(rxs[0]), "x1": int(rxs[-1]) + 1}]
    cores.sort(key=lambda p: p["x0"] + p["x1"])
    for p in rest:
        cx = (p["x0"] + p["x1"]) / 2
        tgt = min(cores, key=lambda c: 0 if c["x0"] <= cx <= c["x1"] else min(abs(cx - c["x0"]), abs(cx - c["x1"])))
        tgt["m"] = tgt["m"] | p["m"]
    return [c["m"] for c in cores], "ok"


def cut(path):
    """Sheet -> four RGBA sprites (or None and a reason)."""
    import numpy as np
    from PIL import Image, ImageFilter
    im = Image.open(path).convert("RGB")
    fg = _mask(im)
    if fg.mean() < 0.03:
        return None, "empty sheet"
    if fg[:, :3].mean() > 0.05 or fg[:, -3:].mean() > 0.05 or fg[:3, :].mean() > 0.05 or fg[-3:, :].mean() > 0.05:
        return None, "figures touch the edge (background not plain or cropped)"
    masks, why = _figures(fg)
    if masks is None:
        return None, why
    boxes = []
    for m in masks:
        ys = np.where(m.any(axis=1))[0]; xs = np.where(m.any(axis=0))[0]
        if not len(ys) or not len(xs):
            return None, "empty figure"
        boxes.append((int(xs[0]), int(ys[0]), int(xs[-1]) + 1, int(ys[-1]) + 1))
    hs = [b[3] - b[1] for b in boxes]
    if min(hs) < 0.45 * max(hs):
        return None, "figure sizes too different"
    s = min((CANVAS - 16) / max(hs), (CANVAS - 8) / max(b[2] - b[0] for b in boxes))
    sprites = []
    for m, (a, top, b, bot) in zip(masks, boxes):
        alpha = Image.fromarray((m * 255).astype(np.uint8), "L").filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
        rgba = im.copy(); rgba.putalpha(alpha)
        piece = rgba.crop((a, top, b, bot))
        piece = piece.resize((max(1, round(piece.width * s)), max(1, round(piece.height * s))), Image.LANCZOS)
        cv = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
        cv.alpha_composite(piece, ((CANVAS - piece.width) // 2, CANVAS - 8 - piece.height))
        sprites.append(cv)
    return sprites, "ok"


def _jd():
    p = out("judges"); os.makedirs(p, exist_ok=True); return p


def status():
    try:
        with open(os.path.join(_jd(), "sheets.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def process(retry=True, max_attempts=6):
    """Cut every finished sheet that has not been used yet. A sheet that does not cut cleanly is queued again with
    a new seed (up to max_attempts). Returns the slugs updated."""
    from .judges import ROSTER
    dd = out("side", "done")
    if not os.path.isdir(dd):
        return []
    st = status(); done = []
    for j in ROSTER:
        slug = j[0]; cur = st.get(slug, {})
        for n in range(1, max_attempts + 1):
            name = f"sheet_{slug}_{n}"; src = os.path.join(dd, name + ".png")
            if not os.path.exists(src) or name in cur.get("tried", []):
                continue
            try:
                sprites, why = cut(src)
            except Exception as e:
                sprites, why = None, f"error: {str(e)[:120]}"
            cur.setdefault("tried", []).append(name)
            if sprites is None:
                log(f"sheets: {name} rejected ({why})")
                cur["last"] = why
                if retry and n < max_attempts:
                    queue([slug], n + 1)
            else:
                old = os.path.join(_jd(), "old"); os.makedirs(old, exist_ok=True)
                for pose, sp in zip(ORDER, sprites):
                    dst = os.path.join(_jd(), f"{slug}_{pose}.webp")
                    if os.path.exists(dst) and not os.path.exists(os.path.join(old, f"{slug}_{pose}.webp")):
                        shutil.copy2(dst, os.path.join(old, f"{slug}_{pose}.webp"))
                    tmp = dst + ".tmp.webp"; sp.save(tmp, "WEBP", quality=90, method=4); os.replace(tmp, dst)
                cur.update({"sheet": name, "t": time.time(), "v": VERSION, "last": "ok"})
                done.append(slug); log(f"sheets: {slug} updated from {name}")
            st[slug] = cur
            tmp = os.path.join(_jd(), "sheets.json.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(st, f)
            os.replace(tmp, os.path.join(_jd(), "sheets.json"))
    return done
