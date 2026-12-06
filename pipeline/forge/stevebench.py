"""SteveBench on the stream (LCDs On Everything, Meatbag Labs): one of SteveBench's six one-shot R&D design briefs per
rotation turn, run live on this PC's 4090 under SteveBench's frozen protocol, with the model's thinking, tool calls,
files and the grader's five checks on air.

Between them come the show's own 22 workshop briefs (forge/bench_briefs.py), under the same protocol, harness and sandbox. All 28
are dealt from a shuffled deck, so nothing repeats until the deck is through, and a workshop brief gets new numbers and new
hidden tests every time. Workshop results stay out of SteveBench's receipts and leaderboard.

The six briefs, the grader, the harness (Pi) and the offline Ubuntu workspace are SteveBench's own, imported from the
checkout at stevebench.repo and never modified, so a finished round of six is a normal SteveBench receipt.
"""
import json, os, subprocess, sys, time

from .util import cfg, out, log, jload

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def conf():
    return cfg().get("stevebench") or {}


def enabled():
    return bool(conf().get("enabled"))


def _pid_alive(pid):
    if not pid:
        return False
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, int(pid))            # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259                  # STILL_ACTIVE
    try:
        os.kill(int(pid), 0)
        return True
    except OSError:
        return False


def _kill_tree(pid):
    if not pid:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(int(pid)), "/T", "/F"], capture_output=True, timeout=20, creationflags=0x08000000)
        else:
            os.kill(int(pid), 9)
    except Exception:
        pass


def model_files():
    from .bench_fetch import plan
    return [dest for _, dest in plan()]


def engine():
    return os.path.join(conf().get("runtime", ""), "llama-server.exe" if os.name == "nt" else "llama-server")


def fetched():
    st = jload(out("bench", "fetch.json"), None) or {}
    return st.get("state") == "done" and all(os.path.exists(p) for p in model_files())


def ready():
    return enabled() and os.path.exists(engine()) and fetched() and os.path.isdir(conf().get("repo", ""))


def ensure_fetch():
    """First time: start the model download as its own process (it survives a restart of the run and resumes)."""
    if not enabled() or fetched():
        return
    st = jload(out("bench", "fetch.json"), None) or {}
    if st.get("state") == "no space":
        return
    from .bench_fetch import VER
    if _pid_alive(st.get("pid")):
        if int(st.get("ver") or 1) >= VER and time.time() - float(st.get("t") or 0) < 600:
            return
        _kill_tree(st.get("pid"))                              # an older downloader (one connection) or a stuck one: replace it
        log(f"stevebench: stopped the old model download (pid {st.get('pid')}); the new one keeps what it already has")
        time.sleep(3)
    try:
        with open(out("bench", "fetch.out"), "ab") as lf:
            flags = (0x00000008 | 0x00000200) if os.name == "nt" else 0      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
            p = subprocess.Popen([sys.executable, "-m", "forge.bench_fetch"], cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT,
                                 stdin=subprocess.DEVNULL, creationflags=flags, close_fds=True)
        log(f"stevebench: downloading {conf().get('name')} {conf().get('quant')} in the background (pid {p.pid}, out\\bench\\fetch.log)")
    except Exception as e:
        log(f"stevebench: could not start the model download: {str(e)[:200]}")


# ---------------------------------------------------------------- SteveBench itself (imported, never modified)
_SB = None


def sb():
    """SteveBench's runner module (benchmark/run.py) with its grader, harness and workspace, from the checkout."""
    global _SB
    if _SB is None:
        import importlib.util
        bdir = os.path.join(conf()["repo"], "benchmark")
        if bdir not in sys.path:
            sys.path.insert(0, bdir)
        spec = importlib.util.spec_from_file_location("stevebench_run", os.path.join(bdir, "run.py"))
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        _SB = m
    return _SB


def what_it_tests():
    """case id -> the 'What I test' line of SteveBench's README, for the booth."""
    import re
    res = {}
    try:
        with open(os.path.join(conf()["repo"], "README.md"), encoding="utf-8") as f:
            for ln in f:
                m = re.match(r"^\|\s*\[([^\]]+)\]\([^)]*designs/(\w+)\.html\)\s*\|\s*(.+?)\s*\|\s*$", ln)
                if m:
                    res[m.group(2)] = m.group(3)
    except OSError:
        pass
    return res


def board():
    """SteveBench's published 4090 leaderboard: [{name, resolved, of}] from the receipts in the checkout."""
    rows = []
    try:
        names = {m["id"]: m["name"] for m in json.load(open(os.path.join(conf()["repo"], "benchmark", "models.json"), encoding="utf-8"))}
    except Exception:
        names = {}
    rdir = os.path.join(conf().get("repo", ""), "benchmark", "results")
    try:
        for d in sorted(os.listdir(rdir)):
            r = jload(os.path.join(rdir, d, "receipt.json"), None) or {}
            if r.get("status") != "complete":
                continue
            key = d.rsplit("-", 1)[0]
            ok = sum(1 for c in r.get("cases", []) if c.get("status") == "resolved")
            rows.append({"name": names.get(key, r.get("model")), "resolved": ok, "of": len(r.get("cases", [])), "harness": r.get("harness")})
    except OSError:
        pass
    rows.sort(key=lambda x: (-x["resolved"], x["name"] or ""))
    return rows


# Pi sends reasoning_effort "medium" with every request. The models already on the SteveBench board have chat templates
# without effort levels, so llama.cpp ignored the field and they thought at their default under the 1,536-token budget.
# Qwen4's template has levels (low, high, xhigh) and llama.cpp b12966 rejects "medium" with HTTP 400. Dropping the field
# gives Qwen4 the same treatment as the rest: its template default (high), capped by --reasoning-budget 1536.
DROP_EFFORT = True


# ---------------------------------------------------------------- the live picture (out/bench/live.json)
class Tap:
    """A transparent loopback proxy between SteveBench's meter and llama-server: every byte is passed through unchanged,
    and the streamed reasoning, answer and tool calls are kept so the stream can show what the model is writing."""

    def __init__(self, upstream):
        import threading
        from http.server import ThreadingHTTPServer
        from urllib.parse import urlsplit
        u = urlsplit(upstream)
        self.host, self.port = u.hostname, u.port
        self.lock = threading.Lock()
        self.reqs = []                                          # one dict per request: think, text, tool, tok, t0, t1, tps
        self.dropped = None                                     # a reasoning_effort value the harness sent and the tap removed
        tap = self

        from http.server import BaseHTTPRequestHandler

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.0"

            def log_message(self, *a):
                pass

            def _up(self, method, body=None, headers=None):
                import http.client
                c = http.client.HTTPConnection(tap.host, tap.port, timeout=1200)
                c.request(method, self.path, body, headers or {})
                return c, c.getresponse()

            def do_GET(self):
                try:
                    c, r = self._up("GET")
                    raw = r.read()
                    self.send_response(r.status)
                    self.send_header("Content-Type", r.getheader("Content-Type", "application/json"))
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    c.close()
                except Exception as e:
                    try:
                        self.send_error(502, str(e)[:200])
                    except Exception:
                        pass

            def do_POST(self):
                n = int(self.headers.get("Content-Length", 0) or 0)
                body = self.rfile.read(n) if n else b""
                try:                                            # see DROP_EFFORT
                    j = json.loads(body)
                    if DROP_EFFORT and isinstance(j, dict) and "reasoning_effort" in j:
                        tap.dropped = j.pop("reasoning_effort")
                        body = json.dumps(j).encode()
                except Exception:
                    pass
                rec = {"t0": time.time(), "t1": None, "first": None, "think": "", "text": "", "tool": None, "tok": 0, "tps": None, "in": None, "done": False}
                with tap.lock:
                    tap.reqs.append(rec)
                c = None
                try:
                    c, r = self._up("POST", body, {"Content-Type": self.headers.get("Content-Type", "application/json")})
                    self.send_response(r.status)
                    self.send_header("Content-Type", r.getheader("Content-Type", "application/json"))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    stream = "event-stream" in (r.getheader("Content-Type") or "")
                    if not stream:
                        raw = r.read()
                        self.wfile.write(raw)
                        try:
                            tap._absorb(rec, json.loads(raw))
                        except Exception:
                            pass
                    else:
                        for line in r:
                            self.wfile.write(line)
                            self.wfile.flush()
                            if line.startswith(b"data:"):
                                p = line[5:].strip()
                                if p and p != b"[DONE]":
                                    try:
                                        tap._absorb(rec, json.loads(p))
                                    except Exception:
                                        pass
                except Exception:
                    pass
                finally:
                    rec["done"] = True
                    rec["t1"] = rec["t1"] or time.time()
                    if c:
                        c.close()
                    self.close_connection = True

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}/v1"

    def _absorb(self, rec, ch):
        with self.lock:
            us = ch.get("usage") or {}
            if us.get("prompt_tokens") is not None:
                rec["in"] = us["prompt_tokens"]
                if us.get("completion_tokens") is not None:
                    rec["tok"] = max(rec["tok"], int(us["completion_tokens"]))
            tm = ch.get("timings") or {}
            if tm.get("predicted_per_second"):
                rec["tps"] = round(float(tm["predicted_per_second"]), 1)
            for choice in ch.get("choices") or []:
                d = choice.get("delta") or choice.get("message") or {}
                got = False
                rc = d.get("reasoning_content") or d.get("reasoning")
                if rc:
                    rec["think"] = (rec["think"] + rc)[-6000:]; got = True
                if d.get("content"):
                    rec["text"] = (rec["text"] + d["content"])[-6000:]; got = True
                for tc in d.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    if rec["tool"] is None or fn.get("name"):
                        if fn.get("name"):
                            rec["tool"] = {"name": fn["name"], "args": ""}
                        elif rec["tool"] is None:
                            rec["tool"] = {"name": "", "args": ""}
                    if fn.get("arguments"):
                        rec["tool"]["args"] = (rec["tool"]["args"] + fn["arguments"])[-6000:]
                    got = True
                if got and "message" not in choice:
                    rec["tok"] += 1
                    now = time.time()
                    rec["first"] = rec["first"] or now
                    rec["t1"] = now
                    if rec["tok"] > 8 and now - rec["first"] > 0.5 and not choice.get("finish_reason"):
                        rec["tps_live"] = round((rec["tok"] - 1) / (now - rec["first"]), 1)

    def __enter__(self):
        import threading
        self.th = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.th.start()
        return self

    def __exit__(self, *a):
        self.server.shutdown()
        self.server.server_close()

    def view(self):
        with self.lock:
            rs = [dict(r, tool=dict(r["tool"]) if r["tool"] else None) for r in self.reqs]
        if not rs:
            return {"req": 0, "tok": 0, "tps": None, "think": "", "text": "", "tool": None, "gen": False}
        cur = rs[-1]
        rates = [r.get("tps") or r.get("tps_live") for r in rs if (r.get("tps") or r.get("tps_live")) and r["tok"] >= 64]
        return {"req": len(rs), "tok": sum(r["tok"] for r in rs), "in": max((r["in"] or 0) for r in rs),
                "tps": cur.get("tps") or cur.get("tps_live") or (rates[-1] if rates else None),
                "think": cur["think"][-1400:], "text": cur["text"][-700:], "tool": ({"name": cur["tool"]["name"], "args": cur["tool"]["args"][-900:]} if cur["tool"] else None),
                "gen": not cur["done"]}


def _tail_jsonl(path, n):
    rows = []
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 200000))
            for ln in f.read().splitlines()[-n:]:
                try:
                    rows.append(json.loads(ln))
                except Exception:
                    pass
    except OSError:
        pass
    return rows


def _clip(s, n):
    s = str(s or "")
    return s if len(s) <= n else s[:n - 3] + "..."


class Live:
    """Writes out/bench/live.json about once a second while a design is on: what the live view shows."""

    def __init__(self, base):
        import threading
        self.d = dict(base, live=True)
        self.tap = None
        self.cell = None
        self.case = None
        self.stop_ev = threading.Event()
        self.th = threading.Thread(target=self._loop, daemon=True)

    def set(self, **kw):
        self.d.update(kw)
        self.write()

    def compose(self):
        d = dict(self.d, now=time.time())
        if self.tap is not None:
            d.update(self.tap.view())
        if self.cell is not None and self.case is not None:
            tools = []
            for t in _tail_jsonl(os.path.join(self.cell, "client", "tool-calls.jsonl"), 12):
                what = t.get("path") or _clip((t.get("command") or "").replace("\n", " ; "), 120)
                tools.append({"tool": t.get("tool"), "ok": bool(t.get("ok")), "what": what, "res": _clip(t.get("result"), 240), "s": t.get("seconds")})
            d["tools"] = tools
            art = os.path.join(self.cell, "workspace", self.case["artifact"])
            try:
                st = os.stat(art)
                with open(art, "rb") as f:
                    head = f.read(1600).decode("utf-8", "replace")
                d["file"] = {"name": self.case["artifact"], "bytes": st.st_size, "head": head, "t": st.st_mtime}
            except OSError:
                d["file"] = None
        return d

    def write(self):
        from .util import jsave
        try:
            jsave(out("bench", "live.json"), self.compose(), compact=True)
        except Exception:
            pass

    def _loop(self):
        while not self.stop_ev.wait(0.8):
            self.write()

    def start(self):
        self.th.start()
        return self

    def end(self, **kw):
        self.stop_ev.set()
        self.d.update(kw)
        self.write()


# ---------------------------------------------------------------- llama-server for one turn
def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


EXTRA = ["--override-tensor", "per_layer_token_embd=CPU", "--load-mode", "mmap", "--lazy-mode", "on"]   # Qwen4's n-gram table stays off the GPU (Unsloth's recommended setup)


def flags():
    """SteveBench's frozen server settings (benchmark/run.py), plus the n-gram table placement Qwen4 needs."""
    P = sb().PROTOCOL
    return ["--ctx-size", str(P["context"]), "--parallel", "1", "--jinja", "--flash-attn", "on",
            "--cache-type-k", "q8_0", "--cache-type-v", "q8_0", "--fit", "on", "--fit-target", "1536",
            "--fit-ctx", str(P["context"]), "--no-context-shift", "--no-warmup", "--temp", "0",
            "--reasoning-budget", str(P["reasoning_tokens"]),
            "--batch-size", "512", "--ubatch-size", "128", "--threads", "8", "--no-webui", "--no-agent", "-lv", "4"] + EXTRA


def engine_label():
    try:
        with open(os.path.join(conf()["runtime"], "BUILD_INFO.txt"), encoding="utf-8") as f:
            v = f.readline().split(":", 1)[1].strip()
        return f"Unsloth llama.cpp {v}"
    except Exception:
        return "Unsloth llama.cpp " + os.path.basename(conf().get("runtime", "")).replace("unsloth-", "")


def weight_info():
    """SHA-256 and size of the model files, as checked when they were downloaded (hashing 32 GB every turn takes minutes)."""
    st = jload(out("bench", "fetch.json"), None) or {}
    from .bench_fetch import plan
    res = []
    for p, dest in plan():
        f = (st.get("files") or {}).get(p) or {}
        res.append({"path": dest, "sha256": f.get("sha256"), "bytes": os.path.getsize(dest) if os.path.exists(dest) else None})
    return res


class Server:
    def __init__(self, live, logpath):
        self.live, self.logpath = live, logpath
        self.proc = None
        self.meta = {}

    def __enter__(self):
        import re, urllib.request
        try:                                               # the forge's own Qwen 4 server steps off the GPU for the benchmark's
            from . import qwen
            qwen.stop("SteveBench needs the GPU")
        except Exception:
            pass
        c = conf()
        port = _free_port()
        alias = c["alias"]
        w = weight_info()
        env = dict(os.environ)
        torch = os.path.join(os.path.expanduser("~"), ".unsloth", "studio", "unsloth_studio", "Lib", "site-packages", "torch", "lib")
        env["PATH"] = torch + os.pathsep + env.get("PATH", "")
        for k in ("LLAMA_API_KEY", "LLAMA_ARG_API_KEY_FILE", "LLAMA_ARG_API_KEY"):
            env.pop(k, None)
        args = [engine(), "-m", w[0]["path"], "--alias", alias, "--host", "127.0.0.1", "--port", str(port), *flags()]
        self.meta = {"backend": engine_label(), "settings": flags(), "weight_sha256": w[0]["sha256"], "weight_bytes": w[0]["bytes"],
                     "components": {"split2": w[1]["sha256"]} if len(w) > 1 else {}, "weights_source": f"{c['hf_repo']} {c['quant']}"}
        self.log = open(self.logpath, "wb")
        self.proc = subprocess.Popen(args, env=env, stdout=self.log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     creationflags=0x08000000 if os.name == "nt" else 0)
        try:
            with open(out("bench", "server.pid"), "w") as f:
                f.write(str(self.proc.pid))
        except OSError:
            pass
        base = f"http://127.0.0.1:{port}"
        t0 = time.time()
        while True:
            if self.proc.poll() is not None:
                raise RuntimeError(f"llama-server exited while loading (code {self.proc.returncode}); see {self.logpath}")
            if time.time() - t0 > int(c.get("load_timeout", 480)):
                raise TimeoutError(f"model load took over {c.get('load_timeout', 480)} s; see {self.logpath}")
            try:
                with urllib.request.urlopen(base + "/health", timeout=2) as r:
                    if r.status == 200:
                        break
            except Exception:
                pass
            self.live.set(load_s=round(time.time() - t0))
            time.sleep(1)
        with urllib.request.urlopen(base + "/props", timeout=10) as r:
            props = json.load(r)
        n_ctx = (props.get("default_generation_settings") or {}).get("n_ctx")
        if n_ctx != sb().PROTOCOL["context"]:
            raise ValueError(f"server context {n_ctx} does not match the frozen protocol")
        self.meta["server_context"] = n_ctx
        self.meta["load_seconds"] = round(time.time() - t0, 1)
        try:
            self.meta["dedicated_gpu_bytes"] = sb().process_vram(self.proc.pid)
        except Exception:
            pass
        try:
            self.log.flush()
            with open(self.logpath, encoding="utf-8", errors="replace") as f:
                txt = f.read()
            m = re.findall(r"offloaded (\d+)/(\d+) layers to GPU", txt)
            if m:
                self.meta["gpu_layers"] = [int(x) for x in m[-1]]
        except OSError:
            pass
        self.url = base + "/v1"
        return self

    def __exit__(self, *a):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=30)
            except subprocess.TimeoutExpired:
                _kill_tree(self.proc.pid)
        try:
            self.log.close()
        except Exception:
            pass
        try:
            os.remove(out("bench", "server.pid"))
        except OSError:
            pass


def kill_children():
    """The run is stopping: no llama-server or harness of ours may stay behind on the GPU."""
    try:
        with open(out("bench", "server.pid")) as f:
            _kill_tree(int(f.read().strip() or 0))
        os.remove(out("bench", "server.pid"))
    except (OSError, ValueError):
        pass
    if os.name == "nt":
        rd = out("bench", "rounds").replace("'", "''")
        ps = (f"Get-CimInstance Win32_Process | Where-Object {{ $_.CommandLine -like '*{rd}*' -and $_.ProcessId -ne {os.getpid()} }} | "
              "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }")
        try:
            subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True, timeout=25, creationflags=0x08000000)
        except Exception:
            pass
    try:
        live = jload(out("bench", "live.json"), None) or {}
        if live.get("live"):
            from .util import jsave
            jsave(out("bench", "live.json"), dict(live, live=False, phase="stopped", now=time.time()), compact=True)
    except Exception:
        pass


# ---------------------------------------------------------------- rounds: six designs, one per turn, one receipt
def state():
    return jload(out("bench", "state.json"), None) or {}


def _save_state(st):
    from .util import jsave
    jsave(out("bench", "state.json"), st)


def _round(meta):
    """The round in progress (out/bench/rounds/<stamp>/receipt.json), or a new one. A round is SteveBench's normal
    six-design run, with each design in its own turn and a fresh server load; the receipt says so under "show"."""
    S = sb()
    st = state()
    rd = st.get("dir")
    rec = jload(os.path.join(rd, "receipt.json"), None) if rd else None
    same = rec and rec.get("status") == "running" and rec.get("suite_sha256") == S.fingerprint() and \
        (rec.get("inference") or {}).get("weight_sha256") == meta.get("weight_sha256") and \
        (rec.get("inference") or {}).get("settings") == meta.get("settings") and (rec.get("inference") or {}).get("backend") == meta.get("backend")
    if same:
        return rd, rec
    n = int(st.get("round") or 0) + 1
    rd = out("bench", "rounds", time.strftime("%Y%m%d-%H%M%S") + "-" + conf()["alias"].lower().replace(".", ""))
    os.makedirs(rd, exist_ok=True)
    agent = S.AGENT
    rec = {"schema": "stevebench-rd-run/1", "suite": S.SUITE["id"], "suite_sha256": S.fingerprint(), "started": S.utc(),
           "model": conf()["alias"], "harness": conf().get("harness", "pi"), "protocol": S.PROTOCOL, "hardware": S.gpu_info(),
           "inference": {k: v for k, v in meta.items() if k not in ("load_seconds",)},
           "runner_sha256": {p.name: S.digest(p) for p in [S.HERE / "run.py", *(agent / n_ for n_ in ("harnesses.py", "inference.py", "workspace.py", "shell.sh", "pi-extension.mjs"))]},
           "status": "running", "cases": [],
           "show": {"by": "LCDs On Everything (lcd-forge forge/stevebench.py)", "round": n,
                    "note": "Each design ran in its own rotation turn with a fresh llama-server load. Live text was read by a pass-through proxy in front of llama-server."}}
    from pathlib import Path
    S.save(Path(rd) / "receipt.json", rec)
    st.update(round=n, dir=rd)
    _save_state(st)
    return rd, rec


def _slot(st):
    """The next card of the deck: ("sb", None) for SteveBench's own next design, or (workshop brief id, seed)."""
    from .bench_briefs import BRIEFS
    import random
    known = set(BRIEFS) | {"sb"}
    deck = [x for x in st.get("deck") or [] if x in known]
    if not deck:
        st["deck_no"] = int(st.get("deck_no") or 0) + 1
        ids = list(BRIEFS); random.Random(f"deck{st['deck_no']}").shuffle(ids)
        if ids[0] == st.get("last_slot"):
            ids.append(ids.pop(0))
        k = len(sb().CASES); step = len(ids) / k                  # SteveBench's six, spread evenly between the others
        deck = []
        for i in range(k):
            deck += ids[round(i * step):round((i + 1) * step)] + ["sb"]
        st["deck_of"] = len(deck)
    st["deck"] = deck
    return deck[0], (None if deck[0] == "sb" else f"deck{st['deck_no']}")


def _deal(done):
    """The front card has been played (done) or hit a technical problem (it goes to the back of the deck)."""
    st = state(); deck = st.get("deck") or []
    if deck:
        x = deck.pop(0)
        if done:
            st["last_slot"] = x
        else:
            deck.append(x)
    st["deck"] = deck
    _save_state(st)


def _workshop(meta, brief, seed, no):
    """The folder and receipt of one workshop brief. Its own schema, so nobody takes it for a SteveBench receipt."""
    S = sb()
    rd = out("bench", "rounds", "workshop-" + time.strftime("%Y%m%d-%H%M%S") + "-" + brief["id"])
    os.makedirs(rd, exist_ok=True)
    return rd, {"schema": "lcd-workshop/1", "started": S.utc(), "model": conf()["alias"], "harness": conf().get("harness", "pi"), "protocol": S.PROTOCOL,
                "inference": {k: v for k, v in meta.items() if k != "load_seconds"}, "status": "running", "cases": [], "brief": brief["id"], "seed": seed,
                "show": {"by": "LCDs On Everything (lcd-forge forge/bench_briefs.py)", "round": no, "note": "A brief of the show's own, not one of SteveBench's six."}}


def _next_case(rec):
    done = {c["id"] for c in rec.get("cases", [])}
    for i, c in enumerate(sb().CASES):
        if c["id"] not in done:
            return i, c
    return None, None


_PRE = {"ok": None, "why": ""}


def preflight():
    """Once per run: the harness is installed and the offline Ubuntu workspace answers (as SteveBench's own runner checks)."""
    if _PRE["ok"] is not None:
        return _PRE["ok"]
    S = sb()
    from pathlib import Path
    try:
        S.installed(conf().get("harness", "pi"))
        rc, check = S.bash(Path(out("bench")), "command -v python3 && echo 'int main(void){return 0;}' | cc -x c -o /tmp/cc-check - && /tmp/cc-check && test ! -e /mnt/c")
        if rc:
            raise RuntimeError("the offline Ubuntu workspace needs cc and python3: " + check[-300:])
        _PRE.update(ok=True, why="")
    except Exception as e:
        _PRE.update(ok=False, why=str(e)[:300])
        log(f"stevebench: preflight failed: {_PRE['why']}")
    return _PRE["ok"]


def _run_case(S, endpoint, rd, rec, case, live, cancel, seed=None):
    """One design, exactly as SteveBench's run_cases does it (same meter, harness, limits and grading)."""
    import hashlib, shutil
    from pathlib import Path
    from .util import event
    P = S.PROTOCOL
    cell = Path(rd) / case["id"]
    if cell.exists():                                          # a turn that was cut off: keep it aside, start the design fresh
        shutil.move(str(cell), str(Path(rd) / f"_aborted-{case['id']}-{int(time.time())}"))
    work = cell / "workspace"
    work.mkdir(parents=True)
    if seed:                                                   # a workshop brief: its text is made from the seed
        from . import bench_briefs
        text = bench_briefs.make(case["id"], seed)["text"]
        (work / "README.md").write_bytes(text.encode("utf-8"))
    else:
        brief = S.HERE / "cases" / case["id"] / "README.md"
        shutil.copyfile(brief, work / "README.md")
        text = brief.read_text(encoding="utf-8")
    prompt = S.INSTRUCTION + text
    alias = conf()["alias"]
    harness = conf().get("harness", "pi")
    live.cell, live.case = str(cell), case
    S.check_served_model(endpoint, alias)
    with S.Inference(endpoint, alias, P["output_tokens"], P["requests"], P["seconds"]) as meter:
        client = S.Harness(harness, cell / "client", work, alias, meter.url, P["context"], P["output_tokens"], "model")
        rec["harness_version"] = client.version
        t0 = time.time()
        live.set(phase="running", t0=t0, limit=P["seconds"])
        event("bench", ph="go", case=case["id"], title=case["title"], n=live.d.get("n"), model=conf().get("name"))
        turn = client.turn(cell / "turn", prompt, P["seconds"], cancel)
        reqs = meter.snapshot(0)
    if turn["failure"] == "cancelled":
        raise KeyboardInterrupt
    valid = bool(reqs) and all(r["tools"] and r["returned_model"] == alias and not r["error"] for r in reqs)
    time_limit = turn["failure"] == "wall-time limit"
    if time_limit and reqs:
        valid = any(r["returned_model"] == alias and r["tools"] for r in reqs) and all(r["returned_model"] in (None, alias) for r in reqs)
    at_limit = len(reqs) >= P["requests"] and valid
    infrastructure = (not valid or (turn["failure"] and not time_limit) or ((turn["exit_code"] or turn["errors"]) and not (time_limit or at_limit)))
    record = {"id": case["id"], "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
              "seconds": turn["seconds"], "requests": len(reqs), "tools": len(turn["tools"]),
              "peak_input": max((r["input_tokens"] or 0 for r in reqs), default=0),
              "output_tokens": sum(r["output_tokens"] or 0 for r in reqs),
              "stop": "time limit" if time_limit else "request limit" if at_limit else "output limit" if reqs and reqs[-1]["finish"] == "length" else "finished"}
    submission = cell / "submission"
    submission.mkdir()
    artifact = work / case["artifact"]
    if S.judge.regular(artifact, 262144):
        saved = submission / case["artifact"]
        shutil.copyfile(artifact, saved)
        record["artifact_sha256"] = S.digest(saved)
    if infrastructure:
        record.update(status="infrastructure", stop="infrastructure",
                      why=_clip(turn["failure"] or turn["errors"] or [r["error"] for r in reqs], 400))
        return record
    live.set(phase="grading")
    if seed:
        checks = bench_briefs.grade(case["id"], seed, submission, S.judge.bash, S.judge.regular)
    else:
        checks = S.judge.grade(case, submission)
    record.update(status="resolved" if all(checks.values()) else "failed", checks=checks)
    return record


def due():
    """A SteveBench turn now? Every stevebench.every-th rotation round, and never sooner than stevebench.gap_min after
    the last one (so it stays an every-now-and-then segment even when the other stages run out of work)."""
    if not ready():
        return False
    every = max(1, int(conf().get("every", 1)))
    st = state()
    now = time.time()
    if now < float(st.get("pause_until") or 0):
        return False
    if now - max(float(st.get("last_t") or 0), float(st.get("last_try") or 0)) < 60 * float(conf().get("gap_min", 40)):
        return False
    return int(st.get("rounds_seen", 0)) % every == 0


def waiting():
    """Seconds until the next SteveBench turn when that is the only work left (None when SteveBench is off or not set up):
    the rotation then waits for it instead of ending the run, so the show keeps getting a design every gap_min minutes."""
    if not ready():
        return None
    st = state()
    now = time.time()
    at = max(float(st.get("pause_until") or 0), max(float(st.get("last_t") or 0), float(st.get("last_try") or 0)) + 60 * float(conf().get("gap_min", 40)))
    return max(0.0, at - now)


def round_passed():
    """Called once per rotation round, so stevebench.every can space the turns out."""
    st = state()
    st["rounds_seen"] = int(st.get("rounds_seen", 0)) + 1
    _save_state(st)


def run(until=None):
    """One rotation turn: load the model, run the next design of the round live, grade it, unload. Returns 1 or 0."""
    from pathlib import Path
    from .util import event
    if not ready():
        return 0
    S = sb()
    st = state()
    if time.time() < float(st.get("pause_until") or 0):
        return 0
    st["last_try"] = time.time()
    _save_state(st)
    if not preflight():
        event("warn", msg="SteveBench is set up but its harness or sandbox is missing (details in forge.log)")
        return 0
    c = conf()
    cancel = Path(out("bench", "cancel.flag"))
    try:
        cancel.unlink()
    except OSError:
        pass
    tests = what_it_tests()
    base = {"model": c.get("name"), "alias": c["alias"], "quant": c["quant"], "engine": engine_label().replace("Unsloth llama.cpp ", ""),
            "harness": c.get("harness", "pi"), "phase": "loading", "load_t0": time.time(), "load_s": 0, "board": board(),
            "protocol": {k: S.PROTOCOL[k] for k in ("seconds", "requests", "output_tokens", "reasoning_tokens", "context")}}
    live = Live(base).start()
    rec = None
    try:
        slog = out("bench", "server.log")
        with Server(live, slog) as srv:
            st = state()
            slot, seed = _slot(st)
            _save_state(st)
            of = int(st.get("deck_of") or len(st["deck"])); n = of - len(st["deck"]) + 1; kind = "workshop" if seed else "stevebench"
            if seed:
                from .bench_briefs import BRIEFS
                case = {k: v for k, v in BRIEFS[slot].items() if k != "make"}
                tests[slot] = case["tests"]
                rd, rec = _workshop(srv.meta, case, seed, st["deck_no"])
            else:
                rd, rec = _round(srv.meta)
                _, case = _next_case(rec)
                if case is None:
                    _deal(True)
                    return 0
            tally = [x for x in (jload(out("bench", "history.json"), None) or []) if x.get("kind") == "workshop" and x.get("round") == rec["show"]["round"]] if seed else [x for x in rec.get("cases", []) if x.get("status") in ("resolved", "failed")]
            live.set(round=rec["show"]["round"], n=n, of=of, kind=kind, case=case["id"], title=case["title"], discipline=case.get("discipline"),
                     artifact=case["artifact"], checks=case["checks"], tests=tests.get(case["id"], ""), load_s=srv.meta.get("load_seconds"),
                     gpu_layers=srv.meta.get("gpu_layers"), tally={"resolved": sum(1 for x in tally if x["status"] == "resolved"), "done": len(tally)})
            event("bench", ph="start", case=case["id"], title=case["title"], n=n, model=c.get("name"))
            log(f"stevebench: deck {st['deck_no']}, brief {n} of {of} ({kind}): {case['title']} "
                f"(loaded in {srv.meta.get('load_seconds')} s, layers {srv.meta.get('gpu_layers')})")
            with Tap(srv.url) as tap:
                live.tap = tap
                record = _run_case(S, tap.url, rd, rec, case, live, cancel, seed)
                live.tap = None
                if tap.dropped is not None:
                    rec["show"]["reasoning_effort"] = (f"The harness sent reasoning_effort={tap.dropped!r}; the pass-through proxy removed the field, "
                                                       "so the model thought at its chat template's default under --reasoning-budget "
                                                       f"{S.PROTOCOL['reasoning_tokens']}, as models without effort levels in their template already did.")
                live.d.update(tap.view())                       # keep the last numbers on screen
            try:
                import shutil
                shutil.copyfile(slog, os.path.join(rd, case["id"], "server.log"))
            except OSError:
                pass
        if record["status"] == "infrastructure":
            _deal(False)
            st = state()
            st["infra"] = int(st.get("infra", 0)) + 1
            if st["infra"] >= 3:
                st["pause_until"] = time.time() + 6 * 3600; st["infra"] = 0
                log("stevebench: three infrastructure failures in a row; SteveBench sits out for six hours")
            _save_state(st)
            log(f"stevebench: {case['id']} hit an infrastructure problem and runs again next turn: {record.get('why')}")
            live.end(live=False, phase="error", why="infrastructure", now=time.time())
            event("bench", ph="error", case=case["id"], title=case["title"])
            return 0
        st = state(); st["infra"] = 0; st["last_t"] = time.time(); _save_state(st)
        _deal(True)
        rec["cases"].append(record)
        if seed or len(rec["cases"]) == len(S.CASES):
            rec["status"] = "complete"
            rec["ended"] = S.utc()
        S.save(Path(rd) / "receipt.json", rec)
        passed = sum(1 for v in (record.get("checks") or {}).values() if v)
        hist = jload(out("bench", "history.json"), None) or []
        hist.append({"t": time.time(), "round": rec["show"]["round"], "n": n, "of": of, "kind": kind, "case": case["id"], "title": case["title"],
                     "discipline": case.get("discipline"), "artifact": case["artifact"], "status": record["status"], "checks": record.get("checks"),
                     "passed": passed, "seconds": record["seconds"], "requests": record["requests"], "tokens": record["output_tokens"],
                     "stop": record["stop"], "dir": os.path.join(rd, case["id"]), "model": c.get("name")})
        from .util import jsave
        jsave(out("bench", "history.json"), hist[-200:])
        done = ([x for x in hist if x.get("kind") == "workshop" and x.get("round") == rec["show"]["round"]] if seed else
                [x for x in rec["cases"] if x.get("status") in ("resolved", "failed")])
        tally = {"resolved": sum(1 for x in done if x["status"] == "resolved"), "done": len(done)}
        live.end(live=False, phase="done", result={"status": record["status"], "checks": record.get("checks"), "passed": passed,
                                                    "seconds": record["seconds"], "stop": record["stop"], "requests": record["requests"]},
                 tally=tally, now=time.time(), t_end=time.time())
        event("bench", ph="end", case=case["id"], title=case["title"], status=record["status"], passed=passed, n=n)
        log(f"stevebench: {case['title']}: {record['status']}, {passed}/5 checks, {record['requests']} requests, "
            f"{record['output_tokens']} tokens, {record['seconds']:.0f} s ({record['stop']})")
        if rec["status"] == "complete" and not seed:
            log(f"stevebench: round {rec['show']['round']} complete: {tally['resolved']} of {len(S.CASES)} resolved ({rd})")
        return 1
    except KeyboardInterrupt:
        live.end(live=False, phase="stopped", now=time.time())
        return 0
    except Exception as e:
        live.end(live=False, phase="error", why=str(e)[:200], now=time.time())
        raise
    finally:
        if live.d.get("live"):
            live.end(live=False, now=time.time())


# ---------------------------------------------------------------- for the live view (forge/dash.py)
_PUB = {"m": 0.0, "v": None}


def brief():
    """Small, cheap: is a design on air right now? (read with every /api/state)"""
    p = out("bench", "live.json")
    try:
        m = os.path.getmtime(p)
    except OSError:
        return None
    if m != _PUB["m"]:
        d = jload(p, None) or {}
        _PUB.update(m=m, v={"live": bool(d.get("live")) and time.time() - m < 30, "phase": d.get("phase"), "case": d.get("case"),
                            "title": d.get("title"), "n": d.get("n"), "t": m})
    v = dict(_PUB["v"] or {})
    if v.get("live") and time.time() - _PUB["m"] > 30:          # the writer stopped (the run was cut off)
        v["live"] = False
    return v


def _newest_each(hist):
    """Newest first, every brief once: the replays on the stream go through different briefs, not the same one again."""
    seen, res = set(), []
    for h in reversed(hist):
        if h.get("case") not in seen:
            seen.add(h.get("case")); res.append(h)
    return res[:28]


def public(full=True):
    """/api/bench: the live picture plus the finished designs (newest first) and the leaderboard. Nothing private:
    the workspace holds only the brief and what the model wrote."""
    d = jload(out("bench", "live.json"), None) or {}
    if d.get("live") and time.time() - float(d.get("now") or 0) > 30:
        d["live"] = False
    hist = jload(out("bench", "history.json"), None) or []
    fetch = jload(out("bench", "fetch.json"), None) or {}
    res = {"live": d, "history": [{k: v for k, v in h.items() if k != "dir"} for h in _newest_each(hist)],
           "fetch": {k: fetch.get(k) for k in ("state", "pct", "mbps", "eta_s")} if fetch else None,
           "ready": ready(), "name": conf().get("name")}
    if full:
        res["board"] = d.get("board") or board()
    return res


def artifact(case_id, n_back=0):
    """The saved submission of the newest finished design with this id (for the replay segment)."""
    hist = jload(out("bench", "history.json"), None) or []
    for h in reversed(hist):
        if h.get("case") == case_id:
            p = os.path.join(h.get("dir") or "", "submission", h.get("artifact") or "")
            try:
                with open(p, "rb") as f:
                    return f.read(4000).decode("utf-8", "replace")
            except OSError:
                return None
    return None
