"""CAD helper that runs in .venv-cad (scipy, trimesh, cadquery). Two jobs:

  select  score every CAD candidate of an item against its 3D mesh and pick the best one.
          The score is volumetric IoU (shared volume / combined volume, 1.0 = same solid) on a voxel grid, after the
          candidate has been turned to match the mesh: the 24 axis-aligned turns and the principal-axis fits are tried,
          the closest few are fine-tuned by ICP, and the best overlap counts. Chamfer distance and silhouette overlap
          from the three axis views are recorded too. A candidate that is empty or will not load is thrown out.
          This replaces "smallest chamfer distance over 24 turns", which liked thin shells and plain boxes too much.
  render  fixed gray views of a mesh and of its CAD solid (turned onto the mesh the same way the score does), from the
          same two cameras, for the design review. Renders of the real geometry, never a redrawn picture.
  exec    run CadQuery programs (StepCAD output), each in its own process with a time limit, and write STL + STEP.

    python cad_select.py select --jobs jobs.json --out DIR
        jobs: [{"id": 1, "ref": "mesh.stl", "cands": {"reasoner": "a.stl", "stepcad": "b.stl"}}]
        writes DIR/<id>/select.json {"pick", "iou": {..}, "cd": {..}, "sil": {..}, "bad": {..}}
    python cad_select.py render --jobs jobs.json
        jobs: [{"id": 1, "ref": "mesh.stl", "cad": "best.stl" or null, "out": "DIR/1"}]
        writes DIR/1/mesh_0.png mesh_1.png (cad_0.png cad_1.png) and render.json
    python cad_select.py exec --jobs jobs.json --timeout 60
        jobs: [{"id": 1, "py": "1.py", "meta": "1.json", "stem": "DIR/1/stepcad"}]
        writes <stem>.py .stl .step and <stem>.json {"ok", "err"}
"""
import argparse, itertools, json, os, subprocess, sys, time

N_GRID = 48            # voxels across the longest side
N_PTS = 3000           # surface samples for alignment


# ---------------- mesh loading and repair ----------------
def repair(m, keep=0.05):
    """Weld across UV seams, drop broken and duplicate faces, drop small floating pieces (under `keep` of the biggest
    piece's box diagonal), fix winding. Every step is optional: a step that fails is skipped."""
    import numpy as np
    for f in (lambda: m.merge_vertices(merge_tex=True, merge_norm=True),
              lambda: m.update_faces(m.nondegenerate_faces()),
              lambda: m.update_faces(m.unique_faces()),
              lambda: m.remove_unreferenced_vertices()):
        try:
            f()
        except Exception:
            pass
    try:
        parts = m.split(only_watertight=False)
        if 1 < len(parts) <= 2000:
            diag = [float(np.linalg.norm(p.extents)) for p in parts]
            big = max(diag)
            kept = [p for p, d in zip(parts, diag) if d >= keep * big]
            if kept and len(kept) < len(parts):
                import trimesh
                m = trimesh.util.concatenate(kept)
    except Exception:
        pass
    try:
        m.fix_normals()
    except Exception:
        pass
    return m


def load(path, fix=True):
    import trimesh
    m = trimesh.load(path, force="mesh")
    if m.is_empty or len(m.faces) < 4:
        raise ValueError("empty mesh")
    if fix:
        m = repair(m)
    m.apply_translation(-(m.bounds[0] + m.bounds[1]) / 2)
    e = float(max(m.extents))
    if not e > 0:
        raise ValueError("flat mesh")
    m.apply_scale(1.0 / e)
    return m


# ---------------- occupancy ----------------
def solid(m, n=N_GRID):
    """Filled voxel grid of a mesh that sits in the unit box. The fill keeps a voxel that has surface on both sides
    along all three axes, so open scans and small leaks still fill while through holes and cup insides stay empty."""
    vg = m.voxelized(1.0 / n)
    try:
        vg = vg.fill(method="orthographic")
    except Exception:
        try:
            vg = vg.fill()
        except Exception:
            pass
    return vg


def lattice(n=N_GRID, half=0.56):
    import numpy as np
    a = (np.arange(n + 6) + 0.5) / (n + 6) * 2 * half - half
    return np.stack(np.meshgrid(a, a, a, indexing="ij"), -1).reshape(-1, 3), n + 6


def occ(vg, pts, mat=None):
    """Which points fall in filled voxels (points outside the grid count as empty). mat: another fill of the same grid."""
    import numpy as np
    idx = vg.points_to_indices(pts)
    shape = np.array(vg.shape)
    inside = np.all((idx >= 0) & (idx < shape), axis=1)
    o = np.zeros(len(pts), bool)
    mat = np.asarray(vg.matrix) if mat is None else mat
    ii = idx[inside]
    o[inside] = mat[ii[:, 0], ii[:, 1], ii[:, 2]]
    return o


def outer(vg):
    """The voxel grid with cavities and holes closed: a voxel also counts when it has material on both sides along
    two of the three axes. A cup becomes a solid cup. Used for the 'form' overlap, so a solid CAD of a hollow
    thin-walled mesh (or the other way round) is not scored as a miss."""
    import numpy as np
    m = np.asarray(vg.matrix); cnt = np.zeros(m.shape, np.int8)
    for ax in range(3):
        f = np.logical_or.accumulate(m, axis=ax)
        b = np.flip(np.logical_or.accumulate(np.flip(m, axis=ax), axis=ax), axis=ax)
        cnt += (f & b)
    return m | (cnt >= 2)


def iou(a, b):
    u = float((a | b).sum())
    return float((a & b).sum()) / u if u else 0.0


def silhouette(a, b, g):
    """Mean overlap of the three axis silhouettes."""
    A = a.reshape(g, g, g); B = b.reshape(g, g, g)
    return sum(iou(A.any(axis=k).ravel(), B.any(axis=k).ravel()) for k in range(3)) / 3.0


# ---------------- alignment ----------------
def _turns():
    import numpy as np
    out = [np.eye(3)]
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            r = np.zeros((3, 3))
            for i, (p, s) in enumerate(zip(perm, signs)):
                r[i, p] = s
            if round(np.linalg.det(r)) == 1 and not np.allclose(r, np.eye(3)):
                out.append(r)
    return out                                           # identity first, then the other 23 axis turns


def _pca(p):
    import numpy as np
    w, v = np.linalg.eigh(np.cov((p - p.mean(0)).T))
    v = v[:, ::-1]
    if np.linalg.det(v) < 0:
        v[:, 2] *= -1
    return v


def _fit(q):
    """Affine (as scale, shift) that puts points back in the unit box after a turn."""
    lo = q.min(0); hi = q.max(0)
    s = 1.0 / (float((hi - lo).max()) or 1.0)
    return s, -(lo + hi) / 2 * s


def _chamfer(tree_g, g, q):
    import numpy as np
    from scipy.spatial import cKDTree
    d1, _ = tree_g.query(q, k=1); d2, _ = cKDTree(q).query(g, k=1)
    return float(np.mean(d1 ** 2) + np.mean(d2 ** 2))


def align(g, p, refine=3):
    """Candidate 4x4 transforms taking candidate points p onto mesh points g, best chamfer first: [(chamfer, M)].
    The closest few come both as found and after ICP; the untouched frame is always included."""
    import numpy as np, trimesh
    from scipy.spatial import cKDTree
    tree = cKDTree(g)
    rots = list(_turns())
    try:
        vg, vp = _pca(g), _pca(p)
        for sx, sy in itertools.product((1, -1), repeat=2):
            rots.append(vg @ np.diag([sx, sy, sx * sy]) @ vp.T)
    except Exception:
        pass
    tried = []
    for k, r in enumerate(rots):
        q = p @ r.T
        s, t = _fit(q)
        m = np.eye(4); m[:3, :3] = r * s; m[:3, 3] = t
        tried.append((_chamfer(tree, g, q * s + t), k, m))
    ident = tried[0]
    tried.sort(key=lambda x: x[0])
    out = []
    for cd, k, m in tried[:refine]:
        try:
            q = trimesh.transform_points(p, m)
            m2, _, _ = trimesh.registration.icp(q[:1500], g, max_iterations=25, scale=True, reflection=False)
            det_s = abs(float(np.linalg.det(m2[:3, :3]))) ** (1.0 / 3.0)
            if not (0.85 <= det_s <= 1.15):
                m2, _, _ = trimesh.registration.icp(q[:1500], g, max_iterations=25, scale=False, reflection=False)
            mm = m2 @ m
            cd2 = _chamfer(tree, g, trimesh.transform_points(p, mm))
            out.append((cd2, mm))
        except Exception:
            pass
        out.append((cd, m))
    if all(x[1] != 0 for x in tried[:refine]):
        out.append((ident[0], ident[2]))
    out.sort(key=lambda x: x[0])
    return out


def score(ref_path, cand_path, cache=None, keep=False):
    """{"iou", "strict", "form", "cd", "sil"} of one candidate against the mesh, or {"bad": why}. iou = max(strict, form).
    keep=True also returns "M" (the 4x4 that puts the normalised candidate on the normalised mesh) and "pm" (that mesh)."""
    import numpy as np, trimesh
    cache = cache if cache is not None else {}
    if "g" not in cache:
        gm = cache.get("gm") if cache.get("gm") is not None else load(ref_path)
        cache["gm"] = gm
        L, gdim = lattice()
        cache.update(g=trimesh.sample.sample_surface(gm, N_PTS, seed=1)[0], L=L, gdim=gdim)
        vgm = solid(gm)
        cache["occ"] = occ(vgm, L); cache["occ_o"] = occ(vgm, L, outer(vgm))
    try:
        pm = load(cand_path, fix=False)
    except Exception as e:
        return {"bad": f"load: {e}"[:120]}
    L = cache["L"]
    vp = solid(pm)
    if int(np.asarray(vp.matrix).sum()) < 8:
        return {"bad": "empty solid"}
    p = trimesh.sample.sample_surface(pm, N_PTS, seed=2)[0]
    best = None; vpo = outer(vp)
    for cd, m in align(cache["g"], p):
        try:
            inv_m = np.linalg.inv(m)
        except np.linalg.LinAlgError:
            continue
        q = trimesh.transform_points(L, inv_m)
        o = occ(vp, q)
        strict = iou(cache["occ"], o); form = iou(cache["occ_o"], occ(vp, q, vpo))
        v = max(strict, form)                              # the overlap that counts: the better of exact volume and outer form
        if best is None or v > best["iou"]:
            best = {"iou": v, "strict": strict, "form": form, "cd": cd, "sil": silhouette(cache["occ"], o, cache["gdim"]), "M": m}
    if best is None:
        return {"bad": "singular alignment"}
    res = {k: round(v, 6) for k, v in best.items() if k != "M"}
    if keep:
        res["M"] = best["M"]; res["pm"] = pm
    return res


def pick(scores):
    """Label with the best overlap. Ties inside 0.01 go to the smaller chamfer distance."""
    ok = {k: v for k, v in scores.items() if "iou" in v}
    if not ok:
        return None
    top = max(v["iou"] for v in ok.values())
    near = [k for k, v in ok.items() if v["iou"] >= top - 0.01]
    return min(near, key=lambda k: ok[k]["cd"])


def cmd_select(a):
    jobs = json.load(open(a.jobs))
    t0 = time.time(); n = 0
    for j in jobs:
        d = os.path.join(a.out, str(j["id"])); os.makedirs(d, exist_ok=True)
        res = {"pick": None, "iou": {}, "cd": {}, "sil": {}, "bad": {}}
        try:
            cache = {}; sc = {}
            for label, path in (j.get("cands") or {}).items():
                if not os.path.exists(path):
                    continue
                try:
                    sc[label] = score(j["ref"], path, cache)
                except Exception as e:
                    sc[label] = {"bad": f"{type(e).__name__}: {e}"[:120]}
            for label, v in sc.items():
                if "bad" in v:
                    res["bad"][label] = v["bad"]
                else:
                    res["iou"][label] = v["iou"]; res["cd"][label] = v["cd"]; res["sil"][label] = v["sil"]
            res["pick"] = pick(sc)
        except Exception as e:
            res["err"] = f"{type(e).__name__}: {e}"[:200]
        json.dump(res, open(os.path.join(d, "select.json"), "w")); n += 1
        print(f"[select] {j['id']}: pick {res['pick']} iou {res['iou']}" + (f" bad {res['bad']}" if res["bad"] else "")
              + (f" err {res['err']}" if res.get("err") else ""), flush=True)
    print(f"[select] {n} items in {time.time() - t0:.0f}s", flush=True)


# ---------------- renders for the design review ----------------
VIEWS = [((1.0, -1.0, 0.75), "front"), ((-1.0, 1.0, 0.75), "back")]


def _prep_pv(tm):
    import numpy as np, pyvista as pv
    faces = np.hstack([np.full((len(tm.faces), 1), 3), tm.faces]).astype(np.int64).ravel()
    m = pv.PolyData(np.asarray(tm.vertices, float), faces)
    if m.n_cells > 120000:
        m = m.decimate(1 - 120000 / m.n_cells)
    return m.rotate_x(90, inplace=False)


def _shots(tm, out_dir, prefix, cad, pl=None, size=(512, 384)):
    """Render all fixed VIEWS of a trimesh using a reusable Plotter context (avoids rebuilding VTK/OpenGL 96x)."""
    import pyvista as pv
    m = _prep_pv(tm)
    own = pl is None
    if own:
        pl = pv.Plotter(off_screen=True, window_size=size)
    else:
        pl.clear_actors()
    pl.set_background("white")
    if cad:
        pl.add_mesh(m, color=(0.55, 0.66, 0.78), smooth_shading=False, ambient=0.3, diffuse=0.7, specular=0.05)
        e = m.extract_feature_edges(feature_angle=35, boundary_edges=True, non_manifold_edges=False, manifold_edges=False)
        if e.n_cells:
            pl.add_mesh(e, color="black", line_width=1.2)
    else:
        pl.add_mesh(m, color=(0.72, 0.72, 0.70), smooth_shading=True, ambient=0.25, diffuse=0.75, specular=0.1)
    d = 3.0
    pl.enable_parallel_projection()
    for k, (cam, _) in enumerate(VIEWS):
        pl.camera_position = [tuple(d * c for c in cam), (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)]
        pl.camera.parallel_scale = 0.74
        pl.reset_camera_clipping_range()
        pl.render()
        pl.screenshot(os.path.join(out_dir, f"{prefix}_{k}.png"))
    if own:
        pl.close()


def cmd_render(a):
    import pyvista as pv
    with open(a.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    t0 = time.time(); n = 0
    pl = pv.Plotter(off_screen=True, window_size=(512, 384))
    try:
        for j in jobs:
            d = j["out"]; os.makedirs(d, exist_ok=True)
            res = {"id": j["id"], "ok": False, "cad": False}
            try:
                gm = load(j["ref"])
                cache = {"gm": gm}
                _shots(gm, d, "mesh", False, pl=pl)
                res["ok"] = True
                if j.get("cad") and os.path.exists(j["cad"]):
                    sc = score(j["ref"], j["cad"], cache, keep=True)
                    if "M" in sc:
                        pm = sc["pm"]; pm.apply_transform(sc["M"])
                        _shots(pm, d, "cad", True, pl=pl)
                        res.update(cad=True, iou=sc["iou"], sil=sc["sil"])
                    else:
                        res["cad_err"] = sc.get("bad")
            except Exception as e:
                res["err"] = f"{type(e).__name__}: {e}"[:200]
            with open(os.path.join(d, "render.json"), "w", encoding="utf-8") as f:
                json.dump(res, f)
            n += 1
            print(f"[render] {j['id']}: {'ok' if res['ok'] else res.get('err')}" + (f" iou {res['iou']}" if "iou" in res else ""), flush=True)
    finally:
        try:
            pl.close()
        except Exception:
            pass
    print(f"[render] {n} items in {time.time() - t0:.0f}s", flush=True)


# ---------------- running programs ----------------
RUNNER = r'''
import ast, json, math, os, sys, tempfile
src, stem, meta = sys.argv[1], sys.argv[2], sys.argv[3]
with open(src, encoding="utf-8") as f:
    code = f.read()
tree = ast.parse(code, src)
ALLOWED_IMPORTS = {"cadquery", "math"}
FORBIDDEN_ATTRS = {"exporters", "system", "popen", "remove", "unlink", "rmdir"}
for node in ast.walk(tree):
    if isinstance(node, ast.Import):
        for a in node.names:
            if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                raise SystemExit(f"blocked import: {a.name}")
    elif isinstance(node, ast.ImportFrom):
        if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS:
            raise SystemExit(f"blocked import: {node.module}")
    elif isinstance(node, ast.Attribute):
        if (node.attr.startswith("__") and node.attr.endswith("__")) or node.attr in FORBIDDEN_ATTRS:
            raise SystemExit(f"blocked attribute: {node.attr}")
import cadquery as cq
def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"blocked import: {name}")
    return __import__(name, globals, locals, fromlist, level)
SAFE_BUILTINS = {k: __builtins__[k] if isinstance(__builtins__, dict) else getattr(__builtins__, k)
                 for k in ("abs", "all", "any", "bool", "dict", "divmod", "enumerate", "filter", "float",
                           "int", "isinstance", "len", "list", "map", "max", "min", "pow", "range",
                           "round", "set", "sorted", "str", "sum", "tuple", "zip", "True", "False", "None")
                 if (k in __builtins__ if isinstance(__builtins__, dict) else hasattr(__builtins__, k))}
SAFE_BUILTINS["__import__"] = _safe_import
ns = {"__builtins__": SAFE_BUILTINS, "cq": cq, "cadquery": cq, "math": math}
with tempfile.TemporaryDirectory() as tmpd:
    old_cwd = os.getcwd()
    try:
        os.chdir(tmpd)
        exec(compile(tree, src, "exec"), ns)
    finally:
        os.chdir(old_cwd)
obj = None
for k in ("final_result", "result", "r", "solid", "part"):
    if k in ns and ns[k] is not None:
        obj = ns[k]; break
if obj is None:
    raise SystemExit("no result in the program")
shape = obj.val() if hasattr(obj, "val") else obj
if hasattr(obj, "vals") and len(obj.vals()) > 1:
    shape = cq.Compound.makeCompound([v for v in obj.vals() if hasattr(v, "wrapped")])
if not shape.Faces() or not (abs(shape.Volume()) > 1e-9):
    raise SystemExit("not a valid solid")
try:
    fr = json.load(open(meta, encoding="utf-8")) if meta and meta != "-" else {}
    if fr.get("scale"):
        shape = shape.scale(float(fr["scale"])).translate(cq.Vector(*[float(x) for x in fr["centre"]]))
except Exception:
    pass
cq.exporters.export(cq.Workplane("XY").newObject([shape]), stem + ".stl", tolerance=0.001, angularTolerance=0.1)
cq.exporters.export(cq.Workplane("XY").newObject([shape]), stem + ".step")
'''


def cmd_exec(a):
    from concurrent.futures import ThreadPoolExecutor
    with open(a.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    runner = os.path.join(os.path.dirname(os.path.abspath(a.jobs)), f"_runner_{os.getpid()}.py")
    with open(runner, "w", encoding="utf-8") as f:
        f.write(RUNNER)

    def _one(j):
        stem = j["stem"]; os.makedirs(os.path.dirname(stem), exist_ok=True)
        res = {"id": j["id"], "ok": False}
        try:
            with open(j["py"], encoding="utf-8") as f:
                code = f.read()
            with open(stem + ".py", "w", encoding="utf-8") as f:
                f.write(code)
            p = subprocess.run([sys.executable, runner, stem + ".py", stem, j.get("meta") or "-"],
                               capture_output=True, text=True, timeout=a.timeout)
            if p.returncode == 0 and os.path.exists(stem + ".stl") and os.path.getsize(stem + ".stl") > 200:
                res["ok"] = True
            else:
                res["err"] = ((p.stderr or p.stdout or "failed").strip().splitlines() or ["failed"])[-1][:200]
        except subprocess.TimeoutExpired:
            res["err"] = f"timed out after {a.timeout:.0f}s"
        except Exception as e:
            res["err"] = f"{type(e).__name__}: {e}"[:200]
        with open(stem + ".json", "w", encoding="utf-8") as f:
            json.dump(res, f)
        print(f"[exec] {j['id']}: {'ok' if res['ok'] else res.get('err')}", flush=True)
        return res["ok"]

    try:
        workers = min(4, max(1, len(jobs)))
        with ThreadPoolExecutor(max_workers=workers) as ex:
            ok = sum(1 for r in ex.map(_one, jobs) if r)
    finally:
        try:
            os.remove(runner)
        except OSError:
            pass
    print(f"[exec] {ok}/{len(jobs)} programs gave a valid solid", flush=True)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("select"); s.add_argument("--jobs", required=True); s.add_argument("--out", required=True)
    r = sub.add_parser("render"); r.add_argument("--jobs", required=True)
    e = sub.add_parser("exec"); e.add_argument("--jobs", required=True); e.add_argument("--timeout", type=float, default=60)
    a = ap.parse_args()
    {"select": cmd_select, "render": cmd_render, "exec": cmd_exec}[a.cmd](a)


if __name__ == "__main__":
    main()
