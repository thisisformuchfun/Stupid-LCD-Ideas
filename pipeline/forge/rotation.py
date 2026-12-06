"""Hourly rotation for the all stage (LCDs On Everything, Meatbag Labs). Since Dec 4 everything runs on Qwen 4.

Instead of finishing every render before any CAD starts, the run takes turns: render briefs + renders + judging, CAD,
then clips and a site refresh, and a live SteveBench design, each for a set number of minutes (rotation: in config.yaml),
best ranks first in each. Qwen 4 (forge/qwen.py) writes the briefs, judges the renders, drafts the CAD in build123d and
checks it; Z-Image draws. The two cannot share the 24 GB, so Qwen 4 steps off the card while Z-Image draws (it reloads
in about 15 s) and Z-Image waits parked in system RAM while Qwen 4 works. A stage with nothing to do hands its time to
the next one; a stage that hits an error is logged, skipped for an hour, and the rest keep going."""
import os, time, traceback
from .util import cfg, log, event, out, jsave, jload

ORDER = [("ideas", "Qwen judges the ideas"), ("images", "Briefs, renders + judging"), ("cad", "Qwen 4 CAD"), ("extras", "Clips + site"), ("stevebench", "SteveBench")]
DEFAULT = {"ideas": 20, "images": 18, "cad": 18, "extras": 6, "stevebench": 12, "build": 45}
LINE = [("build", "The line: one product at a time"), ("stevebench", "SteveBench")]     # since Dec 5 (forge/showcase.py); ORDER is the old batch rotation


def _line():
    from . import showcase
    return showcase.enabled()


def _build(until):
    """The line: one product after the other, each from brief to 3D model, until the turn is over (a product that has started is
    finished). Two products in a row with nothing to show for it end the turn early."""
    from . import showcase, site
    n = miss = 0
    while time.time() < until and showcase.due():
        _wait_gpu_hold()
        if showcase.run():
            n += 1; miss = 0
        else:
            miss += 1
            if miss >= 2:
                break
            time.sleep(5)
    try:
        site.maybe_refresh(force=True)
    except Exception as e:
        log(f"rotation: site refresh failed: {str(e)[:160]}")
    return n


def _booth(turn):
    """Qwen 4 writes the booth's lines about the project for this turn, from its real numbers (forge/booth.py, a few seconds)."""
    try:
        from . import booth
        booth.pack_show(turn)
    except Exception as e:
        log(f"rotation: no lines for the booth: {str(e)[:120]}")


def _ideas(until):
    """Qwen 4 judges the ideas as text before anything is drawn (forge/ideajudge.py)."""
    from . import ideajudge
    _booth("The hearing. Qwen 4 judges ideas as text, one after the other, rewrites the weak ones and approves the best.")
    return ideajudge.run(until=until)


def _has_work(k):
    """Skip a turn that would do nothing: the idea round once it is over, and everything that needs pictures before it is."""
    from . import ideajudge
    if k == "build":
        from . import showcase
        return showcase.due()
    if k == "ideas":
        return not ideajudge.complete()
    if k in ("images", "cad", "extras"):
        ok = ideajudge.cleared()
        if ok is not None and not ok:
            return k == "images" and _side_work()
    if k == "images":
        return _images_has_work()
    if k == "cad":
        from . import b3d
        return bool(b3d.enabled() and b3d.todo_items(1))       # renders at the bar with no CAD, or CAD still under the bar
    return True


def _side_work():
    from . import images
    return images.has_pending_side()


def _images(until):
    from . import images, qa
    ic = cfg()["images"]
    G, Q = int(ic.get("interleave_gen", 128)), int(cfg()["qa"].get("interleave_qa", 256))
    from . import specs
    n = 0
    while time.time() < until:
        try:
            if not n:
                _booth("The pictures. Qwen 4 writes a brief for each approved idea, an image model draws it, and Qwen 4 scores every picture; under 9 of 10 it is drawn again. On screen each picture fights a cartoon judge.")
            specs.run(G)                                   # Qwen 4 writes the briefs for the next batch, just in time
        except Exception as e:
            log(f"rotation: render briefs failed: {str(e)[:200]}")
        g = images.run(G, keep=True, until=until)          # Qwen 4 steps off the GPU for Z-Image here
        q = qa.run(Q, prefer=images.LAST["files"], until=until)  # fresh renders get judged even when the slice just ended
        n += (g or 0) + (q or 0)
        if not g and not q:
            break
    return n


def _images_has_work():
    """Fast check so a completed images+QA stage does not emit empty slice events or VRAM handoffs every cycle."""
    from . import images, build
    qa_on = cfg()["qa"]["enabled"]
    max_att = int(cfg()["qa"]["max_attempts"]) if qa_on else 1
    st = images.state()
    from . import ideajudge
    ok = ideajudge.cleared()
    for it in build.items():
        if ok is not None and int(it["id"]) not in ok:
            continue
        e = st.get(str(it["id"])) or {"att": []}
        if images.needs_work(e, max_att, qa_on) or images.again(e, max_att, qa_on):
            return True
        if qa_on and any(a.get("qa") is None for a in images.live(e)):
            return True
    if images.has_pending_side():
        return True
    return False


def _cad(until):
    """Qwen 4 drafts CAD in build123d for every item whose render passed, best ranks first (forge/b3d.py)."""
    from . import b3d
    _booth("The engineering. Qwen 4 writes every winner as a real CAD model in Python code, builds it, looks at it and fixes it, up to three rounds each.")
    return b3d.run(until=until)


def _extras(until):
    from . import clips, site
    n = clips.run(None, until=until) or 0
    site.maybe_refresh(force=True)
    return n


def _stevebench(until):
    """One SteveBench design live on the stream (forge/stevebench.py). It always runs its full 8 minutes once started."""
    from . import stevebench
    return stevebench.run(until)


SLICE = {"ideas": _ideas, "images": _images, "cad": _cad, "extras": _extras, "stevebench": _stevebench, "build": _build}


def _handoff(k, did=1):
    """Free the GPU for the next turn."""
    try:
        if k == "images":
            from . import images
            if not images.keep_parked():
                images.release()
        elif k in ("cad", "build"):
            from . import b3d
            b3d.stop_worker()
            if k == "build":
                from . import images
                if not images.keep_parked():
                    images.release()
        elif k == "stevebench":
            from . import stevebench
            stevebench.kill_children()
    except Exception as e:
        log(f"rotation: freeing the GPU after {k} failed: {str(e)[:160]}")


def _build_live(plan, nxt):
    """Every showcase.every approved ideas: one of them is built live, start to finish, between two turns (forge/showcase.py)."""
    from . import showcase, b3d
    try:
        if _line() or not showcase.due():                  # the line has its own turn
            return 0
        lbl = "Qwen builds one, live"; t = time.time()
        sl = {"s": "build", "label": lbl, "until": round(t + 720), "mins": 12, "next": nxt, "plan": plan}
        event("slice", **sl); jsave(out("slice.json"), dict(sl, t=t)); log(f"rotation: {lbl}")
        n = showcase.run()
        log(f"rotation: {lbl} did {n} in {(time.time() - t) / 60:.1f} min")
        return n
    except Exception:
        for ln in traceback.format_exc().rstrip().splitlines():
            log("rotation ERROR " + ln)
        return 0
    finally:
        _handoff("images"); _handoff("cad")


def _music(plan, nxt):
    """New tracks for the stream's playlists (forge/music.py): a few minutes before a turn while the songbook has tracks
    that are not made yet. Qwen 4 is off the card meanwhile; the turn that follows loads it again."""
    try:
        from . import music
        m = float((cfg().get("rotation") or {}).get("music", 6))
        if m <= 0 or not (music.pending() or music.pending_masters()) or music.ready():
            return 0
        t = time.time(); until = t + m * 60
        event("slice", s="music", label="Recording new music", until=round(until), mins=m, next=nxt, plan=plan)
        log(f"rotation: recording new music until {time.strftime('%H:%M', time.localtime(until))}")
        n = music.run(until)
        log(f"rotation: music did {n} in {(time.time() - t) / 60:.1f} min")
        return n
    except Exception:
        for ln in traceback.format_exc().rstrip().splitlines():
            log("rotation ERROR " + ln)
        try:
            from . import music
            music.stop()
        except Exception:
            pass
        return 0


def _start_index(order):
    """Pick up where the last run left off, so pauses (the PC in use by day) cannot keep 3D and CAD from their turn:
    the next turn if the last one finished or was nearly over when the run stopped, else that same turn again."""
    last = jload(out("slice.json"), None) or {}
    ks = [k for k, _ in order]
    paused_p = out("paused.json")
    paused = jload(paused_p, None) or {}
    try:
        if os.path.exists(paused_p):
            os.remove(paused_p)
    except OSError:
        pass
    if not last or last.get("s") not in ks or time.time() - float(last.get("t", 0)) > 12 * 3600:
        return 0
    i = ks.index(last["s"])
    stopped = float(paused.get("t", 0))
    if stopped < float(last.get("t", 0)):
        try:
            stopped = min(time.time(), os.path.getmtime(out("forge.log")))
        except OSError:
            stopped = 0.0
    nearly_over = stopped >= float(last.get("until", 0)) - 120
    return (i + 1) % len(ks) if last.get("done") or nearly_over else i


def stop():
    """The run is pausing or done: nothing of the run stays on the GPU."""
    try:
        from . import b3d, qwen
        b3d.stop_worker(); qwen.stop("the run is pausing")
    except Exception:
        pass
    try:
        from . import images
        images.release()
    except Exception:
        pass
    try:
        from . import music
        music.stop()
    except Exception:
        pass


def _wait_gpu_hold(max_wait=300):
    """Pause cleanly between GPU turns while a local calibration/test holds out/gpu_hold.flag (auto-expires after 10 min)."""
    p = out("gpu_hold.flag")
    t0 = time.time(); noted = False
    while os.path.exists(p) and time.time() - t0 < max_wait:
        try:
            if time.time() - os.path.getmtime(p) > 600:
                os.remove(p); break
        except OSError:
            break
        if not noted:
            log("rotation: waiting for local GPU calibration (out/gpu_hold.flag) to finish"); noted = True
        time.sleep(3)


def vram_note(label, settle=90, ok_gb=8.0):
    """How much of the GPU is already taken when a turn starts (so a leftover model shows up in the log). Waits up to
    `settle` seconds for it to drop below ok_gb first: a process that was just stopped can take a while to hand its
    memory back on Windows, and starting a big model on top of it makes everything spill into system RAM."""
    try:
        from . import thermal_lite
        nv = thermal_lite._nvml()
        if not nv:
            return
        pynvml, h = nv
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
    order = [(k, lbl) for k, lbl in (LINE if _line() else ORDER) if mins[k] > 0]
    plan = [{"s": k, "label": lbl, "mins": mins[k]} for k, lbl in order]
    log("rotation: " + ", ".join(f"{lbl} {mins[k]:.0f} min" for k, lbl in order))
    broken = {}                                          # stage -> when it failed; skipped for an hour
    if mins.get("cad", 0) > 0:
        try:
            from . import b3d
            b3d.ensure_env()                               # first time: sets up build123d in .venv-b3d in the background
        except Exception as e:
            log(f"rotation: build123d setup check failed: {str(e)[:160]}")
    try:                                                   # SteveBench on the stream: first time, fetch its model in the background
        from . import stevebench
        stevebench.ensure_fetch()
    except Exception as e:
        log(f"rotation: SteveBench setup check failed: {str(e)[:160]}")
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
            if not _has_work(k):
                continue
            if k == "stevebench":
                try:
                    from . import stevebench
                    if not stevebench.due():
                        continue
                except Exception as e:
                    log(f"rotation: SteveBench check failed: {str(e)[:160]}")
                    continue
            _wait_gpu_hold()
            _music(plan, lbl)
            did += _build_live(plan, lbl)
            nl = next((order[(idx + d) % len(order)][1] for d in range(1, len(order) + 1) if _has_work(order[(idx + d) % len(order)][0])), lbl)
            _wait_gpu_hold()
            qup = False
            try:
                from . import qwen
                qup = bool(qwen.up())
            except Exception:
                pass
            vram_note(lbl, settle=0 if qup else 90)    # Qwen 4 is kept loaded on purpose; whoever needs the card stops it
            until = time.time() + mins[k] * 60
            event("slice", s=k, label=lbl, until=round(until), mins=mins[k], next=nl, plan=plan)
            jsave(out("slice.json"), {"t": time.time(), "s": k, "label": lbl, "until": round(until), "mins": mins[k], "next": nl, "plan": plan})
            log(f"rotation: {lbl} until {time.strftime('%H:%M', time.localtime(until))}")
            t0 = time.time(); n = 0
            try:
                n = SLICE[k](until) or 0
                left = until - time.time()
                if k == "ideas" and _build_live(plan, lbl if left > 120 else nl) and left > 120:     # ten more approved: one was built, now the rest of the turn
                    until = time.time() + left; sl = {"s": k, "label": lbl, "until": round(until), "mins": mins[k], "next": nl, "plan": plan}
                    event("slice", **sl); jsave(out("slice.json"), dict(sl, t=time.time()))
                    n += SLICE[k](until) or 0
            except Exception:
                for ln in traceback.format_exc().rstrip().splitlines():
                    log("rotation ERROR " + ln)
                log(f"rotation: {lbl} failed, skipping it for an hour; the rest keep going")
                event("warn", msg=f"{lbl} hit an error and sits out for an hour (details in forge.log)")
                broken[k] = time.time()
            finally:
                _handoff(k, did=n)
            log(f"rotation: {lbl} did {n} in {(time.time() - t0) / 60:.1f} min")
            jsave(out("slice.json"), dict(jload(out("slice.json"), None) or {}, done=True))
            did += n
        try:
            from . import stevebench
            stevebench.round_passed()
        except Exception:
            pass
        if first:
            first = 0
            continue                                       # a picked-up round counts as partial: go around once more
        if not did:
            wait = None
            try:
                from . import stevebench
                wait = stevebench.waiting()
            except Exception as e:
                log(f"rotation: SteveBench check failed: {str(e)[:160]}")
            if wait is not None:                           # only SteveBench is left: keep the run up for its next turn
                log(f"rotation: only SteveBench has work; next design in about {wait / 60:.0f} min")
                stop()                                     # nothing of the pipeline stays on the GPU meanwhile
                t_end = time.time() + wait
                while time.time() < t_end:
                    time.sleep(min(30.0, max(1.0, t_end - time.time())))
                    if not stevebench.waiting():           # due now (or switched off / gone)
                        break
                continue
            if not broken:
                log("rotation: nothing left to do in any stage")
                stop()
                return
            time.sleep(60)                                 # only a stage sitting out has work: wait for it
