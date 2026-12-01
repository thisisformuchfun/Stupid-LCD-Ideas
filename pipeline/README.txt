LCD-FORGE
Takes the 10,000 hand-written "Add an LCD" ideas (data/seed_items.json) and makes, for every one of them, on one RTX 4090,
all local, all free: a render, a vision-model quality check, a motion clip, a TRELLIS.2 3D mesh, and parametric CAD
(CadQuery code + STEP) from a CAD fine-tuned model. Output is a static site folder ready to publish over the current page.


WHAT IT DOES

  ideas    Nothing to do: all 10,000 ideas are hand-written and scored (ids 1-2052 are the original list, 2053-10000 new).
           Set ideas.llm_fill: true only if you ever want the local LLM to write more.
  rank     Derives BOM / retail / margin / battery / etc with the exact formula the live site uses and ranks all 10,000.
  specs    Writes a render spec per item: what the object looks like, where the LCD sits, the exact text on the screen,
           and a background. New ideas already bring one. Ids 101-200 use the hand list.
  images   Z-Image-Turbo (6B, Apache 2.0) through diffusers, 768 px, 8 steps. Ids 1-200 start from the hand-prompted SDXL
           images; QA checks them like any render and the ones that fail get redrawn. Draws everything else.
           Every screen is a full-color RGB pixel display (like a tiny phone or TV screen). No segment, character,
           dot-matrix, one-color backlit or e-paper screens. Six full-color looks rotate per item and per attempt
           (dark UI, light UI, gradient + progress ring, edge-to-edge, black + bright graphics, dashboard).
           Best ranks first, so stopping early still leaves the top done.
  qa       qwen3-vl:8b looks at every image: right object? screen visible? screen part of the object? full-color RGB
           screen (qa.require_rgb)? junk? Failures get a new seed and screen look, up to 3 attempts; the best is kept.
           Renders made before Nov 29 with a non-RGB screen style are retired (kept on disk, never shown) and redrawn;
           the old full-color ones are re-checked.
  clips    6 s motion clip for every item: slow push-in, a full-color screen panel (colored header with rank and name,
           the concept scrolling below, progress bar), rank badge.
           No depth model, so none of the warped-edge junk the old clips had. Also builds the two countdown movies.
  3d       Real image-to-3D for all 10,000 (best ranks first, 100 per pass) through ComfyUI's built-in
           "Pixal3D & TRELLIS.2: Image to Model" template (MIT models, no compiled extensions). Full-quality GLB kept in
           out/glb/raw; a small web copy (256 px webp textures, meshopt) goes to the site. About a week of nights.
  cad      Parametric CAD (CadQuery code + STEP) for all 10,000, from two local CAD fine-tuned models:
           CAD-Coder 13B (CADCODER/CAD-Coder, MIT DeCoDE lab: LLaVA-1.5 13B fine-tuned on 163k CAD image/code pairs; the
           best open model on single-image input in the 2026 CADBench study) reads a picture and writes CadQuery.
           CADReasoner 2B (kulibinai/cadreasoner, Apache-2.0) rebuilds a 3D mesh, 3 rounds x 3 attempts with feedback.
           1) Right after the images are done, CAD-Coder reads every item's final render: every card gets a CAD model.
           2) After each 3D pass, three candidates per item: CADReasoner from the mesh, CAD-Coder from a gray CAD-style
              render of the mesh (the look it was trained on), and the step-1 result. All are executed and scored against
              the mesh (chamfer distance, best of the 24 axis-aligned rotations); the closest one is kept. The first line
              of best.py says which model made it; out\cad.json keeps all three scores.
           CAD-Coder runs 4-bit (about 8 GB VRAM). On first use it downloads (27 GB), converts once to the transformers
           layout in models\cad-coder-hf and deletes the download. Expect simple but real, editable solids: both models
           were trained on mechanical parts, so organic shapes come out as extrusions, cylinders and cutouts.
  site     Builds out\site: new page for 10,000 items (20 sorts, scopes incl. Crazy, 3D models, Bottom 100/200,
           global shuffle, 300 per page, cards and table, 3D and CAD scopes), image sheets in rank order (100 per sheet),
           full-size renders for the top 100, clips 100 per file, 3D and CAD models in append-only packs loaded by byte
           range into a three.js viewer, CAD tab with the CadQuery code and a Copy button. About 410 files, ~3.5 GB.
  pack     Zips out\site into parts under 190 MB for moving it to Claude.

Every stage is resumable. Stop it any time (close the window or Ctrl+C), run it again, it continues.


NEEDS

  RTX 4090 (24 GB), NVIDIA driver 570 or newer, 32 GB RAM or more, about 150 GB free disk
  (Ollama models 23 GB, Z-Image 20 GB, 3D models 12 GB, CAD env + model 8 GB, raw 3D meshes for 10,000 items
  up to about 60 GB, site about 4 GB).
  Windows 10/11 with winget, or Linux / WSL2.


SETUP (once, about 45 minutes, mostly downloads)

  Windows, in PowerShell inside this folder:
    powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1 -With3D
  Leave off -With3D if you do not want 3D. Add -Flux to also download FLUX.2 klein 4B (faster, see BENCH).

  Linux / WSL2:
    bash setup_linux.sh --3d

  It installs Python 3.12, a venv with the CUDA 12.8 build of torch, diffusers 0.43+, Node.js, Ollama,
  pulls qwen3.8:27b and qwen3-vl:8b, downloads Z-Image-Turbo, and (with -With3D) installs ComfyUI with comfy-cli
  in its own venv. It ends with "run.py doctor", which lists anything still missing.


3D: AUTOMATIC

  ComfyUI's "Pixal3D & TRELLIS.2: Image to Model" template ships here already converted to API format
  (workflows/trellis2_api.json, converted by ComfyUI's own frontend and validated against a live ComfyUI) with its
  model list (workflows/trellis2_models.json). The 3D stage downloads those 7 models (~12 GB) into ComfyUI/models on
  first use, uploads each render, swaps in the seed and file name, drops preview-only outputs, lowers texture and
  mesh sizes for speed (config.yaml model3d.set), and saves the GLB. model3d.use_trellis2 flips the template's
  Pixal3D / TRELLIS.2 switch (default: Pixal3D, the template's own default). If a future ComfyUI renames nodes, export
  the template again from the ComfyUI menu (Workflow, Export (API)) over workflows/trellis2_api.json.


SCHEDULE (set up by setup_now.bat)

  One Windows scheduled task, "lcd-forge": once at 3:05 AM on Nov 28, every day at 6 PM, and whenever the PC goes idle.
  run.py --unattended then decides how long to keep going: always between 6 PM and 9 AM; outside that, only while
  nobody has touched mouse or keyboard for 15 minutes, and it frees the GPU and exits within ~30 s of input.
  Nothing runs before schedule.not_before (3:05 AM Nov 28); earlier triggers exit at once.
  If setup is incomplete (no setup_ok.txt), a triggered run finishes setup first (ensure_setup.ps1, downloads only,
  at most once every 4 hours) and re-registers the task.
  Change the hours in config.yaml (schedule). Remove the task: Unregister-ScheduledTask -TaskName "lcd-forge"
  Restart on new code: create out\restart.flag (or double-click restart_forge.bat). The run stops within 30 s and
  run_all.bat starts it again.
  Logs: out\forge.log (pipeline), out\tasks.log (task starts/ends), out\cad\worker.log (CADReasoner),
  out\cad\coder.log (CAD-Coder).

RUN BY HAND

  Windows: double-click run_all.bat        Linux: bash run_all.sh
  Same as: .venv\Scripts\python run.py all

  It starts Ollama and ComfyUI if needed, keeps the PC from sleeping while it runs, and logs to out\forge.log.
  Check progress any time:  .venv\Scripts\python run.py status

  Single stages:  python run.py ideas | rank | specs | images | qa | clips | 3d | site | pack   (add --limit N to test)
  A good first test before the long run:
    python run.py doctor
    python run.py bench
    python run.py ideas --limit 50
    python run.py specs --limit 40
    python run.py images --limit 20
    python run.py qa
  then look at out\img and out\bench before letting "all" go.


WHERE THINGS ARE, AND WATCHING IT WORK

  out\img\att\<id>_<n>.webp   every render attempt (n = 0, 1, 2), written as they are made
  out\img\<id>.webp           the pick for each item, after the vision check (QA runs after a full image pass)
  out\clips, out\glb, out\cad  clips, 3D meshes, CAD (STEP, STL, CadQuery code per item)
  out\site                    the finished site, rebuilt at the start of every run and every 30 minutes during it
                              (site.refresh_min). Cards show the newest render until QA picks one; items with no
                              render yet show their LCD text. All 10,000 cards are there from the start.
  view_site.bat              opens out\site in your browser from this PC (local server with byte ranges)
  publish_sync.py            what has been pushed to the public page vs what is built (out\published.json);
                              "python publish_sync.py status" says what is waiting to go up


HOW LONG (RTX 4090, rough)

  specs    9,900 items, about 495 LLM calls            3 to 4 h
  images   about 9,800 images at 1.2 s, plus redraws   4 h      (FLUX.2 klein: about 1.5 h)
  qa       about 12,000 checks at 1 s                  3 to 4 h
  clips    10,000 clips on the CPU                     1 to 2 h
  3d       10,000 meshes at 1 to 2 min                 170 to 330 GPU hours: 2 to 3 weeks of nights + idle time
  cad      CAD-Coder on 10,000 renders                 about 30 h (programs run ~1,100 tokens), right after images
           CADReasoner + CAD-Coder per 3D pass          about 45 h more, spread across the 3D passes
  site     sheets, bundles, packs                      10 to 20 min, rebuilt after every 3D/CAD pass
  Renders, QA and clips for all 10,000 finish in about a day and a half; 3D and CAD keep growing nightly after that.
  Faster options in config.yaml: a smaller idea_model, images.backend: flux2klein, qa.max_attempts: 2,
  clips.top_n: 500, model3d.top_n: 100.


BENCH

  python run.py bench   renders the same 6 items with Z-Image-Turbo and FLUX.2 klein 4B, prints seconds per image,
  and writes contact sheets to out\bench. Z-Image is the default: better photoreal and good at short on-screen text.
  FLUX.2 klein 4B is 2 to 3 times faster. Pick with images.backend in config.yaml.


CONFIG (config.yaml, the knobs that matter)

  ideas.target_total       10000
  ollama.idea_model        qwen3.8:27b   (any Ollama model that does JSON output works)
  ollama.vlm_model         qwen3-vl:8b   (needs Ollama 0.12.7 or newer)
  images.backend           zimage | flux2klein | sdturbo | mock
  images.size / batch      768 / 4       (batch drops to 1 by itself on out-of-memory)
  images.keep_top_n        200           keep the current images for ids up to this; 0 = redraw everything
  qa.max_attempts          3
  clips.top_n              10000
  model3d.top_n / chunk    10000 / 100
  cad.iters / samples      3 / 3         CADReasoner rounds and attempts per round
  cad.coder / coder_quant  true / nf4    CAD-Coder 13B on or off; 8bit is closer to full precision but slower
  schedule.*               18 / 9 / 15 (night start, night end, idle minutes)
  site.hires_top_n         100
  The site stage warns past 500 files.


DRY RUN (no GPU, no Ollama, no ComfyUI)

  python run.py all --dry-run --target 3000
  Runs every stage against built-in fake Ollama and ComfyUI servers with placeholder images, into out_dry.
  This is how the pipeline was tested before shipping, including a 10,000-item site build in headless Chrome.


WHEN IT IS DONE: PUBLISHING

  Everything for the page is in out\site, with out\site_manifest.json listing the files and publish batches.
  Open this chat in the Claude desktop app on the PC, add the lcd-forge folder, and say "publish lcd-forge".
  Claude stages out\site (or the out\publish zips from "run.py pack"), checks the page in a browser, and replaces
  the current "Add an LCD" page: the first batch in replace mode (clears the old 322 files), the rest as patches.
  The old ids keep working: id 1-2052 are the same objects with the same scores.


KEEPING THE GPU COOL (small case)
  thermal.* in config.yaml (on by default), no admin needed. Renders: a software power limiter sleeps a few ms before
  each transformer and decoder block, sized 5 times a second so the GPU holds target_c (69 C) at a lower average power.
  QA, 3D and CAD: short pauses between checks or jobs above target. Everywhere: at 74 C the run stops until the card is
  back under 66 C. Temperatures come from NVML (nvidia-ml-py) in about a millisecond. It covers
  renders, QA, 3D (each mesh starts cool) and both CAD models. The live view shows the duty cycle under the gauges.
  Power cap, only while working: run set_power_cap.bat once (one admin prompt). It installs a small guard
  (power_guard.ps1, as two scheduled tasks with admin rights that the run can start without a prompt). When a run starts
  working, the GPU is capped at thermal.power_cap_w (320 W); the guard watches the run every 3 s and puts the card back
  to its default as soon as the run pauses or restarts, or within 20 s if it crashes or is killed. A reboot resets the
  limit too. A 4090 keeps roughly 90% of its speed at 320 W and runs far cooler, so the software limiter rarely needs to
  act. power_cap_w: 0 turns the cap off; set_power_cap.bat off removes the guard. Log: out\power_guard.log.

WATCHING IT LIVE: LCDs ON EVERYTHING (Meatbag Labs)
  watch.bat (or the "LCDs On Everything live" link on the desktop, made by the first run) opens the live view at
  http://127.0.0.1:8765 . Every run starts the dashboard server in the background; it only reads out\ and asks
  nvidia-smi for GPU stats.
  The scene: a sunrise over open water. The sun climbs as the whole job completes (renders, QA, clips, 3D, CAD).
  The jet ski runs as fast as the work goes; each new render splashes up out of its wake into "Fresh off the line".
  The arena: every judged thing is a bout. A judge from the bench of 24 (Judge Pixel Peeper, Grandma Gamut, Count
  Dithercula, Big Dave from QA, the Plunger Paladin...) takes on the item in one of 12 arenas, the arena changes every
  8 bouts, and the bout ends with FINISH IT (a kill move: failed QA, the item gets redrawn) or PROMOTE IT (passed).
  1,425 named moves: 1,200 kills (piledriver, shredder, freeze ray, anvil, blue screen...), 225 promotions (crown,
  ascension, rocket, knighting...), plus signature moves per judge. Image QA verdicts drive it now; 3D meshes and CAD
  models get bouts as they land, whatever model made them. With no live verdicts for 90 s it plays exhibition replays
  of real past verdicts. Keys: F full screen, L the full log.
  Judge and arena art comes from AI Horde (free, crowd-run, anonymous, so slow): the dashboard fills it in the
  background, about 84 images, and uses drawn badges until then. "python run.py judges" fills it in by hand.
  Fights: VS, round, FIGHT, then an exchange where the idea hits back (one shot if it is failing, a real fight if it is
  passing), with damage numbers, combos and hit-stop, then FINISH IT or PROMOTE IT with a slow-motion finishing move.
  Stats: the STATS button (or S) on the PC, at home, or through your owner link: who is watching now (device, where,
  and a name if they typed one), viewers and page loads today, data sent, render and verdict speed, what is left, links.
  Friends can type a name on the shared page; the count and names show for everyone. Visitors are kept as a random
  browser id in out\visitors.json, never an IP address. The owner link is the friends link plus ?key=... from
  out\owner.key: through the internet it unlocks the log and the stats. Keep it to yourself.
  On your phone at home: the dashboard also listens on your home network (dashboard.lan). Run allow_phone.bat once
  (one admin prompt adds a firewall rule for port 8765, home network only), then open the address the dashboard shows
  as "On your phone" on the PC. Add it to the home screen for a full-screen app.
  For friends anywhere: dashboard.share: true starts a Cloudflare quick tunnel (free, no account, nothing opened on
  your router) and shows "Link for friends" on the PC view; out\dash.json has it too. The link is random, changes
  after a reboot, and works for anyone who has it. Friends see the show without the log or any local details.
  Turn it off with share: false.
  Live events are in out\events.jsonl; art and the Horde log in out\judges. dashboard.* in config.yaml: port, lan
  (reach it from your phone on the same network), judges_art.

STREAMING TO YOUTUBE
  The broadcast view is http://127.0.0.1:8765/?broadcast=1 : the show friends get, at 1920x1080, with no buttons, no
  viewer names and no links, the small print along the bottom, and the sound on (add &sound=0 for silence).
  start_broadcast.bat sends it to YouTube through OBS Studio. The first run adds a profile and a scene collection named
  "LCDs On Everything" to OBS (1080p30, NVENC, 6000 kbps, one browser source, page sound only: no desktop audio and
  no microphone) and opens OBS. Paste your YouTube stream key there once: Settings, Stream, Use Stream Key. Do not use
  Connect Account: with an account link OBS asks which broadcast to use at every start. Close OBS, run
  start_broadcast.bat again, and it goes live from the tray. stop_broadcast.bat closes OBS.
  The key stays in OBS; nothing in this folder reads or stores it. Existing OBS profiles and scenes are not touched.
  python run.py broadcast --bc status          what is set up and whether OBS is running
  python run.py broadcast --bc autostart-on    start streaming at every Windows logon (autostart-off removes it)
  The small print: dashboard.fine_print in config.yaml, a list of one or two lines. The default is in forge\dash.py.
  Stream settings: broadcast.bitrate, fps, encoder, sound, obs_path in config.yaml. They are used when the OBS profile
  is first added; after that, change them in OBS.
  If OBS was shut down badly it may ask "safe mode or normal" at its next start and wait for a click.
  Log: out\broadcast.log
  While OBS is open the pipeline keeps working at any hour, whether or not the PC is in use (the show needs new items).
  The dashboard starts the lcd-forge task within a minute or two of OBS opening and again whenever a run stops; closing
  OBS puts the night/idle schedule back within a minute. Off switch: schedule.run_while_streaming: false in config.yaml,
  then restart_forge.bat. Starts are noted in out\tasks.log (lines beginning "keeper:"). Code: forge\sched.py

THE SHOW ON THE STREAM
  The broadcast view (http://127.0.0.1:8765/?broadcast=1, what OBS sends to YouTube) is a show, not a dashboard. The same
  show without the small print: http://127.0.0.1:8765/?show=1 . The plain live view (no ?broadcast, no ?show) is unchanged.

  The frame   Left: the arena, with the item's render (or its 3D mesh or CAD solid, turning) about four times the size
              it was. Right: the item's card: rank, what the screen shows, the 8 hand scores, parts cost, retail, margin,
              battery, prototype weeks, viral score. Under the arena: a caption of whoever is talking. Then one ticker
              line with the five stage counts and the GPU, then the small print. Nothing is smaller than 11 px at 1080p.
  Live first  A fresh verdict, mesh or CAD model is always the next thing on air, marked LIVE. Only while nothing live
              is waiting does the rundown play from the vault, marked REPLAY or FROM THE VAULT, and a vault segment
              steps aside at its next line when something live arrives. The rundown, in order, with a replay bout
              between each: mesh reveal, price check, hall of shame (three failed renders and why), CAD corner (the
              solid and its CadQuery code), top 10 (one per turn, counting down), what you are watching (about every
              6 minutes, for people who just arrived). &wheel=N in the address starts the rundown at entry N (testing).
  The voices  Kokoro text-to-speech (kokoro-onnx, Apache-2.0 model), on the CPU, at below-normal priority: it never
              touches the GPU. Two booth voices (show.announcer and show.analyst in config.yaml name them on the
              captions) and one voice per judge: 28 English Kokoro voices, blends of two, and a speed and pitch each
              (CAST in forge\voice.py). Every line is written by forge\show.py from the catalog and the verdict; the
              phrase lists are at the bottom of that file. A line that is not voiced in time is captioned without sound.
              When many live verdicts are waiting, fights get an intro and a call only, then no voice, as before.
  First start The dashboard sets the voices up by itself, once, in the background (the show runs with captions until
              then): makes .venv-voice, pip installs kokoro-onnx into it, downloads kokoro-v1.0.onnx (310 MB) and
              voices-v1.0.bin (27 MB) into models\kokoro. Log: out\voice\setup.log. A failed setup is retried every
              30 minutes. Spoken lines are kept in out\voice (voice.cache_mb, default 400; the oldest go first).
  Turn it off voice.enabled: false in config.yaml (captions stay). &sound=0 in the OBS address silences everything.
  3D          The web meshes are meshopt-compressed; the page now tells its 3D viewer where the decoder is. Before this,
              a mesh in a fight fell back to the still render.

FEEDBACK ON THE SITE
Only the artifact owner (and org members who can open it) get the
feedback controls; public visitors see the plain catalog.
  Select       toolbar button. Click cards, shift-click for a range,
               or Select page. Pick tags (Go deeper, Re-render, Wrong
               object, Fix CAD, Cut it, ...) and/or type a note, then
               Send to Claude. One comment thread per send, listing the
               item ids and names, anchored to the toolbar.
  Detail view  open any card; the box at the bottom sends feedback on
               that one item.
  Note         toolbar button for a note about the whole site; your
               current view (scope, sort, search) goes with it.
  Noted N      scope that shows what you have sent from this browser.
               Marks live in this browser only (localStorage).
The first send asks you to allow the page to comment as you. If Claude
can't take it right then, the page offers to post it as a plain comment;
reply in that thread with Send to Claude later. Claude reads the threads
(read_comments on the artifact), does the work, and replies in the
thread. Very large selections split into a few threads so each stays
under the 4 KB comment limit.

FILES

  run.py                 the CLI
  config.yaml            settings
  forge\broadcast.py     the YouTube stream: OBS profile and scene, start, stop (start_broadcast.bat)
  forge\show.py          the show: item cards, the vault (what plays when nothing is live), every spoken line
  forge\voice.py         the voice booth: Kokoro setup, who sounds like what, the line cache (out\voice)
  forge\voice_worker.py  runs in .venv-voice: Kokoro on the CPU, one line at a time
  forge\ideas.py         idea generation (prompt, schema, filters, dedupe)
  forge\build.py         merge, calibrate, rank
  forge\scoring.py       the scoring formula (identical to the live site; checked on all 2,052)
  forge\specs.py         render specs and the image prompt
  forge\images.py        diffusers backends, attempts, bench
  forge\qa.py            vision checks
  forge\clips.py         clips and movies
  forge\model3d.py       ComfyUI client and GLB shrink
  forge\cad.py           CAD stage orchestration (GLB -> STL -> worker -> GLB + code + STEP)
  forge\cad_worker.py    runs in .venv-cad: CADReasoner generate / execute / score / refine
  forge\cadcoder_worker.py  runs in .venv-cad: CAD-Coder convert / generate / execute / rotation-invariant scoring
  forge\vendor\          CADReasoner's renderer (Apache-2.0), so the model sees the views it was trained on
  forge\site.py          site build, manifest, pack; page template in forge\_head.html + forge\_body.html
  data\seed_items.json   all 10,000 ideas (hand-written)
  data\keep_images\      the current images for ids 1-200
  data\place200.txt      hand render specs for ids 101-200
  tests\                 fake Ollama, fake ComfyUI, fake workflow for --dry-run
  out\                   everything generated (delete it to start over; out\ideas\new.jsonl holds the new ideas)


TROUBLESHOOTING

  doctor says CUDA no        torch is the CPU build. Rerun the torch line from the setup script.
  out of memory              it falls back to cpu offload and batch 1 by itself. Close games / other GPU apps.
                             Ollama and diffusers never run at the same time; each stage unloads its model.
  Ollama model not found     ollama pull <name>. To use another model, change config.yaml and pull that.
  ideas look samey           raise ideas.temperature to 1.0, or edit THEMES in forge\ideas.py.
  too many QA failures       look at out\images.json "problem" fields; lower qa.min_score to 2, or switch backend.
  3D stage skipped           ComfyUI not running or workflows\trellis2_api.json missing; doctor says which.
  3D errors                  open ComfyUI in the browser and run the template once by hand; fix that first.
  start over on one stage    delete its state: out\specs.json, out\images.json + out\img, out\clips, out\glb.json
