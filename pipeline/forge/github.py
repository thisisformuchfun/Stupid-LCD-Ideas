"""The catalog on GitHub (LCDs On Everything, Meatbag Labs): github.com/thisisformuchfun/Stupid-LCD-Ideas

The Pages site is pushed after every site build when github.push_pages is on (push(), below). The README section is prepared here:
  GitHub Pages   the full sortable catalog (out/site, unchanged: every path in it is relative) on the gh-pages branch,
                 at github.pages_url (default https://thisisformuchfun.github.io/Stupid-LCD-Ideas/). One commit,
                 replaced on every update, so the repository does not grow with each catalog refresh.
  README         a picture grid of the top 48 between the markers below, each picture linking to its card on the
                 Pages site (#item-<id>). The rest of the README is left as it is.
  Big files      3D models, CAD and clips go to GitHub release downloads, not the Pages site (it is capped at 1 GB).

  python -c "from forge import github; github.build()"   writes out/github/: README_top.md (the section) and
                                                          readme_preview.html (the same grid with local pictures)
"""
import html, json, os, shutil, subprocess, threading, time
from .util import cfg, out, log, jload, jsave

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


# ---- GitHub Pages: out/site -> the gh-pages branch, one commit, replaced on every push ----
_busy = threading.Lock()


def _git():
    g = shutil.which("git")
    if g:
        return g
    for p in (r"C:\Program Files\Git\cmd\git.exe", r"C:\Program Files (x86)\Git\cmd\git.exe",
              os.path.join(os.path.expanduser("~"), "scoop", "shims", "git.exe")):
        if os.path.exists(p):
            return p
    return None


def _run(git, d, *a, timeout=120):
    env = dict(os.environ); env["GIT_TERMINAL_PROMPT"] = "0"; env["GCM_INTERACTIVE"] = "never"   # never wait for a person
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    r = subprocess.run([git, "-c", "core.autocrlf=false", "-c", "core.longpaths=true", *a], cwd=d, env=env, capture_output=True, text=True,
                       timeout=timeout, errors="replace", **kw)
    return r.returncode, (r.stdout + r.stderr).strip()


def _mirror(src, dst):
    """Make dst the same as src (changed files only); .git and .nojekyll stay."""
    want = set(); n = 0
    for dp, _, fs in os.walk(src):
        for f in fs:
            if f.endswith(".tmp"):
                continue
            p = os.path.join(dp, f); rel = os.path.relpath(p, src); want.add(rel); q = os.path.join(dst, rel)
            s = os.stat(p)
            try:
                t = os.stat(q); same = t.st_size == s.st_size and int(t.st_mtime) == int(s.st_mtime)
            except OSError:
                same = False
            if not same:
                os.makedirs(os.path.dirname(q), exist_ok=True); shutil.copy2(p, q); n += 1
    for dp, ds, fs in os.walk(dst):
        if ".git" in ds:
            ds.remove(".git")
        for f in fs:
            rel = os.path.relpath(os.path.join(dp, f), dst)
            if rel not in want and rel != ".nojekyll":
                os.remove(os.path.join(dp, f)); n += 1
    return n


def push():
    """Copy out/site to out/github/pages and push it as the gh-pages branch. Returns a one-line result."""
    g = cfg().get("github") or {}
    git = _git()
    if not git:
        return "no git on this PC (install Git for Windows)"
    if not os.path.exists(out("site", "index.html")):
        return "no site built yet"
    d = out("github", "pages"); os.makedirs(d, exist_ok=True)
    remote = g.get("remote") or REPO + ".git"; branch = g.get("branch") or "gh-pages"
    if not os.path.isdir(os.path.join(d, ".git")):
        rc, o = _run(git, d, "init", "-q")
        if rc:
            return "git init failed: " + o[-200:]
        _run(git, d, "checkout", "-q", "-B", branch)
        _run(git, d, "remote", "add", "origin", remote)
    _run(git, d, "remote", "set-url", "origin", remote)
    n = _mirror(out("site"), d)
    open(os.path.join(d, ".nojekyll"), "a").close()
    _run(git, d, "add", "-A", timeout=300)
    rc, _ = _run(git, d, "diff", "--cached", "--quiet")
    st = jload(out("github", "push.json"), {}) or {}
    if rc == 0 and st.get("ok"):
        return "nothing new"
    who = ["-c", "user.name=" + (g.get("name") or "stephen shaffer"), "-c", "user.email=" + (g.get("email") or "thisisformuchfun@users.noreply.github.com")]
    has_head = _run(git, d, "rev-parse", "-q", "--verify", "HEAD")[0] == 0
    msg = "Catalog site, built " + time.strftime("%Y-%m-%d %H:%M")
    rc, o = _run(git, d, *who, "commit", "-q", "--allow-empty", *(["--amend"] if has_head else []), "-m", msg, timeout=300)
    if rc:
        return "commit failed: " + o[-200:]
    rc, o = _run(git, d, "push", "--force", "origin", f"HEAD:{branch}", timeout=int(g.get("push_timeout_s", 1500)))
    if rc:
        return "push failed: " + o[-240:].replace("\n", " | ")
    return f"pushed ({n} files changed)"


def maybe_push(force=False, wait=False):
    """Called after every site build. Runs in the background so the line never waits for the upload."""
    g = cfg().get("github") or {}
    if not g.get("push_pages") and not force:
        return
    st = jload(out("github", "push.json"), {}) or {}
    if not force and time.time() - st.get("t", 0) < float(g.get("push_every_min", 0)) * 60:
        return

    def work():
        if not _busy.acquire(blocking=False):
            return
        try:
            t0 = time.time()
            try:
                res = push()
            except Exception as e:
                res = "push failed: " + str(e)[:200]
            ok = res.startswith("pushed") or res == "nothing new"
            jsave(out("github", "push.json"), {"t": time.time(), "ok": ok, "res": res, "s": round(time.time() - t0)})
            if res != "nothing new" and (ok or res != st.get("res")):      # the same failure is logged once, not every build
                log(f"github: Pages {res}" + (f" in {round(time.time() - t0)} s, {pages_url()}" if ok else ""))
        finally:
            _busy.release()
    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True, name="github-pages").start()
