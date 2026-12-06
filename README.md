# Stupid-LCD-Ideas

10,000 everyday objects with a screen built in, designed one at a time, live on YouTube, by one model on
one RTX 4090.

![One product through the line: the original object, three candidates with a screen, and the CAD](docs/img/the-line-candle-jar-lid.jpg)

This is LCDs On Everything, a Meatbag Labs project: 10,000 everyday objects that have no power and no
electronics today, each with a full-color LCD built in and a specific job for it. Each one goes from a
line of text to a picture, a motion clip and parametric CAD while you watch. Ranked, scored and published
in the open. The benchmark is the smart plunger.

- Live show: LCDs On Everything, on YouTube, around the clock
- Catalog site (sortable, with renders, clips, 3D models and CAD code): https://thisisformuchfun.github.io/Stupid-LCD-Ideas/
- All 10,000 ideas: [catalog/](catalog/)
- The code that runs the whole thing: [pipeline/](pipeline/)

## Contents

- [What changed in December 2026](#what-changed-in-december-2026)
- [The line](#the-line)
- [How the judging works](#how-the-judging-works)
- [The show](#the-show)
- [Chime in: a person in the loop](#chime-in-a-person-in-the-loop)
- [SteveBench on the stream](#stevebench-on-the-stream)
- [The music](#the-music)
- [Levels: from idea to engineering files](#levels-from-idea-to-engineering-files)
- [The catalog site](#the-catalog-site)
- [People as judges (planned)](#people-as-judges-planned)
- [The top 48](#the-top-48)
- [The deal](#the-deal)
- [Source code](#source-code)
- [What is here](#what-is-here)
- [Columns](#columns)
- [License](#license)

## What changed in December 2026

The whole system was rebuilt between December 4 and 5. If you saw the earlier version (24 cartoon judges,
arena fights, TRELLIS meshes, CadQuery), this is what is different:

- One model does all the thinking: Qwen4 35B-A3B, running locally in llama.cpp with its vision projector.
  It writes the render briefs, judges the pictures, writes the CAD, looks at what it built and fixes it.
  Z-Image-Turbo still draws. The older models (qwen3.8, qwen3-vl, TRELLIS.2, CAD-Coder, CADReasoner) are
  retired.
- CAD is build123d now, not CadQuery, and the 3D model is made from the CAD solid. The image-to-3D mesh
  step is gone.
- One product at a time. Every product goes through everything (brief, pictures, review, clip, CAD, 3D
  model) before the next one starts, best ranks first.
- All 10,000 ideas were rewritten. Each is now a specific, serious job for the screen, no two alike, and
  the joke objects were replaced by real ones. The ids and the hand scores are unchanged.
- The tone is serious. The fights, the judges with personas and the jokes are gone. Two announcers say,
  briefly, what the agent is working on.
- All outputs were started over from rank 1. The old renders are not in this repository any more.
- New: a host can chime in by camera and voice and take over decisions, SteveBench runs live between
  build turns, and the stream has its own original music.

## The line

`pipeline/forge/showcase.py` runs one product at a time:

```mermaid
flowchart LR
  A["Idea<br/>name + what the screen shows"] --> B["Reference brief<br/>the real object, its working<br/>surfaces, where a screen fits"]
  B --> C["The original<br/>Z-Image draws the plain object"]
  C --> D["Three candidates<br/>with the screen"]
  D --> E{"Qwen 4 review<br/>7 of 10 to pass"}
  E -- "none passed: rewrite the brief,<br/>draw again, twice at most" --> D
  E -- "best one" --> F["Motion clip"]
  F --> G["CAD in build123d<br/>up to 3 rounds, best kept"]
  G --> H["STEP, STL, textured GLB<br/>+ the code"]
  H --> I["Catalog site"]
```

1. The brief. Qwen 4 first writes down what the object looks like as it is sold today, the features it
   must keep, the working surfaces a screen may not touch, whether a version with a display already
   exists and what this one does better, then which part carries the screen and how big it is.
2. The original. Z-Image-Turbo draws the plain object with no screen. Qwen 4 checks it; a wrong one is
   drawn again.
3. Three candidates. One is drawn from the brief alone, two are drawn from the original itself (image to
   image), so the product stays the true object.
4. The review. Qwen 4 looks at each candidate next to the original, scores it, then picks the best of
   the round side by side.
5. The clip. A 6 second motion clip of the winner.
6. The CAD. Qwen 4 sees the picture and the brief and writes a build123d program with two parts: the body
   and the screen. The program is run, checked, drawn from four sides, and Qwen 4 looks at the views next
   to the picture and fixes its own code. Up to 3 rounds, best kept.
7. The model. STEP and STL from the solid, and a GLB with materials (wood, brushed metal, fabric and so
   on) and the screen lit with its readout.

Where the run stands (December 5, 2026, evening): 142 products through the line since the restart. 132
pictures passed the review; 123 of the 142 scored 9 or 10. 142 have CAD, 92 of them at 8 of 10 and none
higher yet. The first products are getting a second pass under the stricter review.

## How the judging works

Everything is judged by Qwen 4 looking at pictures. There are three checks.

The picture. Each candidate is compared with the original:

    what differs from the original
    is it still the true object
    is the screen on the part the brief named
    are the working surfaces free
    is the screen a believable size
    is the text on it readable
    is it at least as well made as the original
    is the improvement visible
    score, 1 to 10

7 of 10 passes. One "no" on form, place, surfaces, size or quality fails the picture whatever the score.
When no candidate passes, Qwen 4 rewrites the brief from its own review and Z-Image draws again, twice at
most. After that the best one goes on, marked as below the bar. Every screen has to be a full-color pixel
display: segment, character, one-color and e-paper screens fail.

The CAD, measured. The worker checks the program without asking the model: both parts are valid solids,
the screen touches the body, the screen is a sensible size and not buried, the whole thing is a sensible
size.

The CAD, looked at. Qwen 4 sees four views of what it built next to the picture: does it look like it,
is the screen right, a score from 1 to 10, what is missing and one fix. That goes back into the next
round. Under 9 the product comes back for another pass later, and a pass that does not beat the CAD it
already has is dropped.

```mermaid
flowchart TD
  R["Qwen 4 writes a build123d program"] --> X["Worker runs it"]
  X --> K{"Valid solids, screen on the body,<br/>sensible size?"}
  K -- "error or failed check" --> R
  K -- "ok" --> V["Four views drawn"]
  V --> L["Qwen 4 compares the views with the picture<br/>score, what is missing, one fix"]
  L -- "under 9 and rounds left" --> R
  L --> B["Best round kept:<br/>code, STEP, STL, GLB"]
```

CAD levels (`pipeline/forge/grade.py`): NO SOLID, RUNS ONLY, HAS ITS SCREEN, KEEPS THE DESIGN.

Judging decides what gets through each step. It does not change the ranking. The ranking comes from the
8 hand scores in the catalog (see [Columns](#columns)).

## The show

LCDs On Everything runs around the clock on YouTube from one PC. Nothing on screen is staged: it is the
line above, as it happens.

```mermaid
flowchart LR
  P["The line<br/>run.py, forge/showcase.py"] -- "events" --> D["Dashboard server<br/>forge/dash.py"]
  Q["Qwen 4, live<br/>what it reads and writes"] --> D
  S["Announcer lines<br/>forge/booth.py, forge/show.py"] --> D
  K["Voices, on the CPU<br/>forge/voice.py"] --> D
  M["Music<br/>data/music"] --> D
  H["Host app<br/>camera and voice"] -. "WebRTC" .-> B
  D --> B["Show page<br/>/?broadcast=1"]
  B --> O["OBS"] --> Y["YouTube"]
```

What is on screen:

- The product on the line: the original, the three candidates, the review, the clip, then the CAD.
- CAD, live: the build123d code streaming in as Qwen 4 writes it, its four views of what it built, the
  round scores, the geometry checks, then the finished model turning next to its code.
- The item card: rank, what the screen shows, the 8 hand scores, parts cost, retail price, margin,
  battery life, weeks to a prototype.
- A Qwen 4 badge: what the model is doing right now and its tokens per second.
- Two announcers, Vic and Penny. Short lines, nothing written to be funny: what is happening and what
  the agent is working on. Qwen 4 only states its verdicts. Every line is captioned.

The voices run on the CPU so the GPU is never touched. Vic and Penny are Chatterbox Nano speaking in the
voice of two short reference clips, which were made from a written description. Nobody's real voice.
Everything else is Kokoro.

## Chime in: a person in the loop

`chime_in.bat` opens a small app on the stream PC (`pipeline/forge/host.py`).

- Go on air with camera and mic, or voice and an avatar. The host appears in a frame on the stream.
- Talk and the announcers stop. What was said is recognized locally (faster-whisper) and they answer.
- Take control and the host's frame becomes the big one. Qwen 4 moves to an advice line and the line
  waits at each decision: which candidate goes on, draw again with a note, skip, accept the CAD or ask
  for another pass. No answer in 150 seconds and Qwen 4's suggestion is used.
- It learns from the host: which answer styles work (a bandit over four styles), where the pass bar for
  pictures should sit (it moves toward what the host accepts), and standing notes ("from now on",
  "always", "never") that go into Qwen 4's prompts. This is learning from feedback, not weight training.

Built December 5. Not yet tested with a real camera and microphone.

## SteveBench on the stream

Between build turns the GPU runs one SteveBench design live: a one-shot R&D design brief on the same Qwen
4 weights, under SteveBench's fixed protocol (8 minutes, 12 requests, temperature 0, offline sandbox).
The stream shows the model's thinking and tool calls, the clock, and the five checks lighting up.

The deck is 28 briefs: SteveBench's own six, graded by SteveBench's grader, and 22 workshop briefs
written for the show (`pipeline/forge/bench_briefs.py`). Workshop results are kept apart and are not
compared with the SteveBench leaderboard.

## The music

Everything on the stream is original and made on the same PC with ACE-Step 1.5 turbo, so there is
nothing for a rights holder to claim: no covers, no remixes, no samples.

- Takeoff FM: 60 songs with words about an AI on its way up, each in the style of a different decade, by
  bands that do not exist.
- Scene music: separate playlists for build turns, the benchmark and the background, so a long stream
  does not sound the same all day.

The audio files are not in this repository (about 900 MB). The songbook, with the style, tempo, key and
words of every track, is [pipeline/data/music/songbook.json](pipeline/data/music/songbook.json), and
`pipeline/forge/music.py` makes any track the songbook lists.

## Levels: from idea to engineering files

| Level | What the product gains | Gate to get there |
| --- | --- | --- |
| 0 Idea | a name, what the screen shows, 8 scores, cost and price estimates | written and scored by hand |
| 1 Picture | the real object with the screen built in | Qwen 4's review against the original |
| 2 Clip | a 6 second motion clip | none |
| 3 CAD | build123d code, STEP, STL | it builds, the screen is on the body, Qwen 4's look |
| 4 3D model | a GLB with materials, made from the CAD solid | none |
| 5 Built | a real prototype, then Kickstarter | people, for the top-ranked items |

The GPU takes turns: 45 minutes on the line, then one SteveBench design (12 minutes), with a few minutes
of music making before a turn while the songbook still has tracks to make.

The point of the format: an idea-to-engineering workflow is normally invisible. Here every step is a
visible event with a reason and a file at the end. Anyone watching can see what the agent decided and
why, and download what came out.

## The catalog site

https://thisisformuchfun.github.io/Stupid-LCD-Ideas/

All 10,000 ideas, sortable by any score, searchable, filterable by category, frequency and environment.
Products that have been through the line have their picture, clip, a 3D viewer and the build123d code
with a download button. A link ending in `#item-<id>` opens that product's card.

<table>
<tr>
<td width="50%"><img src="docs/img/catalog.jpg" alt="The catalog site"></td>
<td width="50%"><img src="docs/img/catalog-item.jpg" alt="A product card with its 3D model and CAD code"></td>
</tr>
</table>

The site is the `gh-pages` branch of this repository: one commit, replaced after every site build. The run
pushes it by itself, about twice an hour (`pipeline/forge/github.py`).

## People as judges (planned)

Today the judge is Qwen 4, and the host can overrule it from the chime-in app. The judge seat is deliberately small: it gets one item and a checklist, and
returns pass or fail, a score and a reason. Anything that can answer that can sit in the seat, so people
can replace or join the AI judges without changing the rest of the line. Apart from the host seat, none of this is built yet.

```mermaid
flowchart LR
  I["Item + checklist"] --> S(("Judge seat"))
  A["Qwen 4<br/>today"] -.-> S
  C["Chat votes<br/>planned"] -.-> S
  G["Guest judges<br/>planned"] -.-> S
  E["Engineers and buyers<br/>planned"] -.-> S
  S --> O["Pass or fail, score, reason"]
  O --> F["Shown on the stream"]
  O --> R["Record per judge"]
```

The plan, in order:

1. Chat votes. Viewers vote on each verdict (build it or bin it). The crowd result is shown next to the
   AI verdict, and "the crowd overruled the judge" becomes its own event.
2. A crowd score. Votes are saved per item as a new column in the catalog, next to the hand scores, so
   the ranking can use what people actually want.
3. Guest judges. A person takes a named seat on the bench for a session and answers the same checklist
   live. Their verdicts are logged the same way as the AI ones.
4. Human gates where AI is weakest. Would I buy it, can it be built for that cost, is it safe: the
   questions that decide what gets a real prototype go to engineers and buyers, not a vision model.
5. Track records. Every judge, human or AI, gets a record: how often they agree with the crowd, and how
   their picks do later. Judges earn weight.

The last gate is already human: the top-ranked items get built by the Meatbag Labs and North Street Labs
teams.

<!-- lcd-top:start -->
## The top 48

The 48 best-ranked products that have been through the line so far, with the picture Qwen 4 picked. Click
a picture for its card in the catalog site, with the clip, the 3D model and the CAD code. All 10,000 are
in [catalog/](catalog/).

<table>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-1"><img src="renders/top48/1.jpg" width="180" alt="Weekly pill organizer"></a><br><b>#1 Weekly pill organizer</b><br><sub>Which compartment is due now, time of the next dose and a missed-dose alert</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-2"><img src="renders/top48/2.jpg" width="180" alt="Food storage container"></a><br><b>#2 Food storage container</b><br><sub>Contents, date stored and days until it should be eaten, set at the lid</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-3"><img src="renders/top48/3.jpg" width="180" alt="Baby bottle"></a><br><b>#3 Baby bottle</b><br><sub>Milk temperature, volume taken this feed and time since the last feed</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-4"><img src="renders/top48/4.jpg" width="180" alt="Pill bottle cap"></a><br><b>#4 Pill bottle cap</b><br><sub>Time since the cap was last opened and doses taken today against the label</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-5"><img src="renders/top48/5.jpg" width="180" alt="Inhaler"></a><br><b>#5 Inhaler</b><br><sub>Puffs left in the canister, puffs today and a refill-soon warning at 20</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-6"><img src="renders/top48/6.jpg" width="180" alt="Insulin pen"></a><br><b>#6 Insulin pen</b><br><sub>Units and time of the last injection, so a dose is never doubled</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-7"><img src="renders/top48/7.jpg" width="180" alt="Child car seat"></a><br><b>#7 Child car seat</b><br><sub>Recline angle correct or not, harness tension and a child-still-buckled alarm</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-3574"><img src="renders/top48/3574.jpg" width="180" alt="Pill bottle travel lid"></a><br><b>#8 Pill bottle travel lid</b><br><sub>Pills left by weight, days of supply remaining and refill-by date</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-8"><img src="renders/top48/8.jpg" width="180" alt="Baby formula can"></a><br><b>#9 Baby formula can</b><br><sub>Scoops left by weight, days since opening and a one-month discard date</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-9"><img src="renders/top48/9.jpg" width="180" alt="Epinephrine auto-injector case"></a><br><b>#10 Epinephrine auto-injector case</b><br><sub>Expiry countdown and a warning if the injector got too hot or too cold</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-10"><img src="renders/top48/10.jpg" width="180" alt="Breast milk storage bag"></a><br><b>#11 Breast milk storage bag</b><br><sub>Date and time pumped, volume and use-by time for fridge or freezer</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-11"><img src="renders/top48/11.jpg" width="180" alt="Litter box"></a><br><b>#12 Litter box</b><br><sub>Visits today per cat, weight at each visit and a clean-now signal</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-12"><img src="renders/top48/12.jpg" width="180" alt="Prescription bottle"></a><br><b>#13 Prescription bottle</b><br><sub>Days until the refill is due and whether the pharmacy has it ready</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-13"><img src="renders/top48/13.jpg" width="180" alt="Changing pad"></a><br><b>#14 Changing pad</b><br><sub>Baby weight at each change and the growth trend over weeks</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-14"><img src="renders/top48/14.jpg" width="180" alt="Cutting board"></a><br><b>#15 Cutting board</b><br><sub>Weight of what is on the board and nutrition per item, with a raw-meat wash flag</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-15"><img src="renders/top48/15.jpg" width="180" alt="Milk jug sleeve"></a><br><b>#16 Milk jug sleeve</b><br><sub>Date opened, days left and volume remaining by weight</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-16"><img src="renders/top48/16.jpg" width="180" alt="Coffee mug"></a><br><b>#17 Coffee mug</b><br><sub>Drink temperature, safe-to-sip indicator and cups of caffeine today</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-17"><img src="renders/top48/17.jpg" width="180" alt="Reusable water bottle"></a><br><b>#18 Reusable water bottle</b><br><sub>Volume drunk today against a goal and time since the last drink</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-3582"><img src="renders/top48/3582.jpg" width="180" alt="Pain reliever bottle"></a><br><b>#19 Pain reliever bottle</b><br><sub>Doses in the last 24 hours against the daily maximum, with a lockout timer</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-18"><img src="renders/top48/18.jpg" width="180" alt="Bus stop sign"></a><br><b>#20 Bus stop sign</b><br><sub>Minutes until the next two buses on each route, from the transit feed</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-19"><img src="renders/top48/19.jpg" width="180" alt="Milk carton"></a><br><b>#21 Milk carton</b><br><sub>Expiry countdown adjusted for hours spent above fridge temperature</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-20"><img src="renders/top48/20.jpg" width="180" alt="Food pan lid"></a><br><b>#22 Food pan lid</b><br><sub>Prep date and time recorded when the lid closes, with discard time</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-21"><img src="renders/top48/21.jpg" width="180" alt="Salt shaker"></a><br><b>#23 Salt shaker</b><br><sub>Grams of salt dispensed today per household member against a limit</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-3578"><img src="renders/top48/3578.jpg" width="180" alt="Children&#x27;s medicine cup"></a><br><b>#24 Children&#x27;s medicine cup</b><br><sub>Volume poured in mL, time of the last dose and earliest safe next dose</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-22"><img src="renders/top48/22.jpg" width="180" alt="Mailbox"></a><br><b>#25 Mailbox</b><br><sub>Mail delivered today yes or no, time of delivery and outgoing mail waiting</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-23"><img src="renders/top48/23.jpg" width="180" alt="Dog collar"></a><br><b>#26 Dog collar</b><br><sub>Pet name, owner phone and a lost-mode message when away from home</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-24"><img src="renders/top48/24.jpg" width="180" alt="Pet medication pouch"></a><br><b>#27 Pet medication pouch</b><br><sub>Dose given today yes or no, time given and next dose due</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-25"><img src="renders/top48/25.jpg" width="180" alt="Deadbolt (mechanical)"></a><br><b>#28 Deadbolt (mechanical)</b><br><sub>Bolt thrown or not, readable from inside, and time of the last change</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-26"><img src="renders/top48/26.jpg" width="180" alt="Dog food bowl"></a><br><b>#29 Dog food bowl</b><br><sub>Grams eaten today, meal times and a fed-already indicator for the family</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-27"><img src="renders/top48/27.jpg" width="180" alt="Front door"></a><br><b>#30 Front door</b><br><sub>Locked status, who is home and the outdoor temperature before you leave</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-28"><img src="renders/top48/28.jpg" width="180" alt="Pet water bowl"></a><br><b>#31 Pet water bowl</b><br><sub>Volume drunk today, water level and time since last refill</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-29"><img src="renders/top48/29.jpg" width="180" alt="Running sneakers"></a><br><b>#32 Running sneakers</b><br><sub>Miles on this pair and remaining life before the cushioning is worn out</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-30"><img src="renders/top48/30.jpg" width="180" alt="Vitamin bottle"></a><br><b>#33 Vitamin bottle</b><br><sub>Taken today yes or no, set by the cap sensor, and days of supply left</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-31"><img src="renders/top48/31.jpg" width="180" alt="Wallet"></a><br><b>#34 Wallet</b><br><sub>Cash inside by count, weekly spending against budget and a left-behind alert</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-32"><img src="renders/top48/32.jpg" width="180" alt="Kids toothbrush"></a><br><b>#35 Kids toothbrush</b><br><sub>Two-minute timer by mouth quadrant and days brushed in a row</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-2646"><img src="renders/top48/2646.jpg" width="180" alt="Oil change sticker"></a><br><b>#36 Oil change sticker</b><br><sub>Miles and days until the next oil change, counted from the odometer link</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-2648"><img src="renders/top48/2648.jpg" width="180" alt="Tire valve stem"></a><br><b>#37 Tire valve stem</b><br><sub>Tire pressure and a slow-leak trend over the past week</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-33"><img src="renders/top48/33.jpg" width="180" alt="Crib rail"></a><br><b>#38 Crib rail</b><br><sub>Minutes asleep, room temperature and time since the last movement</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-34"><img src="renders/top48/34.jpg" width="180" alt="Oven mitt"></a><br><b>#39 Oven mitt</b><br><sub>Surface temperature of what is being gripped and seconds of safe hold time</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-35"><img src="renders/top48/35.jpg" width="180" alt="Dumbbell"></a><br><b>#40 Dumbbell</b><br><sub>Reps and sets completed, rest timer and the weight of this dumbbell</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-36"><img src="renders/top48/36.jpg" width="180" alt="Knitting needles"></a><br><b>#41 Knitting needles</b><br><sub>Row count, stitches per row and position in the pattern repeat</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-2659"><img src="renders/top48/2659.jpg" width="180" alt="Rearview mirror"></a><br><b>#42 Rearview mirror</b><br><sub>Rear seats occupied indicator and a check-back-seat prompt at engine off</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-37"><img src="renders/top48/37.jpg" width="180" alt="Tampon box"></a><br><b>#43 Tampon box</b><br><sub>Box count left and days until the next cycle is expected to start</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-38"><img src="renders/top48/38.jpg" width="180" alt="Water filter pitcher"></a><br><b>#44 Water filter pitcher</b><br><sub>Liters filtered, filter life left in percent and dissolved-solids reading</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-2681"><img src="renders/top48/2681.jpg" width="180" alt="Bus stop shelter post"></a><br><b>#45 Bus stop shelter post</b><br><sub>Service alerts and detours affecting this stop, with the next scheduled time</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-5391"><img src="renders/top48/5391.jpg" width="180" alt="Shopping cart handle"></a><br><b>#46 Shopping cart handle</b><br><sub>Running total of scanned items and amount left in the shopping budget</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-39"><img src="renders/top48/39.jpg" width="180" alt="Drink coaster"></a><br><b>#47 Drink coaster</b><br><sub>Drink temperature and volume left, measured through the base</sub></td><td align="center" valign="top" width="25%"><a href="https://thisisformuchfun.github.io/Stupid-LCD-Ideas/#item-3301"><img src="renders/top48/3301.jpg" width="180" alt="Breast milk bottle"></a><br><b>#48 Breast milk bottle</b><br><sub>Time pumped, volume and safe-until time at room or fridge temperature</sub></td></tr>
</table>

<sub>Catalog built 2026-12-05. Renders are concept art: the screens and the text on them are invented by the models.</sub>
<!-- lcd-top:end -->

## The deal

Free for noncommercial use. Build one, change it, share it. Credit Meatbag Labs and share your changes
under the same terms.

Selling it, or using it in a business, needs a commercial license from Meatbag Labs. See
[COMMERCIAL.txt](COMMERCIAL.txt).

The top-ranked items will be built and launched on Kickstarter by the Meatbag Labs and North Street Labs
teams.

Everything here is published as prior art, so these ideas stay open and cannot easily be locked up with
a patent. See [DISCLOSURE.txt](DISCLOSURE.txt).

## Source code

Everything that makes the catalog and runs the show is in [pipeline/](pipeline/). It is the code as it
runs on the stream PC, as of December 5, 2026. The full manual is [pipeline/README.txt](pipeline/README.txt).

    pipeline/run.py                the command line: every stage, the dashboard, the broadcast
    pipeline/config.yaml           every setting
    pipeline/forge/showcase.py     the line: one product at a time, start to finish
    pipeline/forge/qwen.py         the Qwen 4 server (llama.cpp) and its live feed for the stream
    pipeline/forge/llm.py          the client every stage uses to ask Qwen 4
    pipeline/forge/specs.py        the reference and render briefs
    pipeline/forge/images.py       pictures (Z-Image-Turbo through diffusers)
    pipeline/forge/qa.py           the picture review
    pipeline/forge/clips.py        motion clips
    pipeline/forge/b3d.py          CAD: Qwen 4 writing build123d, looking at it and fixing it
    pipeline/forge/b3d_worker.py   runs the CAD programs, checks them, exports STEP, STL and GLB
    pipeline/forge/grade.py        CAD levels
    pipeline/forge/site.py         the catalog site build
    pipeline/forge/rotation.py     the GPU taking turns
    pipeline/forge/dash.py         the live view server
    pipeline/forge/_dash.html      the live view and the show page
    pipeline/forge/booth.py        what the announcers say about the work in progress
    pipeline/forge/show.py         item cards and spoken lines
    pipeline/forge/voice.py        the voice booth (Chatterbox Nano and Kokoro, on the CPU)
    pipeline/forge/host.py         the chime-in app: camera, voice, take control, learning
    pipeline/forge/stevebench.py   SteveBench on the stream
    pipeline/forge/music.py        makes the tracks in the songbook (ACE-Step 1.5 turbo)
    pipeline/forge/broadcast.py    OBS setup and start for YouTube
    pipeline/data/seed_items.json  the original 10,000 ideas with their hand scores
    pipeline/data/ideas_v4.jsonl   the December 5 rewrite of all 10,000, laid over the seed list
    pipeline/tests/                fake model servers for a dry run with no GPU

Files from the first version (model3d.py, cad.py, cad_worker.py, cadcoder_worker.py, stepcad.py,
judges.py, ideajudge.py, sheets.py) are still in the folder. The line does not use them.

Needs an RTX 4090 (24 GB), 48 GB of RAM or more, about 100 GB of disk, Windows 10/11. Models are not in
this repository; the setup scripts and the run download them. Setup is described in
[pipeline/README.txt](pipeline/README.txt) under SETUP.

Third-party parts and their licenses are listed in [pipeline/THIRD_PARTY.txt](pipeline/THIRD_PARTY.txt).

## What is here

    catalog/lcd_ideas_10000.csv   all 10,000 ideas with scores, in rank order
    catalog/ALL_IDEAS.txt         the same list as plain text, one idea per line
    catalog/by_category/          one CSV per category; GitHub shows each as a searchable table
    renders/top48/                the pictures of the top 48 products through the line
    pipeline/                     the source code of the pipeline and the show
    docs/img/                     pictures used in this README
    gh-pages branch               the catalog site
    DISCLOSURE.txt                the technical disclosure: what every item is and how it is built
    LICENSE                       what you may do with this
    COMMERCIAL.txt                who needs a commercial license and how to get one
    LICENSES/                     full license texts

On the catalog site for every product that has been through the line: the picture, the motion clip, the
3D model and the build123d code. STEP and STL files will come as release downloads.

## Columns

    rank        position by overall score
    id          permanent item number
    name        the object
    concept     what the screen shows
    cat, room   category, and where you see the object
    batch       original or crazy
    freqLabel   how often it gets handled
    sizeLabel   pocket, handheld or large
    envLabel    where it has to survive: dry, worn, cold, wet, food contact, outdoor, high heat
    U W F M A S R N
                hand scores out of 9: useful, wow, feasible to build, market size, smart-plunger factor,
                safety impact, recurring revenue, novelty
    score       overall: 24% useful, 18% market, 14% feasible, 12% wow, 12% novelty, 10% safety,
                10% recurring, plus a bump for things handled many times a day
    bom         estimated bill of materials, US dollars
    retail      estimated retail price, US dollars
    margin      estimated gross margin, percent
    diff        environment difficulty out of 10
    proto       weeks to a prototype
    battery     battery life in months
    viral       viral potential out of 100
    value       usefulness per $100 of retail price

The estimates are rough ranking aids from a simple formula. They are not quotes.

## How it was made

The list was written and scored with AI tools under Steve Shaffer's direction, and rewritten in full on
December 5, 2026. The pictures, clips, CAD and 3D models come from an automated pipeline running on one
RTX 4090: Z-Image-Turbo draws and Qwen4 35B-A3B does everything else. Renders are concept art.

## License

CC BY-NC-SA 4.0: free to use, change and share for noncommercial purposes, with credit. Commercial
licenses: Meatbag Labs. Full terms in [LICENSE](LICENSE). Third-party parts of pipeline/ keep their own
licenses.

Copyright (c) 2026 Stephen Shaffer (Meatbag Labs)
