# Stupid-LCD-Ideas

10,000 objects with LCDs, generated, judged and modeled live on YouTube by a single RTX 4090.

![A live 3D mesh verdict on the stream](docs/img/live-mesh.jpg)

This is LCDs On Everything, a Meatbag Labs project: 10,000 everyday objects that have no power and no
electronics today, each with a full-color LCD built in and a reason for it. Ranked, scored and published
in the open. The benchmark is the smart plunger.

- Live show: LCDs On Everything, on YouTube, around the clock
- Catalog site (sortable, with renders): https://claude.ai/artifact/BkK3w54krNnDZHcdJpv7uJ
- All 10,000 ideas: [catalog/](catalog/)
- The code that runs the whole thing: [pipeline/](pipeline/)

## Contents

- [How it works](#how-it-works)
- [The show](#the-show)
- [How the judging works](#how-the-judging-works)
- [The game: from idea to engineering files](#the-game-from-idea-to-engineering-files)
- [People as judges (planned)](#people-as-judges-planned)
- [The top 48](#the-top-48)
- [The deal](#the-deal)
- [Source code](#source-code)
- [What is here](#what-is-here)
- [Columns](#columns)
- [License](#license)

## How it works

One PC takes every idea from a line of text to files an engineer can open. Every step is shown live.

```mermaid
flowchart LR
  A["10,000 ideas<br/>8 hand scores each"] --> B["Render<br/>concept art with the screen built in"]
  B --> C{"Vision verdict<br/>is it the object, with a<br/>full-color screen on it?"}
  C -- "fail: redraw, up to 3 tries" --> B
  C -- "pass" --> D["Motion clip"]
  C -- "pass" --> E["3D mesh<br/>from the one render"]
  E --> F["CAD<br/>CadQuery code + STEP"]
  D --> G["Open catalog<br/>free to download"]
  E --> G
  F --> G
  G --> H["Top ranks get built<br/>then Kickstarter"]
```

The stream is that pipeline with a game drawn on top of it:

```mermaid
flowchart LR
  P["Pipeline<br/>run.py"] -- "events: render, verdict,<br/>mesh, CAD" --> D["Dashboard server<br/>forge/dash.py"]
  S["Line writer<br/>forge/show.py"] --> D
  K["Kokoro voices, CPU<br/>forge/voice.py"] --> D
  D --> B["Show page<br/>/?broadcast=1"]
  B --> O["OBS"] --> Y["YouTube"]
```

## The show

LCDs On Everything runs around the clock on YouTube from one PC with one RTX 4090. Nothing on screen is
staged: every fight is a real pass or fail that the pipeline just produced.

![A replay fight in the arena](docs/img/arena-replay.png)

What is on screen:

- The arena. A judge and an item fight. The item is the newest render, 3D mesh or CAD model.
- The item card. Rank, what the screen shows, the 8 hand scores, parts cost, retail price, margin,
  battery life, weeks to a prototype.
- The booth. Two announcers, Vic Voltage (play-by-play) and Penny Pixel (the numbers), plus a voice for
  each judge. All speech is generated locally with Kokoro, and every line is captioned.
- The ticker. How many of the 10,000 are rendered, judged, clipped, meshed and modeled in CAD.

Live work always goes first and is marked LIVE. When the GPU has nothing new, the show plays from the
vault, marked REPLAY or FROM THE VAULT.

```mermaid
flowchart TD
  Q{"Is a fresh verdict, mesh<br/>or CAD model waiting?"}
  Q -- "yes" --> L["LIVE<br/>it fights next"]
  Q -- "no" --> V["FROM THE VAULT<br/>next segment of the rundown"]
  L --> Q
  V -- "steps aside at its next line<br/>if something live arrives" --> Q
```

The rundown, with a replay fight between each segment:

<table>
<tr>
<td width="50%"><img src="docs/img/cad-corner.jpg" alt="CAD corner"><br><b>CAD corner.</b> The solid, turning, next to the CadQuery code that builds it.</td>
<td width="50%"><img src="docs/img/hall-of-shame.jpg" alt="Hall of shame"><br><b>Hall of shame.</b> Three failed renders and the reason each was thrown out.</td>
</tr>
<tr>
<td><img src="docs/img/price-check.jpg" alt="Price check"><br><b>Price check.</b> Guess the shelf price, then the parts cost and margin are revealed.</td>
<td><img src="docs/img/top10.jpg" alt="The top 10"><br><b>The top 10.</b> One per turn, counting down.</td>
</tr>
<tr>
<td><img src="docs/img/what-you-are-watching.png" alt="What you are watching"><br><b>What you are watching.</b> About every 6 minutes, for people who just arrived.</td>
<td><img src="docs/img/live-mesh.jpg" alt="Mesh"><br><b>Mesh reveal.</b> A finished 3D model, all the way around. Fresh meshes go on air live, like this one.</td>
</tr>
</table>

## How the judging works

There are two layers: the verdict, which is real, and the fight, which is how the verdict is shown.

```mermaid
flowchart TD
  R["New render"] --> M["Vision model answers the checklist"]
  M --> P{"Right object, screen visible,<br/>screen on the object, full color,<br/>score 3 or more?"}
  P -- "yes" --> W["A judge takes the fight<br/>PROMOTE IT"]
  W --> N["On to 3D and CAD"]
  P -- "no" --> X["A judge takes the fight<br/>FINISH IT, and reads out the reason"]
  X --> T{"Fewer than 3 attempts?"}
  T -- "yes" --> D["Redraw: new seed,<br/>different screen style"]
  D --> M
  T -- "no" --> K["Best attempt is kept"]
```

The verdict. A local vision model (qwen3-vl 8B) looks at every render and answers a fixed checklist:

    object_ok       is the main subject clearly the right object?
    lcd_visible     is a small screen clearly visible?
    lcd_on_object   is the screen part of the object, not a phone or gadget next to it?
    rgb_screen      is it a full-color pixel display? Segment, character, dot-matrix, one-color
                    backlit and e-paper screens all fail.
    clean           no people, hands, watermarks, duplicates or random text?
    score           1 to 5 as a product concept photo
    problem         a few words on the main problem

A render passes when the object is right, the screen is visible, the screen is on the object, the screen
is full color, and the score is 3 or more. A render that fails is drawn again with a new seed and a
different screen style, up to 3 attempts, and the best attempt is kept.

The fight. Each verdict is handed to one of 24 judges (Judge Pixel Peeper, Grandma Gamut, Count
Dithercula, Big Dave from QA, the Plunger Paladin and the rest), in one of 12 arenas. The outcome is
already decided by the verdict. A pass ends with PROMOTE IT and the item moves on. A fail ends with
FINISH IT, one of 1,200 named kill moves, and the render goes back to be redrawn. The judge reads out the
vision model's actual reason.

3D meshes and CAD models get fights too, as they land. A mesh passes if the image-to-3D model produced a
usable mesh. For CAD, up to three candidate programs are run and compared with the mesh, the closest one
is kept, and it passes if it builds a valid solid.

Judging decides what gets through each gate. It does not change the ranking. The ranking comes from the
8 hand scores in the catalog (see [Columns](#columns)).

## The game: from idea to engineering files

Every item is a character that levels up. Each level is a real engineering artifact, and each gate
between levels is a fight.

| Level | What the item gains | Gate to get there |
| --- | --- | --- |
| 0 Idea | a name, what the screen shows, 8 scores, cost and price estimates | written and scored by hand |
| 1 Render | concept art with the screen built in | the vision verdict |
| 2 Clip | a 6 second motion clip | none |
| 3 3D mesh | a textured GLB made from the one render | did it produce a mesh |
| 4 CAD | CadQuery code and a STEP file you can edit | does it build a valid solid |
| 5 Built | a real prototype, then Kickstarter | people, for the top-ranked items |

The GPU takes turns so that every level is always moving. Best ranks go first at every level.

```mermaid
pie showData title One turn of the GPU, in minutes
  "Renders and judging" : 18
  "3D meshes" : 18
  "CAD" : 18
  "Clips and site" : 6
```

Where the run stands (December 1, 2026): 9,132 of 10,000 rendered, 8,962 judged, 198 meshes, 183 CAD
models.

The point of the format: an idea-to-engineering pipeline is normally invisible. Here every step is a
visible event with a winner, a loser, a reason and a file at the end. Anyone watching can see which ideas
survive each gate, why the others did not, and download what came out.

## People as judges (planned)

Today every judge is an AI. The judge seat is deliberately small: it gets one item and a checklist, and
returns pass or fail, a score and a reason. Anything that can answer that can sit in the seat, so people
can replace or join the AI judges without changing the rest of the game. None of this is built yet.

```mermaid
flowchart LR
  I["Item + checklist"] --> S(("Judge seat"))
  A["AI vision model<br/>today"] -.-> S
  C["Chat votes<br/>planned"] -.-> S
  G["Guest judges<br/>planned"] -.-> S
  E["Engineers and buyers<br/>planned"] -.-> S
  S --> O["Pass or fail, score, reason"]
  O --> F["The fight on stream"]
  O --> R["Record per judge"]
```

The plan, in order:

1. Chat votes. Viewers vote on each fight (build it or bin it). The crowd result is shown next to the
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

The 48 best-scoring ideas, with their renders. Click a picture for the full-size render. All 10,000 are in
[catalog/](catalog/).

<table>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/1.webp"><img src="renders/top48/1.webp" width="180" alt="Weekly pill organizer"></a><br><b>#1 Weekly pill organizer</b><br><sub>Which slot is due now and missed-dose alert</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/2.webp"><img src="renders/top48/2.webp" width="180" alt="Food storage container"></a><br><b>#2 Food storage container</b><br><sub>Date stored, contents and eat-by countdown on the lid</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/3.webp"><img src="renders/top48/3.webp" width="180" alt="Baby bottle"></a><br><b>#3 Baby bottle</b><br><sub>Milk temp, ounces drunk and feeding log</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/4.webp"><img src="renders/top48/4.webp" width="180" alt="Pill bottle cap"></a><br><b>#4 Pill bottle cap</b><br><sub>Last opened time, doses today and missed-dose alert</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/5.webp"><img src="renders/top48/5.webp" width="180" alt="Inhaler"></a><br><b>#5 Inhaler</b><br><sub>Puffs left and daily use log</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/6.webp"><img src="renders/top48/6.webp" width="180" alt="Insulin pen"></a><br><b>#6 Insulin pen</b><br><sub>Last dose time and units</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/7.webp"><img src="renders/top48/7.webp" width="180" alt="Child car seat"></a><br><b>#7 Child car seat</b><br><sub>Install angle, harness tightness and child-left-in-car alarm</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/3574.webp"><img src="renders/top48/3574.webp" width="180" alt="Pill bottle lid"></a><br><b>#8 Pill bottle lid</b><br><sub>Doses left, last taken time, and refill date</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/8.webp"><img src="renders/top48/8.webp" width="180" alt="Baby formula can"></a><br><b>#9 Baby formula can</b><br><sub>Scoops left, mix ratio, prepared-bottle safe timer</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/9.webp"><img src="renders/top48/9.webp" width="180" alt="Epinephrine auto-injector case"></a><br><b>#10 Epinephrine auto-injector case</b><br><sub>Expiry countdown and temp exposure warning</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/10.webp"><img src="renders/top48/10.webp" width="180" alt="Breast milk storage bag"></a><br><b>#11 Breast milk storage bag</b><br><sub>Pump time and safe-use countdown</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/11.webp"><img src="renders/top48/11.webp" width="180" alt="Litter box"></a><br><b>#12 Litter box</b><br><sub>Visits per day, cat weight and scoop reminder</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/12.webp"><img src="renders/top48/12.webp" width="180" alt="Prescription bottle"></a><br><b>#13 Prescription bottle</b><br><sub>Refill countdown and pharmacy pickup</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/13.webp"><img src="renders/top48/13.webp" width="180" alt="Changing pad"></a><br><b>#14 Changing pad</b><br><sub>Baby weight trend at every change</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/14.webp"><img src="renders/top48/14.webp" width="180" alt="Cutting board"></a><br><b>#15 Cutting board</b><br><sub>Built-in scale, nutrition per item, raw-meat cross-contamination timer</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/15.webp"><img src="renders/top48/15.webp" width="180" alt="Milk jug sleeve"></a><br><b>#16 Milk jug sleeve</b><br><sub>Clip-on open date, expiry countdown and ounces left</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/16.webp"><img src="renders/top48/16.webp" width="180" alt="Coffee mug"></a><br><b>#17 Coffee mug</b><br><sub>Drink temp, too-hot warning and caffeine tally</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/17.webp"><img src="renders/top48/17.webp" width="180" alt="Reusable water bottle"></a><br><b>#18 Reusable water bottle</b><br><sub>Ounces drunk today, sip reminders, goal ring</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/3582.webp"><img src="renders/top48/3582.webp" width="180" alt="Pain reliever bottle"></a><br><b>#19 Pain reliever bottle</b><br><sub>Doses today vs daily max</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/18.webp"><img src="renders/top48/18.webp" width="180" alt="Bus stop sign"></a><br><b>#20 Bus stop sign</b><br><sub>Next bus arrival</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/19.webp"><img src="renders/top48/19.webp" width="180" alt="Milk carton"></a><br><b>#21 Milk carton</b><br><sub>Expiry countdown from fill date and sour risk from temp history</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/20.webp"><img src="renders/top48/20.webp" width="180" alt="Food pan lid"></a><br><b>#22 Food pan lid</b><br><sub>Date and time label automatic</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/21.webp"><img src="renders/top48/21.webp" width="180" alt="Salt shaker"></a><br><b>#23 Salt shaker</b><br><sub>Daily sodium tally per person</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/3578.webp"><img src="renders/top48/3578.webp" width="180" alt="Children&#x27;s medicine cup"></a><br><b>#24 Children&#x27;s medicine cup</b><br><sub>Last dose time and next safe dose</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/22.webp"><img src="renders/top48/22.webp" width="180" alt="Mailbox"></a><br><b>#25 Mailbox</b><br><sub>Mail has arrived, delivery time and outgoing-flag status</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/23.webp"><img src="renders/top48/23.webp" width="180" alt="Dog collar"></a><br><b>#26 Dog collar</b><br><sub>Name and owner phone on a lost-mode display</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/24.webp"><img src="renders/top48/24.webp" width="180" alt="Pet medication pouch"></a><br><b>#27 Pet medication pouch</b><br><sub>Dose given and next dose due</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/25.webp"><img src="renders/top48/25.webp" width="180" alt="Deadbolt (mechanical)"></a><br><b>#28 Deadbolt (mechanical)</b><br><sub>Locked status visible from inside and last unlocked time</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/26.webp"><img src="renders/top48/26.webp" width="180" alt="Dog food bowl"></a><br><b>#29 Dog food bowl</b><br><sub>Food eaten today and feeding times</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/27.webp"><img src="renders/top48/27.webp" width="180" alt="Front door"></a><br><b>#30 Front door</b><br><sub>Locked, who is home and weather outside</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/28.webp"><img src="renders/top48/28.webp" width="180" alt="Pet water bowl"></a><br><b>#31 Pet water bowl</b><br><sub>Water drunk today and refill alert</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/29.webp"><img src="renders/top48/29.webp" width="180" alt="Running sneakers"></a><br><b>#32 Running sneakers</b><br><sub>Miles on this pair and replace-at-400 countdown</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/30.webp"><img src="renders/top48/30.webp" width="180" alt="Vitamin bottle"></a><br><b>#33 Vitamin bottle</b><br><sub>Taken-today check and streak</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/31.webp"><img src="renders/top48/31.webp" width="180" alt="Wallet"></a><br><b>#34 Wallet</b><br><sub>Weekly budget left, cash on hand, lost-wallet beep</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/32.webp"><img src="renders/top48/32.webp" width="180" alt="Kids toothbrush"></a><br><b>#35 Kids toothbrush</b><br><sub>Brush timer with cartoon progress and streak</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/2646.webp"><img src="renders/top48/2646.webp" width="180" alt="Oil change sticker"></a><br><b>#36 Oil change sticker</b><br><sub>Miles and days until next oil change, live</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/2648.webp"><img src="renders/top48/2648.webp" width="180" alt="Tire sidewall valve stem"></a><br><b>#37 Tire sidewall valve stem</b><br><sub>Pressure and slow-leak trend</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/33.webp"><img src="renders/top48/33.webp" width="180" alt="Crib rail"></a><br><b>#38 Crib rail</b><br><sub>Baby sleep time, room temp and rollover alert</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/34.webp"><img src="renders/top48/34.webp" width="180" alt="Oven mitt"></a><br><b>#39 Oven mitt</b><br><sub>Grip surface temp warning before you get burned</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/35.webp"><img src="renders/top48/35.webp" width="180" alt="Dumbbell"></a><br><b>#40 Dumbbell</b><br><sub>Rep counter, set timer and weight label</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/36.webp"><img src="renders/top48/36.webp" width="180" alt="Knitting needles"></a><br><b>#41 Knitting needles</b><br><sub>Row counter and stitch count</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/2659.webp"><img src="renders/top48/2659.webp" width="180" alt="Rearview mirror"></a><br><b>#42 Rearview mirror</b><br><sub>Kids in back counter and forgotten-child reminder</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/37.webp"><img src="renders/top48/37.webp" width="180" alt="Tampon box"></a><br><b>#43 Tampon box</b><br><sub>Hours since inserted for toxic shock safety</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/38.webp"><img src="renders/top48/38.webp" width="180" alt="Water filter pitcher"></a><br><b>#44 Water filter pitcher</b><br><sub>Gallons filtered, filter life and TDS readout</sub></td></tr>
<tr><td align="center" valign="top" width="25%"><a href="renders/top48/2681.webp"><img src="renders/top48/2681.webp" width="180" alt="Bus stop shelter post"></a><br><b>#45 Bus stop shelter post</b><br><sub>Next bus in minutes from schedule</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/5391.webp"><img src="renders/top48/5391.webp" width="180" alt="Shopping cart handle"></a><br><b>#46 Shopping cart handle</b><br><sub>Running total and budget left</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/39.webp"><img src="renders/top48/39.webp" width="180" alt="Drink coaster"></a><br><b>#47 Drink coaster</b><br><sub>Drink temp, refill nudge, hydration count</sub></td><td align="center" valign="top" width="25%"><a href="renders/top48/3301.webp"><img src="renders/top48/3301.webp" width="180" alt="Breast milk bottle"></a><br><b>#48 Breast milk bottle</b><br><sub>Pumped time and safe-until time</sub></td></tr>
</table>

<sub>Renders are concept art: the screens and the text on them are invented by the models.</sub>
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
runs on the stream PC. The full manual is [pipeline/README.txt](pipeline/README.txt).

    pipeline/run.py                the command line: every stage, the dashboard, the broadcast
    pipeline/config.yaml           every setting
    pipeline/forge/images.py       renders (Z-Image-Turbo through diffusers)
    pipeline/forge/qa.py           the vision verdict
    pipeline/forge/model3d.py      3D meshes (ComfyUI image-to-3D template)
    pipeline/forge/cad.py          CAD (CAD-Coder and CADReasoner, scored against the mesh)
    pipeline/forge/clips.py        motion clips
    pipeline/forge/site.py         the catalog site build
    pipeline/forge/rotation.py     the GPU taking turns between stages
    pipeline/forge/dash.py         the live view server
    pipeline/forge/_dash.html      the live view and the show page (arena, item card, rundown)
    pipeline/forge/judges.py       the 24 judges, 12 arenas and 1,425 moves
    pipeline/forge/show.py         item cards, the vault, and every spoken line
    pipeline/forge/voice.py        the Kokoro voice booth
    pipeline/forge/broadcast.py    OBS setup and start for YouTube
    pipeline/data/seed_items.json  the 10,000 ideas the pipeline starts from
    pipeline/tests/                fake model servers for a dry run with no GPU

Needs an RTX 4090 class GPU (24 GB), 32 GB of RAM, about 150 GB of disk, Windows 10/11 or Linux. Models
are not in this repository; the setup scripts download them.

    Windows:  powershell -ExecutionPolicy Bypass -File .\setup_windows.ps1 -With3D   then   run_all.bat
    Linux:    bash setup_linux.sh --3d                                               then   bash run_all.sh
    No GPU:   python run.py all --dry-run --target 3000

Third-party parts and their licenses are listed in [pipeline/THIRD_PARTY.txt](pipeline/THIRD_PARTY.txt).

## What is here

    catalog/lcd_ideas_10000.csv   all 10,000 ideas with scores, in rank order
    catalog/ALL_IDEAS.txt         the same list as plain text, one idea per line
    catalog/by_category/          one CSV per category; GitHub shows each as a searchable table
    renders/top48/                the renders of the top 48 items
    pipeline/                     the source code of the pipeline and the show
    docs/img/                     screenshots of the stream
    DISCLOSURE.txt                the technical disclosure: what every item is and how it is built
    LICENSE                       what you may do with this
    COMMERCIAL.txt                who needs a commercial license and how to get one
    LICENSES/                     full license texts

Coming as the pipeline finishes them, as release downloads: a render, a motion clip, a 3D model (GLB)
and parametric CAD (CadQuery code and STEP) for every item.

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

The list was written and scored with AI tools under Steve Shaffer's direction. The renders, clips, 3D
models and CAD come from an automated pipeline running on one RTX 4090, with a vision model judging every
render. Renders are concept art.

## License

CC BY-NC-SA 4.0: free to use, change and share for noncommercial purposes, with credit. Commercial
licenses: Meatbag Labs. Full terms in [LICENSE](LICENSE). Third-party parts of pipeline/ keep their own
licenses.

Copyright (c) 2026 Stephen Shaffer (Meatbag Labs)
