"""Map upper-left image coordinates onto support planes and check Unity readback."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def finite(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"Expected a finite number, got {value!r}")
    return value


def keyed(rows):
    result = {}
    for item in rows:
        name = item["id"]
        if not isinstance(name, str) or not name.strip() or "/" in name or "\\" in name or name in result:
            raise ValueError(f"Missing, duplicate or unsuitable placement ID: {name!r}")
        result[name] = item
    if not result:
        raise ValueError("No placements to check")
    return result


def solve(plan):
    """Return a new layout. Span denotes the vertical extent on the plane through the origin."""
    w, h = finite(plan["width"]), finite(plan["height"])
    span, pitch = finite(plan["span"]), finite(plan["pitch"])
    yaw, fov = finite(plan.get("yaw", 0)), finite(plan.get("fov", 45))
    perspective = plan.get("perspective", False)
    if not isinstance(perspective, bool) or not 0 < pitch < 90 or not 1 < fov < 160:
        raise ValueError("Check projection, downward pitch (0..90) and vertical FOV (1..160)")
    if min(w, h, span) <= 0 or not all(isinstance(v, int) for v in (w, h)):
        raise ValueError("Use positive integer width and height and positive span")
    p, a = map(math.radians, (pitch, yaw))
    s, c = math.sin(p), math.cos(p)
    ca, sa = math.cos(a), math.sin(a)
    distance = span / (2 * math.tan(math.radians(fov / 2))) if perspective else span * 2.5
    layout = dict(plan, items=[], distance=distance, yaw=yaw, fov=fov, perspective=perspective)
    for name, item in keyed(plan["items"]).items():
        u = (finite(item["x"]) - w / 2) * span / h
        v = (h / 2 - finite(item["y"])) * span / h
        e = finite(item.get("elevation", 0))
        # In the camera's vertical section, solve the ray at altitude e.
        if perspective:
            down = s - c * v / distance
            if down <= 1e-6:
                raise ValueError(f"{name}: ray at or above the horizon")
            depth = (distance * s - e) / down
            u, v = u * depth / distance, v * depth / distance
        else:
            depth = distance + (c * v - e) / s
        if depth <= 0.03:
            raise ValueError(f"{name}: support behind camera or inside near clip")
        along = v * s + (depth - distance) * c
        x, z = ca * u + sa * along, ca * along - sa * u
        size = item.get("size")
        if size is not None and any(finite(size[k]) <= 0 for k in "xyz"):
            raise ValueError(f"{name}: non-positive dimensions")
        angle = finite(item.get("yaw", 0))
        layout["items"].append(dict(item, position=dict(x=x, y=e, z=z), yaw=angle))
    return layout


def set_blender_camera(scene, cam, layout):
    """Configure a Blender camera object for the solved layout. No file IO."""
    w, h = layout["width"], layout["height"]
    settings = scene.render
    settings.resolution_x, settings.resolution_y, settings.resolution_percentage = w, h, 100
    settings.pixel_aspect_x = settings.pixel_aspect_y = 1
    data = cam.data
    data.type = "PERSP" if layout["perspective"] else "ORTHO"
    data.sensor_fit = "VERTICAL"
    data.ortho_scale = layout["span"]
    data.lens = data.sensor_height / (2 * math.tan(math.radians(layout["fov"]) * .5))
    data.shift_x = data.shift_y = 0
    data.clip_start, data.clip_end = .03, max(100, layout["distance"] * 10)
    cam.rotation_mode = "XYZ"
    cam.rotation_euler = (math.radians(90 - layout["pitch"]), 0, -math.radians(layout["yaw"]))
    cam.location = cam.rotation_euler.to_matrix().col[2] * layout["distance"]
    scene.camera = cam


def check(layout, report, tolerance, max_px):
    for k in ("width", "height"):
        if layout[k] != report[k]:
            raise ValueError(f"Review {k} differs")
    if layout.get("sha256") and report.get("sourceHash", "").lower() != layout["sha256"].lower():
        raise ValueError("Review uses a different source")
    expected, actual = keyed(layout["items"]), keyed(report["items"])
    if expected.keys() != actual.keys():
        raise ValueError(f"Placement mismatch: {sorted(expected.keys() ^ actual.keys())}")
    errors = {}
    for name, item in expected.items():
        px = finite(actual[name]["anchorErrorPx"])
        if not 0 <= px <= max_px:
            raise ValueError(f"{name}: camera reprojection drifted {px:g} px")
        pt = actual[name]["position"]
        errors[name] = math.dist([finite(pt[k]) for k in "xyz"], [item["position"][k] for k in "xyz"])
    worst = max(errors, key=errors.get)
    if errors[worst] > tolerance:
        raise ValueError(f"{worst}: base moved {errors[worst]:.6g} world units")
    print(f"PLACEMENTS_OK count={len(errors)} max_world_delta={errors[worst]:.8g}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--report", type=Path, help="Compare IDs and base positions to Unity report.json")
    parser.add_argument("--out", type=Path, help="New solved layout for the portable Unity bridge")
    parser.add_argument("--tolerance", type=float, default=.001, help="Maximum world-space base drift")
    parser.add_argument("--max-px", type=float, default=.1, help="Maximum reported camera reprojection drift")
    args = parser.parse_args()
    if finite(args.tolerance) < 0 or finite(args.max_px) < 0:
        raise ValueError("Negative tolerance")
    plan = json.loads(args.plan.read_text("utf-8-sig"))
    if plan.get("image"):
        image = args.plan.parent / plan["image"]
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        if plan.get("sha256") and digest != plan["sha256"].lower():
            raise ValueError("Source image hash changed")
        plan["sha256"] = digest
    layout = solve(plan)
    if args.report:
        check(layout, json.loads(args.report.read_text("utf-8-sig")), args.tolerance, args.max_px)
    text = json.dumps(layout, ensure_ascii=False, indent=2, allow_nan=False)
    if args.out:
        with args.out.open("x", encoding="utf-8") as out:
            out.write(text + "\n")
    elif not args.report:
        print(text)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError) as exc:
        raise SystemExit(f"Layout error: {exc}") from exc
