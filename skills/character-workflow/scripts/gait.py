"""Describe one complete two-step gait cycle in world space, without rating the pose."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from motion import get_rig


def sole_patch(bpy, scene, limb, forward, scale, lo, hi):
    if not ('sole' in limb or 'flat' in limb):
        return None
    frame = limb['flat']
    if type(frame) is not int or not lo <= frame < hi:
        raise ValueError('flat must be an included frame with that foot flat on the ground')
    scene.frame_set(frame)
    obj = scene.objects[limb['sole']]
    if obj.type != 'MESH':
        raise ValueError('Use a separate, stable-topology sole mesh')
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    pts = [ev.matrix_world @ v.co for v in ev.data.vertices]
    z = min(p.z for p in pts)
    bottom = [i for i, p in enumerate(pts) if (p.z-z)*scale < .003]
    back = min(pts[i].dot(forward) for i in bottom)
    indices = [i for i in bottom if (pts[i].dot(forward)-back)*scale < .012]
    return obj, len(pts), indices


def measure(args, cfg):
    import bpy
    from mathutils import Vector
    axes = {'X': (1, 0, 0), '-X': (-1, 0, 0), 'Y': (0, 1, 0), '-Y': (0, -1, 0)}
    forward = Vector(axes[cfg['forward']])
    sides = cfg['legs']
    if set(sides) != {'L', 'R'} or len(set(cfg['shoulders'])) != 2 or len(cfg['shoulders']) != 2:
        raise ValueError('Map two distinct shoulders and one leg per side')
    required = [cfg['pelvis'], *cfg['shoulders']]
    for spec in sides.values():
        required += [spec[k] for k in ('hip', 'knee', 'ankle')]
    if len(set(required)) != len(required):
        raise ValueError('Use distinct joint heads in the bone map')
    rig, action = get_rig(bpy, args.input, args)
    scene = bpy.context.scene
    fps = scene.render.fps / scene.render.fps_base
    unit = scene.unit_settings.scale_length
    first, stop = args.frames
    count = (stop - first) * args.substeps
    patches = {k: sole_patch(bpy, scene, v, forward, unit, first, stop) for k, v in sides.items()}
    rows = []
    for i in range(count):
        frame = first + i // args.substeps
        fraction = (i % args.substeps) / args.substeps
        scene.frame_set(frame, subframe=fraction)
        deps = bpy.context.evaluated_depsgraph_get()
        ob = rig.evaluated_get(deps)

        def head(name):
            return ob.matrix_world @ ob.pose.bones[name].head

        pelvis = head(cfg['pelvis'])
        trunk = sum((head(n) for n in cfg['shoulders']), Vector()) / 2 - pelvis
        if trunk.length < 1e-8:
            raise ValueError('Degenerate torso axis')
        lean = math.degrees(math.atan2(trunk.dot(forward), trunk.z))
        row = dict(frame=frame+fraction, lean_deg=lean, pelvis_z_m=pelvis.z*unit)
        for side, leg in sides.items():
            hip, knee, ankle = (head(leg[k]) for k in ('hip', 'knee', 'ankle'))
            info = dict(ankle_forward_m=(ankle-pelvis).dot(forward)*unit,
                        ankle_z_m=ankle.z*unit, knee_flex_deg=math.degrees((knee-hip).angle(ankle-knee)))
            if 'wrist' in leg:
                info['wrist_forward_m'] = (head(leg['wrist'])-pelvis).dot(forward)*unit
            if patches[side]:
                obj, n, indices = patches[side]
                ev = obj.evaluated_get(deps)
                verts = ev.data.vertices
                if len(verts) != n:
                    raise ValueError('Changing sole vertex count')
                z = [(ev.matrix_world @ v.co).z*unit - args.ground for v in verts]
                info['heel_m'] = sum(z[j] for j in indices) / len(indices)
                info['sole_min_m'] = min(z)
            row[side] = info
        rows.append(row)

    def peak(side, key):
        return max(range(count), key=lambda j: rows[j][side][key])

    lean = [r['lean_deg'] for r in rows]
    result = dict(lean_mean_deg=sum(lean)/count, lean_range_deg=[min(lean), max(lean)],
                  max_split_m=max(abs(r['L']['ankle_forward_m']-r['R']['ankle_forward_m']) for r in rows))
    if args.speed is not None:
        result['step_from_speed_m'] = args.speed*(stop-first)/fps/2
    for side, opposite in [('L', 'R'), ('R', 'L')]:
        values = {}
        foot = peak(side, 'ankle_forward_m')
        for key in ('ankle_forward_m', 'knee_flex_deg', 'ankle_z_m', 'heel_m'):
            if key in rows[0][side]:
                rec = rows[peak(side, key)]
                values[key] = dict(peak=rec[side][key], frame=rec['frame'])
        if 'wrist_forward_m' in rows[0][opposite]:
            wrist = peak(opposite, 'wrist_forward_m')
            delay = (wrist-foot+count/2) % count - count/2
            values['opposite_wrist_delay_frames'] = delay/args.substeps
        if patches[side]:
            values['min_sole_m'] = min(r[side]['sole_min_m'] for r in rows)
            values['heel_vertex_count'] = len(patches[side][2])
        result[side] = values
    return dict(source_sha256=hashlib.sha256(args.input.read_bytes()).hexdigest(), rig=rig.name,
                action=action.name, mapping=cfg, fps=fps, metres_per_unit=unit, ground_m=args.ground,
                frames_exclusive_stop=args.frames, samples_per_frame=args.substeps,
                summary=result, samples=rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    for flag in ('input', 'map', 'report'):
        ap.add_argument('--'+flag, type=Path, required=True)
    for flag in ('armature', 'action', 'slot'):
        ap.add_argument('--'+flag)
    ap.add_argument('--frames', nargs=2, type=int, required=True, metavar=('FIRST', 'STOP'))
    ap.add_argument('--substeps', type=int, default=4)
    ap.add_argument('--ground', type=float, default=0, help='World floor height in metres')
    ap.add_argument('--speed', type=float, help='Forward speed in m/s for a two-step loop')
    a = ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    a.input = a.input.resolve(strict=True)
    a.report = a.report.resolve()
    if a.report.suffix.lower() != '.json' or a.report.exists():
        ap.error('Use a new JSON report')
    if not 1 <= a.substeps <= 32 or not 2 <= a.frames[1]-a.frames[0] <= 50000//a.substeps:
        ap.error('Use a nonempty loop with at most 50000 samples')
    if not math.isfinite(a.ground) or a.speed is not None and not 0 <= a.speed < math.inf:
        ap.error('Invalid ground height or speed')
    cfg = json.loads(a.map.read_text(encoding='utf-8-sig'))
    data = measure(a, cfg)
    serialized = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    a.report.parent.mkdir(parents=True, exist_ok=True)
    with a.report.open('x', encoding='utf-8') as stream:
        stream.write(serialized + '\n')
    print('MEASURED', len(data['samples']), a.report)


if __name__ == '__main__':
    main()
