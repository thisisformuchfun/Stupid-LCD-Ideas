"""Stage: rank. Merge seed + new ideas, calibrate the new scores, derive the money fields, rank everything.
Writes out/items.json (full records). Safe to rerun at any point; ids never change."""
from .util import cfg, log, out, data, jload, jsave, jl_read
from . import scoring
from .ideas import seed_items

SPEC_KEYS = ["object", "where", "shows", "setting"]


def run():
    seed = seed_items()
    new = jl_read(out("ideas", "new.jsonl"))
    if cfg()["ideas"].get("calibrate_scores", True) and new:
        scoring.calibrate(new, [s for s in seed])
    items = []
    for s in seed:
        it = {k: s[k] for k in ["id", "name", "concept", "cat", "room", "env", "freq", "size", "batch", *scoring.DIMS]}
        it["gen"] = "hand"
        for k in ("renamed", "rw", "was"):                 # the Dec 5 rewrite (ideas.seed_items)
            if s.get(k):
                it[k] = s[k]
        items.append(it)
    nid = max(s["id"] for s in seed) + 1
    for n in new:
        it = {k: n[k] for k in ["name", "concept", "cat", "room", "env", "freq", "size", "batch", *scoring.DIMS]}
        it.update(id=nid, gen="llm"); nid += 1
        items.append(it)
    from . import ideajudge
    briefs = ideajudge.apply(items)                        # Qwen 4's text verdicts: twists and replacements, same ids
    for it in items:
        scoring.derive(it)
    ideajudge.weigh(items)
    scoring.rank_all(items)
    jsave(out("items.json"), items)
    # specs that came with new ideas
    specs = jload(out("specs.json"), {}) or {}
    for it, n in zip(items[len(seed):], new):
        specs.setdefault(str(it["id"]), {k: n[k] for k in SPEC_KEYS})
    for k, b in briefs.items():                            # a replaced idea brings its own brief, unless a later round already rewrote that one
        cur = specs.get(k) or {}
        if not (cur.get("redo") and cur.get("base") == b):
            specs[k] = b
    jsave(out("specs.json"), specs)
    log(f"rank: {len(items)} items ({len(new)} new), #1 {min(items, key=lambda x: x['rank'])['name']}")
    return items


def items():
    it = jload(out("items.json"))
    if it is None:
        it = run()
    return it
