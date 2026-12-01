"""The catalog on GitHub (LCDs On Everything, Meatbag Labs): github.com/thisisformuchfun/Stupid-LCD-Ideas

Prepared here, pushed only when Steve says so:
  GitHub Pages   the full sortable catalog (out/site, unchanged: every path in it is relative) on the gh-pages branch,
                 at github.pages_url (default https://thisisformuchfun.github.io/Stupid-LCD-Ideas/). One commit,
                 replaced on every update, so the repository does not grow with each catalog refresh.
  README         a picture grid of the top 48 between the markers below, each picture linking to its card on the
                 Pages site (#item-<id>). The rest of the README is left as it is.
  Big files      3D models, CAD and clips go to GitHub release downloads, not the Pages site (it is capped at 1 GB).

  python -c "from forge import github; github.build()"   writes out/github/: README_top.md (the section) and
                                                          readme_preview.html (the same grid with local pictures)
"""
import html, json, os
from .util import cfg, out, log

START, END = "<!-- lcd-top:start -->", "<!-- lcd-top:end -->"
REPO = "https://github.com/thisisformuchfun/Stupid-LCD-Ideas"


def pages_url():
    return ((cfg().get("github") or {}).get("pages_url") or "https://thisisformuchfun.github.io/Stupid-LCD-Ideas/").rstrip("/") + "/"


def top_items(n=48):
    s = json.load(open(out("site", "items.json"), encoding="utf-8"))
    f = s["f"]
    rows = sorted((dict(zip(f, r)) for r in s["rows"]), key=lambda r: r["rank"])
    have = {int(x[:-5]) for x in os.listdir(out("site", "img")) if x.endswith(".webp") and x[:-5].isdigit()}
    return [r for r in rows if r["id"] in have][:n], len(rows), s.get("meta", {}).get("built", "")


def grid(items, img_base, link_base, cols=4):
    """An HTML table GitHub renders in a README: picture, rank and name, what the screen shows."""
    e = lambda x: html.escape(str(x), quote=True)
    cells = []
    for r in items:
        cells.append(f'<td align="center" valign="top" width="{100 // cols}%">'
                     f'<a href="{e(link_base)}#item-{r["id"]}"><img src="{e(img_base)}img/{r["id"]}.webp" width="180" alt="{e(r["name"])}"></a><br>'
                     f'<b>#{r["rank"]} {e(r["name"])}</b><br><sub>{e(r["concept"])}</sub></td>')
    rows = ["<tr>" + "".join(cells[i:i + cols]) + "</tr>" for i in range(0, len(cells), cols)]
    return "<table>\n" + "\n".join(rows) + "\n</table>"


def section(n=48):
    items, total, built = top_items(n)
    url = pages_url()
    return "\n".join([
        START,
        f"## The top {len(items)}",
        "",
        f"Pictures link to each item's card in the full catalog. All {total:,} items, sortable and searchable: **{url}**",
        "",
        grid(items, url, url),
        "",
        f"<sub>Catalog built {built}. Renders are concept art: the screens and text are invented by the models.</sub>",
        END,
    ])


def apply(readme_text, sec):
    """Put the section into a README: replace it if it is there, else add it after the first paragraph block."""
    sec = sec.strip()
    if START in readme_text and END in readme_text:
        a = readme_text.index(START); b = readme_text.index(END) + len(END)
        return readme_text[:a] + sec + readme_text[b:]
    parts = readme_text.split("\n\n", 2)
    if len(parts) == 3:
        return parts[0] + "\n\n" + parts[1] + "\n\n" + sec + "\n\n" + parts[2]
    return readme_text.rstrip() + "\n\n" + sec + "\n"


def build(n=48):
    d = out("github"); os.makedirs(d, exist_ok=True)
    sec = section(n)
    open(os.path.join(d, "README_top.md"), "w", encoding="utf-8").write(sec + "\n")
    items, total, built = top_items(n)
    prev = ("<!doctype html><meta charset=utf-8><title>README grid preview</title>"
            "<body style='font:14px -apple-system,Segoe UI,Helvetica,Arial,sans-serif;max-width:1012px;margin:24px auto;color:#1f2328'>"
            f"<h2>The top {len(items)}</h2><p>Preview of the README section, with the pictures from this PC. On GitHub they come from the Pages site.</p>"
            + grid(items, "../site/", "../site/index.html") + "</body>")
    open(os.path.join(d, "readme_preview.html"), "w", encoding="utf-8").write(prev)
    log(f"github: README section ({len(items)} items) and preview in out/github; Pages site = out/site at {pages_url()}")
    return len(items)
