"""Blender batch audit of one static .blend, .glb or .fbx. Never saves the model."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import runpy
import struct
import sys

import bpy
import numpy as np


def parse():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--one-atlas", type=int, metavar="SIZE")
    p.add_argument("--packed", action="store_true")
    p.add_argument("--max-triangles", type=int)
    p.add_argument("--tile", nargs=4, type=float, metavar=("X", "Y", "W", "H"))
    p.add_argument("--max-stretch", type=float)
    p.add_argument("--density", type=float)
    p.add_argument("--tolerance", type=float, default=.05)
    p.add_argument("--views", action="store_true")
    p.add_argument("--ppu", type=float)
    p.add_argument("--samples", type=int, default=8)
    p.add_argument("--probe", action="append", nargs=5, default=[],
                   metavar=("VIEW", "U_MIN", "V_MIN", "U_MAX", "V_MAX"))
    a = p.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    a.input = a.input.resolve(strict=True)
    if a.input.suffix.lower() not in (".blend", ".glb", ".fbx"):
        p.error("Input must be a .blend, .glb or .fbx")
    for key in ("one_atlas", "max_triangles", "density", "max_stretch", "ppu", "samples"):
        n = getattr(a, key)
        if n is not None and (not math.isfinite(n) or n <= 0):
            p.error(key + " must be positive")
    if a.tile:
        x, y, w, h = a.tile
        if not a.one_atlas or not (0 <= x < x+w <= a.one_atlas and 0 <= y < y+h <= a.one_atlas):
            p.error("Tile must lie inside --one-atlas SIZE")
    if not a.tile and (a.max_stretch is not None or a.density is not None):
        p.error("Stretch and density checks require a material tile")
    if not 0 <= a.tolerance < 1 or (a.max_stretch is not None and a.max_stretch < 1):
        p.error("Use a tolerance in [0,1) and a stretch threshold >= 1")
    a.out = a.out.resolve()
    if a.out.exists() and any(a.out.iterdir()):
        p.error("Choose a fresh output directory so an older review cannot be mistaken for this one")
    a.out.mkdir(parents=True, exist_ok=True)
    return a


def load_asset(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    ext = path.suffix.lower()
    if ext == ".blend":
        status = bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    elif ext == ".glb":
        status = bpy.ops.import_scene.gltf(filepath=str(path))
    else:
        status = bpy.ops.import_scene.fbx(filepath=str(path), use_image_search=False)
    if 'FINISHED' not in status:
        raise RuntimeError("Asset failed to load")
    bpy.context.view_layer.update()


def inspect_glb(path):
    with path.open("rb") as f:
        magic, ver, size, length, kind = struct.unpack("<4sIII4s", f.read(20))
        if (magic, ver, kind) != (b"glTF", 2, b"JSON") or size != path.stat().st_size or length > size-20:
            raise ValueError("Invalid GLB header")
        doc = json.loads(f.read(length))
    ps = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
    return dict(primitives=len(ps), materials=len(doc.get("materials", [])),
                images=len(doc.get("images", [])), textures=len(doc.get("textures", [])),
                embedded=all("bufferView" in im for im in doc.get("images", [])),
                uv_sets=[sorted(k for k in p["attributes"] if k.startswith("TEXCOORD_")) for p in ps],
                position_entries=sum(doc["accessors"][p["attributes"]["POSITION"]]["count"] for p in ps),
                required_extensions=doc.get("extensionsRequired", []))


def material_images(mat):
    # Count one image datablock once, even when two samplers read it.
    if not mat.use_nodes or not mat.node_tree:
        return set()
    pending = [n for n in mat.node_tree.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output]
    found, seen = set(), set()
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        if node.type == 'TEX_IMAGE' and node.image:
            found.add(node.image)
        if node.type == 'GROUP' and node.node_tree:
            pending.extend(n for n in node.node_tree.nodes if n.type == 'GROUP_OUTPUT')
        pending.extend(link.from_node for pin in node.inputs for link in pin.links)
    return found


def image_info(im):
    file = Path(bpy.path.abspath(im.filepath, library=im.library)) if im.filepath else None
    packed = im.packed_file
    disk = bool(file and file.is_file())
    match = bool(packed.data == file.read_bytes()) if packed and disk else None
    return dict(name=im.name, size=list(im.size), path=str(file) if file else None,
                packed=bool(packed), disk=disk, packed_matches_disk=match,
                sha256=hashlib.sha256(packed.data if packed else file.read_bytes()).hexdigest()
                if packed or disk else None)


def tile_sample(args, row, points, texels, samples, errors):
    # Pixel coordinates have an upper-left origin. Compare physical lengths along
    # both principal axes. Rotation, reflection and vertex order do not change them.
    x, y, w, h = args.tile
    uv = np.asarray([(u*args.one_atlas, (1-v)*args.one_atlas) for u, v in texels])
    within = np.all((uv >= [x-.001, y-.001]) & (uv <= [x+w+.001, y+h+.001]), axis=1)
    if not within.any():
        return
    if not within.all():
        errors.add("A triangle crosses the requested tile on " + row[0])
        return
    e, f = np.array(points[1:]) - points[0]
    length = np.linalg.norm(e)
    height = np.linalg.norm(np.cross(e, f))/length if length else 0.
    if not height:
        errors.add("Degenerate world triangle in tile on " + row[0])
        return
    basis = np.array([[length, e.dot(f)/length], [0., height]])
    jac = (uv[1:] - uv[0]).T @ np.linalg.inv(basis)
    major, minor = np.linalg.svd(jac, compute_uv=False)
    if minor < 1e-9:
        errors.add("Collapsed UV in tile on " + row[0])
        return
    samples.append((row[0], row[1], float(minor), float(major), float(major/minor)))


def inspect_scene(a):
    load_asset(a.input)
    graph = bpy.context.evaluated_depsgraph_get()
    objects = [o for o in bpy.context.view_layer.objects if o.type == 'MESH' and not o.hide_render]
    if not objects:
        raise ValueError("No mesh objects visible for rendering in current view layer")
    errors, notes, materials = set(), set(), set()
    parts, samples, coords, hit_faces, labels = [], [], [], [], []
    if any(o.is_instance for o in graph.object_instances):
        notes.add("Instanced collections or generated instances may be missing from counts. Audit a realized copy.")
    for obj in sorted(objects, key=lambda o: o.name):
        ev = obj.evaluated_get(graph)
        me = ev.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
        try:
            offset = len(coords)
            pts = [tuple(ev.matrix_world @ v.co) for v in me.vertices]
            coords.extend(pts)
            me.calc_loop_triangles()
            layers = [u.name for u in me.uv_layers]
            uv = [tuple(l.uv) for l in me.uv_layers[0].data] if layers else []
            outside = sum(any(t < -1e-6 or t > 1.000001 or not math.isfinite(t) for t in pair) for pair in uv)
            if a.one_atlas and (len(layers) != 1 or outside):
                errors.add("Expected one UV set within [0,1] on " + obj.name)
            used = {p.material_index for p in me.polygons}
            for i in used:
                mat = ev.material_slots[i].material if i < len(ev.material_slots) else None
                if mat:
                    materials.add(mat.original)
                elif a.one_atlas:
                    errors.add("Missing material on " + obj.name)
            keys = [tuple(sorted(p.vertices)) for p in me.polygons]
            row = dict(object=obj.name, vertices=len(pts), triangles=len(me.loop_triangles),
                       uv_sets=layers, corners_outside=outside, material_slots=len(ev.material_slots),
                       unused_vertices=len(pts)-len({l.vertex_index for l in me.loops}),
                       repeated_index_faces=len(keys)-len(set(keys)),
                       zero_area=sum(t.area <= 0 for t in me.loop_triangles))
            if any(row[k] for k in ("unused_vertices", "repeated_index_faces", "zero_area")):
                notes.add("Inspect unused vertices, duplicate indices or zero-area triangles on " + obj.name)
            if obj.modifiers:
                notes.add("Evaluated with viewport modifier settings on " + obj.name)
            parts.append(row)
            if a.probe or (a.tile and len(layers) == 1 and not outside):
                for tri in me.loop_triangles:
                    ident = (obj.name, tri.polygon_index)
                    if a.probe:
                        hit_faces.append(tuple(offset+i for i in tri.vertices))
                        labels.append(ident)
                    if a.tile and len(layers) == 1 and not outside:
                        tile_sample(a, ident, [pts[i] for i in tri.vertices], [uv[i] for i in tri.loops],
                                    samples, errors)
        finally:
            ev.to_mesh_clear()
    if not coords or not np.isfinite(coords).all():
        raise ValueError("Empty mesh or non-finite coordinates")
    lo, hi = np.min(coords, axis=0), np.max(coords, axis=0)
    textures = set().union(*(material_images(m) for m in materials))
    images = [image_info(im) for im in sorted(textures, key=lambda i: i.name)]
    count = sum(p["triangles"] for p in parts)
    data = dict(input=str(a.input), blender=bpy.app.version_string, triangles=count, parts=parts,
                mesh_objects=len(parts), source_unique_vertices=sum(len(m.vertices) for m in {o.data for o in objects}),
                evaluated_vertices=sum(p["vertices"] for p in parts),
                bounds=[lo.tolist(), hi.tolist()], dimensions=(hi-lo).tolist(),
                materials=sorted(m.name for m in materials), images=images)
    if a.max_triangles and count > a.max_triangles:
        errors.add(f"Triangle budget exceeded: {count} > {a.max_triangles}")
    if a.one_atlas and (len(materials) != 1 or len(images) != 1 or images[0]["size"] != [a.one_atlas]*2):
        errors.add("Expected one material and one image of the specified square size")
    if a.packed and (not images or not all(im["packed"] for im in images)):
        errors.add("Embedded images required")
    for im in images:
        if not (im["packed"] or im["disk"]) or not all(im["size"]):
            errors.add("Missing image data: " + im["name"])
        if im["packed_matches_disk"] is False:
            notes.add("Packed and external image bytes differ: " + im["name"])
    if a.input.suffix.lower() == ".glb":
        g = data["glb"] = inspect_glb(a.input)
        if a.one_atlas and (g["images"] != 1 or g["materials"] != 1 or
                            any(sets != ["TEXCOORD_0"] for sets in g["uv_sets"])):
            errors.add("GLB raw UV set, image or material count mismatch")
        if a.packed and not g["embedded"]:
            errors.add("GLB references external images")
    if a.tile:
        if not samples:
            errors.add("No measurable triangles in tile")
        else:
            worst = max(samples, key=lambda x: x[4])
            low, high = min(x[2] for x in samples), max(x[3] for x in samples)
            data["tile"] = dict(rect=a.tile, triangles=len(samples), polygons=len({r[:2] for r in samples}),
                                min_ppu=low, max_ppu=high, max_stretch=worst[4],
                                worst_object=worst[0], worst_polygon=worst[1],
                                max_by_object={obj:max(r[4] for r in samples if r[0]==obj)
                                               for obj in sorted({r[0] for r in samples})})
            if a.max_stretch and worst[4] > a.max_stretch+1e-6:
                errors.add(f"UV stretch {worst[4]:.4f} on {worst[0]} face {worst[1]}")
            if a.density and (low < a.density*(1-a.tolerance)-1e-5 or high > a.density*(1+a.tolerance)+1e-5):
                errors.add("Material scale outside requested density range")
    if a.probe or a.views:
        ortho = runpy.run_path(str(Path(__file__).with_name("orthographic.py")))
        if a.probe:
            data["probes"] = ortho["probe"](a.probe, coords, hit_faces, labels, lo, hi)
        if a.views:
            data["views"] = ortho["render"](a, lo, hi, coords)
            if max(data["views"]["geometry_difference_px"].values()) > .01:
                errors.add("Orthographic projections of the evaluated mesh disagree")
            if max(data["views"]["extent_difference_px"].values()) > 1:
                errors.add("Half-alpha silhouettes differ by more than 1 px. Check edges, opacity and sampling.")
    data["notes"], data["errors"] = sorted(notes), sorted(errors)
    return data


if __name__ == "__main__":
    options = parse()
    report = inspect_scene(options)
    target = options.out/"audit.json"
    target.write_text(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    print("AUDIT", target, report["triangles"], report["errors"], flush=True)
    if report["errors"]:
        raise RuntimeError("Asset checks failed. See audit.json")
