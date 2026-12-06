"""build123d worker. Runs inside .venv-b3d (build123d, pyvista), set up by forge/b3d.py the first time.

Qwen 4 writes a build123d program for an item; this runs it, checks the result, exports it and draws it, so Qwen 4 can
look at what it made and fix it. One process serves many programs: one JSON job per line on stdin, one JSON result per
line on stdout. A program that hangs is the parent's problem (it kills this process and starts a new one).

job:    {"code": "...", "out": "DIR", "views": true, "screen": {"text": "72 F", "title": "Baby bottle", "font": "path.ttf"}}
result: {"ok", "err", "checks": {...}, "dims": [x, y, z], "vol", "faces", "s", "files": {"step", "stl", "glb", "views"}}

The program must leave two parts in its variables: body (the object) and lcd (the screen). Units are millimeters, Z up.
It may also say what the object is made of (body_material, body_color) and leave a second part with its own material (trim,
trim_material, trim_color). The GLB carries those as PBR materials with baked grain textures, and the screen is lit and
shows its readout (export_textured). The four views Qwen 4 judges stay plain: body gray, trim darker gray, screen blue.
Only build123d and math may be imported; files are written here, never by the program."""
import ast, json, math, os, sys, time, traceback

ALLOWED = {"build123d", "math", "copy"}
BAD_NAMES = {"open", "exec", "eval", "compile", "input", "globals", "locals", "vars", "getattr", "setattr", "delattr", "breakpoint",
             "help", "exit", "quit", "memoryview", "__import__"}
BAD_ATTRS = {"system", "popen", "remove", "unlink", "rmdir", "rmtree", "spawn", "walk", "listdir"}


def check_ast(code):
    tree = ast.parse(code, "<qwen>")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED:
                    raise ValueError(f"only build123d and math may be imported, not {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED:
                raise ValueError(f"only build123d and math may be imported, not {node.module}")
        elif isinstance(node, ast.Attribute):
            if (node.attr.startswith("__") and node.attr.endswith("__")) or node.attr in BAD_ATTRS:
                raise ValueError(f"not allowed: .{node.attr}")
        elif isinstance(node, ast.Name):
            if node.id in BAD_NAMES or node.id.startswith("export_") or node.id.startswith("import_"):
                raise ValueError(f"not allowed: {node.id} (the forge exports the files itself)")
    return tree


def safe_builtins():
    import builtins
    keep = ("abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float", "int", "isinstance", "len", "list", "map",
            "max", "min", "pow", "range", "reversed", "round", "set", "sorted", "str", "sum", "tuple", "zip", "print", "type",
            "ValueError", "Exception", "True", "False", "None", "hasattr", "iter", "next", "slice", "frozenset")
    b = {k: getattr(builtins, k) for k in keep if hasattr(builtins, k)}

    def _imp(name, globals=None, locals=None, fromlist=(), level=0):
        if name.split(".")[0] not in ALLOWED:
            raise ImportError(f"only build123d and math may be imported, not {name}")
        return __import__(name, globals, locals, fromlist, level)
    b["__import__"] = _imp
    b["__build_class__"] = builtins.__build_class__
    return b


def as_shape(v, B):
    """A Part, Solid or Compound from whatever the program left (a BuildPart context, a list of parts)."""
    if v is None:
        return None
    if hasattr(v, "part") and not isinstance(v, B.Shape):
        v = v.part
    if isinstance(v, (list, tuple)):
        v = B.Compound(children=[as_shape(x, B) for x in v if x is not None])
    if not isinstance(v, B.Shape):
        raise ValueError(f"expected a build123d part, got {type(v).__name__}")
    return v


def mesh_of(shape, tol):
    import numpy as np, pyvista as pv
    vs, tris = shape.tessellate(tol)
    if not tris:
        return None
    pts = np.array([[v.X, v.Y, v.Z] for v in vs], dtype=float)
    f = np.hstack([np.full((len(tris), 1), 3), np.array(tris, dtype=np.int64)]).ravel()
    return pv.PolyData(pts, f)


def render(body, lcd, path, size=1024, trim=None):
    """Four views in one picture: iso, front, right, top. The body light gray, the screen bright blue."""
    import numpy as np, pyvista as pv
    from PIL import Image, ImageDraw
    pv.OFF_SCREEN = True
    bb = body.bounding_box()
    d = max(bb.size.X, bb.size.Y, bb.size.Z, 1e-3)
    mb, ml = mesh_of(body, d / 400), mesh_of(lcd, d / 400)
    mt = mesh_of(trim, d / 400) if trim is not None else None
    tiles = []
    half = size // 2
    for name, cam in (("ISO", "iso"), ("FRONT", "xz"), ("RIGHT", "yz"), ("TOP", "xy")):
        p = pv.Plotter(off_screen=True, window_size=(half, half))
        p.set_background("#f4f2ee")
        if mb is not None:
            p.add_mesh(mb, color="#b9bcc4", smooth_shading=False, specular=0.25, show_edges=False)
            try:
                p.add_mesh(mb.extract_feature_edges(feature_angle=35, boundary_edges=False, manifold_edges=False), color="#3a3d44", line_width=1.2)
            except Exception:
                pass
        if mt is not None:
            p.add_mesh(mt, color="#8a8f9a", smooth_shading=False, specular=0.25)
        if ml is not None:
            p.add_mesh(ml, color="#1f8bff", ambient=0.35, specular=0.4)
        p.enable_parallel_projection() if cam != "iso" else None
        if cam == "xz":
            p.view_xz(negative=False)
            p.camera.azimuth = 0
        elif cam == "yz":
            p.view_yz()
        elif cam == "xy":
            p.view_xy()
        else:
            p.view_vector((1.0, -1.25, 0.9), viewup=(0, 0, 1))      # from the front right and above: the front faces -Y
        p.reset_camera(); p.camera.zoom(0.94)
        img = p.screenshot(return_img=True)
        p.close()
        im = Image.fromarray(img).convert("RGB")
        ImageDraw.Draw(im).text((10, 8), name, fill=(60, 60, 70))
        tiles.append(im)
    sheet = Image.new("RGB", (size, size), (255, 255, 255))
    for k, im in enumerate(tiles):
        sheet.paste(im.resize((half, half)), ((k % 2) * half, (k // 2) * half))
    dr = ImageDraw.Draw(sheet)
    dr.line([(half, 0), (half, size)], fill=(200, 200, 205), width=2); dr.line([(0, half), (size, half)], fill=(200, 200, 205), width=2)
    sheet.save(path, "JPEG", quality=88)


# ---------------------------------------------------------------- materials and textures (since Dec 5)
# name -> (metallic, roughness, texture, default color, tile in mm, alpha)
MATS = {"plastic": (0.0, 0.55, "fine", "#d9dbe0", 60, 1), "glossy plastic": (0.0, 0.22, "none", "#e9e9ec", 60, 1), "rubber": (0.0, 0.95, "fine", "#2b2b2e", 40, 1),
        "silicone": (0.0, 0.8, "none", "#cfd8e0", 60, 1), "steel": (1.0, 0.32, "brushed", "#b9bcc2", 80, 1), "aluminum": (1.0, 0.42, "brushed", "#c9ccd1", 80, 1),
        "brass": (1.0, 0.3, "brushed", "#c9a24b", 80, 1), "copper": (1.0, 0.3, "brushed", "#c37a4f", 80, 1), "cast iron": (0.6, 0.85, "rough", "#2a2a2c", 50, 1),
        "wood": (0.0, 0.6, "wood", "#a9774a", 140, 1), "bamboo": (0.0, 0.55, "wood", "#d3b27a", 140, 1), "glass": (0.0, 0.06, "none", "#cfe6ee", 60, 0.38),
        "ceramic": (0.0, 0.18, "none", "#f1efe9", 60, 1), "fabric": (0.0, 0.95, "weave", "#7a8390", 24, 1), "leather": (0.0, 0.6, "leather", "#6b4a32", 50, 1),
        "paper": (0.0, 0.9, "fiber", "#f2efe6", 50, 1), "cardboard": (0.0, 0.9, "fiber", "#b8946a", 50, 1), "stone": (0.0, 0.8, "speckle", "#9a9a98", 60, 1),
        "concrete": (0.0, 0.9, "speckle", "#a8a8a4", 60, 1), "wax": (0.0, 0.5, "none", "#efe6d2", 60, 1), "foam": (0.0, 0.95, "fine", "#3a3a3d", 40, 1)}
ALIAS = {"metal": "steel", "stainless": "steel", "stainless steel": "steel", "iron": "cast iron", "chrome": "steel", "aluminium": "aluminum", "gold": "brass",
         "abs": "plastic", "pvc": "plastic", "nylon": "plastic", "acrylic": "glossy plastic", "polycarbonate": "glossy plastic", "porcelain": "ceramic",
         "cloth": "fabric", "canvas": "fabric", "cotton": "fabric", "felt": "fabric", "cork": "wood", "plywood": "wood", "oak": "wood", "walnut": "wood",
         "pine": "wood", "marble": "stone", "granite": "stone", "terracotta": "ceramic", "clay": "ceramic", "tin": "aluminum", "wicker": "bamboo"}


def mat_of(name, color):
    """(material name, "#rrggbb") from what the program said; anything it does not know is plastic in a neutral gray."""
    import re
    n = " ".join(str(name or "").lower().replace("_", " ").split())
    m = n if n in MATS else ALIAS.get(n)
    if not m:
        m = next((k for k in sorted(MATS, key=len, reverse=True) if k in n), None) or next((v for k, v in ALIAS.items() if k in n), None) or "plastic"
    c = str(color or "").strip().lower()
    if not re.match(r"^#[0-9a-f]{6}$", c):
        c = MATS[m][3]
    return m, c


def texture(kind, color, seed=7, size=256):
    """A small tiling texture: the color with the grain of the material."""
    import numpy as np
    from PIL import Image, ImageFilter
    rng = np.random.default_rng(seed)
    rgb = np.array([int(color[k:k + 2], 16) for k in (1, 3, 5)], dtype=float)
    y, x = np.mgrid[0:size, 0:size] / size
    if kind == "brushed":
        v = np.repeat(rng.normal(0, 1, (size, 1)), size, axis=1) * 0.05 + rng.normal(0, 1, (size, size)) * 0.012
    elif kind == "wood":
        warp = np.cumsum(rng.normal(0, 1, size)) / 18.0
        v = 0.09 * np.sin((x * 9 + warp[:, None] * 0 + np.sin(y * 6.283) * 0.35 + warp[None, :] * 0.25) * 6.283) + rng.normal(0, 1, (size, size)) * 0.02
        v += np.repeat(rng.normal(0, 1, (1, size)), size, axis=0) * 0.03
    elif kind == "weave":
        v = 0.07 * np.sign(np.sin(x * 32 * 6.283) * np.sin(y * 32 * 6.283)) * (0.5 + 0.5 * np.abs(np.sin(x * 64 * 6.283))) + rng.normal(0, 1, (size, size)) * 0.02
    elif kind == "leather":
        n = Image.fromarray((rng.random((size, size)) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(3))
        v = (np.asarray(n, dtype=float) / 255 - 0.5) * 0.35
    elif kind == "fiber":
        n = Image.fromarray((rng.random((size, size)) * 255).astype("uint8")).filter(ImageFilter.BoxBlur(1))
        v = (np.asarray(n, dtype=float) / 255 - 0.5) * 0.10 + np.repeat(rng.normal(0, 1, (size, 1)), size, axis=1) * 0.012
    elif kind == "speckle":
        v = rng.normal(0, 1, (size, size)) * 0.05 + (rng.random((size, size)) > 0.97) * -0.22
    elif kind == "rough":
        n = Image.fromarray((rng.random((size, size)) * 255).astype("uint8")).filter(ImageFilter.GaussianBlur(1.5))
        v = (np.asarray(n, dtype=float) / 255 - 0.5) * 0.30
    elif kind == "fine":
        v = rng.normal(0, 1, (size, size)) * 0.018
    else:
        v = np.zeros((size, size))
    img = np.clip(rgb[None, None, :] * (1.0 + v[:, :, None]), 0, 255).astype("uint8")
    return _jpeg(Image.fromarray(img, "RGB"))


def _jpeg(im, q=82):
    """The same picture as a JPEG in memory: the GLB writer keeps a JPEG a JPEG, which is a fifth of the size of a PNG of noise."""
    import io
    from PIL import Image
    b = io.BytesIO(); im.save(b, "JPEG", quality=q); b.seek(0)
    j = Image.open(b); j.load()
    return j


def screen_image(scr, w, h, long_side=384):
    """What the product's screen shows, as a picture: the readout from the render brief in big type on a dark interface."""
    from PIL import Image, ImageDraw, ImageFont
    scr = scr or {}
    a = max(0.2, min(5.0, (w or 1) / (h or 1)))
    W, H = (long_side, max(48, int(long_side / a))) if a >= 1 else (max(48, int(long_side * a)), long_side)
    im = Image.new("RGB", (W, H), (9, 14, 26)); d = ImageDraw.Draw(im)
    for yy in range(H):                                          # a soft vertical gradient
        t = yy / max(1, H - 1)
        d.line([(0, yy), (W, yy)], fill=(int(9 + 10 * t), int(14 + 20 * t), int(26 + 40 * t)))
    def font(px, bold=True):
        for fp in ([scr.get("font")] if scr.get("font") else []):
            try:
                return ImageFont.truetype(fp, int(px))
            except Exception:
                pass
        try:
            return ImageFont.load_default(size=int(px))
        except TypeError:
            return ImageFont.load_default()
    m = max(3, int(min(W, H) * 0.06))
    acc = (64, 196, 255)
    title = " ".join(str(scr.get("title") or "").upper().split())[:22]
    th = max(9, int(H * 0.13))
    if title and H >= 90:
        d.rectangle([0, 0, W, th + m], fill=(16, 28, 52)); d.text((m, m // 2), title, font=font(th * 0.8), fill=(150, 200, 235))
    txt = " ".join(str(scr.get("text") or "").upper().split())[:16] or "ON"
    top = (th + m) if (title and H >= 90) else 0
    box_w, box_h = W - 2 * m, (H - top) * 0.62
    px = int(box_h)
    while px > 8:
        f = font(px); bb = d.textbbox((0, 0), txt, font=f)
        if bb[2] - bb[0] <= box_w and bb[3] - bb[1] <= box_h:
            break
        px -= 2
    f = font(px); bb = d.textbbox((0, 0), txt, font=f)
    d.text(((W - (bb[2] - bb[0])) / 2 - bb[0], top + (H - top) * 0.40 - (bb[3] - bb[1]) / 2 - bb[1]), txt, font=f, fill=(245, 250, 255))
    by = int(H - m - max(4, H * 0.07))                              # a progress bar along the bottom
    d.rounded_rectangle([m, by, W - m, H - m], radius=3, fill=(28, 44, 74))
    d.rounded_rectangle([m, by, m + int((W - 2 * m) * 0.66), H - m], radius=3, fill=acc)
    d.rectangle([0, 0, W - 1, H - 1], outline=(3, 5, 9), width=max(2, int(min(W, H) * 0.025)))
    return im


def _tri(shape, tol):
    import numpy as np
    vs, tris = shape.tessellate(tol, 0.25)
    if not tris:
        return None, None
    return np.array([[v.X, v.Y, v.Z] for v in vs], dtype=float), np.array(tris, dtype=np.int64)


def export_textured(parts, lcd, scr, path, seed=7):
    """The GLB people see: every part with its material (PBR values and a baked grain texture, box-mapped), and the screen lit,
    showing its readout. parts: [(label, shape, material, color)]. Y up, meters, like the plain export it replaces."""
    import numpy as np, trimesh
    from trimesh.visual.material import PBRMaterial
    from trimesh.visual import TextureVisuals
    allpts = []
    scene = trimesh.Scene()
    ref = None
    for label, shape, m, color in parts:
        bb = shape.bounding_box(); d = max(bb.size.X, bb.size.Y, bb.size.Z, 1e-3)
        V, F = _tri(shape, d / 500)
        if V is None:
            continue
        ref = ref if ref is not None else V.mean(axis=0)
        allpts.append(V)
        mesh = trimesh.Trimesh(V, F, process=False)
        N = np.asarray(mesh.vertex_normals)
        metal, rough, kind, _, tile, alpha = MATS[m]
        ax = np.argmax(np.abs(N), axis=1)                           # box mapping: each vertex takes the plane its normal faces
        uv = np.zeros((len(V), 2))
        for a, (i, j) in enumerate(((1, 2), (0, 2), (0, 1))):
            k = ax == a
            uv[k, 0] = V[k, i] / tile; uv[k, 1] = V[k, j] / tile
        tex = texture(kind, color, seed + len(allpts))
        mat = PBRMaterial(name=f"{label}:{m}", baseColorTexture=tex, baseColorFactor=[255, 255, 255, int(255 * alpha)], metallicFactor=float(metal),
                          roughnessFactor=float(rough), alphaMode="BLEND" if alpha < 1 else "OPAQUE", doubleSided=alpha < 1)
        mesh.visual = TextureVisuals(uv=uv, material=mat)
        scene.add_geometry(mesh, node_name=label, geom_name=label)
    # the screen
    lb = lcd.bounding_box(); ld = max(lb.size.X, lb.size.Y, lb.size.Z, 1e-3)
    V, F = _tri(lcd, ld / 300)
    if V is not None:
        mesh = trimesh.Trimesh(V, F, process=False)
        N = np.asarray(mesh.vertex_normals)
        c = (V.max(axis=0) + V.min(axis=0)) / 2
        X = V - V.mean(axis=0)
        _, _, vt = np.linalg.svd(X, full_matrices=False)
        n = vt[-1] / np.linalg.norm(vt[-1])                         # the thin direction of the slab
        body_c = (np.vstack(allpts).max(axis=0) + np.vstack(allpts).min(axis=0)) / 2 if allpts else c - np.array([0, 1, 0])
        if np.dot(n, c - body_c) < 0:
            n = -n
        if abs(np.dot(n, c - body_c)) < 1e-6 and n[1] > 0:           # dead center: face the front
            n = -n
        zup = np.array([0.0, 0.0, 1.0]); yup = np.array([0.0, 1.0, 0.0])
        up = zup if abs(n[2]) < 0.8 else yup                        # a screen lying flat is read from the front
        up = up - np.dot(up, n) * n; up /= np.linalg.norm(up)
        right = np.cross(up, n)
        pu, pv = (V - c) @ right, (V - c) @ up
        w, h = max(pu.max() - pu.min(), 1e-6), max(pv.max() - pv.min(), 1e-6)
        img = _jpeg(screen_image(scr, w, h), 90)
        uv = np.stack([(pu - pu.min()) / w, (pv - pv.min()) / h], axis=1)
        side = (N @ n) < 0.5                                        # edges and back: the dark bezel pixel in the corner
        uv[side] = (0.004, 0.004)
        mat = PBRMaterial(name="lcd:screen", baseColorTexture=img, emissiveTexture=img, emissiveFactor=[1.0, 1.0, 1.0], metallicFactor=0.0, roughnessFactor=0.18)
        mesh.visual = TextureVisuals(uv=uv, material=mat)
        scene.add_geometry(mesh, node_name="lcd", geom_name="lcd")
    T = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]], dtype=float) * np.array([0.001, 0.001, 0.001, 1.0])[:, None]
    scene.apply_transform(T)                                        # Z up in millimeters -> Y up in meters
    data = scene.export(file_type="glb")
    with open(path, "wb") as f:
        f.write(data)
    return len(data)


def run_job(job, B):
    t0 = time.time()
    os.makedirs(job["out"], exist_ok=True)
    code = job["code"]
    check_ast(code)
    g = {"__builtins__": safe_builtins(), "__name__": "qwen_cad"}
    exec("from build123d import *\nimport math\n", g)
    exec(compile(code, "<qwen>", "exec"), g)
    body = as_shape(g.get("body"), B)
    lcd = as_shape(g.get("lcd"), B)
    if body is None:
        raise ValueError("the program must set body = the object (a build123d part)")
    if lcd is None:
        raise ValueError("the program must set lcd = the screen (a build123d part)")
    bv, lv = float(body.volume), float(lcd.volume)
    bb, lb = body.bounding_box(), lcd.bounding_box()
    bd, ld = max(bb.size.X, bb.size.Y, bb.size.Z), max(lb.size.X, lb.size.Y, lb.size.Z)
    checks = {}
    checks["body_solid"] = bool(body.is_valid and bv > 1.0 and len(body.solids()) >= 1)
    checks["lcd_solid"] = bool(lcd.is_valid and lv > 0.01 and len(lcd.solids()) >= 1)
    if not checks["body_solid"]:
        raise ValueError(f"body is not a valid solid (volume {bv:.1f} mm3, {len(body.solids())} solids)")
    if not checks["lcd_solid"]:
        raise ValueError(f"lcd is not a valid solid (volume {lv:.3f} mm3)")
    try:
        gap = float(body.distance_to(lcd))
    except Exception:
        gap = None
    checks["lcd_on_body"] = gap is not None and gap <= 0.6
    ratio = ld / bd if bd else 0
    checks["lcd_size"] = 0.03 <= ratio <= 0.95
    try:
        inside = float((body & lcd).volume) / lv if lv else 1.0
    except Exception:
        inside = None
    checks["lcd_shows"] = inside is None or inside < 0.9           # not buried inside the body
    checks["size_sane"] = 5 <= bd <= 3000
    notes = []
    bm, bc = mat_of(g.get("body_material"), g.get("body_color"))
    mat = {"body": {"m": bm, "c": bc, "said": bool(g.get("body_material"))}}
    trim = None
    if g.get("trim") is not None:                                # a second material: optional, and never a reason to fail the build
        try:
            trim = as_shape(g.get("trim"), B)
            tv = float(trim.volume)
            if not (trim.is_valid and tv > 0.5 and len(trim.solids()) >= 1):
                raise ValueError("not a valid solid")
            if float(body.distance_to(trim)) > 1.5:
                raise ValueError("it does not touch the body")
            if tv > 3 * bv:
                raise ValueError("it is bigger than the body")
            tm, tc = mat_of(g.get("trim_material"), g.get("trim_color"))
            mat["trim"] = {"m": tm, "c": tc}
        except Exception as e:
            notes.append(f"trim left out: {str(e)[:80]}"); trim = None
    rgb = lambda c: B.Color(*(int(c[k:k + 2], 16) / 255 for k in (1, 3, 5)))
    body.color = rgb(bc); body.label = "body"
    lcd.color = B.Color(0.12, 0.55, 1.0); lcd.label = "lcd"
    kids = [body, lcd]
    if trim is not None:
        trim.color = rgb(mat["trim"]["c"]); trim.label = "trim"; kids = [body, trim, lcd]
    asm = B.Compound(children=kids, label="lcd_forge_item")
    files = {k: os.path.join(job["out"], f"best.{k}") for k in ("step", "stl", "glb")}
    B.export_step(asm, files["step"])
    B.export_stl(asm, files["stl"])
    try:                                                         # the textured model; the plain colored one if anything goes wrong
        parts = [("body", body, bm, bc)] + ([("trim", trim, mat["trim"]["m"], mat["trim"]["c"])] if trim is not None else [])
        export_textured(parts, lcd, job.get("screen"), files["glb"])
        mat["tex"] = True
    except Exception as e:
        notes.append(f"plain model, textures failed: {type(e).__name__}: {str(e)[:120]}")
        B.export_gltf(asm, files["glb"], binary=True)
    if job.get("views", True):
        files["views"] = os.path.join(job["out"], "views.jpg")
        render(body, lcd, files["views"], trim=trim)
    return {"ok": True, "err": "", "mat": mat, "notes": notes, "checks": checks, "gap": None if gap is None else round(gap, 3), "ratio": round(ratio, 3),
            "inside": None if inside is None else round(inside, 3), "dims": [round(bb.size.X, 1), round(bb.size.Y, 1), round(bb.size.Z, 1)],
            "vol": round(bv, 1), "faces": len(asm.faces()), "solids": len(body.solids()), "s": round(time.time() - t0, 2), "files": files}


def main():
    OUT = sys.stdout
    sys.stdout = sys.stderr                                      # anything the program or a library prints goes to the log, not the protocol
    import build123d as B

    def reply(d):
        OUT.write(json.dumps(d) + "\n"); OUT.flush()
    reply({"ready": True, "build123d": getattr(B, "__version__", "?")})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            job = json.loads(line)
        except ValueError:
            continue
        if job.get("quit"):
            break
        t0 = time.time()
        try:
            res = run_job(job, B)
        except Exception as e:
            tb = traceback.format_exc()
            ln = ""
            for row in reversed(tb.splitlines()):                 # the line of the program that failed, if any
                if '"<qwen>", line' in row:
                    try:
                        ln = int(row.split("line", 1)[1].split(",")[0])
                    except ValueError:
                        pass
                    break
            msg = f"{type(e).__name__}: {e}"
            if ln:
                src = job.get("code", "").splitlines()
                if 0 < ln <= len(src):
                    msg += f" (line {ln}: {src[ln - 1].strip()[:120]})"
            res = {"ok": False, "err": msg[:700], "s": round(time.time() - t0, 2)}
        reply(res)


if __name__ == "__main__":
    main()
