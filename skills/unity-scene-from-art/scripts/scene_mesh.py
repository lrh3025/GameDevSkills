"""Blender utilities for planar modules and a read-only audit of a static map."""
import argparse
import json
import math
import sys
from collections import defaultdict
from fnmatch import fnmatchcase
from pathlib import Path

import bpy
from mathutils import Vector


def panel_uv(mesh, faces, *, origin, u, v, rect=(0, 0, 1, 1), repeat=False, layer=None):
    """Map face indices in local coordinates. u/v each span one panel or tile.

    Rect is the INNER atlas area in bottom-left UV coordinates. Only whole-image
    repeating textures may intentionally leave [0,1]. Existing colors are untouched.
    """
    if mesh.is_editmode:
        raise ValueError("Use object mode")
    p, a, b = map(Vector, (origin, u, v))
    if len(p) != 3 or len(a) != 3 or len(b) != 3 or not all(math.isfinite(f) for vec in (p,a,b) for f in vec):
        raise ValueError("Use finite 3D vectors")
    if not a.length or not b.length or abs(a.normalized().dot(b.normalized())) > 1e-5:
        raise ValueError("Use nonzero perpendicular axes along the panel")
    x0, y0, x1, y1 = rect
    if not (0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1):
        raise ValueError("Invalid inset rectangle")
    if repeat and tuple(rect) != (0, 0, 1, 1):
        raise ValueError("An atlas cell cannot be repeated with ordinary sampler wrapping")
    if mesh.uv_layers and layer is not None and mesh.uv_layers[0].name != layer:
        raise ValueError("Requested layer is not UV0")
    # Check the complete selection first. Never leave half a panel remapped on failure.
    updates = {}
    n = a.cross(b).normalized()
    for index in faces:
        if not 0 <= index < len(mesh.polygons):
            raise IndexError(index)
        face = mesh.polygons[index]
        if abs(n.dot(face.normal)) < .999:
            raise ValueError(f"Face {index} is not aligned with the panel. Split off the returns.")
        for i in face.loop_indices:
            delta = mesh.vertices[mesh.loops[i].vertex_index].co - p
            s, t = delta.dot(a) / a.length_squared, delta.dot(b) / b.length_squared
            if not repeat:
                if min(s,t) < -1e-5 or max(s,t) > 1.00001:
                    raise ValueError(f"UV would leave its atlas cell at face {index}")
                s, t = [max(0, min(1, r)) for r in (s,t)]
            updates[i] = (x0 + (x1-x0)*s, y0 + (y1-y0)*t)
    if not updates:
        raise ValueError("Empty panel")
    uv = mesh.uv_layers[0] if mesh.uv_layers else mesh.uv_layers.new(name=layer or "UVMap", do_init=False)
    for i, value in updates.items():
        uv.data[i].uv = value
    mesh.update()
    return len(updates)


def inspect(mesh):
    mesh.calc_loop_triangles()
    uv = mesh.uv_layers[0] if mesh.uv_layers else None
    info = dict(name=mesh.name, triangles=len(mesh.loop_triangles), colors=list(mesh.color_attributes.keys()),
                uvLayers=list(mesh.uv_layers.keys()), badUVTriangles=0, outsideUnitSquare=False)
    if uv is not None:
        coords = [tuple(loop.uv) for loop in uv.data]
        info["outsideUnitSquare"] = any(f < -1e-5 or f > 1.00001 for pt in coords for f in pt)
        for tri in mesh.loop_triangles:
            (x,y),(s,t),(p,q) = (coords[i] for i in tri.loops)
            area2 = (s-x)*(q-y)-(p-x)*(t-y)
            if not math.isfinite(area2) or abs(area2) < 1e-12:
                info["badUVTriangles"] += 1
    return info


def audit(scene, uv_patterns, color=None, unit=False):
    uses = defaultdict(list)
    for obj in scene.objects:
        if obj.type == 'MESH':
            uses[obj.data].append(obj.name)
    rows, errors, hits = [], [], set()
    if not uses:
        errors.append("Empty scene")
    for mesh, instances in sorted(uses.items(), key=lambda pair: pair[0].name):
        row = inspect(mesh)
        row["instances"] = sorted(instances)
        rows.append(row)
        if not row["triangles"]:
            errors.append(f"{mesh.name}: empty mesh")
        if color and color not in row["colors"]:
            errors.append(f"{mesh.name}: missing color attribute {color}")
        matches = {pat for pat in uv_patterns if fnmatchcase(mesh.name, pat)}
        hits.update(matches)
        if not matches:
            continue
        if not row["uvLayers"]:
            errors.append(f"{mesh.name}: missing UV0")
        elif row["badUVTriangles"]:
            errors.append(f"{mesh.name}: {row['badUVTriangles']} invalid or collapsed UV0 triangles")
        elif unit and row["outsideUnitSquare"]:
            errors.append(f"{mesh.name}: UV0 outside unit square")
    errors.extend(f"No mesh matched {p}" for p in sorted(set(uv_patterns)-hits))
    return dict(meshes=len(rows), instances=sum(map(len,uses.values())),
                triangles=sum(row["triangles"]*len(row["instances"]) for row in rows),
                withUV=sum(bool(row["uvLayers"]) for row in rows), errors=errors, details=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="New JSON report outside the source file")
    parser.add_argument("--require-uv", action="append", default=[], metavar="MESH_GLOB")
    parser.add_argument("--require-color", metavar="ATTRIBUTE")
    parser.add_argument("--unit", action="store_true", help="UV0 on required meshes must stay within 0..1")
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:] if "--" in sys.argv else [])
    if args.unit and not args.require_uv:
        parser.error("--unit needs at least one --require-uv")
    report = audit(bpy.context.scene, args.require_uv, args.require_color, args.unit)
    if args.out:
        with args.out.open("x", encoding="utf-8") as out:
            json.dump(report, out, ensure_ascii=False, indent=2)
    print("MESH_AUDIT", {k:v for k,v in report.items() if k not in ("details","errors")})
    if report["errors"]:
        raise ValueError(" | ".join(report["errors"][:10]))


if __name__ == "__main__":
    main()
