# Stupid-LCD-Ideas
10,000 objects with LCDs algorithmically generated, live on youtube with a single 4090 GPU!

This is LCDs On Everything, a Meatbag Labs project: 10,000 everyday objects that have no power and no
electronics today, each with a full-color LCD built in and a reason for it. Ranked, scored and published
in the open. The benchmark is the smart plunger.

- Catalog site (sortable, with renders): https://claude.ai/artifact/BkK3w54krNnDZHcdJpv7uJ
- Live show: LCDs On Everything, on YouTube

## The deal

Free for noncommercial use. Build one, change it, share it. Credit Meatbag Labs and share your changes
under the same terms.

Selling it, or using it in a business, needs a commercial license from Meatbag Labs. See
[COMMERCIAL.txt](COMMERCIAL.txt).

The top-ranked items will be built and launched on Kickstarter by the Meatbag Labs and North Street Labs
teams.

Everything here is published as prior art, so these ideas stay open and cannot easily be locked up with
a patent. See [DISCLOSURE.txt](DISCLOSURE.txt).

## What is here

    catalog/lcd_ideas_10000.csv   all 10,000 ideas with scores, in rank order
    catalog/ALL_IDEAS.txt         the same list as plain text, one idea per line
    catalog/by_category/          one CSV per category; GitHub shows each as a searchable table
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
licenses: Meatbag Labs. Full terms in [LICENSE](LICENSE).

Copyright (c) 2026 Stephen Shaffer (Meatbag Labs)
