"""Fake Qwen 4 for dry runs: an OpenAI-compatible /v1/chat/completions that streams like llama-server.
JSON requests (response_format with a schema) get schema-shaped answers; CAD requests get build123d programs, the first
one broken for every third item so the fix-it loop runs. Exercises forge/qwen.py's real streaming client."""
import os, json, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CODE_OK = '''from build123d import *

# body: a rounded block on its base, with a handle on top
with BuildPart() as p:
    Box(90, 60, 40, align=(Align.CENTER, Align.CENTER, Align.MIN))
    fillet(p.edges().filter_by(Axis.Z), 6)
    with Locations((0, 0, 40)):
        Cylinder(8, 30, align=(Align.CENTER, Align.CENTER, Align.MIN))
body = p.part

# lcd: a thin screen on the front face
with BuildPart() as s:
    with Locations(Location((0, -30, 20), (90, 0, 0))):
        Box(44, 24, 1.2, align=(Align.CENTER, Align.CENTER, Align.MIN))
lcd = s.part
'''
CODE_BAD = CODE_OK.replace("fillet(p.edges().filter_by(Axis.Z), 6)", "fillet(p.edges().filter_by(Axis.Z), 60)")


def text_of(msg):
    c = msg.get("content")
    if isinstance(c, str):
        return c
    return " ".join(x.get("text", "") for x in (c or []) if isinstance(x, dict))


_N = {"look": 0, "idea": 0, "pitch": 0}


def from_schema(sch, user):
    """Scores are out of 10, spread so the 9-of-10 loops all run: some ideas keep, some take rewrites, some go back in line;
    renders pass about half the time; CAD reaches 9 on a later round or a later pass."""
    props = (sch or {}).get("properties") or {}
    if "specs" in props:
        ids = [int(x) for x in re.findall(r"^(\d+) \|", user, re.M)]
        return {"specs": [{"id": i, "object": f"a plain object number {i} in gray plastic", "where": "on the top", "shows": f"ID {i}",
                           "setting": "on a white table"} for i in ids]}
    if "real" in props and "must" in props:                 # the reference brief of the line (specs.ground)
        m = re.search(r"^Item: (.+)$", user, re.M); nm = (m.group(1) if m else "object").lower()
        _N["card"] = _N.get("card", 0) + 1; ex = ["none", "some", "common"][_N["card"] % 3]
        return {"real": f"a common {nm}, molded gray plastic body with a rounded top and a flat base, sold in every store",
                "must": ["rounded top", "flat base", "gray plastic body"], "clear": "the working face and the grip",
                "exists": ex, "existing": "" if ex == "none" else f"some {nm}s carry a small one-color counter on the lid",
                "better": "a readable full-color status at a glance without picking it up", "object": f"a plain gray plastic {nm} with a rounded top and a flat base",
                "where": "flush in the flat top", "size": "thumbnail sized, about 25 mm wide", "shows": "OK 12", "ui": "dark screen, white digits, one green bar",
                "setting": "on a white table"}
    if "ui" in props and "object" in props:                 # that brief again, after a failed review (specs._reground)
        return {"object": "a plain gray plastic object with a rounded top and a flat base, true to the store version", "where": "flush in the front of the base",
                "size": "small, about 20 mm wide", "shows": "OK 12", "ui": "dark screen, large white digits", "setting": "on a white table"}
    if "sees" in props and "ok" in props:                   # is the original a true picture of the plain object (qa.ref_check)
        _N["refc"] = _N.get("refc", 0) + 1
        bad = bool(os.environ.get("MOCK_REF_BAD")) and _N["refc"] == 1
        return {"sees": "a gray plastic object", "ok": not bad, "problem": "it is a different object with a handle" if bad else ""}
    if "best" in props and "notes" in props:                # side by side (qa.pick)
        return {"notes": "1 is off in form, 2 is close, 3 is closest", "best": int(os.environ.get("MOCK_PICK") or 2), "why": "Its form is the real one and the screen sits flush."}
    if "true_form" in props:                                # the design review (qa.review_ask): the first round fails on form or place, a later one passes
        _N["rev"] = _N.get("rev", 0) + 1; k = _N["rev"]; two = user.lstrip().startswith("Two pictures")
        late = "front of the base" in user                  # the rewritten brief
        hard = bool(os.environ.get("MOCK_REVIEW_HARD"))     # every first-round candidate fails: the brief has to be rewritten
        form = late or (k % 3 != 1 and not hard); place = late or k % 3 != 2
        if os.environ.get("MOCK_REVIEW_FAIL"):              # nothing ever passes
            form = False
        ok = form and place
        return {"differs": "nothing" if form else "square top instead of a rounded one", "object_ok": True, "true_form": form, "missing": "" if form else "the rounded top", "lcd_visible": True, "lcd_on_object": True, "rgb_screen": True,
                "place_ok": place, "clear_ok": True, "size_ok": True, "text_ok": True, "as_good": True, "better": ok, "clean": True,
                "score": 9, "problem": "" if ok else ("the top is square, not rounded" if not form else "the screen sits on the working face"),
                "fix": "" if ok else "Draw the rounded top of the real one and move the screen into the base.",
                "line": f"Review line {k}: {'with' if two else 'without'} the original beside it."}
    if "object_ok" in props:
        _N["qa"] = _N.get("qa", 0) + 1
        n = (len(user) + _N["qa"] // 7) % 5                 # a later round can pass
        ok = n != 0
        return {"object_ok": ok, "lcd_visible": True, "lcd_on_object": True, "rgb_screen": ok, "clean": True, "score": 9 if n in (1, 3) else 7 if ok else 3,
                "problem": "" if ok else "the screen is a one-color segment display", "line": f"Render line {len(user) % 97}: it has a screen, and opinions."}
    if "looks_like" in props:
        _N["look"] += 1
        if os.environ.get("MOCK_LOOK_BAD") and _N["look"] == int(os.environ["MOCK_LOOK_BAD"]):     # this look says the CAD does not fit the picture
            return {"looks_like": False, "lcd_ok": False, "score": 4, "missing": "the screen is on the wrong face", "fix": "move the screen to the base",
                    "line": "The model has the screen where the old picture had it."}
        return {"looks_like": True, "lcd_ok": True, "score": 9 if _N["look"] % 3 == 0 else 7, "missing": "the handle", "fix": "round the top edge a little more",
                "line": f"CAD line {_N['look']}: it is a box, but a confident one."}
    if "roast" in props:
        _N["idea"] += 1
        again = "your own rewrite" in user
        h = sum(map(ord, user)) % 7
        sc = (9 if h % 2 else 8) if again else (9 if h == 0 else 5 + h % 4)
        return {"roast": f"Idea line {_N['idea']}: a screen on that, sure, why not.", "score": sc, "fix": "keep" if sc >= 9 else "twist"}
    if "pitch" in props:
        _N["pitch"] += 1
        k = _N["pitch"]
        return {"pitch": f"Pitch {k}: you will want this.", "name": f"Mock widget {k}", "concept": f"shows mock job number {k} for the house",
                "room": "kitchen counter", "freq": "D", "size": "M", "env": "dry", **{c: 5 for c in "UWFMASRN"},
                "object": f"a gray plastic mock widget number {k}", "where": "on the front", "shows": f"JOB {k}", "setting": "on a white table"}
    if "number" in props:
        return {"number": 7, "color": "blue"}
    out = {}
    for k, v in props.items():
        t = v.get("type")
        out[k] = True if t == "boolean" else 3 if t == "integer" else [] if t == "array" else ""
    return out


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        if self.path == "/health":
            self._send(200, b'{"status":"ok"}')
        else:
            self._send(404, b"{}")

    def _send(self, code, body, ct="application/json"):
        self.send_response(code); self.send_header("Content-Type", ct); self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        req = json.loads(self.rfile.read(n) or b"{}")
        if req.get("reasoning_effort") not in (None, "off", "low", "high", "xhigh"):
            return self._send(400, json.dumps({"error": {"message": "invalid reasoning_effort"}}).encode())
        msgs = req.get("messages") or []
        user = text_of(msgs[-1]) if msgs else ""
        rf = req.get("response_format") or {}
        think = ""
        if rf.get("json_schema"):
            ans = json.dumps(from_schema(rf["json_schema"].get("schema"), user))
        else:
            ids = re.findall(r"rank (\d+)", " ".join(text_of(m) for m in msgs if m.get("role") == "user"))
            first = sum(1 for m in msgs if m.get("role") == "assistant") == 0
            bad = first and ids and int(ids[0]) % 3 == 0
            ans = "Here is the program.\n```python\n" + (CODE_BAD if bad else CODE_OK) + "```\n"
            if req.get("reasoning_effort") not in (None, "off"):
                think = "The object is a block with a handle. The screen goes on the front face, so I rotate a thin box 90 degrees about X."
        self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()

        def chunk(d):
            self.wfile.write(b"data: " + json.dumps(d).encode() + b"\n\n"); self.wfile.flush()
        k = 0
        for i in range(0, len(think), 12):
            chunk({"choices": [{"index": 0, "delta": {"reasoning_content": think[i:i + 12]}}]}); k += 1
            time.sleep(0.002)
        for i in range(0, len(ans), 10):
            chunk({"choices": [{"index": 0, "delta": {"content": ans[i:i + 10]}}]}); k += 1
            time.sleep(0.002)
        chunk({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 500, "completion_tokens": k},
               "timings": {"predicted_per_second": 117.0}})
        self.wfile.write(b"data: [DONE]\n\n"); self.wfile.flush()


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]
