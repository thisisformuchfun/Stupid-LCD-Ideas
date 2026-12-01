"""Minimal Ollama client: JSON-schema constrained chat, optional images, model unload."""
import base64, io, json, time, urllib.request, urllib.error
from .util import cfg, log


def _post(path, body, timeout):
    url = cfg()["ollama"]["url"].rstrip("/") + path
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def ping():
    try:
        url = cfg()["ollama"]["url"].rstrip("/") + "/api/tags"
        with urllib.request.urlopen(url, timeout=5) as r:
            return [m["name"] for m in json.loads(r.read().decode()).get("models", [])]
    except Exception:
        return None


def has_model(name):
    names = ping() or []
    return name in names or (":" not in name and name + ":latest" in names)


_PULL = {"t": None, "name": None, "err": None}


def pull_bg(name):
    """Pull a model through Ollama in a background thread (the pipeline keeps working meanwhile)."""
    import threading
    t = _PULL["t"]
    if t is not None and t.is_alive():
        return
    def go():
        t0 = time.time(); shown = -1
        try:
            url = cfg()["ollama"]["url"].rstrip("/") + "/api/pull"
            req = urllib.request.Request(url, data=json.dumps({"model": name, "stream": True}).encode(), headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(req, timeout=600) as r:          # progress lines stream in; resumes a partial download
                for ln in r:
                    try:
                        m = json.loads(ln)
                    except Exception:
                        continue
                    if m.get("error"):
                        raise RuntimeError(m["error"])
                    tot, got = m.get("total") or 0, m.get("completed") or 0
                    if tot > 5e8:                                          # the big layer
                        pct = int(100 * got / tot) // 10 * 10
                        if pct != shown:
                            shown = pct; log(f"llm: pulling {name}: {pct}% of {tot / 1e9:.1f} GB")
                    if m.get("status") == "success":
                        break
            log(f"llm: pulled {name} in {(time.time() - t0) / 60:.1f} min")
        except Exception as e:
            _PULL["err"] = str(e)[:200]; log(f"llm: pull of {name} failed: {_PULL['err']}")
    _PULL.update(name=name, err=None, t=threading.Thread(target=go, daemon=True)); _PULL["t"].start()


_STATS = {}


def _stats(model, r, txt):
    """Log Ollama's own timings for the first calls to each model (and every empty reply), so slow stages can be
    diagnosed from out/forge.log: load time, prompt and output tokens, tokens/s, and whether it spent tokens thinking."""
    n = _STATS[model] = _STATS.get(model, 0) + 1
    if n > 3 and txt:
        return
    ns = 1e9
    ec, ed = r.get("eval_count", 0), r.get("eval_duration", 0) / ns
    log(f"  llm {model}: load {r.get('load_duration', 0) / ns:.1f}s, prompt {r.get('prompt_eval_count', 0)} tok "
        f"{r.get('prompt_eval_duration', 0) / ns:.1f}s, out {ec} tok {ed:.1f}s ({ec / ed if ed else 0:.0f} tok/s), "
        f"total {r.get('total_duration', 0) / ns:.1f}s, thinking {len((r.get('message') or {}).get('thinking') or '')} chars"
        + ("" if txt else ", EMPTY content"))


def chat_json(model, system, user, schema, temperature=0.7, images=None, retries=4, num_ctx=8192):
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    if images:
        msgs[-1]["images"] = images
    body = {"model": model, "messages": msgs, "format": schema, "stream": False, "think": False, "keep_alive": "15m",
            "options": {"temperature": temperature, "num_ctx": num_ctx}}
    last = None
    for a in range(retries):
        try:
            r = _post("/api/chat", body, cfg()["ollama"].get("timeout_s", 300))
            txt = r["message"]["content"].strip()
            _stats(model, r, txt)
            if txt.startswith("```"):
                txt = txt.strip("`").split("\n", 1)[-1]
            return json.loads(txt)
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code} {e.read()[:200]}"
            if e.code == 400 and "think" in str(last):
                body.pop("think", None)
        except Exception as e:
            last = str(e)[:200]
        log(f"  llm retry {a + 1}/{retries}: {last}")
        time.sleep(3 * (a + 1))
    raise RuntimeError(f"LLM failed: {last}")


def unload_all():
    """Unload every model Ollama has on the GPU (whoever loaded it). Returns the names."""
    try:
        url = cfg()["ollama"]["url"].rstrip("/") + "/api/ps"
        with urllib.request.urlopen(url, timeout=10) as r:
            names = [m.get("name") or m.get("model") for m in json.loads(r.read().decode()).get("models", [])]
    except Exception:
        return []
    for n in names:
        unload(n)
    return names


def unload(model):
    try:
        _post("/api/generate", {"model": model, "keep_alive": 0}, 60)
    except Exception:
        pass


def img_b64(pil, side=512):
    im = pil.convert("RGB")
    im.thumbnail((side, side))
    b = io.BytesIO(); im.save(b, "JPEG", quality=88)
    return base64.b64encode(b.getvalue()).decode()
