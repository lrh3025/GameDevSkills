"""Render a synchronized, fixed-scale review of one action from an isolated .blend scene."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from motion import get_rig


def encode(ffmpeg, out, views, fps, count, repeat):
    cmd = [ffmpeg, '-hide_banner', '-loglevel', 'error', '-nostdin', '-n']
    for view in views:
        cmd.extend(['-stream_loop', str(repeat-1), '-framerate', str(fps),
                    '-start_number', '0', '-i', view+'-%05d.png'])
    cmd.extend(['-filter_complex', '[0:v][1:v][2:v]hstack=inputs=3',
                '-frames:v', str(count*repeat), '-an', '-c:v', 'libx264',
                '-crf', '16', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', 'review.mp4'])
    subprocess.run(cmd, cwd=out, check=True)


def main():
    import bpy
    from mathutils import Vector
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', required=True, type=Path)
    ap.add_argument('--out', required=True, type=Path)
    ap.add_argument('--frames', nargs=2, type=int, required=True, metavar=('FIRST', 'STOP'))
    for flag in ('armature', 'action', 'slot'):
        ap.add_argument('--'+flag)
    ap.add_argument('--forward', choices=['X','-X','Y','-Y'], default='-Y')
    ap.add_argument('--side', choices=['left','right'], default='right')
    ap.add_argument('--center', type=float, nargs=3)
    ap.add_argument('--scale', type=float)
    ap.add_argument('--size', type=int, default=640)
    ap.add_argument('--samples', type=int, default=8)
    ap.add_argument('--slow', type=int, choices=[1,2,4], default=1)
    ap.add_argument('--repeat', type=int, default=1, help='Total playbacks in MP4')
    ap.add_argument('--ffmpeg', help='Optional FFmpeg executable with libx264')
    ap.add_argument('--plan', action='store_true', help='Only fit camera and write a frame manifest')
    a = ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    first, stop = a.frames
    count = (stop-first)*a.slow
    a.input = a.input.resolve(strict=True)
    a.out = a.out.resolve()
    if a.input.suffix.lower() != '.blend' or a.out.exists():
        ap.error('Use an existing .blend and a fresh output directory')
    if (a.center is None) != (a.scale is None) or (a.scale is not None and
            (not 0 < a.scale < math.inf or not all(math.isfinite(v) for v in a.center))):
        ap.error('Supply --center and positive --scale together')
    if not (1 <= count <= 50000 and 1 <= a.repeat <= 100 and a.samples >= 1 and
            a.size >= 64 and a.size % 2 == 0):
        ap.error('Check frame bounds, samples, playback count and even panel size')
    if a.ffmpeg and Path(a.ffmpeg).is_file():
        a.ffmpeg = str(Path(a.ffmpeg).resolve())
    rig, action = get_rig(bpy, a.input, a)
    scene = bpy.context.scene
    render = scene.render
    fps = render.fps/render.fps_base
    front = Vector({'X':(1,0,0), '-X':(-1,0,0), 'Y':(0,1,0), '-Y':(0,-1,0)}[a.forward])
    right = front.cross(Vector((0,0,1)))
    views = {'front':front, a.side:right if a.side=='right' else -right, 'back':-front}
    meshes = [o for o in bpy.context.view_layer.objects if o.type=='MESH' and not o.hide_render]
    if not meshes:
        raise ValueError('No render meshes found')

    def sample(index):
        scene.frame_set(first+index//a.slow, subframe=(index%a.slow)/a.slow)

    # No per-frame re-centering. The same world-space box covers all frames and panels.
    lo, hi = [math.inf]*3, [-math.inf]*3
    for i in range(count):
        sample(i)
        dg = bpy.context.evaluated_depsgraph_get()
        for mesh in meshes:
            ev = mesh.evaluated_get(dg)
            m = ev.matrix_world
            for corner in ev.bound_box:
                for k, v in enumerate(m @ Vector(corner)):
                    lo[k], hi[k] = min(lo[k], v), max(hi[k], v)
    center = Vector(a.center if a.center else [(l+h)/2 for l,h in zip(lo,hi)])
    extent = max(max(abs(l-c), abs(h-c)) for l,h,c in zip(lo,hi,center))
    scale = a.scale if a.scale is not None else 2.25*extent
    if not 0 < extent < math.inf or extent >= scale/2:
        raise ValueError('Mesh bounds exceed the camera box. Check environment meshes and framing.')
    manifest = dict(source_sha256=hashlib.sha256(a.input.read_bytes()).hexdigest(),
                    rig=rig.name, action=action.name, frames_exclusive_stop=a.frames,
                    source_fps=fps, playback_fps=fps, samples_per_frame=a.slow,
                    panel_order=list(views), frames_per_panel=count, forward=a.forward,
                    center=list(center), scale=scale, size=a.size, bounds=[lo,hi], status='PLANNED')
    a.out.mkdir(parents=True, exist_ok=False)
    plan = a.out/'frames.json'
    plan.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    if a.plan:
        print('PLANNED', plan)
        return
    render.engine = 'CYCLES'
    scene.cycles.samples = a.samples
    scene.cycles.use_animated_seed = False
    render.resolution_x = render.resolution_y = a.size
    render.pixel_aspect_x = render.pixel_aspect_y = 1.
    render.resolution_percentage = 100
    render.use_compositing = render.use_sequencer = render.use_border = False
    render.use_motion_blur = render.use_freestyle = render.use_multiview = False
    render.film_transparent = False
    render.image_settings.file_format = 'PNG'
    render.image_settings.color_mode = 'RGB'
    render.image_settings.color_depth = '8'
    render.use_file_extension = True
    cam = bpy.data.objects.new('ReviewCamera', bpy.data.cameras.new('ReviewCamera'))
    scene.collection.objects.link(cam)
    cam.data.type = 'ORTHO'
    cam.data.ortho_scale = scale
    cam.data.clip_start = scale*.01
    cam.data.clip_end = scale*10
    for i in range(count):
        sample(i)
        for label, axis in views.items():
            scene.camera = cam
            cam.location = center+axis*scale*3
            cam.rotation_euler = (-axis).to_track_quat('-Z', 'Y').to_euler()
            path = a.out/f'{label}-{i:05}.png'
            render.filepath = str(path)
            if 'FINISHED' not in bpy.ops.render.render(write_still=True) or not path.is_file():
                raise RuntimeError('Incomplete plate: '+str(path))
    manifest['status'] = 'RENDERED'
    if a.ffmpeg:
        encode(a.ffmpeg, a.out, views, fps, count, a.repeat)
        manifest.update(mp4_frames=count*a.repeat, status='ENCODED')
    plan.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(manifest['status'], plan)


if __name__ == '__main__':
    main()
