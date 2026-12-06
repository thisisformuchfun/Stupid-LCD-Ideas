"""Qwen 4: the one model the whole show runs on.

Every job that used to need a separate model (render briefs, the image judge, CAD, the design review) goes to one
Qwen4-35B-A3B in llama.cpp (the same Unsloth build and weights SteveBench uses, stevebench: in config.yaml), with its
vision projector (mmproj) so it can look at pictures. SteveBench keeps its own server with its frozen settings; this one
is the forge's "brain" server (qwen: in config.yaml) and is stopped whenever something else needs the GPU (Z-Image,
SteveBench). It loads in about 15 s from a warm disk cache.

Everything the model reads and writes streams through here, so the stream can show it live: out/qwen/live.json holds
what it is doing right now (task, the last of its thinking and its answer, tokens, tokens per second). Plain stdlib:
dash.py reads the same file through public()."""
import base64, io, json, os, subprocess, threading, time, urllib.error, urllib.request
from .util import cfg, log, out, jload, jsave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def conf():
    """qwen: in config.yaml, with the engine, weights and names taken from stevebench: (one copy of the model on disk)."""
    sb = cfg().get("stevebench") or {}
    q = dict(cfg().get("qwen") or {})
    for k in ("runtime", "models", "hf_repo", "quant", "name", "alias"):
        q.setdefault(k, sb.get(k))
    q.setdefault("name", "Qwen4 35B-A3B"); q.setdefault("alias", "Qwen4-35B-A3B")
    q.setdefault("ctx", 32768); q.setdefault("mmproj", "mmproj-F16.gguf"); q.setdefault("load_timeout", 300)
    return q


def name():
    return conf().get("name") or "Qwen4 35B-A3B"


def alias():
    return conf().get("alias") or "Qwen4-35B-A3B"


def engine():
    return os.path.join(conf().get("runtime") or "", "llama-server.exe" if os.name == "nt" else "llama-server")


def weights():
    from .bench_fetch import plan
    return [dest for p, dest in plan() if not p.startswith("mmproj")]


def mmproj():
    return os.path.join(conf().get("models") or "", conf()["mmproj"])


def external():
    """qwen.url in config: an OpenAI-compatible server someone else runs (the dry run's fake one, or a remote box)."""
    u = conf().get("url")
    return str(u).rstrip("/") if u else None


def ready():
    """The engine, the weights and the vision projector are all on disk."""
    if external():
        return True
    try:
        return os.path.exists(engine()) and all(os.path.exists(p) for p in weights()) and os.path.exists(mmproj())
    except Exception:
        return False


def missing():
    if external():
        return ""
    if not os.path.exists(engine()):
        return "the llama.cpp build"
    try:
        if not all(os.path.exists(p) for p in weights()):
            return "the Qwen 4 weights"
    except Exception:
        return "the Qwen 4 weights"
    if not os.path.exists(mmproj()):
        return "the vision projector (mmproj)"
    return ""


# ---------------------------------------------------------------- the server
def _pid_alive(pid):
    from .stevebench import _pid_alive as a
    return a(pid)


def _kill(pid):
    from .stevebench import _kill_tree
    _kill_tree(pid)


def _health(base, t=2):
    try:
        with urllib.request.urlopen(base + "/health", timeout=t) as r:
            return r.status == 200
    except Exception:
        return False


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def server_env():
    env = dict(os.environ)
    torch = os.path.join(os.path.expanduser("~"), ".unsloth", "studio", "unsloth_studio", "Lib", "site-packages", "torch", "lib")
    env["PATH"] = torch + os.pathsep + env.get("PATH", "")
    for k in ("LLAMA_API_KEY", "LLAMA_ARG_API_KEY_FILE", "LLAMA_ARG_API_KEY"):
        env.pop(k, None)
    return env


def flags():
    from .stevebench import EXTRA                         # Qwen4's n-gram table stays off the GPU (Unsloth's recommended setup)
    c = conf(); ctx = str(int(c["ctx"]))
    return ["--ctx-size", ctx, "--parallel", "1", "--jinja", "--flash-attn", "on", "--cache-type-k", "q8_0", "--cache-type-v", "q8_0",
            "--fit", "on", "--fit-target", "1536", "--fit-ctx", ctx, "--no-warmup", "--batch-size", "1024", "--ubatch-size", "512",
            "--threads", "8", "--no-webui", "-lv", "3"] + list(EXTRA)


_LOCK = threading.RLock()


def _srv():
    return jload(out("qwen", "server.json"), None) or {}


def up():
    """Base URL of a running, healthy brain server, else None (any process: the run's server is shared with the dashboard)."""
    if external():
        return external()
    s = _srv()
    if s.get("pid") and s.get("port") and _pid_alive(s["pid"]):
        base = f"http://127.0.0.1:{s['port']}"
        if _health(base):
            return base
    return None


def ensure():
    """Start the server if it is not up. Returns its base URL. Raises when it cannot load."""
    with _LOCK:
        base = up()
        if base:
            return base
        s = _srv()
        if s.get("pid"):
            _kill(s["pid"])                                # a dead or hung one
        if not ready():
            raise RuntimeError(f"Qwen 4 is not set up yet: missing {missing()}")
        try:                                               # SteveBench's own server must not be on the GPU at the same time
            from .stevebench import kill_children
            if os.path.exists(out("bench", "server.pid")):
                kill_children()
        except Exception:
            pass
        os.makedirs(out("qwen"), exist_ok=True)
        port = _free_port()
        args = [engine(), "-m", weights()[0], "--mmproj", mmproj(), "--alias", alias(), "--host", "127.0.0.1", "--port", str(port), *flags()]
        lp = out("qwen", "server.log")
        try:
            if os.path.exists(lp) and os.path.getsize(lp) > 20 * 2 ** 20:
                os.replace(lp, lp + ".1")
        except OSError:
            pass
        lf = open(lp, "ab")
        t0 = time.time()
        LIVE.set(busy=True, kind="load", task="Loading Qwen 4 onto the GPU", phase="loading", t0=t0, text="", think="", tok=0, tps=None)
        p = subprocess.Popen(args, env=server_env(), stdout=lf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             creationflags=0x08000000 if os.name == "nt" else 0)
        jsave(out("qwen", "server.json"), {"pid": p.pid, "port": port, "t": t0})
        base = f"http://127.0.0.1:{port}"
        lim = float(conf()["load_timeout"])
        while True:
            if p.poll() is not None:
                lf.close()
                LIVE.set(busy=False, phase="error")
                raise RuntimeError(f"llama-server exited while loading Qwen 4 (code {p.returncode}); see out/qwen/server.log")
            if time.time() - t0 > lim:
                _kill(p.pid); lf.close()
                LIVE.set(busy=False, phase="error")
                raise TimeoutError(f"Qwen 4 took over {lim:.0f} s to load; see out/qwen/server.log")
            if _health(base):
                break
            LIVE.set(load_s=round(time.time() - t0)); LIVE.write()
            time.sleep(0.5)
        lf.close()
        dt = time.time() - t0
        jsave(out("qwen", "server.json"), {"pid": p.pid, "port": port, "t": t0, "load_s": round(dt, 1)})
        LIVE.set(busy=False, phase="ready", load_s=round(dt))
        log(f"qwen: {name()} up in {dt:.0f} s on port {port} (vision on, {conf()['ctx']} context)")
        return base


def stop(why=""):
    """Free the GPU. Safe to call from any process, any time."""
    with _LOCK:
        s = _srv()
        pid = s.get("pid")
        if external():
            pid = None
        if pid and _pid_alive(pid):
            _kill(pid)
            t0 = time.time()
            while _pid_alive(pid) and time.time() - t0 < 20:
                time.sleep(0.25)
            log(f"qwen: stopped{' (' + why + ')' if why else ''}")
        try:
            os.remove(out("qwen", "server.json"))
        except OSError:
            pass
        LIVE.set(busy=False, phase="off")
        LIVE.write(force=True)
        return bool(pid)


# ---------------------------------------------------------------- what the stream sees
class _Live:
    """out/qwen/live.json: the model's work right now. Writes at most every 0.35 s."""
    def __init__(self):
        self.d = {}
        self.t = 0.0

    def set(self, **kw):
        self.d.update(kw)

    def clear(self, *keys):
        for k in keys:
            self.d.pop(k, None)

    def write(self, force=False):
        now = time.time()
        if not force and now - self.t < 0.35:
            return
        self.t = now
        try:
            jsave(out("qwen", "live.json"), dict(self.d, now=now, model=name()), compact=True)
        except Exception:
            pass


LIVE = _Live()
_STATS = {}


def public():
    """For /api/state: a few fields, cheap. busy is False once nothing has streamed for 20 s."""
    d = jload(out("qwen", "live.json"), None) or {}
    if not d:
        return None
    now = time.time()
    busy = bool(d.get("busy")) and now - float(d.get("now") or 0) < 20
    txt = str(d.get("text") or "") or str(d.get("think") or "")
    tail = " ".join(txt[-240:].split())[-110:]
    return {"busy": busy, "kind": d.get("kind"), "task": d.get("task"), "phase": d.get("phase"), "tps": d.get("tps"), "tok": d.get("tok"),
            "id": d.get("id"), "name": d.get("name"), "tail": tail, "thinking": bool(d.get("thinking")), "model": d.get("model"),
            "round": d.get("round"), "of": d.get("of"), "t": d.get("now"), "load_s": d.get("load_s")}


# ---------------------------------------------------------------- talking to it
def img_url(pil, side=768, quality=88):
    im = pil.convert("RGB")
    im.thumbnail((side, side))
    b = io.BytesIO(); im.save(b, "JPEG", quality=quality)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def image_part(src, side=768):
    """A message part for a picture: a PIL image, a file path, or base64 JPEG text."""
    if isinstance(src, str) and not os.path.exists(src):
        return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + src}}
    if isinstance(src, str):
        from PIL import Image
        with Image.open(src) as im:
            return {"type": "image_url", "image_url": {"url": img_url(im, side)}}
    return {"type": "image_url", "image_url": {"url": img_url(src, side)}}


_NO_EFFORT = {"v": False}                                  # set if this llama.cpp build refuses the reasoning_effort field


def chat(messages, kind="task", task="", effort="off", schema=None, max_tokens=1024, temperature=None, top_p=None,
         timeout=600, live=None, text_tail=600):
    """One streamed request. effort: off | low | high | xhigh. schema: a JSON schema the answer must follow (use with
    effort off). live: extra fields for the stream (id, name, ...). Returns {"text", "think", "tok", "tps", "s", "usage"}."""
    base = ensure()
    think_on = effort != "off"
    if temperature is None:
        temperature = 1.0 if think_on else 0.7
    if top_p is None:
        top_p = 0.95 if think_on else 0.8
    body = {"model": alias(), "messages": messages, "stream": True, "max_tokens": int(max_tokens), "temperature": float(temperature),
            "top_p": float(top_p), "top_k": 20, "stream_options": {"include_usage": True}}
    if not think_on:
        body["presence_penalty"] = 0.0 if schema else 1.5
    if _NO_EFFORT["v"]:
        body["chat_template_kwargs"] = {"enable_thinking": think_on}
    else:
        body["reasoning_effort"] = effort
    if schema:
        body["response_format"] = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema}}
    LIVE.clear("load_s", "id", "name", "rank", "img", "round", "n", "of", "views", "checks", "score", "verdict", "err", "code")
    LIVE.set(busy=True, kind=kind, task=task, phase="thinking" if think_on else "writing", think="", text="", tok=0, tps=None,
             t0=time.time(), thinking=False, **(live or {}))
    LIVE.write(force=True)
    t0 = time.time(); first = None; n = 0; think = []; text = []; usage = {}; timings = {}
    for attempt in range(2):
        req = urllib.request.Request(base + "/v1/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                for raw in r:
                    ln = raw.decode("utf-8", "replace").strip()
                    if not ln.startswith("data:"):
                        continue
                    d = ln[5:].strip()
                    if d == "[DONE]":
                        break
                    try:
                        ch = json.loads(d)
                    except ValueError:
                        continue
                    if ch.get("usage"):
                        usage = ch["usage"]
                    if ch.get("timings"):
                        timings = ch["timings"]
                    for c in ch.get("choices") or []:
                        dl = c.get("delta") or {}
                        rc = dl.get("reasoning_content") or dl.get("reasoning")
                        if rc:
                            think.append(rc); n += 1
                        if dl.get("content"):
                            text.append(dl["content"]); n += 1
                        if (rc or dl.get("content")) and first is None:
                            first = time.time()
                    if n and (n % 4 == 0):
                        el = time.time() - (first or t0)
                        tt = "".join(text)
                        LIVE.set(tok=n, tps=round(n / el, 1) if el > 0.5 else None, think="".join(think)[-700:],
                                 text=tt[-text_tail:], thinking=bool(think) and not tt, phase="thinking" if think and not tt else "writing")
                        LIVE.write()
            break
        except urllib.error.HTTPError as e:
            msg = e.read()[:300].decode("utf-8", "replace")
            if attempt == 0 and e.code == 400 and "reasoning" in msg.lower() and "reasoning_effort" in body:
                _NO_EFFORT["v"] = True                     # older build: switch thinking with the template flag instead
                body.pop("reasoning_effort", None); body["chat_template_kwargs"] = {"enable_thinking": think_on}
                log(f"qwen: server refused reasoning_effort ({msg[:120]}); using enable_thinking instead")
                continue
            LIVE.set(busy=False, phase="error"); LIVE.write(force=True)
            raise RuntimeError(f"Qwen 4 HTTP {e.code}: {msg}")
        except Exception:
            LIVE.set(busy=False, phase="error"); LIVE.write(force=True)
            raise
    s = time.time() - t0
    out_tok = int(usage.get("completion_tokens") or n)
    gen_s = max(1e-3, time.time() - (first or t0))
    tps = timings.get("predicted_per_second") or (out_tok / gen_s if gen_s > 0.3 else None)
    tt = "".join(text)
    LIVE.set(busy=False, tok=out_tok, tps=round(float(tps), 1) if tps else None, think="".join(think)[-700:], text=tt[-text_tail:],
             phase="done", thinking=False, done_t=time.time())
    LIVE.write(force=True)
    try:
        from . import tokens
        tokens.add(alias(), usage.get("prompt_tokens", 0), out_tok)
    except Exception:
        pass
    k = _STATS[kind] = _STATS.get(kind, 0) + 1
    if k <= 2:
        log(f"  qwen {kind}: prompt {usage.get('prompt_tokens', '?')} tok, out {out_tok} tok in {s:.1f} s "
            f"({float(tps or 0):.0f} tok/s), thinking {len(''.join(think))} chars")
    return {"text": tt, "think": "".join(think), "tok": out_tok, "tps": tps, "s": s, "usage": usage}


def parse_json(txt):
    t = (txt or "").strip()
    if t.startswith("```"):
        t = t.strip("`").split("\n", 1)[-1]
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
    a, b = t.find("{"), t.rfind("}")
    if a > 0 and b > a:
        t = t[a:b + 1]
    return json.loads(t)


def ask_json(system, user, schema, images=None, kind="task", task="", temperature=0.2, max_tokens=700, retries=3, live=None, side=768):
    """A JSON answer, thinking off, the schema enforced by the server. images: PIL images, paths or base64 JPEG text."""
    content = [image_part(im, side) for im in (images or [])] + [{"type": "text", "text": user}]
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": content if images else user}]
    last = None
    for a in range(retries):
        try:
            r = chat(msgs, kind=kind, task=task, effort="off", schema=schema, max_tokens=max_tokens, temperature=temperature,
                     top_p=0.8, live=live)
            return parse_json(r["text"])
        except (ValueError, KeyError) as e:
            last = f"bad JSON: {str(e)[:120]}"
        except Exception as e:
            last = str(e)[:200]
            if "not set up" in last:
                raise
        log(f"  qwen retry {a + 1}/{retries}: {last}")
        time.sleep(2 * (a + 1))
    raise RuntimeError(f"Qwen 4 failed: {last}")
