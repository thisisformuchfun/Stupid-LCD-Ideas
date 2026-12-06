"""The workshop briefs: 22 more design briefs for the SteveBench turn on the stream (forge/stevebench.py).

They run under SteveBench's protocol, harness and offline sandbox, but they are this show's own: SteveBench's six briefs,
its grader and its published leaderboard are not touched, and a workshop result never goes into a SteveBench receipt.

make(id, seed) -> {"text": the brief, "groups": hidden tests} or {"text", "grade": function}. The numbers in a brief and its
hidden tests come from the seed, so the same brief is a different job the next time it comes up. JSON designs are built
around a solution that exists, so every brief can be solved.
"""
import json, math, random, re, shutil, tempfile
from datetime import date, timedelta
from fractions import Fraction
from pathlib import Path

PY = ("Save `{a}` for standard-library Python 3. It reads newline-delimited JSON requests from stdin until EOF and prints exactly one "
      "JSON answer per line, in the same order. Requests are independent of each other.")
CC = ("Save a standalone C99 program as `{a}`. The fixture compiles it with `cc -std=c99 -O2 {a} -o prog -lm`. Standard input holds one "
      "request per line until EOF. Print exactly one answer line per request, in the same order.")
BRIEFS = {}


def brief(id, title, discipline, artifact, checks, tests):
    def deco(f):
        BRIEFS[id] = {"id": id, "title": title, "discipline": discipline, "artifact": artifact, "checks": checks, "tests": tests, "make": f}
        return f
    return deco


def _table(head, rows):
    return "\n".join(["| " + " | ".join(map(str, r)) + " |" for r in (head, ["---"] * len(head), *rows)])


def _int(v):
    return type(v) is int


# ================================================================ embedded C
@brief("plunger", "Count plunges without counting the drips", "Embedded C", "plunge.c",
       ["Compiles", "Clean strokes", "Drips and noise", "Unfinished strokes", "Long shift"], "Debouncing a pressure sensor in a toilet plunger, where a splash must not count.")
def _plunger(r):
    hi, k = r.randint(60, 90), r.randint(3, 5)
    lo = hi - r.randint(25, 40)

    def solve(xs):
        n = best = run = 0; on = False; pk = 0
        for x in xs:
            if on:
                if x <= lo:
                    n += 1; best = max(best, pk); on = False; run = 0
                else:
                    pk = max(pk, x)
            elif x >= hi:
                run += 1; pk = x if run == 1 else max(pk, x)
                on = run == k
            else:
                run = 0
        return f"{n} {best}"

    def stroke(n, p=None):
        p = p or r.randint(hi + 5, 250)
        return [r.randint(lo + 1, hi - 1)] + [r.randint(hi, p) for _ in range(n)] + [r.randint(lo + 1, hi - 1) for _ in range(r.randint(0, 3))] + [r.randint(0, lo)]
    cat = lambda *a: [x for s in a for x in s]
    g1 = [cat(*[stroke(k + r.randint(0, 5)) for _ in range(n)]) for n in (1, 3, 6)]
    g2 = [cat([0, 5], *[stroke(r.choice([1, k - 1, k, k + 2])) for _ in range(9)]) for _ in range(4)] + [[hi] * (k - 1) + [hi - 1] + [hi] * (k - 1) + [0], [0] * 9]
    g3 = [stroke(k + 2)[:-1], cat(stroke(k), stroke(k + 1)[:-1]), [hi] * k + [lo], [hi] * k + [lo + 1], [hi] * k + [lo + 1, 255, lo]]
    g4 = [[min(255, max(0, int(120 + 110 * math.sin(i / 7.3) + r.randint(-35, 35)))) for i in range(20000)]]
    enc = lambda g: [(f"{len(x)} " + " ".join(map(str, x)), solve(x)) for x in g]
    ex = [0, hi + 4] + [hi + 9] * k + [lo + 5, 0, hi, 0]
    text = f"""# Count plunges without counting the drips

The handle of a toilet plunger has a pressure sensor and a small screen. Write the counter behind the screen.

{CC.format(a='plunge.c')} A request is `n x1 x2 ... xn`: the number of samples (1 to 20000), then the samples, each 0 to 255. Answer `count peak`.

- The counter starts idle. While idle, {k} samples **in a row** of at least {hi} start a stroke. Any sample below {hi} resets that run.
- A started stroke goes on, whatever the samples do, until the first sample of at most {lo}. That sample completes the stroke, and the counter is idle again with an empty run.
- `count` is the number of completed strokes. A stroke still going when the samples end does not count.
- `peak` is the largest sample of any completed stroke, including the {k} samples that started it, or 0 when no stroke was completed. Samples of runs that never became a stroke, and of unfinished strokes, do not matter.

Example: `{len(ex)} {' '.join(map(str, ex))}` gives `{solve(ex)}`.
"""
    return {"text": text, "groups": [enc(g) for g in (g1, g2, g3, g4)]}


@brief("encoder", "A volume knob that never double-counts", "Embedded C", "knob.c",
       ["Compiles", "One direction", "Change of mind", "Skipped steps", "Long spin"], "Reading a two-bit rotary encoder through reversals, contact bounce and missed steps.")
def _encoder(r):
    order = r.choice([[0, 1, 3, 2], [0, 2, 3, 1]]); top = r.choice([20, 30, 50]); start = r.randint(5, top - 5)
    idx = {v: i for i, v in enumerate(order)}

    def solve(xs):
        vol, acc, bad = start, 0, 0
        for a, b in zip(xs, xs[1:]):
            d = (idx[b] - idx[a]) % 4
            if d == 2:
                bad += 1; acc = 0
            elif d:
                acc += 1 if d == 1 else -1
                if abs(acc) == 4:
                    vol = min(top, max(0, vol + (1 if acc > 0 else -1))); acc = 0
        return f"{vol} {bad}"

    def walk(steps):
        p = r.randint(0, 3); o = [order[p]]
        for s in steps:
            p = (p + s) % 4; o.append(order[p])
        return o
    g1 = [walk([1] * n) for n in (4, 11, 4 * top + 9)] + [walk([-1] * n) for n in (8, 4 * top + 3)] + [walk([])]
    g2 = [walk([r.choice([1, 1, 1, -1]) for _ in range(60)]) for _ in range(3)] + [walk([1, -1] * 20), walk([1, 1, 1, 0, 0, -1, -1, 0, -1, -1, -1, -1, -1])]
    g3 = [walk([r.choice([1, 1, 1, 1, 2]) for _ in range(70)]) for _ in range(3)] + [walk([1, 1, 1, 2, 1, 1, 1, 1]), walk([2, 2, 2])]
    g4 = [walk([r.choice([1, 1, -1, 0, 2 if r.random() < .1 else 1, -1]) for _ in range(30000)])]
    enc = lambda g: [(f"{len(x)} " + " ".join(map(str, x)), solve(x)) for x in g]
    ex = [order[i % 4] for i in range(9)] + [order[(8 + 2) % 4]]
    text = f"""# A volume knob that never double-counts

A cheap rotary encoder gives two bits at a time. Turn them into a volume on a little screen.

{CC.format(a='knob.c')} A request is `n s1 s2 ... sn`: the number of readings (1 to 30001), then the readings, each 0 to 3. Answer `volume errors`.

- Turning clockwise, the readings go round in the order {' -> '.join(map(str, order))} -> {order[0]}. One move along that order is +1 quarter step. One move against it is -1 quarter step. The same reading twice changes nothing.
- The first reading only sets the position.
- A jump to the opposite reading (two places along the order) is an error: add 1 to `errors` and set the quarter-step sum to 0.
- When the quarter-step sum reaches +4, the volume goes up by 1; at -4 it goes down by 1. Then the sum goes back to 0.
- The volume starts at {start} and stays within 0 to {top}. A step past an end is lost, and the sum still goes back to 0.

Example: `{len(ex)} {' '.join(map(str, ex))}` gives `{solve(ex)}`.
"""
    return {"text": text, "groups": [enc(g) for g in (g1, g2, g3, g4)]}


@brief("life", "Artificial life on a fridge magnet", "Embedded C", "life.c",
       ["Compiles", "Quiet patterns", "Round the edges", "Tiny screens", "Long run"], "A cellular automaton with its own rules on a tiny screen that wraps at every edge.")
def _life(r):
    born = sorted(r.choice([[3], [3, 6], [3, 6, 8], [3, 7]])); stay = sorted(r.choice([[2, 3], [2, 3, 8], [2, 3, 5]]))

    def solve(w, h, gens, bits):
        g = [[int(bits[y * w + x]) for x in range(w)] for y in range(h)]
        for _ in range(gens):
            g = [[int(sum(g[(y + b) % h][(x + a) % w] for a in (-1, 0, 1) for b in (-1, 0, 1) if a or b) in (stay if g[y][x] else born)) for x in range(w)] for y in range(h)]
        return "".join(str(v) for row in g for v in row)
    rnd = lambda w, h, d=.35: "".join("1" if r.random() < d else "0" for _ in range(w * h))

    def put(w, h, cells):
        s = ["0"] * (w * h)
        for x, y in cells:
            s[(y % h) * w + x % w] = "1"
        return "".join(s)
    g1 = [(6, 6, 3, put(6, 6, [(2, 2), (3, 2), (2, 3), (3, 3)])), (7, 5, 1, put(7, 5, [(2, 2), (3, 2), (4, 2)])), (5, 5, 0, rnd(5, 5)), (8, 8, 4, "0" * 64)]
    g2 = [(8, 8, 9, put(8, 8, [(7, 7), (0, 7), (1, 7), (1, 6), (0, 5)])), (9, 6, 2, rnd(9, 6)), (6, 11, 5, rnd(6, 11))]
    g3 = [(1, 5, 2, "10110"), (2, 2, 1, "1101"), (2, 6, 3, rnd(2, 6, .5)), (1, 1, 1, "1"), (7, 1, 2, rnd(7, 1, .5))]
    g4 = [(32, 24, 60, rnd(32, 24)), (20, 20, 80, rnd(20, 20))]
    enc = lambda g: [(f"{w} {h} {n} {b}", solve(w, h, n, b)) for w, h, n, b in g]
    text = f"""# Artificial life on a fridge magnet

A fridge magnet with a small black-and-white screen runs a cellular automaton all day. Write its engine.

{CC.format(a='life.c')} A request is `w h steps cells`: width (1 to 32), height (1 to 32), number of steps (0 to 100), and w times h characters `0` or `1`, row by row from the top left. Answer the cells after that many steps, in the same form.

- Every cell has eight neighbour **positions**. The screen wraps: left of the first column is the last column, above the first row is the last row.
- On very narrow or very low screens, several neighbour positions can land on the same cell, or on the cell itself. Count every position, so such a cell counts more than once.
- A dead cell comes alive when its count is one of {born}. A live cell stays alive when its count is one of {stay}. Every other cell is dead in the next step.
- All cells change at the same moment.

Example: `7 5 1 {g1[1][3]}` gives `{solve(*g1[1])}`.
"""
    return {"text": text, "groups": [enc(g) for g in (g1, g2, g3, g4)]}


# ================================================================ JSON designs (a solution is planted first, then the limits are drawn around it)
@brief("gears", "Gear a kitchen timer down with four wheels", "Mechanical design", "gears.json",
       ["Teeth", "Exact ratio", "Box length", "Even wear", "Stock wheels"], "An exact gear ratio out of four wheels that also have to fit in the box.")
def _gears(r):
    while True:
        a, c = r.randint(12, 24), r.randint(12, 24); b, d = r.randint(30, 72), r.randint(30, 72)
        q = Fraction(b * d, a * c)
        if len({a, b, c, d}) == 4 and math.gcd(a, b) == 1 and math.gcd(c, d) == 1 and 4 < q < 15 and q.denominator <= 40:
            break
    box = a + b + c + d + r.randint(0, 3); big = max(b, d)

    def grade(x):
        if not isinstance(x, dict) or set(x) != {"a", "b", "c", "d"} or not all(_int(v) for v in x.values()):
            return [False] * 5
        A, B, C, D = (x[k] for k in "abcd"); ok = all(12 <= v <= 72 for v in (A, B, C, D))
        return [ok, ok and A * C * q == B * D, ok and A + B + C + D <= box, ok and math.gcd(A, B) == 1 and math.gcd(C, D) == 1, ok and len({A, B, C, D}) == 4 and max(A, B, C, D) <= big]
    text = f"""# Gear a kitchen timer down with four wheels

A wind-up kitchen timer needs a slow dial for its screen cover. Pick the tooth counts. Save `gears.json` with exactly four keys, `a`, `b`, `c` and `d`, each a whole number of teeth.

The spring turns wheel `a`. `a` drives `b`. `b` and `c` sit on one shaft. `c` drives `d`, which carries the dial.

- Every wheel has 12 to 72 teeth.
- The spring must turn exactly **{q.numerator}/{q.denominator}** times for one turn of the dial, so (b × d) / (a × c) = {q.numerator}/{q.denominator}. Close is not enough: the dial would drift.
- The box is short: a + b + c + d is at most {box}.
- For even wear, `a` and `b` have no common factor above 1, and neither do `c` and `d`.
- The stock box holds one wheel of each size, so all four counts differ, and its largest wheel has {big} teeth.

You can search for the answer in the workspace. Any set of wheels that meets all five checks passes.
"""
    return {"text": text, "grade": grade, "answer": {"a": a, "b": b, "c": c, "d": d}}


E24 = (10, 11, 12, 13, 15, 16, 18, 20, 22, 24, 27, 30, 33, 36, 39, 43, 47, 51, 56, 62, 68, 75, 82, 91)


@brief("divider", "Read a car battery with a three volt chip", "Analog electronics", "divider.json",
       ["Stock parts", "Never over range", "Uses the range", "Battery drain", "Noise filter"], "Two resistors and a capacitor against tolerance, battery drain and alternator noise.")
def _divider(r):
    vref = r.choice([2.5, 3.0, 3.3]); vmax = r.choice([15.5, 16.0, 18.0, 24.0]); R = [x * m for m in (0.1, 1, 10) for x in E24]; C = (1, 2.2, 4.7, 10, 22, 47, 100, 220)
    top = lambda a, b: vmax * b * 1.01 / (b * 1.01 + a * .99)
    fc = lambda a, b, c: 1e6 / (2 * math.pi * (a * b / (a + b)) * c)         # kohm and nF -> Hz
    cand = [(a, b) for a in R for b in R if .95 * vref <= top(a, b) <= vref and 20 <= a + b <= 900]
    a, b = r.choice(cand); cs = [c for c in C if 5 <= fc(a, b, c) <= 2000]; c = r.choice(cs or [100])
    f0 = fc(a, b, c); flo, fhi = round(f0 * .8, 1), round(f0 * 1.25, 1)
    iq = math.ceil(1000 * vmax / (a + b) * 1.04); vlow = math.floor(top(a, b) * .985 * 1000) / 1000
    stock = lambda v: type(v) in (int, float) and any(abs(v - x) < 1e-6 for x in R)

    def grade(x):
        if not isinstance(x, dict) or set(x) != {"r_top_kohm", "r_bottom_kohm", "c_nf"} or not all(type(v) in (int, float) and math.isfinite(v) and v > 0 for v in x.values()):
            return [False] * 5
        A, B, K = x["r_top_kohm"], x["r_bottom_kohm"], x["c_nf"]; ok = stock(A) and stock(B) and any(abs(K - v) < 1e-6 for v in C)
        return [ok, top(A, B) <= vref + 1e-9, top(A, B) >= vlow - 1e-9, 1000 * vmax / (A + B) <= iq + 1e-9, flo - 1e-6 <= fc(A, B, K) <= fhi + 1e-6]
    text = f"""# Read a car battery with a three volt chip

A screen in a gear-shift knob shows the battery voltage. Its chip reads 0 to {vref} V. Pick two resistors and a capacitor. Save `divider.json` with exactly three keys: `r_top_kohm`, `r_bottom_kohm` and `c_nf`, all plain numbers.

The top resistor goes from the battery to the chip's input. The bottom resistor and the capacitor go from that input to ground.

- Resistors come from the 1% E24 series: {', '.join(map(str, E24))}, times 0.1, 1 or 10, in kohm. Capacitors: {', '.join(map(str, C))} nF.
- Worst case means the battery at {vmax} V, the bottom resistor 1% high and the top resistor 1% low. Then the input sees V = {vmax} × 1.01·Rb / (1.01·Rb + 0.99·Rt). It must be **at most {vref} V** ...
- ... and **at least {vlow} V**, or the reading wastes the chip's range.
- With nominal parts, the current through both resistors at {vmax} V is at most {iq} µA (volts over kohm gives mA).
- With nominal parts, the filter corner 1 / (2·π·(Rt ∥ Rb)·C) is between {flo} and {fhi} Hz.

You can search for the parts in the workspace. Any set that meets all five checks passes.
"""
    return {"text": text, "grade": grade, "answer": {"r_top_kohm": round(a, 3), "r_bottom_kohm": round(b, 3), "c_nf": c}}


@brief("mallow", "Launch a marshmallow into a moving-day mug", "Experimental physics", "launch.json",
       ["Dial settings", "Clears the cat", "Under the lamp", "Drops in", "In the mug"], "Ballistics with a cat, a lamp and a mug in the way. Two whole numbers decide it.")
def _mallow(r):
    g = 981.0
    y = lambda x, a, v: x * math.tan(math.radians(a)) - g * x * x / (2 * (v * math.cos(math.radians(a))) ** 2)
    rim = r.randint(8, 14)

    def land(a, v):                                          # where it comes down through the rim height
        vy, vx = v * math.sin(math.radians(a)), v * math.cos(math.radians(a)); q = vy * vy - 2 * g * rim
        return None if q < 0 else (vx * (vy + math.sqrt(q)) / g, math.degrees(math.atan2(math.sqrt(q), vx)))
    while True:
        a, v = r.randint(40, 74), r.randint(420, 780); L = land(a, v)
        if L and 120 < L[0] < 420:
            break
    x0, st = L; mug = round(x0 + r.uniform(-2, 2), 1); cat = round(mug * r.uniform(.2, .45)); hc = math.floor(y(cat, a, v) - r.uniform(3, 9))
    apex = (v * math.sin(math.radians(a))) ** 2 / (2 * g); lamp = math.ceil(apex + r.uniform(3, 10)); steep = math.floor(st - r.uniform(1, 3))

    def grade(d):
        if not isinstance(d, dict) or set(d) != {"angle_deg", "speed_cm_s"} or not all(_int(z) for z in d.values()):
            return [False] * 5
        A, V = d["angle_deg"], d["speed_cm_s"]
        if not (20 <= A <= 80 and 200 <= V <= 900):
            return [False] * 5
        l = land(A, V)
        return [True, y(cat, A, V) >= hc, (V * math.sin(math.radians(A))) ** 2 / (2 * g) <= lamp, bool(l) and l[1] >= steep, bool(l) and abs(l[0] - mug) <= 3]
    text = f"""# Launch a marshmallow into a moving-day mug

A spoon with a screen shows how to aim it. Work out the aim. Save `launch.json` with exactly two keys, `angle_deg` and `speed_cm_s`, both whole numbers.

The marshmallow leaves the spoon at x = 0, height 0, at that angle above the table and that speed. Ignore air drag. Gravity is 981 cm/s². Heights are above the launch point, in cm.

- The spoon's dial goes from 20 to 80 degrees and from 200 to 900 cm/s.
- A cat sits at x = {cat}. The marshmallow must be at least {hc} cm high there.
- The lamp hangs low: the highest point of the flight is at most {lamp} cm.
- The rim of the mug is {rim} cm high. Coming down through that height, the marshmallow falls at least {steep} degrees below horizontal, or it bounces off the far rim.
- At that moment, its x is within 3 cm of the middle of the mug, at x = {mug}.

You can search for the settings in the workspace. Any aim that meets all five checks passes.
"""
    return {"text": text, "grade": grade, "answer": {"angle_deg": a, "speed_cm_s": v}}


@brief("seating", "Seat eight relatives without a fight", "Systems design", "table.json",
       ["Everyone once", "Feuds apart", "Inseparable", "Across the table", "Near the door"], "A constraint puzzle every family knows: who sits next to whom at the long dinner.")
def _seating(r):
    who = r.sample(["Aunt Doris", "Uncle Ray", "Grandma", "Cousin Lou", "Dad", "Mom", "Little Max", "Aunt Pearl", "Grandpa", "Cousin Bea", "Uncle Hank"], 8)
    s = r.sample(who, 8); adj = lambda o, a, b: (o.index(a) - o.index(b)) % 8 in (1, 7); opp = lambda o, a, b: (o.index(a) - o.index(b)) % 8 == 4
    pairs = [(a, b) for i, a in enumerate(who) for b in who[i + 1:]]
    feud = r.sample([p for p in pairs if not adj(s, *p)], 7); love = r.sample([p for p in pairs if adj(s, *p)], 3)
    face = r.sample([p for p in pairs if opp(s, *p)], 2); door = r.sample([n for n in who if s.index(n) in (0, 1, 7)], 2)

    def grade(d):
        if not isinstance(d, dict) or set(d) != {"seats"} or not isinstance(d["seats"], list) or len(d["seats"]) != 8 or not all(isinstance(n, str) for n in d["seats"]) or sorted(d["seats"]) != sorted(who):
            return [False] * 5
        o = d["seats"]
        return [True, not any(adj(o, *p) for p in feud), all(adj(o, *p) for p in love), all(opp(o, *p) for p in face), all(o.index(n) in (0, 1, 7) for n in door)]
    li = lambda ps: "; ".join(f"{a} and {b}" for a, b in ps)
    text = f"""# Seat eight relatives without a fight

Place cards with screens need a seating plan. Save `table.json` with exactly one key, `seats`: a list of eight names, for seats 0 to 7 in order around a round table. Seat 7 is next to seat 0. Seat 0 faces seat 4, 1 faces 5, 2 faces 6 and 3 faces 7.

The guests are {', '.join(who)}. Spell the names exactly like that.

- Everyone sits exactly once.
- These pairs are not talking and must not sit next to each other: {li(feud)}.
- These pairs insist on sitting next to each other: {li(love)}.
- These pairs want to face each other across the table: {li(face)}.
- {door[0]} and {door[1]} must be near the door, on seat 7, 0 or 1.

You can search for the plan in the workspace. Any plan that meets all five checks passes.
"""
    return {"text": text, "grade": grade, "answer": {"seats": s}}


@brief("badge", "Fit six parts on a name badge", "Circuit board layout", "badge.json",
       ["On the board", "No overlap", "Connector edge", "Hot and cold", "Short wires"], "A packing job on a tiny circuit board, with a hot chip and a shy antenna.")
def _badge(r):
    W, H = 60, 34
    while True:
        parts = {"screen": (r.randint(22, 28), r.randint(14, 18)), "battery": (r.randint(14, 20), r.randint(9, 12)), "chip": (8, 8), "antenna": (r.randint(8, 12), 4),
                 "charger": (6, r.randint(5, 7)), "button": (6, 6)}
        pos = {}
        for n, (w, h) in parts.items():
            for _ in range(300):
                x = W - w if n == "charger" else r.randint(1, W - w - 1); y = r.randint(1, H - h - 1)
                if all(x + w + 1 <= X or X + parts[m][0] + 1 <= x or y + h + 1 <= Y or Y + parts[m][1] + 1 <= y for m, (X, Y) in pos.items()):
                    pos[n] = (x, y); break
            else:
                break
        if len(pos) == 6:
            break
    ctr = lambda p, n: (p[n][0] + parts[n][0] / 2, p[n][1] + parts[n][1] / 2)
    man = lambda p, a, b: abs(ctr(p, a)[0] - ctr(p, b)[0]) + abs(ctr(p, a)[1] - ctr(p, b)[1])
    far = math.floor(man(pos, "chip", "antenna") - r.randint(0, 2)); w1, w2 = math.ceil(man(pos, "charger", "battery")) + 1, math.ceil(man(pos, "chip", "screen")) + 1

    def grade(d):
        if not isinstance(d, dict) or set(d) != set(parts) or not all(isinstance(v, list) and len(v) == 2 and all(_int(t) for t in v) for v in d.values()):
            return [False] * 5
        on = all(x >= 0 and y >= 0 and x + parts[n][0] <= W and y + parts[n][1] <= H for n, (x, y) in d.items()); ns = list(parts)
        gap = all(d[a][0] + parts[a][0] + 1 <= d[b][0] or d[b][0] + parts[b][0] + 1 <= d[a][0] or d[a][1] + parts[a][1] + 1 <= d[b][1] or d[b][1] + parts[b][1] + 1 <= d[a][1]
                  for i, a in enumerate(ns) for b in ns[i + 1:])
        return [on, gap, d["charger"][0] + parts["charger"][0] == W, man(d, "chip", "antenna") >= far, man(d, "charger", "battery") <= w1 and man(d, "chip", "screen") <= w2]
    text = f"""# Fit six parts on a name badge

The badge's circuit board is {W} mm wide and {H} mm high. Place the parts. Save `badge.json` with exactly six keys: `{'`, `'.join(parts)}`. Each value is the part's bottom-left corner `[x, y]` in whole millimetres from the bottom-left corner of the board. Parts cannot be turned.

{_table(['Part', 'Width (mm)', 'Height (mm)'], [[n, *wh] for n, wh in parts.items()])}

- Every part is completely on the board. Touching the edge is fine.
- Between each pair of parts there is at least 1 mm of space along x or along y.
- The charger's plug sticks out on the right, so the charger's right side is exactly on the right edge of the board.
- Distances are measured between part centres as |dx| + |dy|. The chip runs hot and noisy: it is at least {far} mm from the antenna.
- The charger is at most {w1} mm from the battery, and the chip at most {w2} mm from the screen.

You can search for a layout in the workspace. Any layout that meets all five checks passes.
"""
    return {"text": text, "grade": grade, "answer": {k: list(v) for k, v in pos.items()}}


@brief("coincell", "Make a coin cell last through the holidays", "Power design", "power.json",
       ["On the menu", "Battery life", "Budget", "Fresh enough", "Readable"], "Trading battery life against price, brightness and how often the screen wakes up.")
def _coincell(r):
    cells = {"CR2032": (225, .45), "CR2450": (600, .95), "CR2477": (1000, 1.6), "2xAAA": (1100, .8)}
    chips = {"tiny": (3.0, 2.1, .55), "fast": (9.0, .7, 1.1), "sleepy": (4.0, 1.4, 1.65)}              # active mA, sleep uA*..., price
    sleep = {"tiny": 9.0, "fast": 14.0, "sleepy": 1.5}; wake = {"tiny": 1.6, "fast": .5, "sleepy": .9}
    gl = list(range(1, 11))
    avg = lambda ch, ev, l, on: (chips[ch][0] * wake[ch] + (chips[ch][0] + 1.5 * l) * on) / ev + sleep[ch] / 1000
    life = lambda ce, ch, ev, l, on: cells[ce][0] * .85 / avg(ch, ev, l, on) / 24
    price = lambda ce, ch: cells[ce][1] + chips[ch][2]
    allx = [(ce, ch, ev, l, on) for ce in cells for ch in chips for ev in range(30, 1801, 30) for l in gl for on in (1, 2, 3, 4, 5)]
    while True:
        p = r.choice(allx); d = life(*p)
        if 45 < d < 420 and p[3] >= 3 and p[4] >= 2 and p[2] <= 900:
            break
    ce, ch, ev, l, on = p; days = math.floor(d * .97); money = round(price(ce, ch) + .04, 2); bright = l * on

    def grade(x):
        ks = {"cell", "chip", "every_s", "light", "show_s"}
        if not isinstance(x, dict) or set(x) != ks or x["cell"] not in list(cells) or x["chip"] not in list(chips) or not all(_int(x[k]) for k in ("every_s", "light", "show_s")):
            return [False] * 5
        if not (10 <= x["every_s"] <= 3600 and 1 <= x["light"] <= 10 and 1 <= x["show_s"] <= 5):
            return [False] * 5
        q = (x["cell"], x["chip"], x["every_s"], x["light"], x["show_s"])
        return [True, life(*q) >= days, price(q[0], q[1]) <= money + 1e-9, q[2] <= ev, q[3] * q[4] >= bright]
    text = f"""# Make a coin cell last through the holidays

A fruitcake tin has a screen that wakes up now and then to say how old the fruitcake is. Choose its parts and its habits. Save `power.json` with exactly five keys: `cell` and `chip` (names from the tables), and the whole numbers `every_s` (10 to 3600), `light` (1 to 10) and `show_s` (1 to 5).

{_table(['Cell', 'Capacity (mAh)', 'Price ($)'], [[n, *v] for n, v in cells.items()])}

{_table(['Chip', 'Awake (mA)', 'Wake-up time (s)', 'Asleep (µA)', 'Price ($)'], [[n, chips[n][0], wake[n], sleep[n], chips[n][2]] for n in chips])}

Once every `every_s` seconds the chip wakes up, then shows the screen for `show_s` seconds. The average current in mA is

`(awake × wake_up_time + (awake + 1.5 × light) × show_s) / every_s + asleep / 1000`

with `awake` in mA and `asleep` in µA. Only 85% of a cell's capacity is usable, so the life in days is `0.85 × capacity / average / 24`.

- The cell, the chip and the three numbers are on the menu.
- It lasts at least **{days} days**.
- Cell and chip together cost at most **${money:.2f}**.
- It wakes up at least every {ev} seconds: `every_s` is at most {ev}.
- People have to see it: `light × show_s` is at least {bright}.

You can search for the design in the workspace. Any design that meets all five checks passes.
"""
    return {"text": text, "grade": grade, "answer": {"cell": ce, "chip": ch, "every_s": ev, "light": l, "show_s": on}}


# ================================================================ Python programs
@brief("pixels", "Squeeze a photo frame into two bytes a pixel", "Display firmware", "pixels.py",
       ["Pack", "Unpack", "Both directions", "Byte order", "Bad input"], "Packing full-color pixels into sixteen bits, with rounding that has to be exact.")
def _pixels(r):
    big = r.random() < .5; name = "big-endian (high byte first)" if big else "little-endian (low byte first)"; bo = "big" if big else "little"
    pk = lambda px: "".join((((p[0] * 31 + 127) // 255 << 11) | ((p[1] * 63 + 127) // 255 << 5) | (p[2] * 31 + 127) // 255).to_bytes(2, bo).hex() for p in px)

    def un(h):
        o = []
        for i in range(0, len(h), 4):
            v = int.from_bytes(bytes.fromhex(h[i:i + 4]), bo); a, b, c = v >> 11, v >> 5 & 63, v & 31
            o.append([a << 3 | a >> 2, b << 2 | b >> 4, c << 3 | c >> 2])
        return o
    rp = lambda n: [[r.randint(0, 255) for _ in range(3)] for _ in range(n)]
    P = lambda px: ({"pack": px}, pk(px)); U = lambda h: ({"unpack": h}, un(h))
    hx = lambda n: "".join(r.choice("0123456789abcdef") for _ in range(4 * n))
    g = [[P([[255, 255, 255]]), P([[0, 0, 0], [255, 0, 0]]), P(rp(6)), P([[4, 2, 4], [5, 3, 5], [12, 6, 12]]), P(rp(40))],
         [U("ffff0000"), U(hx(5)), U(hx(30)), U(hx(3).upper())], [P([]), U(""), U(pk(rp(9))), P(un(hx(9)))],
         [P([[0, 255, 0]]), P([[0, 4, 0]]), P([[8, 0, 0]]), U("0800"), U("0008")],
         [({"pack": [[256, 0, 0]]}, None), ({"pack": [[1, 2]]}, None), ({"pack": [[1, -1, 3]]}, None), ({"unpack": "fff"}, None), ({"unpack": "zzzz"}, None), ({"unpack": "ff ff0"}, None), ({"pack": [[1, 2, 3.5]]}, None)]]
    text = f"""# Squeeze a photo frame into two bytes a pixel

A tiny photo frame stores pixels as RGB565. Write the converter. {PY.format(a='pixels.py')}

- `{{"pack": [[r, g, b], ...]}}` returns one lower-case hex string, four digits per pixel. Each colour is a whole number from 0 to 255.
- Red and blue are scaled to 5 bits as `(c * 31 + 127) // 255`, green to 6 bits as `(c * 63 + 127) // 255`. Red goes in the top 5 bits of the 16-bit word, green in the middle 6, blue in the bottom 5.
- Every word is written **{name}**.
- `{{"unpack": "hex"}}` returns the list of `[r, g, b]`. A 5-bit value `v` becomes `(v << 3) | (v >> 2)`, a 6-bit value becomes `(v << 2) | (v >> 4)`. Upper-case and lower-case digits are both fine.
- An empty list packs to `""` and an empty string unpacks to `[]`.
- Return `null` for bad input: a pixel without exactly three colours, a colour that is not a whole number or is out of range, a hex string with other characters or with a length that is not a multiple of four.

Example: `{{"pack": [[255, 128, 0]]}}` returns `"{pk([[255, 128, 0]])}"`.
"""
    return {"text": text, "groups": g}


@brief("digits", "Drive a calculator's digits by hand", "Display firmware", "digits.py",
       ["Plain numbers", "Decimal points", "Right-aligned", "Too long", "Not a number"], "Turning text into the glowing bars of a seven-segment display, dots included.")
def _digits(r):
    base = {"0": "abcdef", "1": "bc", "2": "abdeg", "3": "abcdg", "4": "bcfg", "5": "acdfg", "6": "acdefg", "7": "abc", "8": "abcdefg", "9": "abcdfg", "-": "g", "E": "adefg", " ": ""}
    order = list("abcdefg"); r.shuffle(order); bit = {s: i for i, s in enumerate(order)}; n = r.choice([6, 8])
    val = {c: sum(1 << bit[s] for s in v) for c, v in base.items()}

    def solve(t):
        o = []
        for c in t:
            if c == ".":
                if not o or o[-1] & 128:
                    o.append(128)
                else:
                    o[-1] |= 128
            elif c in val:
                o.append(val[c])
            else:
                return None
        return [val["-"]] * n if len(o) > n else [0] * (n - len(o)) + o
    q = lambda *a: [({"show": t}, solve(t)) for t in a]
    num = lambda k: "".join(r.choice("0123456789") for _ in range(k))
    g = [q("1234567890"[:n], num(n), num(n), "-" + num(n - 1)), q("3.14159"[:n + 1], "12.5" + num(n - 3), "1.2.3" + num(n - 3), num(n) + "."), q("7", "-42", "", "0.5", "E 3"),
         q(num(n + 1), num(n - 1) + "..5", "-" + num(n) + ".5", " " * (n + 1)), q("12a", "1,5", "e5", ".", "..", "+1", "3 .5")]
    text = f"""# Drive a calculator's digits by hand

A wallet with a calculator display needs its display driver. {PY.format(a='digits.py')}

`{{"show": "text"}}` returns a list of exactly {n} numbers, one per digit position from left to right.

- The seven bars of a digit are the usual a to g: a on top, b upper right, c lower right, d at the bottom, e lower left, f upper left, g in the middle. On this board they are wired to these bits: {', '.join(f'{s} = {1 << bit[s]}' for s in 'abcdefg')}. The decimal point is 128. A position's number is the sum of what is lit.
- The characters are lit like this: {', '.join(f'`{c}` {v}' for c, v in base.items() if v)}. A space lights nothing.
- A `.` lights the decimal point of the position before it. If there is no position before it, or that one already has its decimal point lit, the `.` takes a new position of its own (128).
- Shorter text is right-aligned, with dark positions (0) on the left. Empty text is all dark.
- If the text needs more than {n} positions, show `-` on all {n} positions.
- Any other character makes the answer `null`, even if the text is also too long.

Example: `{{"show": "-4.2"}}` returns `{json.dumps(solve('-4.2'))}`.
"""
    return {"text": text, "groups": g}


@brief("kettle", "Keep the gravy at the right temperature", "Control engineering", "heat.py",
       ["Push", "Memory", "Damping", "No wind-up", "Two dinners"], "A PID controller that must not wind itself up while the heater is at its limit.")
def _kettle(r):
    kp, ki, kd = r.choice([2, 3, 4]), r.choice([.1, .2, .25]), r.choice([1, 1.5, 2]); dt = r.choice([1, 2])

    def solve(sp, temps, gains=None):
        a, b, c = gains or (kp, ki, kd); I = 0.0; prev = None; o = []
        for t in temps:
            e = sp - t; D = 0.0 if prev is None else -(t - prev) / dt; nI = I + e * dt; u = a * e + b * nI + c * D
            if (u > 100 and e > 0) or (u < 0 and e < 0):
                nI = I; u = a * e + b * nI + c * D
            I = nI; prev = t; o.append(round(min(100.0, max(0.0, u)), 6))
        return o
    q = lambda sp, ts, g=None: ({"target": sp, "temps": ts, **({"gains": list(g)} if g else {})}, solve(sp, ts, g))
    ramp = lambda a, b, n: [round(a + (b - a) * i / (n - 1) + r.uniform(-.4, .4), 2) for i in range(n)]
    g = [[q(70, ramp(60, 69, 8), (kp, 0, 0)), q(65, [65, 66, 64, 50], (kp, 0, 0))], [q(70, [68, 68, 68, 69, 69, 70, 71], (0, ki, 0)), q(70, ramp(66, 71, 12), (1, ki, 0))],
         [q(70, ramp(62, 72, 10), (1, 0, kd)), q(60, [55, 58, 58, 57], (2, 0, kd))], [q(80, [20] * 12 + ramp(30, 84, 14)), q(60, [90] * 8 + ramp(85, 55, 14)), q(95, ramp(15, 97, 40))],
         [q(72, ramp(60, 73, 15)), q(55, ramp(58, 50, 15)), q(70, []), q(70, [70])]]
    text = f"""# Keep the gravy at the right temperature

A gravy boat with a heater and a screen needs its controller. {PY.format(a='heat.py')}

`{{"target": T, "temps": [t0, t1, ...]}}` returns the list of heater powers in percent, one per temperature. Readings are {dt} s apart. An optional `"gains": [kp, ki, kd]` replaces the normal gains, which are kp = {kp}, ki = {ki}, kd = {kd}.

For every reading `t`, with a sum `I` that starts at 0 for each request:

1. The error is `e = T - t`.
2. The rate is `D = -(t - previous t) / {dt}`, or 0 for the first reading.
3. Try the new sum `J = I + e * {dt}` and the power `u = kp*e + ki*J + kd*D`.
4. If `u` is above 100 while `e` is above 0, or below 0 while `e` is below 0, the heater is already at its limit: forget `J`, keep the old sum, and use `u = kp*e + ki*I + kd*D`. Otherwise the sum becomes `J`.
5. The answer for this reading is `u` limited to 0 to 100.

Answers within 0.001 are fine. No readings gives an empty list.

Example: `{json.dumps(q(70, [60, 66, 69.5])[0])}` returns `{json.dumps(q(70, [60, 66, 69.5])[1])}`.
"""
    return {"text": text, "groups": g}


@brief("elevator", "Teach an elevator some manners", "Control software", "lift.py",
       ["One trip", "Turning round", "Calls on the way", "Busy building", "Nobody home"], "An elevator that has to finish its direction before it turns, with calls coming in.")
def _elevator(r):
    top = r.choice([12, 15, 20])

    def solve(floor, calls):
        t = 0; todo = set(); cs = sorted(calls, key=lambda c: c[0]); i = 0; d = 0; stops = []
        while True:
            while i < len(cs) and cs[i][0] <= t:
                todo.add(cs[i][1]); i += 1
            if floor in todo:
                stops.append([t, floor]); todo.discard(floor); t += 3
                continue
            if not todo:
                if i >= len(cs):
                    return stops
                d = 0; t = cs[i][0]
                continue
            up = any(f > floor for f in todo); dn = any(f < floor for f in todo)
            if d == 0:
                m = min(abs(f - floor) for f in todo); d = 1 if floor + m in todo else -1
            elif d == 1 and not up:
                d = -1
            elif d == -1 and not dn:
                d = 1
            floor += d; t += 1
    rc = lambda n, tm: [[r.randint(0, tm), r.randint(0, top)] for _ in range(n)]
    q = lambda f, c: ({"floor": f, "calls": c}, solve(f, c))
    g = [[q(0, [[0, 5]]), q(7, [[4, 2]]), q(3, [[0, 3]])], [q(5, [[0, 8], [0, 3]]), q(5, [[0, 7], [0, 3]]), q(4, [[0, 6], [0, 2], [0, 9]])],
         [q(0, [[0, 10], [2, 6], [9, 3]]), q(0, [[0, 6], [4, 5], [6, 6], [7, 6]]), q(top, [[0, 1], [3, top], [5, top - 6]])], [q(r.randint(0, top), rc(14, 60)) for _ in range(5)],
         [q(2, []), q(0, [[0, 4], [50, 4], [90, 0]]), q(6, rc(4, 200))]]
    text = f"""# Teach an elevator some manners

An elevator button panel with a screen needs its brain. The building has floors 0 to {top}. {PY.format(a='lift.py')}

`{{"floor": f, "calls": [[time, floor], ...]}}` returns the list of stops `[time, floor]` in the order they happen. The elevator starts at time 0, idle, on floor `f`. Calls may come in any order in the list.

At every moment it does the first of these that applies:

1. Every call whose time is now or earlier is added to the set of wanted floors. A floor that is already wanted is not added twice.
2. If the current floor is wanted, it stops: record `[now, floor]`, remove the floor from the set, and spend 3 seconds there. Then start again at 1. A call for this floor that arrives during those 3 seconds, or right at their end, makes a new stop.
3. If no floor is wanted, it becomes idle and waits until the time of the next call, then starts again at 1. With no more calls it is finished.
4. Otherwise it moves one floor, which takes 1 second, then starts again at 1. An idle elevator first chooses the direction of the nearest wanted floor, and up if two are equally near. A moving elevator keeps its direction as long as any wanted floor lies that way, and turns round when there is none. Stopping at a floor does not change its direction.

Example: `{json.dumps(q(5, [[0, 8], [0, 3], [1, 6]])[0])}` returns `{json.dumps(q(5, [[0, 8], [0, 3], [1, 6]])[1])}`.
"""
    return {"text": text, "groups": g}


@brief("shelf", "Will the shelf hold the bowling trophies", "Structural engineering", "shelf.py",
       ["One trophy", "Full shelf", "On the brackets", "Worst spot", "Bad input"], "Bracket forces and the worst bending spot of a shelf, worked out exactly.")
def _shelf(r):
    wmax = r.choice([8, 12, 20])

    def solve(L, loads, w):
        if type(L) not in (int, float) or L <= 0 or w < 0 or any(not 0 <= x <= L or f <= 0 for x, f in loads):
            return None
        L, w = Fraction(str(L)), Fraction(str(w)); ls = [(Fraction(str(x)), Fraction(str(f))) for x, f in loads]
        R = sum((f * x for x, f in ls), Fraction(0)) / L + w * L / 2; Q = sum((f for _, f in ls), Fraction(0)) + w * L - R
        M = lambda x: Q * x - w * x * x / 2 - sum(f * (x - a) for a, f in ls if a < x)
        pts = sorted({Fraction(0), L, *[a for a, _ in ls]}); xs = set(pts)
        if w:
            for a, b in zip(pts, pts[1:]):
                z = (Q - sum((f for c, f in ls if c <= a), Fraction(0))) / w
                if a < z < b:
                    xs.add(z)
        best = max(M(x) for x in xs); at = min(x for x in xs if M(x) == best)
        return {"left": float(Q), "right": float(R), "moment": float(best), "at": float(at)}
    q = lambda L, loads, w=0: ({"length": L, "loads": loads, "board": w}, solve(L, loads, w))
    rl = lambda L, n: [[round(r.uniform(.05, L - .05), 2), r.randint(2, 60)] for _ in range(n)]
    g = [[q(2, [[1, 40]]), q(1.5, [[.4, 25]]), q(3, rl(3, 1))], [q(2.4, rl(2.4, 4)), q(1.8, rl(1.8, 6)), q(3, rl(3, 3), r.randint(2, wmax))], [q(2, [[0, 30], [2, 50]]), q(2, [[0, 30], [1.2, 10]], 4), q(1, [])],
         [q(2, [], 10), q(3, [[1, 20], [2, 20]]), q(2.5, rl(2.5, 5), wmax), q(4, [[3.5, 80]], wmax)],
         [q(0, []), q(2, [[2.5, 10]]), q(2, [[-.1, 10]]), q(2, [[1, 0]]), q(2, [[1, 5]], -1)]]
    text = f"""# Will the shelf hold the bowling trophies

A shelf with a screen on its front edge shows how badly it is overloaded. Write the sums behind it. {PY.format(a='shelf.py')}

`{{"length": L, "loads": [[x, F], ...], "board": w}}` describes a shelf of L metres that rests freely on a bracket at each end. Each load is F newtons at x metres from the left end. The board itself weighs w newtons per metre, spread evenly. Return an object with four numbers:

- `left` and `right`: the upward force of each bracket.
- `moment`: the largest bending moment anywhere on the shelf, in newton metres. At a point x it is `left` times x, minus F times (x - a) for each load at a left of x, minus w times x squared over 2.
- `at`: where that largest moment is, in metres. If it is the same at several places, give the one nearest to the left end.

With a board weight, the largest moment can lie between two loads. A load exactly on a bracket goes straight into that bracket. With no loads and no board weight, all four numbers are 0.

Return `null` if L is not above 0, w is below 0, a load is not above 0, or a load is off the shelf. Answers within 0.001 are fine.

Example: `{json.dumps(q(2, [[.5, 40]])[0])}` returns `{json.dumps(q(2, [[.5, 40]])[1])}`.
"""
    return {"text": text, "groups": g}


@brief("barcode", "Print the barcode for a smart plunger", "Instrument software", "barcode.py",
       ["Check digit", "Draw the bars", "Scan the bars", "Upside down", "Smudged"], "Drawing a shop barcode bar by bar, then reading one that was scanned upside down.")
def _barcode(r):
    L = ["0001101", "0011001", "0010011", "0111101", "0100011", "0110001", "0101111", "0111011", "0110111", "0001011"]
    R_ = ["".join("10"[int(c)] for c in x) for x in L]; G = [x[::-1] for x in R_]
    par = ["LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG", "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL"]
    ck = lambda s: str(-sum(int(c) * (3 if i % 2 else 1) for i, c in enumerate(s)) % 10)

    def bars(s):
        return "101" + "".join((L if p == "L" else G)[int(c)] for c, p in zip(s[1:7], par[int(s[0])])) + "01010" + "".join(R_[int(c)] for c in s[7:]) + "101"

    def one(b):
        if len(b) != 95 or set(b) - {"0", "1"} or b[:3] != "101" or b[45:50] != "01010" or b[92:] != "101":
            return None
        p = ""; o = ""
        for i in range(6):
            x = b[3 + 7 * i:10 + 7 * i]
            if x in L: p += "L"; o += str(L.index(x))
            elif x in G: p += "G"; o += str(G.index(x))
            else: return None
        for i in range(6):
            x = b[50 + 7 * i:57 + 7 * i]
            if x not in R_: return None
            o += str(R_.index(x))
        if p not in par: return None
        s = str(par.index(p)) + o
        return s if ck(s[:12]) == s[12] else None
    scan = lambda b: one(b) or one(b[::-1]); c12 = lambda: "".join(r.choice("0123456789") for _ in range(12)); full = lambda: (lambda s: s + ck(s))(c12())

    def flip(b, i):
        return b[:i] + "10"[int(b[i])] + b[i + 1:]
    bad = full(); wrong = bad[:12] + str((int(bad[12]) + r.randint(1, 9)) % 10); B = [bars(full()) for _ in range(9)]
    g = [[({"check": s}, s + ck(s)) for s in (c12(), c12(), "000000000000", c12())], [({"draw": s}, bars(s + ck(s))) for s in ("0" + c12()[1:], c12(), c12(), "9" + c12()[1:])],
         [({"scan": b}, scan(b)) for b in B[:4]], [({"scan": b[::-1]}, scan(b)) for b in B[4:7]],
         [({"scan": flip(B[7], r.randint(3, 40))}, None), ({"scan": bars(wrong)}, None), ({"scan": B[8][:-1]}, None), ({"scan": flip(B[8], 46)}, None), ({"check": "12345"}, None), ({"draw": "12345678901x"}, None)]]
    g[4][0] = (g[4][0][0], scan(g[4][0][0]["scan"]))
    text = f"""# Print the barcode for a smart plunger

The plunger is going on sale, so it needs an EAN-13 barcode, and the till has to read it. {PY.format(a='barcode.py')}

- `{{"check": "12 digits"}}` returns the 13-digit string with the check digit added. Counting from the left, digits 1, 3, 5, ... count once and digits 2, 4, 6, ... count three times. The check digit brings that sum up to a multiple of 10.
- `{{"draw": "12 digits"}}` adds the check digit and returns the 95 modules as a string, `1` for black and `0` for white.
- `{{"scan": "modules"}}` returns the 13 digits, or `null` if it is not a valid barcode. The scanner may have read it **upside down**, which reverses the whole string.

{_table(['Digit', 'L code', 'Left pattern when it is the first digit'], [[i, L[i], par[i]] for i in range(10)])}

The R code of a digit is its L code with every 0 and 1 swapped. The G code is its R code read backwards. The barcode is `101`, then digits 2 to 7 in L or G code, then `01010`, then digits 8 to 13 in R code, then `101`. The first digit is not drawn: it decides which of digits 2 to 7 use L and which use G, as the pattern column says from left to right.

A scan is valid only if the length, the three guard patterns, every digit code, the L and G pattern and the check digit are all right. Return `null` when `check` or `draw` does not get exactly 12 digits.

Example: `{{"check": "400638133393"}}` returns `"{'400638133393' + ck('400638133393')}"`.
"""
    return {"text": text, "groups": g}


MORSE = dict(zip("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789", ".- -... -.-. -.. . ..-. --. .... .. .--- -.- .-.. -- -. --- .--. --.- .-. ... - ..- ...- .-- -..- -.-- --.. ----- .---- ..--- ...-- ....- ..... -.... --... ---.. ----.".split()))


@brief("morse", "Read a flashlight from across the lake", "Signal processing", "morse.py",
       ["Letters", "Words", "Shaky hand", "Numbers", "Nonsense"], "Decoding flashes of light from somebody with a shaky thumb.")
def _morse(r):
    unit = r.choice([100, 120, 150]); back = {v: k for k, v in MORSE.items()}

    def solve(fl):
        out_, cur = "", ""
        for i, (on, off) in enumerate(fl):
            cur += "." if on < 2 * unit else "-"
            last = i == len(fl) - 1
            if last or off >= 2 * unit:
                out_ += back.get(cur, "?"); cur = ""
                if not last and off >= 5 * unit:
                    out_ += " "
        return out_

    def send(msg, j=0.0):
        k = lambda n: int(n * unit * (1 + r.uniform(-j, j))); fl = []; ws = msg.split(" ")
        for wi, w in enumerate(ws):
            for ci, c in enumerate(w):
                code = MORSE.get(c, c.replace("_", "-")) if len(c) == 1 and c in MORSE else "......"
                for si, s in enumerate(code):
                    end = si == len(code) - 1
                    fl.append([k(1 if s == "." else 3), k(1) if not end else k(3) if ci < len(w) - 1 else k(7)])
        return fl
    q = lambda fl: ({"flashes": fl}, solve(fl)); u = unit
    msgs = r.sample(["BRING CHIPS", "THE FISH ARE WINNING", "SEND A BIGGER BOAT", "WE ATE THE BAIT", "WHO TOOK MY PANTS", "THE GOAT IS DRIVING", "NEED DRY SOCKS", "CANOE IS A SUBMARINE NOW"], 5)
    g = [[q(send(c)) for c in ("SOS", "E", "QUIZ")], [q(send(m)) for m in msgs[:3]], [q(send(m, .24)) for m in msgs[3:]] + [q([[2 * u - 1, 2 * u - 1], [2 * u, 2 * u], [u, 5 * u - 1], [u, 5 * u], [u, 9]])],
         [q(send("MEET AT 1930")), q(send("2 BEERS 5 FISH 0 PLAN", .2)), q(send("867"))], [q([]), q(send("A#B")), q([[u, u]] * 9), q([[9999, 0]])]]
    text = f"""# Read a flashlight from across the lake

A flashlight with a screen shows what the other flashlight is saying. Write the decoder for Morse code. {PY.format(a='morse.py')}

`{{"flashes": [[on, off], ...]}}` returns the message as one JSON string, not an object. Every pair is the length of a flash and of the darkness after it, in milliseconds.

- One unit is {unit} ms. A flash shorter than {2 * unit} ms is a dot. Any other flash is a dash.
- Darkness shorter than {2 * unit} ms stays within a letter. From {2 * unit} ms on it ends the letter. From {5 * unit} ms on it ends the letter and also the word, which adds one space.
- The darkness after the last flash means nothing: the last flash always ends its letter, with no space after it.
- A group of dots and dashes that is no letter or digit becomes `?`.
- No flashes gives an empty string.

The code is the international one: {', '.join(f'{k} `{v}`' for k, v in MORSE.items())}. Answer in capitals.

Example: `{json.dumps(q(send('HI A'))[0])}` returns `"HI A"`.
"""
    return {"text": text, "groups": g}


@brief("bins", "A trash can that knows what day it is", "Calendar software", "bins.py",
       ["Trash week", "Recycling week", "Holidays", "New Year", "Not a date"], "Trash days, recycling weeks and holidays, the calendar problem on every street.")
def _bins(r):
    wd = r.randint(0, 4); names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]; a0 = date(2026, 1, 5) + timedelta(days=wd + 7 * r.randint(0, 1))

    def solve(ds, hol):
        try:
            d = date.fromisoformat(ds) if re.fullmatch(r"\d{4}-\d\d-\d\d", ds) else None
        except ValueError:
            d = None
        if d is None:
            return None
        hs = {date.fromisoformat(h) for h in hol}; res = {}
        for key, step in (("trash", 7), ("recycling", 14)):
            n = a0 + timedelta(days=step * ((d - a0).days // step - 1))
            while True:
                mon = n - timedelta(days=wd); real = n + timedelta(days=1) if any(mon + timedelta(days=i) in hs for i in range(wd + 1)) else n
                if real >= d:
                    res[key] = real.isoformat(); break
                n += timedelta(days=step)
        return res
    q = lambda d, h=(): ({"today": d.isoformat() if isinstance(d, date) else d, "holidays": [x.isoformat() for x in h]}, solve(d.isoformat() if isinstance(d, date) else d, [x.isoformat() for x in h]))
    rd = lambda: date(2026, 2, 1) + timedelta(days=r.randint(0, 900)); near = lambda n, o: a0 + timedelta(days=7 * n + o)
    g = [[q(rd()) for _ in range(4)] + [q(near(9, 0)), q(near(9, 1))], [q(near(n, o)) for n, o in ((10, 0), (11, 0), (11, 1), (24, -3), (25, -3))],
         [q(near(12, -1), [near(12, 0)]), q(near(12, 1), [near(12, 0)]), q(near(14, 0), [near(14, -wd)]), q(near(15, -wd), [near(15, 1)]), q(near(16, 2), [near(16, 0), near(17, 0), near(18, -wd)])],
         [q(date(2026, 12, 29), [date(2026, 12, 25), date(2027, 1, 1)]), q(date(2027, 12, 31), [date(2028, 1, 3)]), q(date(2028, 2, 28)), q(date(2028, 2, 29))], [q("2026-02-30"), q("tomorrow"), q("2026-13-01"), q("26-01-05")]]
    text = f"""# A trash can that knows what day it is

The lid of a trash can shows when to roll it out. {PY.format(a='bins.py')}

`{{"today": "YYYY-MM-DD", "holidays": ["YYYY-MM-DD", ...]}}` returns `{{"trash": "YYYY-MM-DD", "recycling": "YYYY-MM-DD"}}`: the next collection of each, today included.

- Trash is collected every {names[wd]}.
- Recycling is collected every **second** {names[wd]}. One of those is {a0.isoformat()}, and it goes on every 14 days before and after that.
- A week runs from Monday to Sunday. If any day from that week's Monday up to and including its {names[wd]} is a holiday, that week's collections happen one day later, on {(names + ['Saturday'])[wd + 1]}. Two holidays in a week still mean one day. Holidays later in the week change nothing.
- A delayed collection counts until its real day: if it was moved to {(names + ['Saturday'])[wd + 1]} and today is {(names + ['Saturday'])[wd + 1]}, the answer is today.
- All holidays in the list are valid dates. If `today` is not a real date in the form YYYY-MM-DD, return `null`.

Example: `{json.dumps(q(near(12, -1), [near(12, 0)])[0])}` returns `{json.dumps(q(near(12, -1), [near(12, 0)])[1])}`.
"""
    return {"text": text, "groups": g}


@brief("vacuum", "Get a robot vacuum home before the battery dies", "Robotics", "home.py",
       ["Open floor", "Furniture", "Slow turns", "Big house", "Locked in"], "Finding the cheapest way home when turning costs more than driving.")
def _vacuum(r):
    turn = r.choice([2, 3, 4]); rug = r.choice([3, 4, 5])

    def solve(G):
        import heapq
        H, W = len(G), len(G[0]); s = next((y, x) for y in range(H) for x in range(W) if G[y][x] == "S"); D = ((-1, 0), (0, 1), (1, 0), (0, -1)); q = [(0, *s, 0)]; seen = set()
        while q:
            c, y, x, d = heapq.heappop(q)
            if (y, x, d) in seen:
                continue
            seen.add((y, x, d))
            if G[y][x] == "H":
                return c
            for e in ((d + 1) % 4, (d + 3) % 4):
                heapq.heappush(q, (c + turn, y, x, e))
            Y, X = y + D[d][0], x + D[d][1]
            if 0 <= Y < H and 0 <= X < W and G[Y][X] != "#":
                heapq.heappush(q, (c + (rug if G[Y][X] == "~" else 1), Y, X, d))
        return None

    def room(h, w, wall, rugs):
        c = [["#" if r.random() < wall else "~" if r.random() < rugs else "." for _ in range(w)] for _ in range(h)]
        (a, b), (e, f) = r.sample([(y, x) for y in range(h) for x in range(w)], 2); c[a][b] = "S"; c[e][f] = "H"
        return ["".join(x) for x in c]

    def good(*a):
        while True:
            g_ = room(*a)
            if solve(g_):
                return g_
    q = lambda G: ({"floor": G}, solve(G))
    g = [[q(["S.H"]), q(["H", ".", "S"]), q(["S", ".", "H"]), q(good(5, 6, 0, 0))], [q(good(6, 8, .25, 0)) for _ in range(3)], [q(good(7, 9, .15, .35)) for _ in range(4)] + [q(["S~~~H", "....."])],
         [q(good(30, 40, .22, .2)), q(good(40, 40, .28, .1))], [q(["S#H"]), q(["S.#.", "..##", "###H"]), q(["#S#", "###", "H.."])]]
    text = f"""# Get a robot vacuum home before the battery dies

A robot vacuum with a screen shows how much battery the way home costs. {PY.format(a='home.py')}

`{{"floor": ["row", "row", ...]}}` returns the smallest cost to get from `S` to `H`, or `null` if there is no way. All rows have the same length, at most 40 by 40.

- `S` is the robot and `H` its home. `.` is bare floor, `~` is rug and `#` is furniture. The robot cannot leave the map or enter furniture.
- The robot starts facing **up**, towards the first row.
- Driving one square forward costs 1, or {rug} if the square it drives **onto** is rug. It cannot drive backwards or sideways.
- Turning 90 degrees on the spot costs {turn}. Turning all the way round is two turns.
- It is home as soon as it is on `H`, whichever way it faces.

Example: `{{"floor": ["S.H"]}}` returns `{solve(['S.H'])}`: one turn to the right and two squares.
"""
    return {"text": text, "groups": g}


@brief("fever", "A soup spoon that knows it is too hot", "Sensor calibration", "spoon.py",
       ["On the table", "In between", "Off the ends", "Broken wire", "Spikes"], "A thermistor, a calibration table and a sensor that now and then lies.")
def _fever(r):
    raw = sorted(r.sample(range(300, 3800), 7), reverse=True)
    while min(a - b for a, b in zip(raw, raw[1:])) < 150:
        raw = sorted(r.sample(range(300, 3800), 7), reverse=True)
    tc = [0, 15, 30, 45, 60, 80, 100]; lo, hi = r.randint(30, 80), r.randint(4000, 4060)

    def conv(v):
        if v >= raw[0]: return Fraction(0)
        if v <= raw[-1]: return Fraction(100)
        for (a, b), (x, y) in zip(zip(raw, raw[1:]), zip(tc, tc[1:])):
            if b <= v <= a:
                return Fraction(x) + Fraction((a - v) * (y - x), a - b)

    def solve(xs):
        good_ = []; o = []
        for v in xs:
            if v < lo or v > hi:
                o.append("ERR"); good_ = []; continue
            good_ = (good_ + [v])[-3:]; o.append(float(conv(sorted(good_)[len(good_) // 2] if len(good_) != 2 else min(good_))))
        return o
    q = lambda xs: ({"raw": xs}, solve(xs)); rr = lambda n: [r.randint(raw[-1], raw[0]) for _ in range(n)]
    g = [[q([v]) for v in raw], [q([v]) for v in rr(6)], [q([raw[0] + 20]), q([raw[-1] - 30]), q([hi]), q([lo])], [q([lo - 1]), q([hi + 1, 0, 4095]), q(rr(3) + [4095] + rr(3)), q([])],
         [q([1500, 1510, hi, 1520, 1505, lo, 1498]), q(rr(12)), q([2000, 3000]), q([3000, 2000, 2500, 0, 1800, 2600])]]
    text = f"""# A soup spoon that knows it is too hot

A spoon has a temperature sensor and a screen. Turn raw readings into degrees. {PY.format(a='spoon.py')}

`{{"raw": [v0, v1, ...]}}` takes whole numbers from 0 to 4095 and returns a list with one answer per reading.

{_table(['Raw reading', 'Degrees C'], list(zip(raw, tc)))}

- Between two rows of the table, the temperature is a straight line. Above the largest raw value it is 0 degrees, below the smallest it is 100.
- A reading below {lo} or above {hi} means a broken wire. Its answer is the string `"ERR"`, and the spoon forgets all earlier readings.
- Any other reading goes into a memory of the last three good readings since the start or since the last `"ERR"`. The answer is the temperature for the **middle value** of that memory: with three readings the median, with two the **smaller raw value**, with one that reading.

Answers within 0.001 are fine. An empty list gives an empty list. Requests do not share their memory.

Example: `{json.dumps(q([raw[2], raw[4], raw[3]])[0])}` returns `{json.dumps(q([raw[2], raw[4], raw[3]])[1])}`.
"""
    return {"text": text, "groups": g}


@brief("dither", "Show grandma's portrait in black and white", "Image processing", "dither.py",
       ["Flat colors", "Gray ramp", "Thin pictures", "Every other row", "Whole portrait"], "Faking shades of gray with nothing but black and white dots, to the exact dot.")
def _dither(r):
    th = r.choice([112, 128, 140]); snake = r.random() < .5

    def solve(img):
        H = len(img); W = len(img[0]) if H else 0; e = [list(x) for x in img]; o = []
        for y in range(H):
            row = [0] * W; back = snake and y % 2; d = -1 if back else 1
            for x in (range(W - 1, -1, -1) if back else range(W)):
                v = e[y][x]; b = 1 if v >= th else 0; row[x] = b; er = v - 255 * b
                for X, Y, k in ((x + d, y, 7), (x - d, y + 1, 3), (x, y + 1, 5), (x + d, y + 1, 1)):
                    if 0 <= X < W and Y < H:
                        e[Y][X] += er * k // 16
            o.append("".join(map(str, row)))
        return o
    q = lambda im: ({"gray": im}, solve(im)); flat = lambda v, w, h: [[v] * w for _ in range(h)]
    g = [[q(flat(0, 4, 3)), q(flat(255, 4, 3)), q(flat(th, 1, 1)), q(flat(th - 1, 1, 1))], [q([[int(255 * x / 15) for x in range(16)] for _ in range(4)]), q(flat(90, 8, 1))],
         [q([[r.randint(0, 255)] for _ in range(12)]), q([[r.randint(0, 255) for _ in range(14)]])], [q(flat(100, 7, 6)), q(flat(180, 6, 7)), q([[r.randint(60, 200) for _ in range(9)] for _ in range(8)])],
         [q([[min(255, max(0, int(128 + 100 * math.sin(x / 5) * math.cos(y / 6) + r.randint(-20, 20)))) for x in range(48)] for y in range(40)])]]
    way = ("Rows are scanned in turns: the first row (row 0) from left to right, row 1 from right to left, row 2 from left to right, and so on. In a right-to-left row, \"next\" means to the left and \"before\" means to the right."
           if snake else "Every row is scanned from left to right. \"Next\" means to the right and \"before\" means to the left.")
    text = f"""# Show grandma's portrait in black and white

A locket has a screen that can only do black and white. Turn gray pictures into dots with error diffusion. {PY.format(a='dither.py')}

`{{"gray": [[g, ...], ...]}}` takes rows of whole numbers from 0 (black) to 255 (white) and returns a list of strings, one per row, `1` for a white dot and `0` for a black one.

- Work through the rows from top to bottom. {way}
- A pixel becomes white when its current value is at least {th}. Its error is the current value minus 255 for white, or minus 0 for black.
- Right away, hand the error on: 7/16 to the next pixel of this row, 3/16 to the pixel below and one before, 5/16 to the pixel straight below, and 1/16 to the pixel below and one next.
- Each share is the whole number `error * k // 16` with Python's rounding **down** (so -1 // 16 is -1). Shares that fall outside the picture are lost. Values may go below 0 or above 255 on the way; do not limit them.

Example: `{{"gray": [[100, 100, 100], [100, 100, 100]]}}` returns `{json.dumps(solve([[100] * 3] * 2))}`.
"""
    return {"text": text, "groups": g}


@brief("fractions", "A measuring cup that can do fractions", "Parser design", "cups.py",
       ["Order of work", "Brackets", "Cups and bits", "Minus signs", "Spilled"], "A little calculator that answers in cups and fractions, never in decimals.")
def _fractions(r):
    class Bad(Exception):
        pass

    def solve(s):
        tok = re.findall(r"\d+|[-+*/()]|\S", s); i = 0
        peek = lambda: tok[i] if i < len(tok) else None

        def take():
            nonlocal i
            i += 1
            return tok[i - 1]

        def atom():
            t = peek()
            if t is None: raise Bad
            if t == "-":
                take(); return -atom()
            if t == "(":
                take(); v = add()
                if peek() != ")": raise Bad
                take(); return v
            if t.isascii() and t.isdigit():
                return Fraction(int(take()))
            raise Bad

        def mul():
            v = atom()
            while peek() in ("*", "/"):
                o = take(); w = atom()
                if o == "/" and w == 0: raise Bad
                v = v * w if o == "*" else v / w
            return v

        def add():
            v = mul()
            while peek() in ("+", "-"):
                o = take(); w = mul(); v = v + w if o == "+" else v - w
            return v
        try:
            v = add()
            if i != len(tok): raise Bad
        except Bad:
            return None
        sg = "-" if v < 0 else ""; v = abs(v); w, f = divmod(v.numerator, v.denominator)
        return sg + (str(w) if not f else f"{f}/{v.denominator}" if not w else f"{w} {f}/{v.denominator}")
    n = lambda a=1, b=12: r.randint(a, b); q = lambda s: ({"sum": s}, solve(s))
    g = [[q(f"{n()} + {n()} * {n()}"), q(f"{n(20, 90)} - {n()} - {n()}"), q(f"{n()}*{n()}+{n()}*{n()}"), q("42")], [q(f"({n()} + {n()}) * {n()}"), q(f"{n()} * ({n()} - ({n()} + {n()}))"), q(f"(({n()}))"), q(f"({n()}+{n()})/({n()}+{n()})")],
         [q("1/2 + 1/3"), q("7/4"), q(f"{n()}/{n(2, 9)} + {n()}/{n(2, 9)} - {n()}/{n(2, 9)}"), q("6/3"), q("1/3/5"), q("3/8 * 4")], [q(f"-{n()} + {n()}"), q(f"{n()} - -{n()}"), q("-(1/2 + 2)"), q("--5"), q("2 * -3/4"), q("1/2 - 1/2")],
         [q("1/0"), q("2 +"), q("(1 + 2"), q("1 2"), q(""), q("3 $ 4"), q("2(3)"), q("1.5 + 1"), q(")("), q("4/(2-2)"), q("+3")]]
    text = f"""# A measuring cup that can do fractions

A measuring cup with a screen does the sums of a recipe. {PY.format(a='cups.py')}

`{{"sum": "text"}}` returns the result as a string.

- The text has whole numbers without a sign, `+`, `-`, `*`, `/` and round brackets. Spaces may stand between them and mean nothing, but `1 2` is two numbers in a row, which is an error.
- `*` and `/` go before `+` and `-`. Equal ones go from left to right, so `1/3/5` is 1/15.
- A `-` may also stand in front of a number, of a bracket or of another such `-`, and it binds tightest: `2 * -3` is fine and `--5` is 5. A `+` in front is not allowed.
- All sums are exact. There are no decimals.
- The answer is a mixed number in lowest terms: `3`, `3/4`, `1 1/2`, and for negative results one minus sign in front: `-1 1/2`. Zero is `0`.
- Return `null` for anything else: a broken sum, an unknown character, an empty text, or a division by zero.

Example: `{{"sum": "1/2 + 2 * (3/4 - 1/8)"}}` returns `{json.dumps(solve('1/2 + 2 * (3/4 - 1/8)'))}`.
"""
    return {"text": text, "groups": g}


@brief("change", "A vending machine that is low on quarters", "Optimization", "change.py",
       ["Exact change", "Greedy trap", "Running low", "Big spender", "No deal"], "Giving change with the fewest coins when the drawer is nearly empty.")
def _change(r):
    coins = r.choice([[1, 7, 10, 25], [1, 5, 12, 20], [2, 5, 9, 20], [1, 6, 10, 24]])

    def best(amt, stock):
        INF = 10 ** 9; dp = [0] + [INF] * amt
        for c, s in zip(coins, stock):
            nd = dp[:]
            for k in range(1, s + 1):
                if k * c > amt:
                    break
                for a in range(k * c, amt + 1):
                    if dp[a - k * c] + k < nd[a]:
                        nd[a] = dp[a - k * c] + k
            dp = nd
        return dp[amt] if dp[amt] < INF else None

    def chk(q_, got):
        b = best(q_["amount"], q_["drawer"])
        if b is None:
            return got is None
        return isinstance(got, list) and len(got) == 4 and all(_int(x) for x in got) and all(0 <= x <= s for x, s in zip(got, q_["drawer"])) and sum(x * c for x, c in zip(got, coins)) == q_["amount"] and sum(got) == b
    q = lambda a, s: ({"amount": a, "drawer": s}, chk)
    trap = [a for a in range(8, 70) if best(a, [99] * 4) is not None and best(a, [99] * 4) < (lambda a: sum(divmod(a, coins[3])[:1]) + sum([(a % coins[3]) // coins[2], (a % coins[3] % coins[2]) // coins[1], (a % coins[3] % coins[2] % coins[1]) // coins[0]]))(a)] or [14, 18]
    no = next(a for a in range(sum(c * s for c, s in zip(coins, [1, 1, 1, 1])) + 1, 999)); st = lambda m: [r.randint(0, m) for _ in range(4)]
    g = [[q(coins[3] + coins[1], [9] * 4), q(coins[2] * 2, [9] * 4), q(r.randint(30, 90), [30] * 4)], [q(a, [40] * 4) for a in r.sample(trap, min(4, len(trap)))],
         [q(r.randint(20, 80), st(4)) for _ in range(5)] + [q(coins[3] * 2, [20, 20, 20, 1])], [q(r.randint(400, 900), [60, 40, 30, 20]) for _ in range(3)], [q(0, [3, 3, 3, 3]), q(no, [1, 1, 1, 1]), q(5000, [2, 2, 2, 2]), q(3, [0, 5, 5, 5])]]
    ex = {"amount": coins[2] + coins[1], "drawer": [5, 5, 5, 0]}
    text = f"""# A vending machine that is low on quarters

In a country with odd coins, a vending machine with a screen gives change. The coins are worth {coins[0]}, {coins[1]}, {coins[2]} and {coins[3]} cents. {PY.format(a='change.py')}

`{{"amount": cents, "drawer": [n0, n1, n2, n3]}}` gives the amount to pay out (0 to 5000) and how many coins of {', '.join(map(str, coins))} cents are in the drawer (0 to 60 of each). Return the list of four whole numbers with how many of each to pay out.

- The coins add up to exactly the amount.
- Never pay out more of a coin than the drawer has.
- Use as few coins as possible. Taking the biggest coins first does **not** always do that. If several ways use equally few coins, any of them is right.
- For an amount of 0, return `[0, 0, 0, 0]`.
- If the drawer cannot make the amount, return `null`.
- A few hundred requests have to finish within seconds.

Example: `{json.dumps(ex)}` can return `[0, 1, 1, 0]`.
"""
    return {"text": text, "groups": g}


# ================================================================ building and grading
def make(id, seed):
    b = BRIEFS[id]
    return b["make"](random.Random(f"{id}:{seed}"))


def same(want, got, depth=0):
    if callable(want):
        return want(got)
    if want is None:
        return got is None
    if isinstance(want, bool) or isinstance(got, bool):
        return want is got
    if isinstance(want, float):
        return type(got) in (int, float) and math.isfinite(got) and abs(got - want) <= .0011
    if isinstance(want, int):
        return type(got) in (int, float) and got == want
    if isinstance(want, str):
        return isinstance(got, str) and got == want
    if isinstance(want, list):
        return isinstance(got, list) and len(got) == len(want) and all(same(a, b) for a, b in zip(want, got))
    return isinstance(got, dict) and set(got) == set(want) and all(same(v, got[k]) for k, v in want.items())


def grade(id, seed, source, bash, regular):
    """{check: passed}. The submission only ever runs in SteveBench's offline sandbox (bash), one process for all requests."""
    b = BRIEFS[id]; m = make(id, seed); path = Path(source) / b["artifact"]; none = dict.fromkeys(b["checks"], False)
    if not regular(path, 262144):
        return none
    if "grade" in m:
        try:
            return dict(zip(b["checks"], [bool(x) for x in m["grade"](json.loads(path.read_text(encoding="utf-8-sig")))], strict=True))
        except (ValueError, TypeError, OverflowError, RecursionError, ZeroDivisionError):
            return none
    c = b["artifact"].endswith(".c"); res = []
    with tempfile.TemporaryDirectory(prefix="lcd-bench-") as tmp:
        w = Path(tmp); shutil.copyfile(path, w / b["artifact"])
        if c:
            rc, _ = bash(w, f"cc -std=c99 -O2 {b['artifact']} -o prog -lm")
            if rc:
                return none
            res.append(True)
        for g in m["groups"]:                                  # a group runs on its own: one crash costs one check
            (w / "stimulus").write_bytes("".join((q if c else json.dumps(q)) + "\n" for q, _ in g).encode("ascii"))
            (w / "measured").unlink(missing_ok=True)
            try:
                rc, _ = bash(w, ("timeout 20 ./prog" if c else f"timeout 20 python3 -I {b['artifact']}") + " < stimulus > measured")
            except Exception:
                rc = 1
            f = w / "measured"; ok = not rc and regular(f, 2_000_000)
            if ok:
                lines = f.read_text(encoding="utf-8", errors="replace").splitlines(); ok = len(lines) == len(g)
                for (q, want), ln in zip(g, lines):
                    try:
                        if c:
                            ok = ok and ln.split() == want.split()
                        else:
                            got = json.loads(ln); ok = ok and (want(q, got) if callable(want) else same(want, got))
                    except (ValueError, RecursionError, OverflowError, TypeError):
                        ok = False
            res.append(bool(ok))
    return dict(zip(b["checks"], res, strict=True))
