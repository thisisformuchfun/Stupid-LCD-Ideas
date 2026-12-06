"""The forge's language-model client: every call goes to Qwen 4 (forge/qwen.py), whatever model name the caller passes.
Same interface the stages always used (chat_json with a JSON schema and optional base64 images), so ideas, specs, the
judge and the review did not change shape. Ollama is gone (Dec 4: this is a Qwen-only system now)."""
import base64, io
from .util import log
from . import qwen


def ping():
    """A list with the model's name when Qwen 4 is set up (weights, vision and engine on disk), else None."""
    return [qwen.alias()] if qwen.ready() else None


def has_model(name):
    return qwen.ready()


def pull_bg(name):
    """Nothing to pull: the weights come down once with SteveBench's downloader (forge/bench_fetch.py)."""
    return None


def chat_json(model, system, user, schema, temperature=0.7, images=None, retries=4, num_ctx=8192, think=False,
              kind="task", task="", live=None, max_tokens=None):
    """model and num_ctx are ignored (one model, its own context). think: False or "low"/"high" (True = low).
    With thinking on, the schema is asked for in words and checked here (the grammar applies to the whole reply)."""
    eff = "off" if not think else ("low" if think is True else str(think))
    if eff == "off":
        return qwen.ask_json(system, user, schema, images=images, kind=kind, task=task, temperature=temperature,
                             max_tokens=max_tokens or 1500, retries=retries, live=live)
    import json
    content = [qwen.image_part(im) for im in (images or [])] + [{"type": "text", "text": user + "\n\nAnswer with one JSON object that follows this schema:\n" + json.dumps(schema)}]
    msgs = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    last = None
    for a in range(retries):
        try:
            r = qwen.chat(msgs, kind=kind, task=task, effort=eff, max_tokens=max_tokens or 4000, temperature=temperature, live=live)
            return qwen.parse_json(r["text"])
        except Exception as e:
            last = str(e)[:200]
            log(f"  llm retry {a + 1}/{retries}: {last}")
    raise RuntimeError(f"LLM failed: {last}")


def unload_all():
    """Free the GPU: stop the Qwen 4 server. Returns the names stopped."""
    return [qwen.alias()] if qwen.stop("freeing the GPU") else []


def unload(model):
    """Kept for the old callers. Does nothing: Qwen 4 stays loaded until something else needs the GPU (images.run and
    SteveBench stop it themselves), so a judge pass followed by a brief pass does not reload it."""
    return None


def img_b64(pil, side=512):
    im = pil.convert("RGB")
    im.thumbnail((side, side))
    b = io.BytesIO(); im.save(b, "JPEG", quality=88)
    return base64.b64encode(b.getvalue()).decode()
