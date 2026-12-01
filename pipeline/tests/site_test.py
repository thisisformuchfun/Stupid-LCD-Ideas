"""Headless check of a built site folder: python tests/site_test.py out_dry10k/site [three_dir]
Serves the folder with Range support, points the page's import map at a local three.js copy, and walks the main paths."""
import json, os, shutil, sys, threading, time
from http.server import ThreadingHTTPServer
from functools import partial

site = os.path.abspath(sys.argv[1]); three = sys.argv[2] if len(sys.argv) > 2 else "/home/claude/vendor/node_modules/three"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from RangeHTTPServer import RangeRequestHandler

vend = os.path.join(site, "vendor")
if not os.path.exists(vend):
    os.makedirs(vend); os.symlink(three, os.path.join(vend, "three"))
html = open(os.path.join(site, "index.html"), encoding="utf-8").read()
test_html = html.replace("https://cdn.jsdelivr.net/npm/three@0.170.0/", "./vendor/three/")
open(os.path.join(site, "test.html"), "w", encoding="utf-8").write(test_html)

class Q(RangeRequestHandler):
    def log_message(self, *a):
        pass
srv = ThreadingHTTPServer(("127.0.0.1", 0), partial(Q, directory=site)); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{port}/test.html"
J = json.load(open(os.path.join(site, "items.json")))
N = len(J["rows"]); fi = {k: n for n, k in enumerate(J["f"])}
g_ids = [r[fi["id"]] for r in J["rows"] if r[fi["g"]]]
k_ids = [r[fi["id"]] for r in J["rows"] if r[fi.get("k", fi["g"])]] if "k" in fi else []
from playwright.sync_api import sync_playwright
res = []
def ok(c, m):
    res.append((bool(c), m)); print(("PASS " if c else "FAIL ") + m, flush=True)

shots = os.path.join(os.path.dirname(site), "shots"); os.makedirs(shots, exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch(executable_path="/usr/bin/google-chrome", args=["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
    pg = b.new_page(viewport={"width": 1366, "height": 900})
    errs = []; pg.on("pageerror", lambda e: errs.append(str(e))); pg.on("response", lambda r: r.status >= 400 and "favicon" not in r.url and errs.append(f"{r.status} {r.url}"))
    reqs = []; pg.on("request", lambda r: reqs.append(r.url))
    pg.goto(base); pg.wait_for_selector(".card"); time.sleep(1.5)
    ok(pg.locator(".card").count() == 100, f"top 100 cards ({pg.locator('.card').count()})")
    ok(f"{N:,}" in pg.inner_text("#h1"), "title shows " + pg.inner_text("#h1"))
    at0 = len({u for u in reqs if "/atlas/" in u}); ok(at0 <= 3, f"initial view loads {at0} image sheets")
    pg.screenshot(path=os.path.join(shots, "top.png"))
    pg.click("[data-sc=all]"); time.sleep(.5)
    ok(pg.inner_text("#count").startswith(f"{N:,}"), "all scope " + pg.inner_text("#count"))
    ok(pg.locator(".card").count() == 300, "300 per page")
    nb = pg.locator(".pager").first.locator("button").count(); ok(nb <= 12, f"pager condensed ({nb} buttons)")
    pg.locator(".pager").first.locator("button", has_text="Next").click(); time.sleep(.4)
    ok("301 to 600" in pg.inner_text(".pager span:last-child"), "page 2: " + pg.locator(".pager span").last.inner_text())
    reqs.clear(); pg.click("[data-k=bom]"); time.sleep(1.2)
    at1 = len({u for u in reqs if "/atlas/" in u}); ok(at1 <= 25, f"BOM sort before scrolling loads {at1} sheets (lazy)")
    pg.click("[data-k=rnd]"); time.sleep(.5)
    rk = pg.eval_on_selector_all(".card .rank", "e=>e.slice(0,30).map(x=>+x.textContent.slice(1))")
    ok(pg.inner_text("#count").startswith(f"{N:,}") and max(rk) > N * .5, f"shuffle spans all {N:,} (max rank on page {max(rk)})")
    pg.click("[data-sc=bot100]"); time.sleep(.4)
    rk = pg.eval_on_selector_all(".card .rank", "e=>e.map(x=>+x.textContent.slice(1))")
    ok(len(rk) == 100 and min(rk) > N - 100 and rk[0] == N, f"bottom 100 worst first ({rk[0]}..{rk[-1]})")
    pg.click("[data-sc=bot200]"); time.sleep(.3); ok(pg.locator(".card").count() == 200, "bottom 200")
    pg.click("[data-sc=crazy]"); time.sleep(.3); cz = sum(1 for r in J["rows"] if r[fi["batch"]] == "crazy")
    ok(pg.inner_text("#count").startswith(f"{cz:,}"), "crazy " + pg.inner_text("#count"))
    if g_ids:
        pg.click("[data-sc=m3d]"); time.sleep(.3); ok(pg.locator(".card").count() == len(g_ids), f"3D scope {len(g_ids)}")
    pg.click("[data-sc=top]"); time.sleep(.3)
    pg.click("[data-k=score]"); pg.click("[data-k=score]"); time.sleep(.3)
    pg.click("[data-k=score]"); time.sleep(.3)
    # detail: clip
    pg.locator(".card").first.click(); pg.wait_for_selector("#stage video"); time.sleep(2.5)
    t = pg.eval_on_selector("#stage video", "v=>v.currentTime"); ok(t > 0.3, f"clip plays (t={t:.1f})")
    pg.screenshot(path=os.path.join(shots, "clip.png"))
    pg.click(".tabs [data-m=render]"); time.sleep(.6); ok(pg.locator("#stage img").count() == 1, "render tab shows full-size image")
    if g_ids:
        pg.click(".tabs [data-m='3d']"); pg.wait_for_selector("#stage canvas", timeout=20000); time.sleep(2.5)
        ok("could not" not in pg.inner_text("#stage"), "3D model loads: " + pg.inner_text("#stage"))
        import io
        from PIL import Image, ImageStat
        im = Image.open(io.BytesIO(pg.locator("#stage canvas").screenshot())).convert("L")
        sd = ImageStat.Stat(im).stddev[0]
        ok(sd > 8, f"3D canvas shows a model (pixel spread {sd:.0f})")
        pg.screenshot(path=os.path.join(shots, "3d.png"))
        # second open from the same pack
        pg.keyboard.press("Escape"); time.sleep(.3)
        pg.click("[data-sc=m3d]"); time.sleep(.3); pg.locator(".card").nth(min(5, len(g_ids) - 1)).click()
        pg.click(".tabs [data-m='3d']"); pg.wait_for_selector("#stage canvas", timeout=20000); time.sleep(1.5)
        ok("could not" not in pg.inner_text("#stage"), "another 3D model from the pack loads")
        rr = [u for u in reqs if "/glb/" in u]; ok(len(rr) >= 2, f"GLB fetched by range from packs ({len(rr)} requests)")
    if k_ids:
        pg.keyboard.press("Escape"); time.sleep(.3)
        pg.click("[data-sc=cad]"); time.sleep(.3); ok(pg.locator(".card").count() == len(k_ids), f"CAD scope {len(k_ids)}")
        pg.locator(".card").first.click(); time.sleep(.5)
        pg.click(".tabs [data-m='cad']"); pg.wait_for_selector("#stage canvas", timeout=20000); time.sleep(2)
        ok("could not" not in pg.inner_text("#stage"), "CAD model loads")
        pg.wait_for_function("document.querySelector('#dlg .code pre') && document.querySelector('#dlg .code pre').textContent.includes('cadquery')", timeout=10000)
        ok(True, "CadQuery code shown: " + pg.inner_text("#dlg .code pre").splitlines()[0][:40])
        ok(not pg.is_disabled("#dlg .code button"), "Copy code button enabled")
        pg.screenshot(path=os.path.join(shots, "cad.png"))
        pg.click(".tabs [data-m='render']"); time.sleep(.3); ok(pg.locator("#dlg .code").count() == 0, "code panel hides on other tabs")
    pg.keyboard.press("Escape"); time.sleep(.3)
    # an item past the clip range: render only, tile canvas
    pg.click("[data-sc=all]"); pg.click("[data-k=name]"); time.sleep(.4)
    pg.fill("#q", "mock"); time.sleep(.6)
    pg.locator(".card").first.click(); time.sleep(1.2)
    ok(pg.locator("#stage canvas").count() == 1 or pg.locator("#stage video").count() == 1, "detail for a low-ranked item shows its tile")
    pg.screenshot(path=os.path.join(shots, "low.png")); pg.keyboard.press("Escape"); pg.fill("#q", ""); time.sleep(.4)
    pg.click("#vTable"); time.sleep(.6); ok(pg.locator("tbody tr").count() == 300, "table view 300 rows")
    pg.click("#vCards"); time.sleep(.3)
    pg.click("#movies [data-mv='0']"); pg.wait_for_selector("dialog.movie video"); time.sleep(2)
    ok(pg.eval_on_selector("dialog.movie video", "v=>v.currentTime") > .5, "countdown movie plays")
    pg.keyboard.press("Escape")
    ok(not errs, "no page errors" + ("" if not errs else ": " + " | ".join(errs[:4])))
    m = b.new_page(viewport={"width": 400, "height": 860}); m.goto(base); m.wait_for_selector(".card"); time.sleep(1)
    w = m.evaluate("document.documentElement.scrollWidth"); ok(w <= 400, f"phone width no sideways scroll ({w})")
    m.screenshot(path=os.path.join(shots, "phone.png"))
    b.close()
os.remove(os.path.join(site, "test.html")); shutil.rmtree(vend)
bad = [m for g, m in res if not g]
print(f"\n{len(res) - len(bad)}/{len(res)} passed" + ("" if not bad else "\nFAILED: " + "; ".join(bad)))
sys.exit(1 if bad else 0)
