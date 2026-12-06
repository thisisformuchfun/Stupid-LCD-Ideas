"""Serve out/site on this PC so you can watch the site fill in while the pipeline runs.
  python serve_site.py [port]      then open http://127.0.0.1:8765
Supports byte ranges (the 3D viewer and clips need them). Reload the page to see the latest rebuild."""
import os, re, sys, webbrowser
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from functools import partial

ROOT = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(ROOT, "out", "site")


class H(SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def end_headers(self):
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def send_head(self):
        rng = self.headers.get("Range")
        path = self.translate_path(self.path)
        m = re.match(r"bytes=(\d+)-(\d*)$", rng or "")
        if not m or not os.path.isfile(path):
            return super().send_head()
        size = os.path.getsize(path); a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else size - 1
        b = min(b, size - 1)
        self._left = None
        if a > b:
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{size}")
            self.end_headers()
            return None
        f = open(path, "rb"); f.seek(a)
        self.send_response(206)
        self.send_header("Content-Type", self.guess_type(path))
        self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.send_header("Content-Length", str(b - a + 1))
        self.end_headers()
        self._left = b - a + 1
        return f

    def copyfile(self, src, dst):
        left = getattr(self, "_left", None)
        self._left = None
        try:
            if left is None:
                return super().copyfile(src, dst)
            while left > 0:
                buf = src.read(min(1 << 16, left))
                if not buf:
                    break
                dst.write(buf); left -= len(buf)
        except ConnectionError:
            return


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
    if not os.path.exists(os.path.join(SITE, "index.html")):
        print("out/site is not built yet. It is built at the start of each run, or now with: python run.py site"); return
    srv = ThreadingHTTPServer(("127.0.0.1", port), partial(H, directory=SITE))
    url = f"http://127.0.0.1:{port}/"
    print(f"Serving {SITE} at {url}  (Ctrl+C to stop; reload the page for the newest rebuild)")
    try:
        webbrowser.open(url)
    except Exception:
        pass
    srv.serve_forever()


if __name__ == "__main__":
    main()
