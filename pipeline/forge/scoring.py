"""Same scoring as the live site: 8 hand scores (1-9) plus derived money / engineering estimates."""
import bisect

FREQ = {"H": ("Many times a day", 21), "D": ("Daily", 7), "W": ("Weekly", 1)}
SIZE = {"S": ("Pocket", 3.0, 0.6), "M": ("Handheld", 5.0, 1.0), "L": ("Large", 9.0, 2.0)}
ENV = {"dry": ("Dry indoor", 0.0, 1, 0, 1.0), "body": ("Worn / skin", 1.0, 3, 1, 0.9), "cold": ("Cold / fridge", 1.0, 3, 1, 0.7),
       "wet": ("Wet / splash", 1.5, 5, 2, 0.9), "food": ("Food contact", 2.0, 5, 2, 0.9), "out": ("Outdoor / UV", 2.5, 5, 2, 0.8),
       "hot": ("High heat", 3.5, 8, 3, 0.6)}
DIMS = ["U", "W", "F", "M", "A", "S", "R", "N"]


def derive(it):
    """Fill derived fields from U..N, freq, size, env. Mutates and returns it."""
    U, W, F, M, A, S, R, N = (int(it[k]) for k in DIMS)
    f, s, e = it["freq"], it["size"], it["env"]
    flab, upw = FREQ[f]; slab, sbase, sbat = SIZE[s]; elab, eadd, ediff, eproto, ebat = ENV[e]
    bom = round((sbase + eadd + (9 - F) * 0.5) * 2) / 2
    retail = max(9, int(bom * (2.6 + 0.13 * W + 0.07 * M))) + 0.99
    it.update(
        freqLabel=flab, upw=upw, sizeLabel=slab, envLabel=elab, bom=bom, retail=retail,
        margin=round((retail - bom * 1.35) / retail * 100),
        diff=round(min(10, max(1, ediff * 0.8 + (9 - F) * 0.55 + (0.6 if s == "S" else 0))), 1),
        proto=round(2 + (9 - F) * 1.2 + eproto),
        battery=max(3, round({"H": 9, "D": 18, "W": 36}[f] * sbat * ebat)),
        viral=round((A * 0.55 + W * 0.45) / 9 * 100),
        score=round(min(100, (U * .24 + W * .12 + F * .14 + M * .18 + R * .10 + N * .12 + S * .10) / 9 * 100 + {"H": 4, "D": 2, "W": 0}[f]), 1),
        value=round(U / retail * 100, 1))
    return it


def calibrate(new_items, ref_items):
    """Quantile-map each score dimension of the new items onto the reference distribution.
    LLMs tend to hand out 7s and 8s; this keeps a new idea's rank comparable with the hand-scored ones."""
    if not new_items or not ref_items:
        return new_items
    for d in DIMS:
        ref = sorted(int(r[d]) for r in ref_items)
        raw = sorted(int(n["raw"][d]) for n in new_items)
        n = len(raw)
        for it in new_items:
            v = int(it["raw"][d])
            lo = bisect.bisect_left(raw, v); hi = bisect.bisect_right(raw, v)
            q = ((lo + hi) / 2) / n
            idx = min(len(ref) - 1, max(0, int(q * len(ref))))
            it[d] = int(min(9, max(1, ref[idx])))
    return new_items


def rank_all(items):
    items.sort(key=lambda x: (-x["score"], -int(x["U"]), x["name"]))
    for r, it in enumerate(items):
        it["rank"] = r + 1
        it["top"] = r < 100
    items.sort(key=lambda x: x["id"])
    return items
