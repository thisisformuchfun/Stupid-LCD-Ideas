"""What a CAD model has actually achieved. Three separate things, never one "pass":
  runs    the build123d program executes and gives valid solids (body and screen)
  match   the screen is really on the object: it touches the body, is a sensible size for it, and is not buried inside
          (measured on the geometry by forge/b3d_worker.py). Called "has its screen" on the stream.
  design  Qwen 4 looked at four views of the solid next to the product render and says it reads as the product with its
          screen where it belongs, scoring at least cad.grade.design_score (9) of 10 (forge/b3d.py, kept in review.json).
          Reviews from before the 10-point judge (no "scale": 10) were out of 5; they are doubled here.
level: 0 no solid, 1 runs only (provisional), 2 has its screen, 3 has its screen and keeps the design.
first_break(): the first stage where an item stopped being the product: render or cad.
Since Dec 4 the whole system runs on Qwen 4 (no 3D mesh stage: the GLB comes from the CAD solid), so there is no mesh
overlap any more; iou stays in the result as None for old readers. Stdlib only, no file access: callers pass the records in."""


def thresholds(cfg):
    g = ((cfg or {}).get("cad") or {}).get("grade") or {}
    return int(g.get("design_score", 9)), int(g.get("strong_score", 10))


def ten(rv):
    """The review's score out of 10."""
    if not rv or rv.get("score") is None:
        return None
    return int(rv["score"]) if rv.get("scale") == 10 else 2 * int(rv["score"])


def iou_of(rec):
    return None


def trusted(cfg):
    """Reviewers whose verdicts count (cad.review.trusted). Default: Qwen 4, the only model in the system."""
    c = cfg or {}
    t = ((c.get("cad") or {}).get("review") or {}).get("trusted")
    if t is None:
        t = [((c.get("qwen") or {}).get("alias")) or ((c.get("stevebench") or {}).get("alias")) or "Qwen4-35B-A3B"]
    return [str(x) for x in (t or []) if x]


def usable(rv, cfg):
    """The review entry if it has a verdict from a trusted reviewer, else None."""
    return rv if (rv and "cad_ok" in rv and rv.get("model") in trusted(cfg)) else None


def design_ok(rv, need=9):
    if not rv or "cad_ok" not in rv or rv.get("cad_ok") is None:
        return None
    return bool(rv.get("cad_ok") and rv.get("lcd_ok") is not False and (ten(rv) or 0) >= need)


def same_cad(rec, rv):
    """True if review record rv describes the exact CAD currently installed in rec."""
    if not rec or not rv:
        return False
    if rv.get("src") != rec.get("src"):
        return False
    if rec.get("rev"):
        return rv.get("rev") == rec.get("rev")
    return True


def grade(rec, rv, cfg):
    """rec: the item's entry in cad.json, rv: its entry in review.json (None unless it reviewed this same CAD)."""
    need, strong_s = thresholds(cfg)
    runs = bool(rec and rec.get("ok"))
    rv = usable(rv, cfg)
    if rv and rec and not same_cad(rec, rv):
        rv = None                                        # the review was of an earlier CAD
    match = bool(rec.get("lcd")) if runs else None
    design = design_ok(rv, need) if runs else None
    score = ten(rv) if rv else None
    level = 0 if not runs else 1 if not match else 3 if design else 2
    label = ("NO SOLID", "RUNS ONLY" if match is False else "NOT CHECKED YET", "HAS ITS SCREEN", "KEEPS THE DESIGN")[level]
    return {"runs": runs, "iou": None, "match": match, "strong": bool(score is not None and score >= strong_s and design),
            "design": design, "level": level, "label": label, "need": need, "score": score, "rounds": (rec or {}).get("rounds")}


def first_break(render_pass, rec, rv, cfg):
    """render | cad | None. None also when nothing is known to be broken yet."""
    if render_pass is False:
        return "render"
    g = grade(rec, rv, cfg)
    if rec is not None and (not g["runs"] or g["match"] is False or g["design"] is False):
        return "cad"
    return None
