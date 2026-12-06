"""Stage: clips. 6 second motion clip per item for the top N: slow push-in and drift, a full-color screen panel with the name and
the concept scrolling across it, and the rank badge. No depth model, so no warping artifacts. Also builds the two countdown movies."""
import math, os, shutil, subprocess, time
from multiprocessing import Pool
from PIL import Image, ImageDraw, ImageFont
from .util import cfg, log, out, data, jload, jsave, event
from . import build

RED = (217, 58, 34)
OVERLAY = "rgb1"            # bump to re-render every clip when the overlay design changes
# header colors for the full-color screen panel, picked per item
HUES = [((0, 122, 255), (88, 86, 214)), ((255, 45, 85), (255, 149, 0)), ((52, 199, 89), (0, 199, 190)),
        ((175, 82, 222), (255, 45, 85)), ((255, 159, 10), (255, 214, 10)), ((10, 132, 255), (100, 210, 255))]


def ffmpeg():
    f = shutil.which("ffmpeg")
    if f:
        return f
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise RuntimeError("ffmpeg not found (install it, or pip install imageio-ffmpeg)")


def font(name, size):
    p = data("fonts", name)
    return ImageFont.truetype(p, size) if os.path.exists(p) else ImageFont.load_default()


def clean(s):
    return "".join(c if c.isalnum() or c in " %/.+-:#" else " " for c in s.upper())


def rounded(size, r, fill):
    m = Image.new("L", size, 0); ImageDraw.Draw(m).rounded_rectangle([0, 0, size[0] - 1, size[1] - 1], r, fill=255)
    im = Image.new("RGB", size, fill); return im, m


def screen_parts(it, S):
    """A full-color screen panel: bezel, glossy dark glass, a colored header with rank and name, and a ticker strip."""
    W, H = int(S * .9), int(S * .2); bz = max(3, S // 120); r = max(6, S // 40)
    fh, fb = font("Archivo_wght_800_.ttf", int(H * .27)), font("Archivo_wght_500_.ttf", int(H * .26))
    c1, c2 = HUES[it["id"] % len(HUES)]
    panel, mask = rounded((W, H), r, (14, 14, 16))
    glass, gm = rounded((W - 2 * bz, H - 2 * bz), r - bz // 2, (10, 14, 30))
    g = ImageDraw.Draw(glass); hh = int((H - 2 * bz) * .46)
    for x in range(glass.width):                                     # header gradient
        t = x / max(1, glass.width - 1)
        g.line([(x, 0), (x, hh)], fill=tuple(int(c1[k] + (c2[k] - c1[k]) * t) for k in range(3)))
    name = it["name"]; title = f"#{it['rank']}  {name}"
    while fh.getlength(title) > glass.width - 24 and len(name) > 4:
        name = name[:-2]; title = f"#{it['rank']}  {name.rstrip()}..."
    g.text((12, hh / 2), title, font=fh, fill=(255, 255, 255), anchor="lm")
    panel.paste(glass, (bz, bz), gm)
    msg = " ".join(str(it["concept"]).split()) + "      "
    tw = int(fb.getlength(msg)) + 1; th = H - 2 * bz - hh - max(4, H // 16) - 4
    strip = Image.new("RGB", (tw * 2, th), (10, 14, 30)); sd = ImageDraw.Draw(strip)
    for k in (0, tw):
        sd.text((k, th / 2), msg, font=fb, fill=(120, 220, 255), anchor="lm")
    geo = dict(x=bz + 12, y=bz + hh + 2, w=glass.width - 24, th=th, tw=tw, bar_y=H - bz - max(4, H // 16) - 2, bar_h=max(3, H // 22),
               c1=c1, c2=c2, bz=bz)
    return panel, mask, strip, geo


def screen_frame(parts, t):
    panel, mask, strip, g = parts
    im = panel.copy()
    off = int(t * g["tw"] * 1.15) % g["tw"]
    im.paste(strip.crop((off, 0, off + g["w"], g["th"])), (g["x"], g["y"]))
    d = ImageDraw.Draw(im); x0 = g["x"]; x1 = g["x"] + g["w"]
    d.rounded_rectangle([x0, g["bar_y"], x1, g["bar_y"] + g["bar_h"]], g["bar_h"] // 2, fill=(40, 46, 70))
    d.rounded_rectangle([x0, g["bar_y"], x0 + max(g["bar_h"], int((x1 - x0) * t)), g["bar_y"] + g["bar_h"]], g["bar_h"] // 2, fill=g["c2"])
    return im, mask


def encoder(path, w, h, fps, crf=27):
    return subprocess.Popen([ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "-",
                             "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-g", str(fps * 6),
                             "-movflags", "+faststart", path], stdin=subprocess.PIPE)


def render(job):
    it, src, dst, S, secs = job
    fps = 24; n = secs * fps
    base = Image.open(src).convert("RGB")
    W0 = base.width
    p = encoder(dst + ".part.mp4", S, S, fps)
    parts = screen_parts(it, S)
    bf = font("Archivo_wght_800_.ttf", int(S / 22))
    badge = Image.new("RGB", (int(S * .146), int(S * .071)), RED)
    ImageDraw.Draw(badge).text((badge.width / 2, badge.height / 2), f"#{it['rank']}", font=bf, fill=(255, 255, 255), anchor="mm")
    ph = (it["id"] % 7) / 7 * 2 * math.pi
    for fr in range(n):
        t = fr / n
        z = 1.04 + 0.08 * (0.5 - 0.5 * math.cos(math.pi * t))           # ease-in push
        cx = W0 / 2 + math.sin(2 * math.pi * t + ph) * W0 * 0.02
        cy = W0 / 2 + math.cos(2 * math.pi * t + ph) * W0 * 0.012
        half = W0 / (2 * z)
        im = base.transform((S, S), Image.EXTENT, (cx - half, cy - half, cx + half, cy + half), Image.BICUBIC)
        pan, pm = screen_frame(parts, t)
        im.paste(pan, ((S - pan.width) // 2, S - pan.height - int(S * .025)), pm)
        im.paste(badge, (int(S * .025), int(S * .025)))
        p.stdin.write(im.tobytes())
    p.stdin.close()
    rc = p.wait()
    if rc != 0:
        try:
            os.remove(dst + ".part.mp4")
        except OSError:
            pass
        raise RuntimeError(f"ffmpeg failed (rc={rc}) for item {it['id']}")
    os.replace(dst + ".part.mp4", dst)
    return it["id"]


def run(limit=None, until=None, only=None):
    cc = cfg()["clips"]
    if not cc["enabled"]:
        log("clips: disabled"); return 0
    items = sorted(build.items(), key=lambda x: x["rank"])[: int(cc["top_n"])]
    st = jload(out("clips.json"), {}) or {}
    jobs = []
    for it in items:
        src = out("img", f"{it['id']}.webp"); dst = out("clips", f"{it['id']}.mp4")
        if not os.path.exists(src):
            continue
        if os.path.exists(dst) and st.get(str(it["id"])) == [it["rank"], os.path.getmtime(src), OVERLAY]:
            continue
        jobs.append((it, src, dst, int(cc["size"]), int(cc["seconds"])))
    if only is not None:                                   # one clip for the live build (showcase.py), no movies
        jobs = [j for j in jobs if int(j[0]["id"]) == int(only)]
        for j in jobs:
            event("stage", s="clips", todo=1)
            render(j); st[str(only)] = [j[0]["rank"], os.path.getmtime(j[1]), OVERLAY]; jsave(out("clips.json"), st)
            event("clip", id=j[0]["id"], rank=j[0]["rank"], name=j[0]["name"], n=1, of=1)
        return len(jobs)
    if limit:
        jobs = jobs[:limit]
    log(f"clips: {len(jobs)} to render (top {cc['top_n']})")
    if not jobs:
        need_movies = any(not os.path.exists(out("site", "movie", f"{nm}.mp4")) for nm in ("top100", "next100"))
        if need_movies and (not until or time.time() <= until):
            movies()
        return 0
    event("stage", s="clips", todo=len(jobs))
    by_id = {j[0]["id"]: j[0] for j in jobs}
    w = int(cc.get("workers") or 0) or max(1, (os.cpu_count() or 4) - 2)
    done = 0
    with Pool(w) as pool:
        for i in pool.imap_unordered(render, jobs):
            it = by_id[i]
            st[str(i)] = [it["rank"], os.path.getmtime(out("img", f"{i}.webp")), OVERLAY]
            done += 1
            event("clip", id=i, rank=it["rank"], name=it["name"], n=done, of=len(jobs))
            if done % 50 == 0:
                jsave(out("clips.json"), st); log(f"  clips {done}/{len(jobs)}")
            if until and time.time() > until:
                pool.terminate(); break                    # rotation: this slice is over
    jsave(out("clips.json"), st)
    if (done > 0 or any(not os.path.exists(out("site", "movie", f"{nm}.mp4")) for nm in ("top100", "next100"))) and (not until or time.time() <= until):
        movies()
    return done


def movies():
    """Countdown movies from the clips: #100 to #1 and #200 to #101, 3 seconds each."""
    items = sorted(build.items(), key=lambda x: x["rank"])
    os.makedirs(out("site", "movie"), exist_ok=True)
    for name, lo, hi in (("top100", 1, 100), ("next100", 101, 200)):
        seq = [it for it in items if lo <= it["rank"] <= hi and os.path.exists(out("clips", f"{it['id']}.mp4"))][::-1]
        if len(seq) < 5:
            continue
        lst = out("clips", f"_{name}.txt")
        with open(lst, "w", encoding="utf-8") as f:
            for it in seq:
                f.write(f"file '{os.path.abspath(out('clips', str(it['id']) + '.mp4')).replace(chr(92), '/')}'\noutpoint 3\n")
        dst = out("site", "movie", f"{name}.mp4")
        tmp = dst + ".part.mp4"
        subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-preset", "veryfast",
                        "-crf", "28", "-pix_fmt", "yuv420p", "-movflags", "+faststart", tmp], check=True)
        os.replace(tmp, dst)
        log(f"clips: movie {name} ({len(seq)} items)")
