"""lcd-forge: turn the 2,052-idea "Add an LCD" catalog into 10,000 ideas with new renders, clips and 3D, on one RTX 4090.

  python run.py doctor          check GPU, Python packages, ffmpeg, Ollama models, ComfyUI
  python run.py all             every stage in order; safe to stop and rerun, it resumes
  python run.py <stage> [--limit N]
        stages: ideas rank ideajudge specs images qa clips 3d cad site pack
  python run.py bench           render the same 6 items with Z-Image-Turbo and FLUX.2 klein, print seconds per image
  python run.py status          what is done, what is left
  python run.py all --dry-run   whole pipeline against built-in fake Ollama and ComfyUI servers with placeholder images
"""
import argparse, os, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)


def acquire_lock():
    """One pipeline at a time (the scheduled task and a manual run must not share the GPU)."""
    from forge.util import out
    p = out("run.lock")
    if os.path.exists(p):
        try:
            with open(p, encoding="utf-8") as f:
                pid = int(f.read().strip() or 0)
        except Exception:
            pid = 0
        if pid and pid_alive(pid):
            print(f"another lcd-forge run is active (pid {pid}); exiting"); sys.exit(0)
    with open(p, "w", encoding="utf-8") as f:
        f.write(str(os.getpid()))
    import atexit

    def _unlock():
        try:
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    cur = f.read().strip()
                if cur == str(os.getpid()):
                    os.remove(p)
        except OSError:
            pass
    atexit.register(_unlock)


def pid_alive(pid):
    if os.name == "nt":
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
            if code.value != 259:
                return False
            buf = ctypes.create_unicode_buffer(512)
            sz = ctypes.c_ulong(len(buf))
            if ctypes.windll.kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
                exe = os.path.basename(buf.value).lower()
                if exe and not exe.startswith("python"):
                    return False
            return True
        finally:
            ctypes.windll.kernel32.CloseHandle(h)
    try:
        os.kill(pid, 0); return True
    except Exception:
        return False


def idle_seconds():
    if os.name != "nt":
        return 10 ** 9
    import ctypes

    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LII(); li.cbSize = ctypes.sizeof(LII)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
        return 10 ** 9
    return ((ctypes.windll.kernel32.GetTickCount() - li.dwTime) & 0xFFFFFFFF) / 1000.0


def allowed_now():
    """Run any time between night_start and night_end, and any time OBS is open (the stream is up:
    schedule.run_while_streaming); otherwise only while nobody has touched the PC for idle_minutes."""
    from forge.util import cfg
    sc = cfg().get("schedule", {})
    h = time.localtime().tm_hour
    a, b = int(sc.get("night_start", 18)), int(sc.get("night_end", 9))
    night = (h >= a or h < b) if a > b else (a <= h < b)
    if night or idle_seconds() >= 60 * float(sc.get("idle_minutes", 15)):
        return True, night
    try:
        from forge import sched
        return sched.stream_override(), night
    except Exception:
        return False, night


def on_hold():
    """out\\hold.flag: the system is being rebuilt. No run starts (scheduled, idle, keeper or by hand with "all"), and a
    running one frees the GPU and stops within 30 s. Delete the flag to go back on air."""
    from forge.util import out
    return os.path.exists(out("hold.flag"))


def gate():
    """Scheduled runs: not before schedule.not_before; at night always; by day only once the PC has been idle
    for idle_minutes (the idle trigger can fire sooner, so wait it out, and give up as soon as someone touches it)."""
    from forge import util
    if on_hold():
        util.log("schedule: on hold (out\\hold.flag); not starting"); return False
    nb = str(util.cfg().get("schedule", {}).get("not_before") or "")
    if nb and time.strftime("%Y-%m-%d %H:%M") < nb:
        util.log(f"schedule: first run is set for {nb}; not starting"); return False
    ok, night = allowed_now()
    last = idle_seconds()
    while not ok:
        time.sleep(30)
        cur = idle_seconds()
        if cur < last:
            util.log("schedule: PC in use outside the night window; not starting"); return False
        last = cur
        ok, night = allowed_now()
    return True


def watchdog():
    """Unattended runs back off as soon as someone uses the PC outside the night window: free the GPU and exit.
    Every stage resumes where it stopped, so the next 6 PM or idle trigger picks it up again.
    out\\restart.flag also stops it; run_all.bat sees the flag, deletes it and starts over, so new code takes effect."""
    import threading
    from forge.util import log, cfg

    from forge.util import out
    flag = out("restart.flag")

    def loop():
        while True:
            time.sleep(30)
            ok, night = allowed_now()
            restart = os.path.exists(flag)
            hold = on_hold()
            if hold:
                ok = False; restart = False
            if restart or not ok:
                log("restart requested (out\\restart.flag): stopping so run_all.bat starts again on the new code" if restart else
                    "on hold (out\\hold.flag): freeing the GPU and stopping" if hold else
                    "schedule: PC in use outside the night window, pausing (will resume on the next trigger)")
                try:
                    from forge import b3d
                    b3d.stop_worker()                         # the build123d worker runs as a separate process
                except Exception:
                    pass
                try:
                    from forge import stevebench
                    stevebench.kill_children()                # SteveBench's llama-server and harness
                except Exception:
                    pass
                try:
                    from forge import llm
                    llm.unload_all()                          # Qwen 4's server
                except Exception:
                    pass
                try:
                    from forge import music
                    music.stop()                              # ComfyUI, when tracks were being made
                except Exception:
                    pass
                try:
                    from forge import power
                    if not restart:
                        power.stop()                          # pausing: reset GPU limit (on restart, keep guard alive to avoid 480W race)
                except Exception:
                    pass
                try:
                    from forge import tokens
                    tokens.flush()
                except Exception:
                    pass
                try:
                    from forge.util import jsave
                    jsave(out("paused.json"), {"t": time.time(), "why": "restart" if restart else "schedule"})
                except Exception:
                    pass                                      # the rotation picks up at the right turn next time
                try:
                    lp = out("run.lock")
                    if os.path.exists(lp):
                        with open(lp, encoding="utf-8") as f:
                            cur = f.read().strip()
                        if cur == str(os.getpid()):
                            os.remove(lp)
                except OSError:
                    pass
                os._exit(0)
    threading.Thread(target=loop, daemon=True).start()


def keep_awake():
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # ES_CONTINUOUS | ES_SYSTEM_REQUIRED
        except Exception:
            pass


def dry_setup(args):
    from forge import util
    c = util.load_config(args.config)
    from tests import mock_qwen
    po = mock_qwen.start(0)
    c["out_dir"] = args.out or "out_dry"
    c.setdefault("qwen", {})["url"] = f"http://127.0.0.1:{po}"
    if os.environ.get("LCD_B3D_PY"):
        c["cad"].setdefault("b3d", {})["python"] = os.environ["LCD_B3D_PY"]
    c["images"]["backend"] = args.backend or "mock"
    c.setdefault("stevebench", {})["enabled"] = False             # never start the 20 GB download from a dry run
    if args.target:
        c["ideas"]["target_total"] = args.target
    c["clips"]["top_n"] = min(c["clips"]["top_n"], args.clips)
    util.log(f"dry run: fake Qwen 4 on {po}, images={c['images']['backend']}, out={c['out_dir']}")


def status():
    from forge.util import cfg, out, jload, jl_read
    from forge import ideas, images
    seed = ideas.seed_items(); new = jl_read(out("ideas", "new.jsonl"))
    items = jload(out("items.json")) or []
    sp = jload(out("specs.json"), {}) or {}
    st = images.state()
    fin = sum(1 for e in st.values() if e.get("final")); att = sum(len(e.get("att", [])) for e in st.values())
    unq = sum(1 for e in st.values() for a in e.get("att", []) if a.get("qa") is None)
    clips = len([f for f in os.listdir(out("clips")) if f.endswith(".mp4") and not f.startswith("_")]) if os.path.isdir(out("clips")) else 0
    g = jload(out("glb.json"), {}) or {}
    cd = jload(out("cad.json"), {}) or {}
    print(f"ideas   {len(seed) + len(new):,} / {cfg()['ideas']['target_total']:,}  ({len(new):,} new)")
    print(f"ranked  {len(items):,}")
    from forge import ideajudge
    jc = ideajudge.counts()
    print(f"judged  {jc['n']:,} ideas as text: {jc['keep']:,} kept, {jc['twist']:,} twisted, {jc['new']:,} replaced")
    print(f"specs   {len(sp):,}")
    print(f"images  {fin:,} final, {att:,} attempts, {unq:,} waiting for QA")
    print(f"clips   {clips:,} / {cfg()['clips']['top_n']:,}")
    print(f"3d      {sum(1 for v in g.values() if v.get('ok')):,} ok, {sum(1 for v in g.values() if not v.get('ok')):,} failed, target {cfg()['model3d']['top_n']}")
    print(f"cad     {sum(1 for v in cd.values() if v.get('ok')):,} ok, {sum(1 for v in cd.values() if not v.get('ok')):,} failed (CAD follows the 3D meshes)")
    m = jload(out("site_manifest.json"))
    if m:
        print(f"site    {m['count']} files, {m['mb']} MB, {len(m['batches'])} publish batches")


def doctor():
    import shutil, subprocess
    from forge.util import cfg
    ok = True

    def line(good, what, fix=""):
        nonlocal ok
        ok &= bool(good)
        print(("  ok   " if good else "  FIX  ") + what + ("" if good else "  ->  " + fix))
    print("lcd-forge doctor")
    try:
        import torch
        g = torch.cuda.is_available()
        line(g, f"torch {torch.__version__}, CUDA {'yes: ' + torch.cuda.get_device_name(0) + ', ' + str(round(torch.cuda.get_device_properties(0).total_memory / 2 ** 30)) + ' GB' if g else 'no'}",
             "install the CUDA build of torch (setup script does this)")
    except Exception as e:
        line(False, "torch import", str(e))
    try:
        import diffusers
        line(hasattr(diffusers, "ZImagePipeline") and hasattr(diffusers, "Flux2KleinPipeline"), f"diffusers {diffusers.__version__}", "pip install -U diffusers")
    except Exception as e:
        line(False, "diffusers import", str(e))
    from forge.clips import ffmpeg
    try:
        line(True, "ffmpeg " + ffmpeg())
    except (SystemExit, RuntimeError) as e:
        line(False, "ffmpeg", str(e))
    from forge import qwen, b3d
    line(qwen.ready(), f"{qwen.name()} (weights, vision projector, llama.cpp)", f"missing {qwen.missing()}: the run downloads it (forge/bench_fetch.py)")
    line(b3d.env_ok(), "build123d (.venv-b3d)", "the run sets it up the first time (python -m forge.b3d --setup)")
    try:
        from huggingface_hub import try_to_load_from_cache
        repo = {"zimage": cfg()["images"]["zimage_repo"], "flux2klein": cfg()["images"]["flux2klein_repo"]}.get(cfg()["images"]["backend"])
        if repo:
            hit = try_to_load_from_cache(repo, "model_index.json")
            line(isinstance(hit, str), f"image model {repo} downloaded", f"hf download {repo}  (the setup script does this)")
        else:
            print(f"  --   images.backend is {cfg()['images']['backend']} (test backend)")
    except Exception as e:
        line(False, "huggingface_hub", str(e))
    print("  ok   Node.js (GLB compression)" if shutil.which("npx") else "  --   Node.js not found: GLBs are not compressed, big ones are dropped (optional)")
    try:
        free = shutil.disk_usage(HERE).free / 2 ** 30
        line(free > 60, f"{free:.0f} GB free disk", "need about 60 GB (models 45 GB, outputs 10 GB)")
    except Exception:
        pass
    print("ready" if ok else "fix the lines marked FIX, then run: python run.py all")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("stage", choices=["doctor", "all", "ideas", "rank", "specs", "images", "qa", "clips", "3d", "cad", "site", "pack", "bench", "status", "ideajudge", "setup3d", "gate", "dash", "judges", "broadcast", "music", "tiktok"])
    ap.add_argument("--limit", type=int, default=None, help="do at most N units of work in this stage")
    ap.add_argument("--config", default=None)
    ap.add_argument("--dry-run", action="store_true", help="fake Ollama + ComfyUI, placeholder images, separate out folder")
    ap.add_argument("--backend", default=None, help="images backend override: zimage, flux2klein, sdturbo, mock")
    ap.add_argument("--target", type=int, default=None, help="dry run: number of ideas (default from config)")
    ap.add_argument("--clips", type=int, default=120, help="dry run: clips for the top N")
    ap.add_argument("--models", type=int, default=12, help="dry run: 3D models for the top N")
    ap.add_argument("--out", default=None)
    ap.add_argument("--real-cad", action="store_true", help="dry run: use the real CAD worker (.venv-cad) instead of the mock")
    ap.add_argument("--cdn", default=None, help="base URL for three.js in the built page (testing)")
    ap.add_argument("--open", action="store_true", help="dash: open the dashboard in the browser")
    ap.add_argument("--unattended", action="store_true", help="scheduled-task mode: obey the night/idle schedule")
    ap.add_argument("--bc", default="start", choices=["start", "auto", "setup", "stop", "status", "autostart-on", "autostart-off"],
                    help="broadcast: the YouTube stream through OBS (forge/broadcast.py, start_broadcast.bat)")
    ap.add_argument("--tk", default="status", choices=["status", "next", "render", "post", "ingest", "analyze"],
                    help="tiktok: vertical short generator, official API uploader, and engagement data miner (forge/tiktok.py)")
    ap.add_argument("--format", default="auto", choices=["auto", "roast", "vs_cad", "shame", "plunger"],
                    help="tiktok render/next format override")
    ap.add_argument("--mode", default="draft", choices=["draft", "direct"],
                    help="tiktok post mode: draft (TikTok inbox, no audit needed) or direct (audited Content Posting API)")
    ap.add_argument("--csv", default=None, help="tiktok ingest: path to a TikTok Studio analytics CSV file")
    a = ap.parse_args()
    from forge import util
    if a.dry_run:
        dry_setup(a)
    else:
        util.load_config(a.config)
        if a.out:
            util.cfg()["out_dir"] = a.out
        if a.backend:
            util.cfg()["images"]["backend"] = a.backend
    if a.stage == "broadcast":                            # the YouTube stream through OBS (no lock: it only starts OBS)
        from forge import broadcast
        sys.exit(broadcast.main(a.bc) or 0)
    if a.stage == "tiktok":                               # vertical shorts + engagement mining (CPU-only, safe alongside live run)
        from forge import tiktok
        sys.exit(tiktok.main(cmd=a.tk, limit=a.limit, fmt=a.format, mode=a.mode, csv_path=a.csv) or 0)
    if a.stage == "dash":                                 # the live dashboard server (no lock: it only reads)
        from forge import dash
        return dash.serve(open_browser=a.open)
    if a.stage == "music":                                # the playlists (forge/music.py): make what the songbook lists and data/music lacks
        from forge import music
        if a.limit == 0:
            print(music.status()); return
        print("made", music.run(limit=a.limit), "tracks;", music.status()); return
    if a.stage == "judges":
        from forge import judges
        n = judges.fill(budget_s=10 ** 6); print(f"judges: {n} new images"); return
    if a.stage not in ("doctor", "status", "setup3d", "gate", "dash") and on_hold() and not a.dry_run:
        util.log(f"on hold (out\\hold.flag): '{a.stage}' not started"); print("on hold (out\\hold.flag)"); return
    if a.stage not in ("doctor", "status", "setup3d", "gate"):
        acquire_lock()
    if a.stage == "gate":                                 # run_all.bat asks this before starting Ollama/ComfyUI
        sys.exit(0 if gate() else 1)
    if a.unattended:
        if not gate():
            return
        watchdog()
    keep_awake()
    if a.stage == "all" and not a.dry_run:
        try:
            from forge import dash
            dash.ensure(open_browser=not a.unattended)  # live view; opens it on manual runs
        except Exception:
            pass
    if a.stage in ("all", "images", "qa", "3d", "cad", "bench") and not a.dry_run:
        try:
            from forge import power
            power.start()                               # power cap while this run works; reset on any exit
            import atexit
            atexit.register(power.stop)
        except Exception:
            pass
    if a.stage == "all" and not a.dry_run:
        try:
            from forge import reset
            reset.maybe()                               # out\reset.flag: archive the listed outputs before any state is loaded
        except Exception as e:
            util.log(f"reset failed: {str(e)[:200]}")
    from forge import ideas, build, specs, images, qa, clips, site
    t0 = time.time()
    s = a.stage
    if s == "all" and (not a.dry_run or os.environ.get("LCD_TEST_PREP")):
        from forge import prep                          # the move to Qwen 4: finished here while the construction page is up
        while prep.on():
            if prep.run():
                while prep.on():
                    time.sleep(15)
            else:
                util.log("prep: trying again in 10 minutes")
                for _ in range(40):
                    if not prep.on():
                        break
                    time.sleep(15)
    if s == "doctor":
        sys.exit(0 if doctor() else 1)
    if s == "status":
        return status()
    if s == "setup3d":
        from forge import model3d
        sys.exit(0 if model3d.setup_models() else 1)
    if s == "bench":
        return images.bench([a.backend] if a.backend else None)
    if s in ("ideas", "all"):
        ideas.run(a.limit)
    if s in ("rank", "all") or s == "ideas":
        build.run()
    if s == "all":
        site.maybe_refresh(force=True, cdn=a.cdn)       # all 10,000 cards right away, with whatever media exists so far
    if s == "ideajudge" or (s == "all" and not (util.cfg().get("rotation") or {}).get("enabled")):
        from forge import ideajudge                     # Qwen 4 judges every idea as text before anything is drawn
        ideajudge.run(a.limit)
    if s == "specs" or (s == "all" and not (util.cfg().get("rotation") or {}).get("enabled")):
        specs.run(a.limit)                              # with the rotation on, Qwen 4 writes each batch's briefs just before it is drawn
    if s == "images":
        images.run(a.limit)
    if s == "qa":
        qa.run(a.limit)
    if s == "all" and (util.cfg().get("rotation") or {}).get("enabled"):
        # renders, 3D, CAD and clips take turns every hour instead of one after another (forge/rotation.py)
        from forge import rotation
        rotation.run()
        site.run(a.cdn)
        site.pack()
        util.log(f"done: {s} in {(time.time() - t0) / 60:.1f} min")
        status()
        return
    if s == "all":
        # generate -> check -> regenerate the failures, until nothing is left (each pass swaps the GPU between models)
        ic = util.cfg()["images"]
        if ic.get("interleave", True) and util.cfg()["qa"]["enabled"]:
            # draw a batch, judge it (plus some backlog), draw the next: both models stay warm (Z-Image parks in RAM
            # while the judge has the GPU), and the dashboard always has renders or verdicts coming in
            G, Q = int(ic.get("interleave_gen", 64)), int(util.cfg()["qa"].get("interleave_qa", 96))
            while True:
                g = images.run(G, keep=True)
                q = qa.run(Q, prefer=images.LAST["files"])
                if not g and not q:
                    break
            images.release()
        else:
            for p in range(int(util.cfg()["qa"]["max_attempts"]) + 1):
                g = images.run(a.limit)
                q = qa.run()
                if not g and not q:
                    break
    if s in ("clips", "all"):
        clips.run(a.limit)
    if s == "3d":
        from forge import model3d                       # retired Dec 4 (the GLB now comes from the CAD solid); kept for reference
        model3d.run(a.limit)
    if s == "cad" or s == "all":
        from forge import b3d                           # Qwen 4 drafts CAD in build123d (rotation off: one pass over everything)
        b3d.run(a.limit)
    if s in ("site", "all"):
        site.run(a.cdn)
    if s in ("pack", "all"):
        site.pack()
    util.log(f"done: {s} in {(time.time() - t0) / 60:.1f} min")
    if s == "all":
        status()


def _crashed():
    """The run died on an error: put the traceback in forge.log, and (for an unattended all-stage run) ask run_all.bat
    to start again in a minute through out/crash.flag, at most 5 times an hour so a hard fault cannot loop forever."""
    import traceback
    from forge import util
    try:
        for ln in traceback.format_exc().rstrip().splitlines():
            util.log("CRASH " + ln)
        if "all" in sys.argv and "--unattended" in sys.argv:
            p = util.out("crashes.json")
            now = time.time()
            ts = [t for t in (util.jload(p, []) or []) if now - t < 3600] + [now]
            util.jsave(p, ts)
            if len(ts) <= 5:
                open(util.out("crash.flag"), "w").write(time.strftime("%Y-%m-%d %H:%M:%S"))
                util.log("CRASH: run_all.bat starts the run again in a minute")
            else:
                util.log("CRASH: 6 crashes in an hour, not restarting; the next scheduled start tries again")
    except Exception:
        pass


if __name__ == "__main__":
    try:
        main()
    except (SystemExit, KeyboardInterrupt):
        raise
    except BaseException:
        _crashed()
        raise
