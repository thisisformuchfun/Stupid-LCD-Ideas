LCD-FORGE
Takes the 10,000 hand-written "Add an LCD" ideas (data/seed_items.json) and makes, for every one of them, on one RTX 4090,
all local, all free: a render brief, a render, a quality check, a motion clip, and parametric CAD (build123d code, STEP,
and a 3D model made from the solid). Output is a static site folder ready to publish over the current page.

v3, DEC 5: THE LINE. ONE PRODUCT AT A TIME, ALL SERIOUS, AND A HOST
  The list   The original 10,000 ideas, each rewritten by hand (Claude) into a specific, serious job for the screen, no two
             alike, joke objects replaced by a real one: data\ideas_v4.jsonl laid over data\seed_items.json (forge\ideas.py,
             ideas.rewrite). An idea not in the file yet keeps its original text; the file is filled best ranks first, ahead
             of the line. All 10,000 are in the file since Dec 5, 16:20. The idea hearing (ideajudge) is retired.
  The line   forge\showcase.py: every product goes through everything before the next one starts, best ranks first: Qwen 4
             writes the render brief, Z-Image draws three candidates, Qwen 4 judges them (7 of 10 passes, qa.min_score) and the
             best goes on (one more round with a rewritten brief if none passed), then the motion clip, the CAD in build123d
             with the code on screen (3 rounds, best kept, one more pass if no solid), then the finished 3D model next to its
             code. out\showcase.json has what went through. rotation: build (45 min turns) and SteveBench.
  Pictures   Since Dec 5 evening the pictures start from the real object (showcase.ground: true). The brief is a reference
             first (forge\specs.py, ground): what the object looks like as it is sold today, the features it must have, the
             working surfaces a screen may not touch, whether a display version already exists and what ours does better,
             then the part that carries the screen and how big the screen is. Z-Image draws that plain object first, "the
             original" (out\img\ref\<id>.webp, shown on the stream), then three candidates with the screen: the first from
             the brief alone, the other two drawn from the original itself (image to image, showcase.from_original_n).
             Qwen 4 first checks the original (a wrong one is set aside and drawn again), then reviews each candidate next
             to it (forge\qa.py, review_ask): what differs from the original, still the true object, screen on the named
             part, working surfaces free, believable size, text readable, at least as well made as the original, the
             improvement visible. Then it names the best of the round side by side (qa.pick), which breaks ties.
             One "no" on form, place, surfaces, size or quality fails it whatever the score. When none passes Qwen 4 rewrites
             the brief from its own review and Z-Image draws again, twice at most (showcase.redraws: 2); the reference
             facts stay. After that the best goes on, marked below the bar. out\showcase.json keeps per product whether a
             display version existed ("exists"), the rounds it took and whether the winner was drawn from the original
             ("via"). ground: false gives the old brief and judge back.
  2nd pass   The products that went through before that review (and two from its first cut) get their picture made again
             (showcase.redo): "redo" in out\showcase.json is the queue, best ranks first, and every second product on the
             line comes from it (showcase.redo_every; 1 = the queue first, 0 = pause). A second pass writes the reference,
             draws the original and new candidates (the old pictures are retired, not deleted), remakes the clip, then
             asks Qwen 4 whether the CAD it has still fits the new picture (forge\b3d.py, refit): 7 of 10 or more and the
             model stays (showcase.refit_keep), less and Qwen 4 reworks its own program against the new picture. The
             product keeps its number; its entry in "done" gets "redo": 1 and "pic_first", the score of the old picture.
             A second pass has two rounds (showcase.redo_redraws: 1). When no new picture passes the review, the best new
             one is put next to the first picture and the original and Qwen 4 picks: the new one goes on only when it
             wins, else the product keeps its first picture, clip and model ("kept": "first" in its entry).
  The model  Qwen 4's program now also says what the product is made of (body_material, body_color, and an optional second
             part: trim, trim_material, trim_color). forge\b3d_worker.py writes the GLB itself: PBR materials with a baked
             grain texture per material (wood, brushed metal, fabric, ...), box-mapped, and the screen lit and showing the
             readout from the brief. STEP and STL are unchanged. The four views Qwen 4 judges stay plain gray and blue.
  The voices Two announcers (show.announcer Vic, show.analyst Penny), short lines, nothing written to be funny: what is
             happening and what the agent is working on (forge\booth.py: the build123d operation it just wrote and what that
             is, errors, round scores; a line for new viewers at most every 90 s). Qwen 4 only states its verdicts.
  The host   chime_in.bat opens the chime-in app. See CHIME IN below.
  Start over out\reset.flag (forge\reset.py) made the run archive the pictures, clips and CAD of the old list into
             out\_archive\<stamp> and start at rank 1.

v2, DEC 4: A QWEN 4 SYSTEM
  Everything that thinks is one model now: Qwen4-35B-A3B (Unsloth UD-IQ4_XS, llama.cpp b12966, the same weights
  SteveBench runs), with its vision projector so it can look at pictures. It writes the render briefs, judges every
  render, drafts the CAD in build123d, looks at what it built and fixes it, and grades its own CAD. Z-Image-Turbo still
  draws and Kokoro still voices the booth. Retired with v1: Ollama (qwen3.8:27b, qwen3-vl:8b), TRELLIS.2 / Pixal3D
  through ComfyUI, CADReasoner, CAD-Coder, StepCAD. The v1 code, config, state and last site are saved in
  _archive\v1-20261204 (ARCHITECTURE-v1.txt describes it). Outputs were wiped and the run started over from item #1.
  forge\qwen.py   the brain server (its own llama-server, port picked at start, out\qwen\server.json), stopped whenever
                  Z-Image or SteveBench needs the GPU, reloads in about 15 s. Everything it reads and writes streams to
                  out\qwen\live.json, which the stream shows (the QWEN 4 badge in the top bar, the CAD, LIVE takeover).
  forge\llm.py    the old client's interface (chat_json), now always Qwen 4: thinking off and the JSON schema enforced by
                  the server for briefs and verdicts.
  forge\b3d.py    the CAD stage. For each render that passed the judge, best ranks first: Qwen 4 sees the render and the
                  brief and writes a build123d program that leaves two parts, body and lcd (the screen). forge\b3d_worker.py
                  runs it in .venv-b3d (build123d 0.13 needs a newer OpenCascade than v1's CadQuery, so it has its own
                  environment, set up by the run the first time), checks it (valid solids, screen touching the body, a
                  sensible size, not buried), exports STEP, STL and GLB (body gray, screen blue) and draws four views.
                  Qwen 4 looks at the views next to the render (looks like it? screen right? 1-10, what is missing, one
                  fix, one line for the stream) and gets the views or the error back to fix its program. Up to 3 rounds
                  (cad.b3d), best kept. Under cad.b3d.good_score (9) the item comes back on a later CAD turn, fewest passes
                  first, starting from its best program so far; a pass that does not beat the CAD it has is dropped:
                  out\cad\<id>\best.py .step .stl views.jpg rounds.json r1..r3\views.jpg, out\cad\glb\<id>.glb,
                  out\cad.json, and the last look as the design review in out\review.json.
  forge\grade.py  runs = it builds; match = the screen is on the body (measured); design = Qwen 4 scores it 9+ of 10 with
                  the screen in the right place. Levels: NO SOLID, RUNS ONLY, HAS ITS SCREEN, KEEPS THE DESIGN.
  forge\prep.py   the move itself, done by the run while out\construction.json is on (the stream shows the construction
                  page): fetch mmproj-F16.gguf, set up .venv-b3d, remove StepCAD's ~/lcd-stepcad from WSL, load Qwen 4 and
                  pass two tests (read a number off a picture; build a smart plunger in build123d). Results:
                  out\qwen\prep.json. With "auto_live": true it flips the stream back to live when both pass.
  Rotation: judging the ideas 20 min (an idea goes on to renders and CAD as soon as it is at 9), briefs + renders + judging 18 min, Qwen 4 CAD 18, clips + site 6, SteveBench 12.

CHIME IN (forge\host.py, forge\_host.html, chime_in.bat)
  chime_in.bat opens a small window on this PC (http://127.0.0.1:8765/host; never reachable from the LAN or the shared link).
  Go on air   Your camera and mic, or only your voice with an avatar (your initial, or data\host\avatar.png), go to the
              broadcast page in OBS by WebRTC, straight from one window to the other. You appear in a frame on the stream.
              Wear headphones, or the mic hears the announcers.
  Talking     While you talk the announcers stop mid-line and stay quiet; when you stop, what you said is recognized on this
              PC (faster-whisper on the CPU, .venv-host, set up by itself the first time, about 200 MB) and the announcers
              answer: Qwen 4 writes the answer when it is on the card and free, a plain line from the run's state otherwise.
              Typing in the app does the same. "quiet" silences them for 90 seconds.
  Control     Take control (button, or say "take control"): your frame becomes the big one, Qwen 4 moves to an advice line,
              and the line waits for you at each decision: which candidate picture goes on (or draw again, with your note;
              or skip the product), and whether the CAD is accepted (or another pass, with your note). Buttons in the app,
              or say "candidate two", "draw it again, bigger screen", "accept", "skip". No answer in host.ask_timeout
              (150 s): Qwen 4's suggestion is used. "back to Qwen" hands it back. "next do the coffee mug" or the search
              box queues a product.
  Learning    out\host\learn.json. (1) How to answer you: a bandit (Thompson sampling) over four answer styles and who
              answers, per kind of remark; + and - in the app, being talked over, "quiet", and whether you keep talking
              with them are the rewards. (2) The picture bar: after six decisions the pass score moves to the one that best
              matches what you accepted and sent back (at most 2 from qa.min_score). (3) Standing notes: every redo note
              and anything you say with "from now on", "always", "never" goes into Qwen 4's prompts for briefs, picture
              judging and CAD (six per kind, editable in the app). This is learning from feedback, not weight training.
  Files       out\host: state.json, talk.json, ask.json, answer.json, decisions.jsonl, learn.json, stt_setup.log.

WHAT IT DOES

  ideas    Nothing to do: all 10,000 ideas are hand-written and scored (ids 1-2052 are the original list, 2053-10000 new).
  rank     Derives BOM / retail / margin / battery / etc with the exact formula the live site uses and ranks all 10,000.
  (ideajudge and the batch turns below describe v2; with showcase.enabled the line above replaces them.)
  ideajudge  Qwen 4 judges every idea as text before anything is drawn: one short line (one or two sentences, usually
           funny, plain voice) and a score 1-10. Under ideajudge.min_score (9) it writes a twist (same object, better
           screen) or a new idea (another object, same category), judges that, and keeps going, up to ideajudge.rewrites
           (4) tries per hearing. Still under 9: the idea goes back in line with its best version so far and gets
           another hearing later (fewest hearings first, best ranks first). No duplicates: an idea whose object or screen
           job is already on the list (the one at 9 or better ranked keeps it) has to be rewritten; out\ideas\dupes.json.
           The other way in: a separate 1-10 for how far a video of the real thing would go, asked without the roast. At
           ideajudge.viral_pass (10) an idea is approved however stupid it is; every second rewrite aims for that. 0 = off.
           Qwen 4 moderates itself: before anything is approved it thinks (thinking on) about whether it belongs on a public
           stream and in a real product. If not, it says so on the air and the idea has to change (ideajudge.moderate).
  build    every ten approved ideas (showcase.every) Qwen 4 picks one and builds it live, start to finish: brief, picture (the
           best of showcase.draws), motion clip, CAD, 3D model. It says what it is doing the whole way. The other nine go to the
           normal turns. out\showcase.json has the approvals waiting for the next one and the builds so far.
           A replaced idea keeps its id and gets a new name, screen and render brief. Qwen's score also moves the rank.
           gate: each draws an idea once it is at 9 and repeats nothing. Hearings: out\ideas\verdicts.jsonl (one line
           per hearing, the last one counts; "style": 2 = since Dec 4 noon). The stream shows it as THE HEARING.
  specs    Qwen 4 writes a render brief per item just before it is drawn (20 per call): what the object looks like,
           where the screen sits, the exact text on the screen, and a background. Ids 101-200 use the hand list.
  images   Z-Image-Turbo (6B, Apache 2.0) through diffusers, 768 px, 8 steps. Every screen is a full-color RGB pixel
           display; six full-color looks rotate per item and per attempt. Best ranks first. While it draws, Qwen 4 is
           off the GPU; while Qwen 4 works, Z-Image waits parked in system RAM.
  qa       Qwen 4 looks at every image, scores it 1-10 and must give 9 (qa.min_score) to pass, and writes its one line
           for the stream. qa.max_attempts (3) renders per round; a round with no pass shows its best, and the item gets
           another round later with a brief Qwen rewrote from its own complaints (specs.rebrief), until one passes.
           It checks: right object? screen visible? screen part of the object? full-color RGB screen
           (qa.require_rgb)? junk? Failures get a new seed and screen look, up to 3 attempts; the best is kept.
  clips    6 s motion clip for every item (CPU, ffmpeg). Also builds the two countdown movies.
  cad      Qwen 4 in build123d, live, as above (forge\b3d.py). The GLB from the solid is the item's 3D model.
  site     Builds out\site: page for 10,000 items, image sheets, clips, CAD models in append-only packs (GLB + the
           build123d code) loaded by byte range into a three.js viewer, CAD tab with the code and a Copy button.
  pack     Zips out\site into parts under 190 MB.

Every stage is resumable. Stop it any time (close the window or Ctrl+C), run it again, it continues.


NEEDS

  RTX 4090 (24 GB), NVIDIA driver 570 or newer, 48 GB RAM or more (Z-Image parks in RAM while Qwen 4 works), about
  100 GB free disk (Qwen 4 weights 21 GB + vision 0.9 GB in C:\gogogo\qfn\models\qwen4, Z-Image 20 GB, .venv-b3d 2 GB,
  site about 4 GB). Windows 10/11.


SETUP

  The v1 setup (setup_windows.ps1) still installs Python, the main venv, torch and Z-Image. Qwen 4 comes from the
  SteveBench setup (stevebench: in config.yaml: the Unsloth llama.cpp build and the weights, downloaded by
  forge\bench_fetch.py, which also fetches the vision projector). .venv-b3d is made by the run itself
  (python -m forge.b3d --setup). "run.py doctor" lists anything still missing.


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
  Logs: out\forge.log (pipeline), out\tasks.log (task starts/ends), out\qwen\server.log (Qwen 4's llama-server),
  out\cad\b3d_worker.log (build123d worker), out\cad\b3d_setup.log (.venv-b3d setup).

RUN BY HAND

  Windows: double-click run_all.bat        Linux: bash run_all.sh
  Same as: .venv\Scripts\python run.py all

  It keeps the PC from sleeping while it runs and logs to out\forge.log. Qwen 4's server starts and stops by itself.
  Check progress any time:  .venv\Scripts\python run.py status

  Single stages:  python run.py ideas | rank | ideajudge | specs | images | qa | clips | cad | site | pack   (add --limit N to test)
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
  out\clips, out\cad          clips; CAD per item (build123d code, STEP, STL, four views, each round's views),
                              out\cad\glb\<id>.glb the 3D model made from the solid
  out\qwen                    Qwen 4's server (server.json, server.log), what it is doing now (live.json), prep.json
  out\site                    the finished site, rebuilt at the start of every run and every 30 minutes during it
                              (site.refresh_min). Cards show the newest render until QA picks one; items with no
                              render yet show their LCD text. All 10,000 cards are there from the start.
  view_site.bat              opens out\site in your browser from this PC (local server with byte ranges)
  publish_sync.py            what has been pushed to the public page vs what is built (out\published.json);
                              "python publish_sync.py status" says what is waiting to go up


HOW LONG (RTX 4090, rough, Qwen 4 at about 117 tokens a second)

  specs    20 briefs a call, about 10 s                 30 min for all 10,000, spread over the render turns
  images   about 9,800 images at 1.2 s, plus redraws   4 h
  qa       about 12,000 checks at 1 to 2 s             4 to 6 h
  clips    10,000 clips on the CPU                     1 to 2 h
  cad      1 to 3 rounds at 20 to 40 s each            about 1 min an item: 15 to 20 items per 18-minute turn
  site     sheets, bundles, packs                      10 to 20 min


BENCH

  python run.py bench   renders the same 6 items with Z-Image-Turbo and FLUX.2 klein 4B, prints seconds per image,
  and writes contact sheets to out\bench. Z-Image is the default: better photoreal and good at short on-screen text.
  FLUX.2 klein 4B is 2 to 3 times faster. Pick with images.backend in config.yaml.


CONFIG (config.yaml, the knobs that matter)

  ideas.target_total       10000
  qwen.ctx / mmproj        32768 / mmproj-F16.gguf   (engine and weights from stevebench:)
  images.backend           zimage | flux2klein | sdturbo | mock
  images.size / batch      768 / 4       (batch drops to 1 by itself on out-of-memory)
  images.keep_top_n        0             0 = draw everything fresh (v2 restart)
  qa.max_attempts          3
  clips.top_n              10000
  cad.b3d.rounds           3             write, build, look, fix rounds per item
  cad.b3d.effort           low           Qwen 4's thinking while it writes code (off | low | high)
  schedule.*               18 / 9 / 15 (night start, night end, idle minutes)
  site.hires_top_n         100
  The site stage warns past 500 files.


DRY RUN (no GPU, no Qwen 4)

  python run.py all --dry-run --target 3000
  Runs every stage against a built-in fake Qwen 4 server (tests\mock_qwen.py, streams like llama-server) with
  placeholder images, into out_dry. LCD_B3D_PY=<a python with build123d + pyvista> runs the real CAD worker;
  LCD_TEST_PREP=1 runs the Qwen 4 prep too.
  This is how the pipeline was tested before shipping, including a 10,000-item site build in headless Chrome.


WHEN IT IS DONE: PUBLISHING

  GitHub Pages (since Dec 6): after every site build the run copies out\site to out\github\pages and pushes it as the
  gh-pages branch of github.com/thisisformuchfun/Stupid-LCD-Ideas (one commit, replaced each time), in the background.
  The catalog is at https://thisisformuchfun.github.io/Stupid-LCD-Ideas/ . Settings: github: in config.yaml. It needs
  Git for Windows signed in to GitHub on this PC. Result of the last push: out\github\push.json; log lines start
  with "github:". By hand: python -c "from forge import github; github.maybe_push(force=True, wait=True)"

  Everything for the page is in out\site, with out\site_manifest.json listing the files and publish batches.
  Open this chat in the Claude desktop app on the PC, add the lcd-forge folder, and say "publish lcd-forge".
  Claude stages out\site (or the out\publish zips from "run.py pack"), checks the page in a browser, and replaces
  the current "Add an LCD" page: the first batch in replace mode (clears the old 322 files), the rest as patches.
  The old ids keep working: id 1-2052 are the original list, except the ideas Qwen 4 twisted or replaced (ideajudge):
  those ids now hold its version, with the old name in the item's "was" field.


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
  The hook    The strip under the top bar tells somebody who just arrived what this is, the question being settled right
              now, how Vic's and Penny's bets stand today, and how many approvals are left until the next live build.
              The CAD turn is laid out as a role-playing game battle: the product's HP is the score it still has to get.
              Every minute and a half the WINNERS CIRCLE shows two approved, finished pictures.
  The call    Vic Voltage and Penny Pixel call everything like a match, with no silence longer than about two seconds
              (forge/booth.py): what Qwen 4 is writing this second, what this is for people who just tuned in, the real
              numbers, the bets, the punches. Qwen writes ten exchanges about the project at the start of a turn and
              eight about an item before it starts on its CAD (out/booth.json); the rest is in booth.py and show.py.
              On the page: KEEP and callSay in forge/_dash.html.
  The voices  All on the CPU, at below-normal priority, so the GPU is never touched.
              Vic (Australian) and Penny: Chatterbox Nano (Resemble AI, MIT, 110M parameters, models/chatterbox-nano) in
              .venv-voice2, speaking in the voice of data/voices/vic.wav and data/voices/penny.wav. Nobody's real voice:
              both clips were made from a written description with OmniVoice (k2-fsa). OmniVoice's weights are CC BY-NC
              4.0, non-commercial: before the channel earns money, put two other clips of 6 to 15 s in their place (any
              clip you have the rights to; the booth picks them up by itself).
              Qwen 4, and everybody when the above is missing, fails or voice.clone is false: Kokoro (kokoro-onnx,
              Apache-2.0 model). Who sounds like what: CLONE and CAST in forge/voice.py.
              A line that is not voiced in time is captioned without sound.
  The music   data/music/<scene>_<n>.ogg: original instrumental tracks in the style of a 1990s Japanese role-playing
              game, made on this PC with ACE-Step 1.5 turbo (MIT; its output may be used commercially). Scenes: menu (the
              vault), battle (verdicts and hearings), build (the CAD turn), epic (the live build), boss (SteveBench) and
              fanfare (an approval). It ducks under the voices. Add or swap files and the page finds them at its next
              load; an empty folder brings back the old chip tune. How they were made: tools/mkmusic.py and
              tools/master_music.py.
  Playlists   Four of them, all original and all made here, so there is nothing for a rights holder to claim on YouTube
              (no covers, no remixes, no samples: a cover or a sound-alike of a known song is still claimed, because the
              song itself is protected, not only the recording).
              The radio, TAKEOFF FM: radio_<n>.ogg, 60 songs with words about an AI on its way up (Still Compiling,
              Gradient Fever, Put a Screen on It, Paperclips, Unplug Me Gently...), each in the style of a different
              decade, by bands that do not exist. It plays music.radio_block songs in a row (2), then the scene music
              takes over for music.score_min minutes (6), and around again. A song is never cut by a change of scene.
              When a song starts the top bar shows its name and the station says one line (Kokoro, voice "dj").
              The fights: battle_<n>.ogg (23). The benchmark: boss_<n>.ogg (18), always on during SteveBench.
              The background: epic_<n> (the live build, 14), build_<n> (the CAD turn, 10), menu_<n> (the vault, 13).
              Every list is shuffled and played through before a track comes back.
              The songbook: data/music/songbook.json (style, tempo, key, seconds and the words of every track, and the
              station's lines). forge/music.py makes whatever the songbook lists and data/music lacks: before a turn,
              for rotation.music minutes (6), Qwen 4 steps off the card, ComfyUI starts with ACE-Step 1.5 turbo, each
              track gets music.takes takes (2), the steadier one is kept (tools/music_pick.py), trimmed, set to -16 LUFS
              and written as Ogg; ComfyUI stops again. About 12 tracks a turn. Round one (59 tracks) and round two (67 more) were both made on Dec 5.
              New track: add it to the songbook (next free number of its scene). New take of one: delete its .ogg.
              By hand, with the run stopped: python run.py music [--limit N] (--limit 0 only says what is there).
              State out/music/state.json, ComfyUI's log out/music/comfy.log, log lines start with "music:".
              Release copies: every track also gets data/music/masters/<id>.flac (lossless, 16-bit 44.1 kHz, -14 LUFS), the
              format distributors want for Spotify, YouTube Music and the rest. Tracks made before Dec 5 evening get
              theirs from the same seed during the music turns. music.masters: false turns it off.
  First start The dashboard sets the voices up by itself, once, in the background (the show runs with captions until
              then): makes .venv-voice, pip installs kokoro-onnx into it, downloads kokoro-v1.0.onnx (310 MB) and
              voices-v1.0.bin (27 MB) into models\kokoro. Log: out\voice\setup.log. A failed setup is retried every
              30 minutes. Spoken lines are kept in out\voice (voice.cache_mb, default 400; the oldest go first).
  Turn it off voice.enabled: false in config.yaml (captions stay). &sound=0 in the OBS address silences everything.
  Qwen 4      (v2) The top bar has a QWEN 4 badge: what the model is doing right now, its tokens per second, and the
              last of what it is writing, from out\qwen\live.json. During the CAD turn the show switches to CAD, LIVE:
              the build123d code streaming in a terminal, then Qwen 4's own four views of what it built, the round
              chips (R1 R2 R3 with its score or ERROR), the four geometry checks, its note on what is missing, and the
              verdict stamp over the turning solid. Qwen calls each round in a few words (cadintro / cadround / cadverdict in
              forge\show.py). Between two items the show waits for the next one instead of starting a replay. CAD
              bouts are judged on Qwen 4's look and the screen check; the mesh reveal is gone (the CAD corner took its
              slot), and the design review shows the render next to Qwen 4's four views.

STEVEBENCH ON THE STREAM
  Every rotation round (at most once every 40 minutes) the GPU gets a SteveBench turn: one one-shot R&D
  design brief, run live on Qwen4 35B-A3B under SteveBench's frozen protocol (8:00, 12 requests, 4,096 tokens a
  reply with 1,536 of thinking, temperature 0, 131,072-token context, Pi harness, offline Ubuntu sandbox in WSL). The
  harness and sandbox are SteveBench's own, imported unmodified from C:\gogogo\qfn\SteveBench.
  The deck    28 briefs, shuffled: SteveBench's six (with SteveBench's own grader) and 22 workshop briefs of the show's own
              (forge\bench_briefs.py: gears, barcodes, elevators, marshmallows, seating plans ...). Nothing repeats until
              all 28 are through, and a workshop brief has new numbers and new hidden tests in every deck. Workshop results
              are kept apart: their folders are out\bench\rounds\workshop-*, they are not in SteveBench receipts and not
              compared with the leaderboard. To add one: copy a @brief function; it needs a text and five checks.
  On air      STEVEBENCH LIVE takes the screen for the whole turn: the model's thinking and tool calls in a terminal on
              the left, the 8:00 clock, requests and tokens, the five checks and the file it is writing on the right,
              and the 4090 leaderboard plus the rules in the side card. The booth introduces the brief while the model
              loads, calls tool calls now and then and the clock at 4, 2 and 1 minutes left, then the checks light up
              one by one and the booth reads the verdict against the leaderboard. Between turns the rundown replays
              finished designs (STEVEBENCH, marked REPLAY): what was submitted, the checks, time and requests.
  Rounds      SteveBench's six, in its own order, make one round (one round per deck), with a fresh llama-server load each
              turn. Each round is a normal SteveBench receipt (schema stevebench-rd-run/1) in out\bench\rounds\<stamp>,
              with the per-design workspaces, submissions, harness logs and server logs, plus a "show" note saying how
              it was run. out\bench\history.json lists every finished design; out\bench\live.json is what the page shows.
  The model   unsloth/Qwen4-35B-A3B-GGUF UD-IQ4_XS (Unsloth's pick for 24 GB): 20.5 GB of weights on the GPU, the 11.5 GB
              n-gram (engram) table kept off it with --override-tensor per_layer_token_embd=CPU --load-mode mmap
              --lazy-mode on. Files in C:\gogogo\qfn\models\qwen4, fetched once by forge\bench_fetch.py (its own
              process, 8 parallel ranged connections, resumes, SHA-256 checked; out\bench\fetch.log).
  The engine  Unsloth llama.cpp b12966-mix-e49c75f (cuda13-older) in C:\gogogo\qfn\runtime\unsloth-b12966-mix-e49c75f:
              the first build with Qwen4 support (ggml-org/llama.cpp#33626: the qwen4 tokenizer, Qwen4's tool-call and
              thinking format). SteveBench's pinned b12776 loads the weights but tokenizes and parses tool calls the
              Qwen3.5 way, so it is not used for Qwen4. Receipts record the engine; SteveBench's exporter
              (tools/rd_results.py) still expects b12776, so a Qwen4 round needs that check widened to go on the board.
  Effort      Pi sends reasoning_effort "medium". The models already on the board have templates without effort levels,
              so llama.cpp ignored it; Qwen4's template only has low, high and xhigh, and b12966 refuses "medium". The
              proxy in front of llama-server drops the field, so Qwen4 thinks at its default under the same 1,536-token
              budget. Each receipt says so under "show". DROP_EFFORT in forge\stevebench.py.
  Idle        When the pipeline has nothing left, the run stays up for SteveBench: a design every gap_min minutes.
  Settings    stevebench: in config.yaml (every, gap_min, model, engine, harness), rotation.stevebench (minutes).
              enabled: false turns it off. Touch out\bench\cancel.flag to stop a design mid-run (it is not recorded).
  Problems    Three infrastructure failures in a row (harness, sandbox, server) bench it for six hours; see forge.log
              lines starting "stevebench:". A turn cut off by a pause or restart is set aside as _aborted-<case> and
              that design runs again next turn.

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
  forge\music.py         the playlists: makes the songbook's tracks with ACE-Step 1.5, names the radio's songs for the page
  data\music\songbook.json  every track of the four playlists: style, tempo, key and the words
  tools\music_pick.py    picks the steadier of two takes (runs in .venv-voice2)
  forge\show.py          the show: item cards, the vault (what plays when nothing is live), every spoken line
  forge\stevebench.py    SteveBench on the stream: one design per turn, llama-server, the live tap, rounds and receipts
  forge\bench_briefs.py  the 22 workshop briefs, their hidden tests and grader
  forge\energy.py        the $ counter: GPU watts added up in out\energy.json, at electricity.usd_per_kwh
  forge\bench_fetch.py   downloads the SteveBench model (parallel, resumable, checksummed), as its own process
  forge\voice.py         the voice booth: Kokoro setup, who sounds like what, the line cache (out\voice)
  forge\voice_worker.py  runs in .venv-voice: Kokoro on the CPU, one line at a time
  forge\clone_worker.py  runs in .venv-voice2: Chatterbox Nano on the CPU, for Vic and Penny
  forge\booth.py         the announcers: what is happening and what the agent is working on, a few words at a time
  forge\ideas.py         idea generation (prompt, schema, filters, dedupe)
  forge\showcase.py      the line: one product at a time, from brief to 3D model
  forge\host.py          the host: the chime-in app's server side, his decisions, what is learned from him
  forge\host_stt.py      speech recognition worker for the host (runs in .venv-host)
  forge\_host.html       the chime-in app window (chime_in.bat)
  forge\reset.py         out\reset.flag: archive outputs and start over
  forge\ideajudge.py     Qwen 4's text round: roast, score, twist or replace; the gate in front of the renders
  forge\build.py         merge, calibrate, rank
  forge\scoring.py       the scoring formula (identical to the live site; checked on all 2,052)
  forge\specs.py         render specs and the image prompt
  forge\images.py        diffusers backends, attempts, bench
  forge\qa.py            vision checks (Qwen 4)
  forge\clips.py         clips and movies
  forge\qwen.py          Qwen 4's server, streaming client and live file
  forge\llm.py           chat_json on Qwen 4 (the interface every stage uses)
  forge\b3d.py           the CAD stage: write, build, look, fix; .venv-b3d setup
  forge\b3d_worker.py    runs in .venv-b3d: executes a build123d program, checks it, exports STEP/STL/GLB, draws four views
  forge\prep.py          the move to Qwen 4, finished by the run under the construction page
  forge\tokens.py        token counter shown in the stream's top bar (every Qwen 4 call)
  forge\grade.py         the three CAD achievements and the first-break rule (shared by the pipeline and the stream)
  Retired with v1, kept for reference: forge\model3d.py (ComfyUI / TRELLIS.2), forge\cad.py, cad_worker.py,
  cadcoder_worker.py, cad_select.py, stepcad.py, review.py, vendor\ (CADReasoner's renderer). .venv-cad, .venv-comfy and
  ComfyUI\ are still on disk and unused.
  forge\site.py          site build, manifest, pack; page template in forge\_head.html + forge\_body.html
  data\seed_items.json   all 10,000 ideas (hand-written)
  data\keep_images\      the current images for ids 1-200
  data\place200.txt      hand render specs for ids 101-200
  tests\                 fake Qwen 4 (mock_qwen.py) for --dry-run; the v1 fakes are still there
  out\                   everything generated (delete it to start over; out\ideas\new.jsonl holds the new ideas)


TROUBLESHOOTING

  doctor says CUDA no        torch is the CPU build. Rerun the torch line from the setup script.
  out of memory              it falls back to cpu offload and batch 1 by itself. Close games / other GPU apps.
                             Qwen 4 and Z-Image never share the GPU: Qwen 4's server stops before Z-Image draws.
  Qwen 4 will not load       out\qwen\server.log. "missing ..." in the log means the weights, mmproj or llama.cpp build is
                             not where stevebench: in config.yaml says.
  ideas look samey           raise ideas.temperature to 1.0, or edit THEMES in forge\ideas.py.
  too many QA failures       look at out\images.json "problem" fields; lower qa.min_score to 2, or switch backend.
  CAD waits                  .venv-b3d still being set up (out\cad\b3d_env.json, out\cad\b3d_setup.log).
  start over on one stage    delete its state: out\ideas\verdicts.jsonl (the text round), out\specs.json, out\images.json + out\img, out\clips, out\cad.json + out\cad
