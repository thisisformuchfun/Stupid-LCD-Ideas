"""The QA judges and arenas for the LCDs On Everything live view (Meatbag Labs), and the art for them from AI Horde (aihorde.net, free, crowd-run).

Every judged thing (an image QA verdict now; 3D meshes and CAD models as they land) becomes a bout in the dashboard:
a judge from this roster, in one of the arenas, ends it with a kill move (failed) or a promotion (passed).

Art: each judge gets four poses (stance, attack, cheer, hurt) cut from one character sheet the 4090 draws (sheets.py),
so the poses match; AI Horde fills in anything missing, and each arena gets a backdrop from it.
fill() is resumable and runs in the dashboard server's background thread, so it never touches the GPU the pipeline uses.
Anonymous AI Horde requests are low priority: the whole set (about 84 images) can take an hour or more.
Missing art falls back to drawn badges, so the dashboard works from the first second.

  python run.py judges          fill in missing art now (Ctrl+C any time; it resumes)
"""
import io, json, os, time, urllib.request, urllib.error
from .util import out, stable_int

API = "https://aihorde.net/api/v2"
HDR = {"apikey": "0000000000", "Content-Type": "application/json", "Client-Agent": "lcd-forge:1.0:anon", "User-Agent": "lcd-forge/1.0"}
MODELS = ["Dreamshaper", "Flat-2D Animerge", "Deliberate", "Art Of Mtg"]
NEG = "text, letters, words, logo, watermark, signature, blurry, cropped, out of frame, multiple characters, nsfw, nude, gore, blood, weapon pointed at viewer"

# slug, name, title, color, look, signature kill moves, signature promotions, quip
ROSTER = [
    ("pixel-peeper", "Judge Pixel Peeper", "Sees every subpixel", "#ffd166", "a tiny old man in a huge white judge's wig holding a giant magnifying glass",
     ["Magnifier Melt", "Subpixel Sentence", "Wig Whip"], ["Ruling of Radiance", "Gavel of Glory"], "I counted the pixels. Twice."),
    ("captain-bezel", "Captain Bezel", "Terror of the thick border", "#3a86ff", "a swaggering pirate captain with a black rectangular picture-frame eyepatch and a parrot",
     ["Plank Walk", "Bezel Broadside", "Kraken Crunch"], ["Treasure Chest Coronation", "Jolly Roger Raise"], "Arr, that border be too wide."),
    ("rgb-inquisitor", "The RGB Inquisitor", "No one expects a segment display", "#e63946", "a hooded monk in a robe split into red, green and blue stripes with glowing eyes",
     ["Tri-Color Tribunal", "Channel Split", "Heretic Hue Shift"], ["Full-Spectrum Blessing", "Additive Anointing"], "Monochrome? Confess."),
    ("grandma-gamut", "Grandma Gamut", "Knits in every color", "#ff70a6", "a sweet grandma in a rainbow cardigan wielding two giant knitting needles",
     ["Yarn Ball Yeet", "Purl Pummel", "Cardigan Clothesline"], ["Cozy Quilt Crowning", "Cookie of Approval"], "Oh honey, that's only one color."),
    ("count-dithercula", "Count Dithercula", "Feeds on banding", "#7b2cbf", "a dramatic vampire count whose cape is made of black and purple checkerboard pixels",
     ["Dither Drain", "Checkerboard Chomp", "Crypt Compression"], ["Midnight Masquerade", "Velvet Cape Lift"], "I vant to dither your gradient."),
    ("sir-segmentus", "Sir Segmentus the Banished", "Former champion, now bitter", "#06d6a0", "a gloomy armored knight whose armor is made of glowing green seven-segment digits",
     ["Eight-Eight-Eight Smash", "Decimal Point Drop", "Segment Sever"], ["Reluctant Salute", "Grudging Knighthood"], "In my day we had seven segments and liked it."),
    ("baron-kerning", "Baron von Kerning", "Spacing is everything", "#adb5bd", "a monocled aristocrat in a top hat juggling giant floating letters",
     ["Ligature Lariat", "Tracking Tornado", "Widow Orphan Wallop"], ["Typographic Toast", "Monocle Pop"], "Your letters are too intimate."),
    ("dr-moire", "Dr. Moire", "Mad scientist of interference", "#4cc9f0", "a mad scientist with wild hair in a lab coat covered in dizzy wavy stripes",
     ["Interference Implosion", "Wavy Wipeout", "Fringe Fracture"], ["Eureka Elevation", "Beaker Toast"], "Fascinating. Delete it."),
    ("lady-backlight", "Lady Backlight", "Diva of the glow", "#ffbe0b", "a glamorous diva in a sequined gown glowing brightly from behind like a lamp",
     ["Bloom Blast", "Halo Smack", "Diva Dim-Out"], ["Spotlight Serenade", "Encore Ascension"], "Darling, you simply do not glow."),
    ("big-dave", "Big Dave from QA", "Has seen things", "#fb8500", "a big burly man in a hi-vis vest with a clipboard and a giant coffee mug",
     ["Clipboard Clap", "Coffee Spill Special", "Ticket Closed Won't Fix"], ["Ship It", "Thumbs Up Of Destiny"], "Yeah, no."),
    ("gamma-goblin", "The Gamma Goblin", "Lives in the shadows", "#8ac926", "a mischievous green goblin carrying a staff shaped like a brightness slider",
     ["Crushed Blacks Crunch", "Curve Clobber", "Shadow Gobble"], ["Midtone Mambo", "Goblin Gold Rush"], "Too dark! Too bright! Gimme!"),
    ("admiral-antialias", "Admiral Antialias", "Softens every edge", "#90e0ef", "a stern navy admiral with soft blurry glowing edges and a telescope",
     ["Jaggy Torpedo", "Edge Bombardment", "Staircase Sink"], ["Smooth Sailing Salute", "Fleet Week Parade"], "Jaggies off my deck."),
    ("nana-nits", "Nana Nits", "Measures brightness in cookies", "#ffadad", "a tiny granny with a lint roller and thick glasses hunting dead pixels",
     ["Lint Roller Ruin", "Dead Pixel Pinch", "Handbag Haymaker"], ["Gold Star Sticker", "Pinch On The Cheek"], "Speak up, I can't see your screen."),
    ("prof-polarizer", "Professor Polarizer", "Tilts his head and it vanishes", "#2ec4b6", "a tweed professor wearing huge rotating sunglasses and a bow tie",
     ["Ninety Degree Blackout", "Crossed Filter Crush", "Lecture Of Doom"], ["Tenure Track", "Summa Cum Lumen"], "Rotate it. See? Nothing."),
    ("agent-smudge", "Agent Smudge", "Licensed to wipe", "#495057", "a secret agent in a trench coat and sunglasses holding a microfiber cloth like a weapon",
     ["Fingerprint Frame-Up", "Microfiber Takedown", "Classified Wipe"], ["Clearance Granted", "Covert Coronation"], "This screen has been compromised."),
    ("saint-refresh", "Saint Refresh Rate", "Halo spins at 240 Hz", "#caffbf", "a serene monk with a fast spinning glowing halo and flowing robes",
     ["Frame Drop Smite", "Judder Judgment", "V-Sync Vanish"], ["Ascension at 240 Hz", "Holy High Refresh"], "Bless this frame. Not that one."),
    ("chef-contrast", "Chef Contrast", "Black and white, nothing between", "#f8f9fa", "a burly chef in a black and white checkered apron swinging a giant cleaver and a ladle",
     ["Cleaver Cut", "Low-Contrast Soup", "Kitchen Nightmare"], ["Chef's Kiss", "Michelin Star Launch"], "It's RAW. The contrast is RAW."),
    ("burn-in-phantom", "The Burn-In Phantom", "Never leaves", "#9d4edd", "a spooky friendly ghost with a faded rectangular logo shape burned into its chest",
     ["Ghost Image Grab", "Static Haunt", "Permanent Logo Curse"], ["Spectral Promotion", "Boo-tiful Ascension"], "I'll be staying. Forever."),
    ("madame-aspect", "Madame Aspect Ratio", "Sees your true proportions", "#ff006e", "a flamboyant fortune teller with a crystal ball stretching and squishing reality",
     ["Letterbox Lock", "Stretch Snap", "Pillarbox Prison"], ["Golden Ratio Blessing", "Crystal Ball Coronation"], "I foresee... a redraw."),
    ("lord-lumen", "Lord Lumen", "King of candela", "#ffea00", "a sun king with a crown made of glowing light bulbs and a golden cape",
     ["Solar Flare Smite", "Candela Crush", "Lux Eclipse"], ["Royal Radiance", "Sunrise Knighthood"], "Kneel before my nits."),
    ("coach-glare", "Coach Glare", "Reflective tracksuit, zero chill", "#00b4d8", "an intense gym coach in a shiny reflective tracksuit with a whistle and a stopwatch",
     ["Drop And Give Me Twenty", "Whistle Blast", "Glare Suplex"], ["Varsity Letter", "Gatorade Shower"], "Hustle! That glare is lazy!"),
    ("plunger-paladin", "The Plunger Paladin", "Keeper of the original benchmark", "#ef476f", "a heroic paladin in shining armor holding a giant toilet plunger with a small color screen on its handle",
     ["Sacred Plunge", "Clog Of Judgment", "Suction Smite"], ["Holy Unclog", "Order Of The Plunger"], "By the smart plunger, you are judged."),
    ("mx-colortemp", "Mx. Color Temperature", "Half warm, half cool", "#ffb703", "a wizard whose whole body is split straight down the middle, one side made of orange fire and the other side made of blue ice, both halves showing in every pose",
     ["Kelvin Kick", "White Balance Wallop", "Thermal Shock"], ["Daylight Blessing", "D65 Coronation"], "Too cold. Also too warm."),
    ("sgt-stuck-pixel", "Sergeant Stuck Pixel", "One red dot, total discipline", "#d00000", "a shouting drill sergeant with one bright glowing red square on his forehead",
     ["Boot Camp Brick", "Pixel Push-Up", "Dishonorable Discharge"], ["Medal Of Honor", "Promotion To Colonel"], "Drop and render twenty!"),
]

ARENAS = [
    ("sunrise-pier", "Sunrise Pier", "#ff9e6d", "a wooden pier over a calm ocean at sunrise, jet skis tied to the dock, palm trees"),
    ("neon-boardwalk", "Neon Boardwalk", "#ff4fa3", "a beach boardwalk with neon arcade signs glowing at dawn, wet reflective planks"),
    ("factory-furnace", "Factory Floor", "#ff6b35", "a giant glowing factory floor with conveyor belts and sparks, molten orange light"),
    ("clean-room", "Clean Room Cathedral", "#bde0fe", "a bright white semiconductor clean room shaped like a cathedral, yellow light, glossy floor"),
    ("kitchen-colosseum", "Kitchen Counter Colosseum", "#ffd6a5", "a huge kitchen countertop turned into a colosseum, giant spoons and jars as pillars"),
    ("bathroom-temple", "Bathroom Tile Temple", "#a0c4ff", "an ancient temple built from blue bathroom tiles, a golden plunger on an altar"),
    ("server-dojo", "Server Room Dojo", "#4cc9f0", "a dojo inside a server room with blinking rack lights, paper lanterns, wooden floor"),
    ("volcano-lab", "Volcano QA Lab", "#e85d04", "a secret laboratory inside a volcano with lava falls and testing benches"),
    ("billboard-desert", "Billboard Graveyard", "#f4a261", "a desert at sunrise full of giant broken old billboards and tumbleweeds"),
    ("pixel-islands", "Floating Pixel Islands", "#80ffdb", "floating blocky islands in a pastel sunrise sky with waterfalls falling into clouds"),
    ("jetski-lagoon", "Jet Ski Lagoon", "#00bbf9", "a tropical lagoon at sunrise with jet ski wakes, turquoise water and rocky cliffs"),
    ("arcade-rooftop", "Arcade Rooftop", "#c77dff", "a city rooftop at dawn with glowing arcade cabinets and a giant retro sun on the horizon"),
]

POSES = {
    "stance": "standing in a confident fighting stance, facing right",
    "attack": "lunging forward in a dynamic attack pose, facing right, motion lines",
    "cheer": "celebrating with both arms raised high, big grin",
    "hurt": "recoiling from a hit, stumbling backward, comical pained expression, stars around the head",
}


def d():
    p = out("judges"); os.makedirs(p, exist_ok=True); return p


def keys():
    """Everything to draw, most useful first: a stance for every judge, then the arenas, then the other poses."""
    k = [f"{j[0]}_stance" for j in ROSTER] + [f"arena_{a[0]}" for a in ARENAS]
    k += [f"{j[0]}_attack" for j in ROSTER] + [f"{j[0]}_cheer" for j in ROSTER] + [f"{j[0]}_hurt" for j in ROSTER]
    return k


def request(key):
    if key.startswith("arena_"):
        a = next(x for x in ARENAS if x[0] == key[6:])
        prompt = (f"fighting game arena background, {a[3]}, sunrise sky with orange and pink clouds, wide establishing shot, "
                  f"empty stage floor in the foreground, no people, vivid painterly video game art ### {NEG}, people, characters")
        params = {"width": 640, "height": 384}
    else:
        slug, pose = key.rsplit("_", 1)
        j = next(x for x in ROSTER if x[0] == slug)
        prompt = (f"full body fighting game character sprite, {j[4]}, {POSES[pose]}, bold cartoon style, thick clean outlines, "
                  f"vivid saturated colors, warm sunrise rim light, centered, plain white background ### {NEG}")
        params = {"width": 512, "height": 512, "post_processing": ["strip_background"]}
        params["seed"] = str(stable_int(slug, 2 ** 31))    # same seed for every pose of a judge: a better chance they match
    params.update({"sampler_name": "k_euler_a", "cfg_scale": 7, "steps": 24, "n": 1, "karras": True})
    return {"prompt": prompt, "params": params, "nsfw": False, "censor_nsfw": True, "r2": True, "shared": False, "models": MODELS}


def _call(path, body=None, timeout=30):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode() if body is not None else None, headers=HDR)
    return json.load(urllib.request.urlopen(req, timeout=timeout))


def _log(msg):
    try:
        open(os.path.join(d(), "horde.log"), "a", encoding="utf-8").write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except Exception:
        pass


def have(key):
    return os.path.exists(os.path.join(d(), key + ".webp"))


def fill(budget_s=600, max_pending=4, stop=None):
    """Submit, poll and download until everything exists or budget_s runs out. Safe to call again any time."""
    from PIL import Image
    jp = os.path.join(d(), "jobs.json")
    try:
        with open(jp, encoding="utf-8") as f:
            jobs = json.load(f)
    except Exception:
        jobs = {}
    t_end = time.time() + budget_s; made = 0

    def save():
        tmp = jp + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(jobs, f)
        os.replace(tmp, jp)

    while time.time() < t_end and not (stop and stop.is_set()):
        todo = [k for k in keys() if not have(k)]
        if not todo:
            break
        pend = {k: v for k, v in jobs.items() if v.get("id") and not have(k)}
        for k, v in list(pend.items()):
            try:
                c = _call(f"/generate/check/{v['id']}")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    jobs[k] = {"tries": v.get("tries", 0) + 1}; save()
                continue
            except Exception:
                continue
            if c.get("faulted") or (not c.get("done") and time.time() - v.get("t", 0) > 3600):
                _log(f"{k}: {'faulted' if c.get('faulted') else 'timed out'}"); jobs[k] = {"tries": v.get("tries", 0) + 1}; save(); continue
            if c.get("done"):
                try:
                    g = (_call(f"/generate/status/{v['id']}").get("generations") or [{}])[0]
                    if g.get("censored") or not g.get("img"):
                        _log(f"{k}: censored or empty, retrying"); jobs[k] = {"tries": v.get("tries", 0) + 1}; save(); continue
                    import urllib.parse
                    u = urllib.parse.urlparse(str(g["img"]))
                    if u.scheme != "https" or not u.netloc:
                        raise ValueError(f"refused non-https image url: {u.scheme}")
                    with urllib.request.urlopen(urllib.request.Request(g["img"], headers={"User-Agent": HDR["User-Agent"]}), timeout=60) as resp:
                        raw = resp.read(15 * 2 ** 20 + 1)
                    if len(raw) > 15 * 2 ** 20:
                        raise ValueError("image exceeds 15 MB limit")
                    im = Image.open(io.BytesIO(raw))
                    im = im.convert("RGBA") if not k.startswith("arena_") else im.convert("RGB")
                    tmp = os.path.join(d(), k + ".tmp.webp")
                    im.save(tmp, "WEBP", quality=88, method=4); os.replace(tmp, os.path.join(d(), k + ".webp"))
                    jobs[k] = {"done": True, "model": g.get("model"), "seed": g.get("seed")}; save(); made += 1
                    _log(f"{k}: saved ({g.get('model')})")
                except Exception as e:
                    _log(f"{k}: download failed {str(e)[:120]}")
                    jobs[k] = {"tries": v.get("tries", 0) + 1}; save()
        pend = {k: v for k, v in jobs.items() if v.get("id") and not have(k)}
        todo = [k for k in keys() if not have(k)]
        for k in todo:
            if len(pend) >= max_pending:
                break
            if k in pend or jobs.get(k, {}).get("tries", 0) >= 4:
                continue
            try:
                r = _call("/generate/async", request(k))
                jobs[k] = {"id": r["id"], "t": time.time(), "tries": jobs.get(k, {}).get("tries", 0)}; pend[k] = jobs[k]; save()
                _log(f"{k}: submitted {r['id']}")
            except urllib.error.HTTPError as e:
                _log(f"{k}: submit refused {e.code} {e.read()[:160]!r}"); break
            except Exception as e:
                _log(f"{k}: submit failed {str(e)[:120]}"); break
        if stop:
            stop.wait(8)
        else:
            time.sleep(8)
    return made


def _url(key):
    try:
        return f"/judges/{key}.webp?v={int(os.path.getmtime(os.path.join(d(), key + '.webp')))}"
    except OSError:
        return None


def catalog():
    """What the dashboard needs: the roster with whatever art exists so far. Fighters drawn from a character sheet
    are clean cut-outs (cut) and may face left on the sheet (flip)."""
    from . import sheets
    sh = sheets.status()
    js = [{"slug": s, "name": n, "title": t, "color": c, "kill": k, "promote": p, "quip": q,
           "cut": sh.get(s, {}).get("last") == "ok" or bool(sh.get(s, {}).get("sheet")), "flip": bool(sh.get(s, {}).get("flip")),
           "poses": {pose: _url(f"{s}_{pose}") for pose in POSES}}
          for s, n, t, c, _, k, p, q in ROSTER]
    ar = [{"slug": s, "name": n, "color": c, "img": _url(f"arena_{s}")} for s, n, c, _ in ARENAS]
    return {"judges": js, "arenas": ar}


def background(stop):
    """Dashboard thread: cut new character sheets into poses as the 4090 finishes them, and fill in any missing art."""
    while not stop.is_set():
        try:
            from . import sheets
            sheets.process()
        except Exception as e:
            _log(f"sheets error {str(e)[:160]}")
        try:
            jp = os.path.join(d(), "jobs.json")
            try:
                with open(jp, encoding="utf-8") as f:
                    jobs = json.load(f)
            except Exception:
                jobs = {}
            if any(not have(k) and (jobs.get(k, {}).get("id") or jobs.get(k, {}).get("tries", 0) < 4) for k in keys()):
                fill(budget_s=600, stop=stop)
        except Exception as e:
            _log(f"fill error {str(e)[:160]}")
        stop.wait(30)
