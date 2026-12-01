"""Hourly rotation for the all stage (LCDs On Everything, Meatbag Labs).

Instead of finishing every render before any 3D or CAD starts, the run takes turns: renders + judging, 3D meshes, CAD,
then clips and a site refresh, each for a set number of minutes (rotation: in config.yaml), best ranks first in each.
So every hour the live view shows all four kinds of work, and 3D and CAD results arrive while renders are still going.
A stage with nothing to do hands its time to the next one; a stage that hits an error is logged, skipped for an hour,
and the rest keep going. Each turn ends by freeing the GPU for the next one (Z-Image and the judge, ComfyUI, CAD workers
all need most of the 24 GB)."""
import os, time, traceback
from .util import cfg, log, event, out, jsave, jload

ORDER = [("images", "Renders + judging"), ("3d", "3D meshes"), ("cad", "CAD models"), ("extras", "Clips + site")]
DEFAULT = {"images": 18, "3d": 18, "cad": 18, "extras": 6}


def _images(until):
    from . import images, qa
    ic = cfg()["images"]
    G, Q = int(ic.get("interleave_gen", 128)), int(cfg()["qa"].get("interleave_qa", 256))
    n = 0
    while time.time() < until:
        g = images.run(G, keep=True, until=until)
        q = qa.run(Q, prefer=images.LAST["files"])          # fresh renders get judged even when the slice just ended
        n += (g or 0) + (q or 0)
        if not g and not q:
            break
    return n


def _mesh_cad_waiting():
    import os
    from .util import out, jload
    from .cad import mesh_done
    g = jload(out("glb.json"), {}) or {}
    st = jload(out("cad.json"), {}) or {}
    return sum(1 for k, v in g.items() if v.get("ok") and os.path.exists(out("glb", "raw", f"{k}.glb")) and not mesh_done(st.get(k)))


def _3d(until):
    from . import model3d
    return model3d.run(None, until=until)


def _cad(until):
    """First CAD from the product renders (CAD-Coder), and the three-way CAD for items that have a mesh; when both have
    work, each gets half the slice so both kinds keep showing up."""
    from . import cad, model3d
    model3d.free()
    n = 0
    half = time.time() + (until - time.time()) / 2 if _mesh_cad_waiting() else until
    n += cad.run_image(until=half) or 0
    if time.time() < until:
        n += cad.run(until=until) or 0
    return n


def _extras(until):
    from . import clips, site
    n = clips.run(None, until=until) or 0
    site.maybe_refresh(force=True)
    return n


SLICE = {"images": _images, "3d": _3d, "cad": _cad, "extras": _extras}


def _handoff(k):
    """Free the GPU for the next turn."""
    try:
        if k == "images":
            from . import images, llm
            images.release()
            oc = cfg()["ollama"]
            for m in (oc.get("vlm_model"), oc.get("vlm_fallback"), oc.get("idea_model")):
                if m:
                    llm.unload(m)
        elif k == "3d":
            # stop ComfyUI outright: asking it to free memory leaves TRELLIS's models on the GPU (about 10 GB), and the
            # next turn then spills into system RAM and crawls. It starts again in about 35 s at the next 3D turn.
            from . import model3d
            model3d.interrupt(); model3d.stop_server()
        elif k == "cad":
            from . import model3d
            model3d.free()
    except Exception as e:
        log(f"rotation: freeing the GPU after {k} failed: {str(e)[:160]}")


def _start_index(order):
    """Pick up where the last run left off, so pauses (the PC in use by day) cannot keep 3D and CAD from their turn:
    the next turn if the last one finished or was nearly over when the run stopped, else that same turn again."""
    last = jload(out("slice.json"), None) or {}
    ks = [k for k, _ in order]
    if not last or last.get("s") not in ks or time.time() - float(last.get("t", 0)) > 12 * 3600:
        return 0
    i = ks.index(last["s"])
    stopped = float((jload(out("paused.json"), None) or {}).get("t", 0))
    nearly_over = stopped >= float(last.get("until", 0)) - 120
    return (i + 1) % len(ks) if last.get("done") or nearly_over else i


def stop():
    """The run is pausing or done: stop ComfyUI so nothing of the run stays on the GPU."""
    try:
        from . import model3d
        model3d.interrupt(); model3d.stop_server()
    except Exception:
        pass


def vram_note(label, settle=90, ok_gb=8.0):
    """How much of the GPU is already taken when a turn starts (so a leftover model shows up in the log). Waits up to
    `settle` seconds for it to drop below ok_gb first: a process that was just stopped can take a while to hand its
    memory back on Windows, and starting a big model on top of it makes everything spill into system RAM."""
    try:
        import pynvml
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        t0 = time.time()
        m = pynvml.nvmlDeviceGetMemoryInfo(h)
        while m.used / 2 ** 30 > ok_gb and time.time() - t0 < settle:
            time.sleep(5)
            m = pynvml.nvmlDeviceGetMemoryInfo(h)
        waited = time.time() - t0
        used = m.used / 2 ** 30
        who = f" (waited {waited:.0f}s for it to clear)" if waited >= 5 else ""
        if used > ok_gb:
            try:                                           # which programs hold the GPU (names; Windows often hides the sizes)
                import subprocess
                r = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader"],
                                   capture_output=True, text=True, timeout=15, creationflags=0x08000000 if os.name == "nt" else 0)
                apps = []
                for ln in (r.stdout or "").splitlines():
                    parts = [x.strip() for x in ln.split(",")]
                    if len(parts) >= 2:
                        apps.append(parts[1].replace("\\", "/").rsplit("/", 1)[-1] + (" " + parts[2] if len(parts) > 2 else ""))
                py = sum(1 for x in apps if x.lower().startswith("python"))
                keep = [x for x in apps if any(w in x.lower() for w in ("python", "ollama", "obs", "comfy"))]
                who += f"; {py} Python process(es) on the GPU" + (("; " + " | ".join(keep))[:300] if keep else "")
            except Exception:
                pass
        log(f"rotation: {label} starts with {used:.1f} of {m.total / 2 ** 30:.0f} GB of GPU memory in use{who}")
    except Exception:
        pass


def run():
    rc = cfg().get("rotation", {}) or {}
    mins = {k: float(rc.get(k, d)) for k, d in DEFAULT.items()}
    order = [(k, lbl) for k, lbl in ORDER if mins[k] > 0]
    plan = [{"s": k, "label": lbl, "mins": mins[k]} for k, lbl in order]
    log("rotation: " + ", ".join(f"{lbl} {mins[k]:.0f} min" for k, lbl in order))
    broken = {}                                          # stage -> when it failed; skipped for an hour
    if mins.get("cad", 0) > 0:
        try:
            from . import cad
            cad.kill_orphans()
            cad.coder_ready()                              # first time: starts the CAD-Coder download in the background now
        except Exception as e:
            log(f"rotation: CAD-Coder setup check failed: {str(e)[:160]}")
    first = _start_index(order)
    if first:
        log(f"rotation: picking up at {order[first][1]}")
    while True:
        did = 0
        for idx, (k, lbl) in enumerate(order):
            if idx < first:
                continue
            if broken.get(k) and time.time() - broken[k] < 3600:
                continue
            broken.pop(k, None)
            nk, nl = order[(idx + 1) % len(order)]
            until = time.time() + mins[k] * 60
            if k != "3d":
                try:
                    from . import model3d
                    model3d.stop_server()                    # a ComfyUI left from an earlier run or turn
                except Exception:
                    pass
            if k != "images":
                try:
                    from . import llm
                    gone = llm.unload_all()                  # a judge or idea model Ollama kept on the GPU
                    if gone:
                        log("rotation: unloaded from Ollama: " + ", ".join(gone))
                except Exception:
                    pass
            if k == "cad":
                try:
                    from . import cad
                    cad.kill_orphans()
                except Exception:
                    pass
            vram_note(lbl)
            event("slice", s=k, label=lbl, until=round(until), mins=mins[k], next=nl, plan=plan)
            jsave(out("slice.json"), {"t": time.time(), "s": k, "label": lbl, "until": round(until), "mins": mins[k], "next": nl, "plan": plan})
            log(f"rotation: {lbl} until {time.strftime('%H:%M', time.localtime(until))}")
            t0 = time.time(); n = 0
            try:
                n = SLICE[k](until) or 0
            except Exception:
                for ln in traceback.format_exc().rstrip().splitlines():
                    log("rotation ERROR " + ln)
                log(f"rotation: {lbl} failed, skipping it for an hour; the rest keep going")
                event("warn", msg=f"{lbl} hit an error and sits out for an hour (details in forge.log)")
                broken[k] = time.time()
            finally:
                _handoff(k)
            log(f"rotation: {lbl} did {n} in {(time.time() - t0) / 60:.1f} min")
            jsave(out("slice.json"), dict(jload(out("slice.json"), None) or {}, done=True))
            did += n
        if first:
            first = 0
            continue                                       # a picked-up round counts as partial: go around once more
        if not did:
            if not broken:
                log("rotation: nothing left to do in any stage")
                stop()
                return
            time.sleep(60)                                 # only a stage sitting out has work: wait for it
