"""Fake Ollama for dry runs: answers /api/chat with schema-shaped JSON so the real client code is exercised."""
import json, random, re, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ADJ = "Folding Pocket Garden Kitchen Travel Kids Spare Wooden Glass Steel Rubber Paper Cotton Ceramic Bamboo Copper Wool Felt Cork Brass".split()
NOUN = ("ladle doorstop napkin ring coat hook sock hamper sieve trivet bookend plant tag door wedge mop head candle snuffer bread box "
        "shoe horn rain gauge funnel clothespin rolling pin cutting board ice tray dust pan garden stake mailbox flag").split(" ")
_n = [0]
_lock = threading.Lock()


def ideas(schema, user):
    p = schema["properties"]["ideas"]["items"]["properties"]
    cats = p["cat"]["enum"]
    m = re.search(r"Category: (.+)", user); cat = m.group(1).strip() if m else random.choice(cats)
    if cat not in cats:
        cat = random.choice(cats)
    n = int(re.search(r"Write (\d+) new ideas", user).group(1))
    out = []
    for _ in range(n):
        with _lock:
            _n[0] += 1; k = _n[0]
        nm = f"{random.choice(ADJ)} {random.choice(NOUN)} {k}"
        if random.random() < .04:
            nm = "Smart phone case"          # must be rejected
        out.append({"name": nm, "concept": f"Shows how many times it was used today and when to replace it (mock {k})", "cat": cat,
                    "room": "kitchen counter", "freq": random.choice("HDW"), "size": random.choice("SML"), "env": random.choice(p["env"]["enum"]),
                    **{d: random.randint(3, 9) for d in "UWFMASRN"},
                    "object": f"a plain {nm.lower()} made of wood and steel", "where": "set into the side", "shows": f"USE {k % 99}",
                    "setting": "on a white kitchen counter"})
    if out and random.random() < .2:
        out.append(dict(out[0]))                  # duplicate, must be rejected
    return {"ideas": out}


def specs(user):
    ids = [int(x) for x in re.findall(r"^(\d+) \|", user, re.M)]
    return {"specs": [{"id": i, "object": f"a plain object number {i} in gray plastic", "where": "on the top", "shows": f"ID {i}", "setting": "on a white table"} for i in ids]}


def qa():
    good = random.random() < .72
    return {"object_ok": good or random.random() < .5, "lcd_visible": good, "lcd_on_object": True, "rgb_screen": good or random.random() < .3, "clean": True,
            "score": random.randint(3, 5) if good else random.randint(1, 3), "problem": "" if good else "no screen visible"}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path.startswith("/api/tags"):
            return self._send({"models": [{"name": "qwen3.8:27b"}, {"name": "qwen3-vl:8b"}]})
        self._send({"error": "not found"}, 404)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        if self.path == "/api/generate":
            return self._send({"done": True})
        if self.path != "/api/chat":
            return self._send({"error": "not found"}, 404)
        sch = body.get("format") or {}
        user = body["messages"][-1]["content"]
        props = sch.get("properties", {})
        if "ideas" in props:
            res = ideas(sch, user)
        elif "specs" in props:
            res = specs(user)
        elif "object_ok" in props:
            if not body["messages"][-1].get("images"):
                return self._send({"error": "qa call without image"}, 400)
            res = qa()
        else:
            res = {}
        self._send({"model": body.get("model"), "message": {"role": "assistant", "content": json.dumps(res)}, "done": True})


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]
