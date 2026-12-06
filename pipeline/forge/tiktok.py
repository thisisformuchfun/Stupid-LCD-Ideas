"""TikTok vertical short factory + engagement data-mining loop (LCDs On Everything, Meatbag Labs).

Turns the 10,000-item catalog, VLM roasts, 3D renders, and CAD design reviews into high-retention 9:16 (1080x1920)
TikTok videos tagged with structured experiment metadata, publishes via the official TikTok Content Posting API v2
(or exports a clean local queue for Drafts/Studio), ingests real engagement metrics (Display API v2 or TikTok Studio
CSV exports), and runs empirical-Bayes / Thompson-sampling lift analysis to learn which formats, hooks, categories,
and price points go viral.

CLI (via run.py tiktok):
  python run.py tiktok next [--limit 6]                     pick next explore/exploit batch (80% exploit / 20% explore)
  python run.py tiktok render [--limit 3] [--format auto]   render 1080x1920 9:16 MP4s + Kokoro VO + captions into out/tiktok/queue/
  python run.py tiktok post [--mode draft|direct] [--limit 1] upload queued videos via official TikTok Content Posting API v2
  python run.py tiktok ingest [--csv path]                  sync metrics from TikTok Display API v2 and/or out/tiktok/analytics/*.csv
  python run.py tiktok analyze                              mine likes/shares/comments/watch-time -> insights.json, boosts.json, report.md
  python run.py tiktok status                               show queue, posted count, top-performing formats/categories
"""
import csv, hashlib, json, math, os, random, re, shutil, subprocess, sys, tempfile, time, urllib.request, urllib.error
from PIL import Image, ImageDraw, ImageFont
from .util import cfg, log, out, data, jload, jsave, ROOT
from . import build, clips as clipmod, show, voice

W, H = 1080, 1920
FORMATS = ("roast", "vs_cad", "shame", "plunger")
HOOKS = {
    "roast": [
        ("price_shock", "WOULD YOU PAY ${retail:.0f} FOR THIS?"),
        ("would_you_buy", "DUMB OBJECT + COLOR LCD"),
        ("screen_text", "WAIT FOR WHAT THE SCREEN SAYS"),
    ],
    "vs_cad": [
        ("cad_fail", "AI TRIED TO CAD THIS OBJECT..."),
        ("cad_review", "RENDER vs 3D MESH vs AI CAD"),
    ],
    "shame": [
        ("judge_reject", "THE AI JUDGE DESTROYED THIS"),
        ("hall_of_shame", "REJECTED BY THE LCD BENCH"),
    ],
    "plunger": [
        ("plunger_rank", "BEATS THE SMART PLUNGER?"),
        ("kickstarter", "SHOULD WE BUILD THIS FOR REAL?"),
    ],
}
NOWIN = (0x08000000 | 0x00004000) if os.name == "nt" else 0


def conf():
    c = dict(cfg().get("tiktok") or {})
    c.setdefault("site_url", "github.com/thisisformuchfun/Stupid-LCD-Ideas")
    c.setdefault("handle", "@meatbaglabs")
    c.setdefault("explore_rate", 0.20)
    c.setdefault("daily_target", 4)
    c.setdefault("hashtags", ["#lcdsoneverything", "#hardware", "#3dprinting", "#cad", "#tech", "#engineering", "#meatbaglabs"])
    return c


def tdir(*parts):
    p = out("tiktok", *parts)
    os.makedirs(os.path.dirname(p) if os.path.splitext(p)[1] else p, exist_ok=True)
    return p


def _font(px, bold=True):
    fn = "Archivo_wght_800_.ttf" if bold else "Archivo_wght_500_.ttf"
    p = data("fonts", fn)
    try:
        if os.path.exists(p):
            return ImageFont.truetype(p, px)
    except Exception:
        pass
    try:
        return ImageFont.load_default(size=px)
    except Exception:
        return ImageFont.load_default()


def _wrap(draw, text, font, max_w, max_lines=3):
    words = str(text or "").split()
    lines, cur = [], ""
    for w in words:
        cand = (cur + " " + w).strip()
        if draw.textlength(cand, font=font) <= max_w:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) >= max_lines - 1:
                # append remaining words to last line with ellipsis if overflowing
                continue
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def _price_tier(retail):
    r = float(retail or 0)
    if r < 20:
        return "under_20"
    if r < 40:
        return "20_to_40"
    if r < 75:
        return "40_to_75"
    return "75_plus"


def _slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s or "item").lower()).strip("-")[:36] or "item"


def _posts_state():
    return jload(tdir("posts.json"), {"posts": []}) or {"posts": []}


def _save_posts(st):
    jsave(tdir("posts.json"), st)


def _insights():
    return jload(tdir("insights.json"), {}) or {}


def _posted_ids():
    st = _posts_state()
    ids = set()
    for p in st.get("posts") or []:
        if p.get("item_id") is not None:
            ids.add(int(p["item_id"]))
    qdir = tdir("queue")
    if os.path.isdir(qdir):
        for fn in os.listdir(qdir):
            mp = os.path.join(qdir, fn, "meta.json")
            if os.path.exists(mp):
                m = jload(mp, {}) or {}
                if m.get("item_id") is not None:
                    ids.add(int(m["item_id"]))
    return ids


# ---------------- Kokoro TTS one-shot synthesis (CPU, reuses .venv-voice + models/kokoro) ----------------
def synth_voice(role, text, dst_wav):
    """Synthesize a voiceover WAV using the installed Kokoro environment, returning duration in seconds (or 0)."""
    text = show.speak(text)
    py = voice.venv_py()
    md = voice.model_dir()
    onnx_p = os.path.join(md, "kokoro-v1.0.onnx")
    voices_p = os.path.join(md, "voices-v1.0.bin")
    if not py or not os.path.exists(py) or not os.path.exists(onnx_p) or not os.path.exists(voices_p):
        return 0.0
    c = voice.cast(role)
    req = json.dumps(dict(c, id=1, text=text, out=dst_wav)) + "\n"
    worker = os.path.join(ROOT, "forge", "voice_worker.py")
    try:
        p = subprocess.Popen([py, worker, onnx_p, voices_p, "4"],
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             text=True, encoding="utf-8", creationflags=NOWIN)
        try:
            ready_line = p.stdout.readline()
            if not ready_line:
                return 0.0
            p.stdin.write(req); p.stdin.flush()
            res_line = p.stdout.readline()
            try:
                p.stdin.close()
            except Exception:
                pass
            p.wait(timeout=10)
            res = json.loads(res_line) if res_line else {}
            if res.get("ok") and os.path.exists(dst_wav):
                return float(res.get("dur") or res.get("sec") or 0.0)
        finally:
            if p.poll() is None:
                p.kill()
    except Exception as e:
        log(f"tiktok: voice synthesis skipped ({str(e)[:120]})")
    return 0.0


# ---------------- script & experiment arm selection (80/20 Explore / Exploit) ----------------
def _arm_score(ins, dim, val, default=1.0):
    tbl = (ins.get("dimensions") or {}).get(dim) or {}
    row = tbl.get(str(val))
    if not row:
        return default
    # Thompson-like jitter around empirical-Bayes shrunk lift so ties keep exploring
    mean = float(row.get("lift", 1.0))
    n = max(1, int(row.get("n", 0)))
    sigma = 0.25 / math.sqrt(n)
    return max(0.2, random.gauss(mean, sigma))


def pick_next(limit=6, fmt_override="auto"):
    """Select the next batch of unposted items + (format, hook) experiment arms using 80% exploit / 20% explore."""
    items = build.items()
    if not items:
        return []
    posted = _posted_ids()
    imgs = jload(out("images.json"), {}) or {}
    rv = jload(out("review.json"), {}) or {}
    cad = jload(out("cad.json"), {}) or {}
    ins = _insights()
    exp_rate = float(conf().get("explore_rate", 0.20))
    plunger = next((it for it in items if it["name"].lower() == "toilet plunger"), None)
    p_rank = plunger["rank"] if plunger else 100

    # Pool of items that actually have high-res final renders (or review sheets / rejected attempts)
    eligible = [it for it in items if it["id"] not in posted and os.path.exists(out("img", f"{it['id']}.webp"))]
    if not eligible:
        return []

    chosen = []
    used = set()
    for slot in range(int(limit)):
        explore = (not ins.get("n_posts")) or (random.random() < exp_rate)
        if fmt_override and fmt_override != "auto" and fmt_override in FORMATS:
            fmt = fmt_override
        elif explore:
            fmt = FORMATS[slot % len(FORMATS)] if not ins.get("n_posts") else random.choice(FORMATS)
        else:
            fmt = max(FORMATS, key=lambda f: _arm_score(ins, "format", f))

        # Filter candidates that have the required asset for this format
        if fmt == "vs_cad":
            pool = [it for it in eligible if it["id"] not in used and os.path.exists(out("review", f"{it['id']}.webp")) and cad.get(str(it["id"]), {}).get("ok")]
        elif fmt == "shame":
            pool = []
            for it in eligible:
                if it["id"] in used:
                    continue
                e = imgs.get(str(it["id"])) or {}
                bad = [a for a in (e.get("att") or []) if a.get("qa") and not a.get("pass") and os.path.exists(out("img", "att", a.get("file", "")))]
                if bad:
                    pool.append(it)
        else:
            pool = [it for it in eligible if it["id"] not in used]

        if not pool:
            fmt = "roast"
            pool = [it for it in eligible if it["id"] not in used]
        if not pool:
            break

        if explore:
            # Explore: sample from top 800 viral/ranked or crazy list
            sub = sorted(pool, key=lambda it: (-(it.get("viral") or 0), it["rank"]))[:250]
            it = random.choice(sub)
        else:
            # Exploit: score candidates by prior viral score * learned category/batch/price lifts
            def _score(it):
                base = (float(it.get("viral") or 50) / 100.0) * 0.6 + (float(it.get("score") or 50) / 100.0) * 0.4
                lift = (_arm_score(ins, "cat", it.get("cat")) *
                        _arm_score(ins, "batch", it.get("batch")) *
                        _arm_score(ins, "price_tier", _price_tier(it.get("retail"))))
                if fmt == "vs_cad":
                    r = rv.get(str(it["id"])) or {}
                    if r.get("missing"):
                        lift *= 1.35                      # real vision roast commentary is TikTok gold
                return base * lift
            top_k = sorted(pool, key=_score, reverse=True)[:15]
            it = random.choice(top_k[:5])

        used.add(it["id"])
        hooks = HOOKS[fmt]
        hook_key, hook_tpl = random.choice(hooks) if explore else max(hooks, key=lambda h: _arm_score(ins, "hook", h[0]))
        chosen.append({
            "item": it, "format": fmt, "hook": hook_key,
            "hook_text": hook_tpl.format(retail=float(it.get("retail") or 29), rank=it["rank"], plunger=p_rank),
            "explore": explore, "plunger_rank": p_rank,
        })
    return chosen


def _build_copy(pick):
    it = pick["item"]; fmt = pick["format"]; p_rank = pick["plunger_rank"]
    name = it["name"]; concept = it["concept"]; retail = float(it.get("retail") or 29); bom = float(it.get("bom") or 5)
    rv = (jload(out("review.json"), {}) or {}).get(str(it["id"])) or {}
    cad = (jload(out("cad.json"), {}) or {}).get(str(it["id"])) or {}
    imgs = (jload(out("images.json"), {}) or {}).get(str(it["id"])) or {}
    c_iou = ((cad.get("iou") or {}).get(cad.get("src")) if cad else None)

    role = "announcer"
    sub_badge = f"RANK #{it['rank']:,}  |  EST. RETAIL ${retail:.0f}"
    cta = "COMMENT YES OR NO — WOULD YOU BUY THIS?"
    img_path = out("img", f"{it['id']}.webp")
    extra_box = f'ON THE SCREEN: "{concept}"'

    if fmt == "vs_cad":
        img_path = out("review", f"{it['id']}.webp")
        pct = f"{round(100 * float(c_iou))}%" if c_iou is not None else "?"
        miss = rv.get("missing") or "almost every important detail"
        sub_badge = f"CAD OVERLAP: {pct}  |  RANK #{it['rank']:,}"
        extra_box = f"AI DESIGN CRITIQUE: LOST {miss.upper()}"
        vo = (f"We asked local AI to build real CAD for an LCD {name}. "
              f"The render looked great, the 3D mesh held up, and the CAD solid hit {pct} overlap, "
              f"except it completely lost {miss}. Would you still 3D print it?")
        cta = "RATE THIS AI CAD 1 TO 10 IN THE COMMENTS"
    elif fmt == "shame":
        bad = [a for a in (imgs.get("att") or []) if a.get("qa") and not a.get("pass") and os.path.exists(out("img", "att", a.get("file", "")))]
        att = bad[-1] if bad else None
        if att:
            img_path = out("img", "att", att["file"])
            why = (att.get("qa") or {}).get("problem") or "it failed the full-color LCD check"
        else:
            why = "the screen did not look like a real display"
        role = "captain-bezel"
        sub_badge = f"REJECTED RENDER  |  #{it['rank']:,} {name.upper()}"
        extra_box = f"VERDICT: {why}"
        vo = (f"Rejected! Our AI judge threw out this LCD {name} immediately because {why}. "
              f"All ten thousand everyday objects have to earn their screen. Should this one have passed?")
        cta = "FAIR REJECTION OR TOO HARSH? COMMENT BELOW"
    elif fmt == "plunger":
        beat = "beats" if it["rank"] < p_rank else "loses to"
        sub_badge = f"#{it['rank']:,} vs SMART PLUNGER #{p_rank}"
        extra_box = f'SCREEN SHOWS: "{concept}"  |  PARTS ${bom:.2f} -> RETAIL ${retail:.0f}'
        vo = (f"Number {it['rank']} of ten thousand dumb objects that need a screen: the LCD {name}. "
              f"The screen shows {concept}. It {beat} the smart toilet plunger at number {p_rank}, "
              f"with parts around {bom:.0f} dollars and retail around {retail:.0f}. Would you back it?")
        cta = "SMART PLUNGER OR THIS? DROP YOUR PICK"
    else:
        vo = (f"Day by day we are putting a full color LCD on ten thousand everyday objects. "
              f"Number {it['rank']}: the {name}. The screen shows {concept}. "
              f"Estimated parts {bom:.0f} dollars, retail {retail:.0f}, {it.get('margin', 70)} percent margin. "
              f"Genius hardware or total waste of silicon?")
        cta = "GENIUS OR GARBAGE? COMMENT BELOW"

    tags = list(conf().get("hashtags") or [])
    cat_tag = "#" + re.sub(r"[^a-z0-9]+", "", str(it.get("cat") or "").lower())
    if len(cat_tag) > 2 and cat_tag not in tags:
        tags.append(cat_tag)
    caption = (f"{pick['hook_text']} — #{it['rank']} {name}\n"
               f"Screen shows: {concept}\n"
               f"Parts ~${bom:.2f} | Retail ~${retail:.0f} | Score {float(it.get('score') or 0):.1f}/100\n"
               f"Full catalog & free 3D/CAD files: {conf()['site_url']} (#item-{it['id']})\n\n"
               + " ".join(tags[:8]))
    return {"role": role, "vo": vo, "sub_badge": sub_badge, "extra_box": extra_box, "cta": cta, "img": img_path, "caption": caption}


# ---------------- 1080x1920 vertical frame composer + ffmpeg encoder ----------------
def _render_card_png(pick, copy, dst_png):
    """Build a crisp 1080x1920 synthwave vertical broadcast frame with transparent media cutout for Ken Burns zoom."""
    it = pick["item"]
    # Draw full background + text frame (opaque) and paste centered hero media separately or composite via ffmpeg
    im = Image.new("RGBA", (W, H), (14, 7, 34, 255))
    d = ImageDraw.Draw(im)
    # Vertical twilight synthwave gradient
    for y in range(0, H, 4):
        u = y / H
        r = int(16 + 38 * (1 - abs(u - 0.35)))
        g = int(8 + 14 * (1 - u))
        b = int(38 + 46 * (1 - abs(u - 0.28)))
        d.rectangle([0, y, W, y + 4], fill=(r, g, b, 255))
    # Subtle perspective grid lines at bottom
    for k in range(10):
        yy = int(1460 + (k / 9.0) ** 1.7 * 450)
        d.line([(0, yy), (W, yy)], fill=(255, 90, 175, 42), width=2)
    # Top brand pill (auto-sized to text so it never overflows)
    f_sm = _font(26, True); f_hook = _font(58, True); f_name = _font(52, True); f_body = _font(34, False); f_cta = _font(32, True); f_stat = _font(30, True)
    pill_txt = f"MEATBAG LABS  //  #{it['rank']:,} OF 10,000"
    pw = int(d.textlength(pill_txt, font=f_sm)) + 56
    d.rounded_rectangle([64, 86, min(W - 64, 64 + pw), 142], radius=28, fill=(255, 77, 94, 255))
    d.text((92, 99), pill_txt, font=f_sm, fill=(255, 255, 255, 255))
    # Hook headline
    y = 172
    for ln in _wrap(d, pick["hook_text"], f_hook, W - 128, 2):
        d.text((64, y), ln, font=f_hook, fill=(255, 210, 122, 255))
        y += 70
    # Sub-badge
    d.rounded_rectangle([64, y + 6, W - 64, y + 62], radius=14, fill=(255, 255, 255, 26), outline=(255, 210, 122, 140), width=2)
    d.text((88, y + 18), copy["sub_badge"][:46], font=f_sm, fill=(255, 240, 224, 255))
    # Transparent window cutout for moving 952x952 hero media (at y=406..1358)
    mx0, my0, mw, mh = 64, 406, 952, 952
    d.rounded_rectangle([mx0 - 8, my0 - 8, mx0 + mw + 8, my0 + mh + 8], radius=30, fill=(255, 200, 87, 255))
    d.rectangle([mx0, my0, mx0 + mw, my0 + mh], fill=(0, 0, 0, 0))
    # Item title + screen concept card + stat pills below media
    y2 = my0 + mh + 28
    for ln in _wrap(d, it["name"], f_name, W - 128, 1):
        d.text((64, y2), ln, font=f_name, fill=(255, 255, 255, 255))
        y2 += 62
    box_lines = _wrap(d, copy["extra_box"], f_body, W - 180, 2)
    box_h = 44 + len(box_lines) * 42
    d.rounded_rectangle([64, y2 + 6, W - 64, y2 + 6 + box_h], radius=18, fill=(24, 12, 52, 238), outline=(79, 209, 232, 185), width=3)
    by = y2 + 24
    for ln in box_lines:
        d.text((90, by), ln, font=f_body, fill=(224, 246, 255, 255))
        by += 42
    # 3 crisp metric pills (Parts / Retail / Score)
    sy = y2 + 6 + box_h + 16
    stats = [f"PARTS ${float(it.get('bom') or 5):.0f}", f"RETAIL ${float(it.get('retail') or 29):.0f}", f"SCORE {float(it.get('score') or 0):.1f}/100"]
    sw = (W - 128 - 28) // 3
    for idx, stxt in enumerate(stats):
        sx = 64 + idx * (sw + 14)
        fill_c = (255, 200, 87, 40) if idx == 1 else (255, 255, 255, 20)
        out_c = (255, 200, 87, 175) if idx == 1 else (255, 255, 255, 65)
        d.rounded_rectangle([sx, sy, sx + sw, sy + 64], radius=14, fill=fill_c, outline=out_c, width=2)
        stw = d.textlength(stxt, font=f_stat)
        d.text((sx + (sw - stw) / 2, sy + 16), stxt, font=f_stat, fill=(255, 224, 140, 255) if idx == 1 else (255, 255, 255, 255))
    # Bottom CTA pill (kept above TikTok's bottom ~210px UI safe zone!)
    d.rounded_rectangle([64, 1696, W - 64, 1778], radius=41, fill=(255, 200, 87, 255))
    tw = d.textlength(copy["cta"], font=f_cta)
    d.text(((W - tw) / 2, 1719), copy["cta"], font=f_cta, fill=(26, 13, 46, 255))
    im.save(dst_png, "PNG")
    return mx0, my0, mw, mh


def render_batch(limit=3, fmt="auto"):
    """Render N ready-to-post 1080x1920 vertical TikTok MP4s + captions + experiment metadata into out/tiktok/queue/."""
    picks = pick_next(limit=limit, fmt_override=fmt)
    if not picks:
        log("tiktok: no eligible unposted items to render"); return []
    ff = clipmod.ffmpeg()
    made = []
    for pick in picks:
        it = pick["item"]
        copy = _build_copy(pick)
        if not os.path.exists(copy["img"]):
            continue
        slug = f"{time.strftime('%Y%m%d')}_{it['id']}_{pick['format']}_{_slug(it['name'])}"
        qdir = tdir("queue", slug)
        os.makedirs(qdir, exist_ok=True)
        wav_p = os.path.join(qdir, "voice.wav")
        vo_sec = synth_voice(copy["role"], copy["vo"], wav_p)
        dur = max(8.5, min(22.0, (vo_sec + 1.4) if vo_sec > 0 else 10.0))
        frames = int(round(dur * 30))

        with tempfile.TemporaryDirectory() as td:
            ov_png = os.path.join(td, "overlay.png")
            hero_png = os.path.join(td, "hero.png")
            mx0, my0, mw, mh = _render_card_png(pick, copy, ov_png)
            # Prepare square hero image (letterboxed cleanly for 3-panel review sheets, cover-fit for renders)
            with Image.open(copy["img"]) as him:
                him = him.convert("RGB")
                if pick["format"] == "vs_cad":
                    canvas = Image.new("RGB", (mw, mh), (255, 255, 255))
                    him.thumbnail((mw - 16, mh - 16), Image.LANCZOS)
                    canvas.paste(him, ((mw - him.width) // 2, (mh - him.height) // 2))
                else:
                    canvas = him.resize((mw, mh), Image.LANCZOS)
                canvas.save(hero_png, "PNG")

            mp4_tmp = os.path.join(qdir, "video.tmp.mp4")
            mp4_dst = os.path.join(qdir, "video.mp4")
            # Smooth Ken Burns zoom on hero placed behind the alpha-cutout 1080x1920 overlay
            fc = (
                f"[0:v]scale={int(mw*1.12)}:{int(mh*1.12)},"
                f"zoompan=z='min(zoom+0.0009,1.12)':d={frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={mw}x{mh}:fps=30[hero];"
                f"color=c=#0e0722:s={W}x{H}:d={dur:.2f}:r=30[bg];"
                f"[bg][hero]overlay={mx0}:{my0}:shortest=1[m1];"
                f"[m1][1:v]overlay=0:0:shortest=1,format=yuv420p[vout]"
            )
            cmd = [ff, "-y", "-loglevel", "error", "-loop", "1", "-i", hero_png, "-loop", "1", "-i", ov_png]
            if vo_sec > 0 and os.path.exists(wav_p):
                # Subtle synth pad under Kokoro VO so video never has dead air
                cmd += ["-i", wav_p,
                        "-f", "lavfi", "-t", f"{dur:.2f}", "-i", "sine=frequency=110:sample_rate=44100",
                        "-filter_complex", fc + ";[2:a]apad=whole_dur=" + f"{dur:.2f}" + ",volume=1.15[vo];[3:a]volume=0.035[bed];[vo][bed]amix=inputs=2:duration=first[aout]",
                        "-map", "[vout]", "-map", "[aout]"]
            else:
                cmd += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
                        "-filter_complex", fc, "-map", "[vout]", "-map", "2:a"]
            cmd += ["-t", f"{dur:.2f}", "-r", "30", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                    "-c:a", "aac", "-b:a", "160k", "-ar", "44100", "-movflags", "+faststart", mp4_tmp]
            subprocess.run(cmd, check=True, creationflags=NOWIN)
            os.replace(mp4_tmp, mp4_dst)

        with open(os.path.join(qdir, "caption.txt"), "w", encoding="utf-8") as f:
            f.write(copy["caption"])
        cad_e = (jload(out("cad.json"), {}) or {}).get(str(it["id"])) or {}
        rv_e = (jload(out("review.json"), {}) or {}).get(str(it["id"])) or {}
        meta = {
            "slug": slug, "item_id": it["id"], "rank": it["rank"], "name": it["name"],
            "format": pick["format"], "hook": pick["hook"], "hook_text": pick["hook_text"],
            "explore": pick["explore"], "cat": it.get("cat"), "room": it.get("room"),
            "env": it.get("env"), "batch": it.get("batch"), "retail": it.get("retail"),
            "price_tier": _price_tier(it.get("retail")), "viral_prior": it.get("viral"),
            "score": it.get("score"), "has_cad": bool(cad_e.get("ok")),
            "review_score": rv_e.get("score"), "duration_s": round(dur, 1),
            "voiced": vo_sec > 0, "video": mp4_dst, "caption": copy["caption"],
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "status": "queued",
        }
        jsave(os.path.join(qdir, "meta.json"), meta)
        made.append(meta)
        log(f"tiktok: rendered {slug} ({dur:.1f}s, voiced={vo_sec > 0}, fmt={pick['format']}, hook={pick['hook']})")
    return made


# ---------------- Official TikTok Content Posting API v2 (Drafts Inbox or Audited Direct Post) ----------------
def _access_token():
    tok = (os.environ.get("TIKTOK_ACCESS_TOKEN") or "").strip()
    if tok:
        return tok
    td = jload(tdir("token.json"), {}) or {}
    return str(td.get("access_token") or "").strip()


def post_queued(mode="draft", limit=1):
    """Upload queued MP4s using the official TikTok Content Posting API v2 (video.upload for draft, video.publish for direct)."""
    tok = _access_token()
    if not tok:
        log("tiktok: TIKTOK_ACCESS_TOKEN not set (and no out/tiktok/token.json). "
            "Upload MP4s from out/tiktok/queue/ manually via TikTok Studio, or set TIKTOK_ACCESS_TOKEN after OAuth.")
        return 0
    qroot = tdir("queue")
    if not os.path.isdir(qroot):
        return 0
    st = _posts_state()
    posted = 0
    endpoint = ("https://open.tiktokapis.com/v2/post/publish/video/init/" if mode == "direct"
                else "https://open.tiktokapis.com/v2/post/publish/inbox/video/init/")
    for slug in sorted(os.listdir(qroot)):
        if posted >= int(limit):
            break
        mp = os.path.join(qroot, slug, "meta.json")
        vp = os.path.join(qroot, slug, "video.mp4")
        if not (os.path.exists(mp) and os.path.exists(vp)):
            continue
        meta = jload(mp, {}) or {}
        if meta.get("status") == "posted":
            continue
        sz = os.path.getsize(vp)
        body = {
            "source_info": {"source": "FILE_UPLOAD", "video_size": sz, "chunk_size": sz, "total_chunk_count": 1}
        }
        if mode == "direct":
            body["post_info"] = {"title": meta.get("caption", "")[:2200], "privacy_level": "PUBLIC_TO_EVERYONE",
                                 "disable_duet": False, "disable_comment": False, "disable_stitch": False}
        req = urllib.request.Request(endpoint, data=json.dumps(body).encode("utf-8"), method="POST",
                                     headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8"})
        with urllib.request.urlopen(req, timeout=60) as r:
            init_res = json.loads(r.read().decode("utf-8"))
        data_obj = init_res.get("data") or {}
        upload_url = data_obj.get("upload_url"); publish_id = data_obj.get("publish_id")
        if not upload_url:
            raise RuntimeError(f"TikTok init failed: {init_res}")
        with open(vp, "rb") as vf:
            raw = vf.read()
        put_req = urllib.request.Request(upload_url, data=raw, method="PUT",
                                         headers={"Content-Type": "video/mp4", "Content-Length": str(sz),
                                                  "Content-Range": f"bytes 0-{sz - 1}/{sz}"})
        with urllib.request.urlopen(put_req, timeout=300) as r:
            if r.status not in (200, 201, 206):
                raise RuntimeError(f"TikTok upload HTTP {r.status}")
        meta["status"] = "posted"; meta["publish_id"] = publish_id; meta["post_mode"] = mode
        meta["posted_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        jsave(mp, meta)
        st.setdefault("posts", []).append(meta)
        _save_posts(st)
        posted += 1
        log(f"tiktok: uploaded {slug} via {mode} API (publish_id={publish_id})")
    return posted


# ---------------- Engagement Ingestion (Official Display API v2 + Day-1 TikTok Studio CSV) ----------------
def _parse_num(v):
    s = str(v or "").strip().replace(",", "").replace("%", "")
    if not s:
        return 0.0
    mult = 1.0
    if s[-1:].lower() == "k":
        mult = 1e3; s = s[:-1]
    elif s[-1:].lower() == "m":
        mult = 1e6; s = s[:-1]
    try:
        return float(s) * mult
    except ValueError:
        return 0.0


def _index_known_posts():
    st = _posts_state()
    by_slug = {p["slug"]: p for p in st.get("posts") or [] if p.get("slug")}
    by_item = {int(p["item_id"]): p for p in st.get("posts") or [] if p.get("item_id") is not None}
    qroot = tdir("queue")
    if os.path.isdir(qroot):
        for slug in os.listdir(qroot):
            mp = os.path.join(qroot, slug, "meta.json")
            if os.path.exists(mp):
                m = jload(mp, {}) or {}
                if slug not in by_slug:
                    by_slug[slug] = m
                if m.get("item_id") is not None and int(m["item_id"]) not in by_item:
                    by_item[int(m["item_id"])] = m
    return st, by_slug, by_item


def ingest_csv(csv_path=None):
    """Ingest TikTok Studio / Creator Center analytics CSVs from out/tiktok/analytics/ (or a specific file)."""
    paths = [csv_path] if csv_path else [os.path.join(tdir("analytics"), f) for f in sorted(os.listdir(tdir("analytics"))) if f.lower().endswith(".csv")]
    st, by_slug, by_item = _index_known_posts()
    updated = 0
    for p in paths:
        if not os.path.exists(p):
            continue
        with open(p, encoding="utf-8-sig", newline="") as f:
            for row in csv.DictReader(f):
                low = {str(k).strip().lower(): v for k, v in row.items() if k is not None}
                title = low.get("video title") or low.get("title") or low.get("caption") or low.get("description") or ""
                slug = low.get("slug") or ""
                m_id = re.search(r"#item-(\d+)", title)
                rec = by_slug.get(slug) or (by_item.get(int(m_id.group(1))) if m_id else None)
                if not rec and title:
                    tl = title.lower()
                    rec = next((x for x in by_slug.values() if x.get("name") and x["name"].lower() in tl), None)
                if not rec:
                    continue
                metrics = {
                    "views": int(_parse_num(low.get("video views") or low.get("views") or low.get("total views"))),
                    "likes": int(_parse_num(low.get("likes") or low.get("like_count"))),
                    "comments": int(_parse_num(low.get("comments") or low.get("comment_count"))),
                    "shares": int(_parse_num(low.get("shares") or low.get("share_count"))),
                    "saves": int(_parse_num(low.get("saves") or low.get("favorites") or low.get("bookmarks"))),
                    "avg_watch_s": _parse_num(low.get("average watch time") or low.get("avg_watch_s")),
                    "full_watch_pct": _parse_num(low.get("watched full video") or low.get("full_watch_pct")),
                    "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }
                rec["metrics"] = metrics
                if rec not in st["posts"]:
                    rec.setdefault("status", "posted")
                    st["posts"].append(rec)
                updated += 1
    if updated:
        _save_posts(st)
    log(f"tiktok: ingested metrics for {updated} post(s) from {len(paths)} CSV file(s)")
    return updated


def ingest_api():
    """Sync view/like/comment/share counts from official TikTok Display API v2 (/v2/video/list/)."""
    tok = _access_token()
    if not tok:
        return 0
    url = "https://open.tiktokapis.com/v2/video/list/?fields=id,title,video_description,duration,view_count,like_count,comment_count,share_count"
    req = urllib.request.Request(url, data=json.dumps({"max_count": 20}).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read().decode("utf-8"))
    vids = (res.get("data") or {}).get("videos") or []
    st, by_slug, by_item = _index_known_posts()
    updated = 0
    for v in vids:
        desc = f"{v.get('title', '')} {v.get('video_description', '')}"
        m_id = re.search(r"#item-(\d+)", desc)
        rec = by_item.get(int(m_id.group(1))) if m_id else None
        if not rec:
            continue
        rec["tiktok_video_id"] = v.get("id")
        rec["metrics"] = {
            "views": int(v.get("view_count") or 0), "likes": int(v.get("like_count") or 0),
            "comments": int(v.get("comment_count") or 0), "shares": int(v.get("share_count") or 0),
            "saves": int((rec.get("metrics") or {}).get("saves") or 0),
            "avg_watch_s": float((rec.get("metrics") or {}).get("avg_watch_s") or 0),
            "full_watch_pct": float((rec.get("metrics") or {}).get("full_watch_pct") or 0),
            "synced_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        if rec not in st["posts"]:
            rec["status"] = "posted"; st["posts"].append(rec)
        updated += 1
    if updated:
        _save_posts(st)
    log(f"tiktok: synced {updated} video(s) from TikTok Display API v2")
    return updated


# ---------------- Bayesian Virality Data Mining ----------------
def virality_score(post):
    """Composite virality score balancing retention (watch-through) + high-intent actions (shares/saves/comments/likes)."""
    m = post.get("metrics") or {}
    views = max(0, int(m.get("views") or 0))
    if views <= 0:
        return None
    likes = int(m.get("likes") or 0); comments = int(m.get("comments") or 0)
    shares = int(m.get("shares") or 0); saves = int(m.get("saves") or 0)
    eng_rate = (likes + 4.0 * comments + 8.0 * shares + 5.0 * saves) / max(100.0, float(views))
    dur = max(1.0, float(post.get("duration_s") or 12.0))
    if m.get("full_watch_pct"):
        watch = min(1.0, float(m["full_watch_pct"]) / (100.0 if float(m["full_watch_pct"]) > 1.5 else 1.0))
    elif m.get("avg_watch_s"):
        watch = min(1.2, float(m["avg_watch_s"]) / dur)
    else:
        watch = 0.50
    reach = math.log10(max(10.0, float(views)))
    return round((0.55 * watch + 0.45 * min(1.5, eng_rate * 6.0)) * reach, 4)


def analyze():
    """Mine engagement patterns across format, hook, category, room, batch, price_tier, duration -> insights + boosts + report."""
    st = _posts_state()
    scored = []
    for p in st.get("posts") or []:
        vs = virality_score(p)
        if vs is not None:
            row = dict(p); row["vscore"] = vs
            dur = float(p.get("duration_s") or 12)
            row["dur_bucket"] = "under_10s" if dur < 10 else ("10_to_15s" if dur <= 15 else "over_15s")
            scored.append(row)

    if not scored:
        ins = {"n_posts": 0, "global_mean": 0.0, "dimensions": {}, "top_posts": [], "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        jsave(tdir("insights.json"), ins)
        log("tiktok: analyze found 0 posts with engagement metrics yet (drop TikTok Studio CSVs in out/tiktok/analytics/ and run ingest)")
        return ins

    gmean = sum(x["vscore"] for x in scored) / len(scored)
    prior_n = 3.0                                          # empirical-Bayes shrinkage toward global mean
    dims = {}
    for dim in ("format", "hook", "cat", "room", "env", "batch", "price_tier", "dur_bucket"):
        buckets = {}
        for x in scored:
            k = str(x.get(dim) or "unknown")
            buckets.setdefault(k, []).append(x)
        tbl = {}
        for k, rows in buckets.items():
            n = len(rows)
            raw = sum(r["vscore"] for r in rows) / n
            shrunk = (sum(r["vscore"] for r in rows) + prior_n * gmean) / (n + prior_n)
            lift = round(shrunk / max(1e-6, gmean), 3)
            tbl[k] = {
                "n": n, "mean_vscore": round(raw, 3), "shrunk_vscore": round(shrunk, 3), "lift": lift,
                "avg_views": round(sum((r.get("metrics") or {}).get("views", 0) for r in rows) / n),
                "avg_likes": round(sum((r.get("metrics") or {}).get("likes", 0) for r in rows) / n),
                "avg_shares": round(sum((r.get("metrics") or {}).get("shares", 0) for r in rows) / n),
            }
        dims[dim] = dict(sorted(tbl.items(), key=lambda kv: -kv[1]["lift"]))

    top_posts = sorted(scored, key=lambda x: -x["vscore"])[:10]
    ins = {
        "n_posts": len(scored), "global_mean": round(gmean, 3), "dimensions": dims,
        "top_posts": [{"slug": x["slug"], "name": x["name"], "format": x["format"], "hook": x["hook"],
                       "vscore": x["vscore"], "views": (x.get("metrics") or {}).get("views", 0),
                       "likes": (x.get("metrics") or {}).get("likes", 0), "shares": (x.get("metrics") or {}).get("shares", 0)}
                      for x in top_posts],
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    jsave(tdir("insights.json"), ins)

    # Export clean category/batch virality multipliers that can feed back into lcd-forge ranking/show priority
    boosts = {
        "updated_at": ins["updated_at"], "n_posts": ins["n_posts"],
        "cat": {k: v["lift"] for k, v in (dims.get("cat") or {}).items() if v["n"] >= 2},
        "batch": {k: v["lift"] for k, v in (dims.get("batch") or {}).items() if v["n"] >= 2},
        "format": {k: v["lift"] for k, v in (dims.get("format") or {}).items()},
        "hook": {k: v["lift"] for k, v in (dims.get("hook") or {}).items()},
    }
    jsave(tdir("boosts.json"), boosts)

    # Human-readable markdown report
    md = [f"# TikTok Engagement Mining Report ({ins['updated_at']})\n",
          f"- **Scored posts:** {ins['n_posts']}  |  **Baseline virality score:** {ins['global_mean']}\n"]
    for dim in ("format", "hook", "cat", "batch", "price_tier", "dur_bucket"):
        md.append(f"\n## Lift by `{dim}`\n| Value | Posts | Lift | Avg Views | Avg Likes | Avg Shares |\n|---|---:|---:|---:|---:|---:|")
        for k, v in list((dims.get(dim) or {}).items())[:10]:
            md.append(f"| {k} | {v['n']} | **{v['lift']:.2f}x** | {v['avg_views']:,} | {v['avg_likes']:,} | {v['avg_shares']:,} |")
    md.append("\n## Top Performing Videos\n| Item | Format | Hook | Views | Likes | Shares | VScore |\n|---|---|---|---:|---:|---:|---:|")
    for x in ins["top_posts"]:
        md.append(f"| {x['name']} | {x['format']} | {x['hook']} | {x['views']:,} | {x['likes']:,} | {x['shares']:,} | **{x['vscore']:.2f}** |")
    with open(tdir("report.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(md) + "\n")
    log(f"tiktok: analyzed {len(scored)} posts -> out/tiktok/insights.json, boosts.json, report.md")
    return ins


def status():
    qroot = tdir("queue")
    q = [f for f in os.listdir(qroot) if os.path.exists(os.path.join(qroot, f, "video.mp4"))] if os.path.isdir(qroot) else []
    st = _posts_state()
    ins = _insights()
    print(f"tiktok queue: {len(q)} rendered vertical MP4(s) in out/tiktok/queue/")
    print(f"tiktok posts tracked: {len(st.get('posts') or [])}  |  scored with metrics: {ins.get('n_posts', 0)}")
    if ins.get("dimensions", {}).get("format"):
        top_f = next(iter(ins["dimensions"]["format"].items()))
        print(f"top format so far: {top_f[0]} ({top_f[1]['lift']:.2f}x lift, n={top_f[1]['n']})")
    return 0


def main(cmd="status", limit=3, fmt="auto", mode="draft", csv_path=None):
    if cmd == "next":
        picks = pick_next(limit=limit or 6, fmt_override=fmt)
        for idx, p in enumerate(picks, 1):
            it = p["item"]
            print(f"{idx}. #{it['rank']:5d} {it['name']:32s}  fmt={p['format']:7s} hook={p['hook']:14s} ({'explore' if p['explore'] else 'exploit'})  -> {p['hook_text']}")
        return 0
    if cmd == "render":
        made = render_batch(limit=limit or 3, fmt=fmt)
        print(f"rendered {len(made)} TikTok vertical video(s) into out/tiktok/queue/")
        return 0
    if cmd == "post":
        n = post_queued(mode=mode, limit=limit or 1)
        print(f"uploaded {n} video(s) ({mode})")
        return 0
    if cmd == "ingest":
        n = ingest_api() + ingest_csv(csv_path)
        print(f"ingested {n} metric record(s)")
        return 0
    if cmd == "analyze":
        analyze()
        return 0
    return status()
