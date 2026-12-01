"""Fake ComfyUI for dry runs: /system_stats /upload/image /prompt /history /view.
Each prompt returns a textured box GLB made from the uploaded image, so the real client, packer and the page's 3D viewer get tested."""
import io, json, re, threading, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP = {}       # name -> png bytes
JOBS = {}     # prompt_id -> dict
POLLS = {}


def glb_from(png):
    import numpy as np, trimesh
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGB").resize((256, 256))
    s = [(-1, -1, -.35), (1, 1, .35)]
    (x0, y0, z0), (x1, y1, z1) = s
    faces4 = [((x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)), ((x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)),
              ((x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)), ((x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)),
              ((x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)), ((x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1))]
    V, F, UV = [], [], []
    for n, q in enumerate(faces4):
        b = len(V); V += q
        UV += [(0, 0), (1, 0), (1, 1), (0, 1)] if n == 0 else [(.02, .02), (.05, .02), (.05, .05), (.02, .05)]
        F += [(b, b + 1, b + 2), (b, b + 2, b + 3)]
    m = trimesh.Trimesh(vertices=np.array(V), faces=np.array(F), process=False,
                        visual=trimesh.visual.TextureVisuals(uv=np.array(UV), image=im))
    return trimesh.Scene(m).export(file_type="glb")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, b, ctype="application/json", code=200):
        if not isinstance(b, (bytes, bytearray)):
            b = json.dumps(b).encode()
        self.send_response(code); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        if self.path == "/system_stats":
            return self._send({"system": {"comfyui_version": "0.34-mock"}, "devices": []})
        m = re.match(r"/history/(.+)", self.path)
        if m:
            pid = m.group(1); POLLS[pid] = POLLS.get(pid, 0) + 1
            j = JOBS.get(pid)
            if not j or POLLS[pid] < 2:
                return self._send({})
            return self._send({pid: {"status": {"status_str": "success", "completed": True},
                                     "outputs": {"21": {"result": [{"filename": j["file"], "subfolder": "3d", "type": "output"}]}}}})
        if self.path.startswith("/view?"):
            fn = re.search(r"filename=([^&]+)", self.path).group(1)
            j = next((j for j in JOBS.values() if j["file"] == fn), None)
            return self._send(glb_from(UP[j["image"]]), "model/gltf-binary") if j else self._send({"error": "nf"}, code=404)
        self._send({"error": "not found"}, code=404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = self.rfile.read(n)
        if self.path == "/upload/image":
            nm = re.search(rb'filename="([^"]+)"', body).group(1).decode()
            start = body.index(b"\r\n\r\n") + 4; end = body.index(b"\r\n--", start)
            UP[nm] = body[start:end]
            return self._send({"name": nm, "subfolder": "", "type": "input"})
        if self.path == "/prompt":
            req = json.loads(body); wf = req["prompt"]
            img = next(v["inputs"]["image"] for v in wf.values() if v["class_type"] == "LoadImage")
            pref = next(v["inputs"]["filename_prefix"] for v in wf.values() if "filename_prefix" in v.get("inputs", {}))
            pid = uuid.uuid4().hex
            JOBS[pid] = {"image": img, "file": pref.replace("/", "_") + "_00001_.glb"}
            return self._send({"prompt_id": pid, "number": len(JOBS)})
        self._send({"error": "not found"}, code=404)


def start(port=0):
    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1]
