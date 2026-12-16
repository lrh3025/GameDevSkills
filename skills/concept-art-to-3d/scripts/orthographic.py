"""Ortho projections and mesh-first-hit probes. Called by audit_asset.py."""
from collections import Counter
import math

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
import numpy as np


# Each pair gives the signed horizontal and vertical axes of the image.
PLANES = {
    "front": (Vector((1, 0, 0)), Vector((0, 0, 1))),
    "left": (Vector((0, -1, 0)), Vector((0, 0, 1))),
    "top": (Vector((1, 0, 0)), Vector((0, 1, 0))),
}


def probe(requests, verts, triangles, labels, lo, hi):
    bvh = BVHTree.FromPolygons(verts, triangles, all_triangles=True)
    center = Vector((lo+hi)/2)
    radius = max(1e-5, Vector(hi-lo).length)
    result = []
    for name, *rect in requests:
        u0, v0, u1, v1 = map(float, rect)
        if name not in PLANES or not (u1 > u0 and v1 > v0):
            raise ValueError("Probe views are front, left, top. Bounds must increase.")
        right, up = PLANES[name]
        toward_eye = right.cross(up)
        origin = toward_eye * (toward_eye.dot(center)+radius)
        hits = Counter()
        n = 48
        for j in range(n):
            v = v0+(j+.5)*(v1-v0)/n
            for i in range(n):
                u = u0+(i+.5)*(u1-u0)/n
                index = bvh.ray_cast(origin+u*right+v*up, -toward_eye, radius*2)[2]
                if index is not None:
                    hits[labels[index]] += 1
        result.append(dict(view=name, bounds=[u0, v0, u1, v1], rays=n*n,
                           misses=n*n-sum(hits.values()),
                           first_hits=[dict(object=key[0], polygon=key[1], hits=count)
                                       for key, count in hits.most_common()]))
    return result


def silhouette(path, w, h):
    im = bpy.data.images.load(str(path), check_existing=False)
    try:
        if list(im.size) != [w, h] or im.channels != 4:
            raise ValueError("Expected a full frame RGBA render")
        values = np.empty(w*h*4, dtype=np.float32)
        im.pixels.foreach_get(values)
        alpha = values.reshape((h, w, 4))[:, :, 3]

        def limits(profile):
            indices = np.flatnonzero(profile >= .5)
            if not len(indices):
                raise ValueError("No silhouette in " + path.name)
            l, r = int(indices[0]), int(indices[-1])
            if l == 0 or r == len(profile)-1:
                raise ValueError("Clipped silhouette in " + path.name)
            # Thresholding both boundary texels at once can jump two pixels.
            # Interpolate the half-alpha crossing between adjacent pixel centers.
            left = l - (profile[l]-.5)/(profile[l]-profile[l-1])
            right = r + (profile[r]-.5)/(profile[r]-profile[r+1])
            return r-l+1, round(float(right-left), 4)

        axes = [limits(alpha.max(axis=i)) for i in (0, 1)]
        return [axis[0] for axis in axes], [axis[1] for axis in axes]
    finally:
        bpy.data.images.remove(im)


def differences(dims):
    return dict(width=round(abs(dims["front"][0]-dims["top"][0]), 4),
                depth=round(abs(dims["left"][0]-dims["top"][1]), 4),
                height=round(abs(dims["front"][1]-dims["left"][1]), 4))


def render(args, lo, hi, coords):
    scene = bpy.context.scene
    span = Vector(hi-lo)
    extent = max(span)
    if extent <= 0:
        raise ValueError("Zero-size bounding box")
    center = Vector((lo+hi)/2)
    ppu = args.ppu or 1024/extent
    pad = max(8, math.ceil(.045*extent*ppu))
    data = bpy.data.cameras.new("Audit orthographic")
    data.type = 'ORTHO'
    data.sensor_fit = 'HORIZONTAL'
    data.clip_start = max(.000001, extent*.001)
    data.clip_end = max(1., extent*10)
    obj = bpy.data.objects.new("Audit camera", data)
    scene.collection.objects.link(obj)
    scene.camera = obj
    fallback = not any(o.type == 'LIGHT' and not o.hide_render for o in bpy.context.view_layer.objects)
    if fallback:
        world = bpy.data.worlds.new("Audit ambient")
        world.use_nodes = True
        world.node_tree.nodes.get("Background").inputs[0].default_value = (.7, .7, .7, 1)
        scene.world = world
        light = bpy.data.lights.new("Audit sunlight", 'SUN')
        light.energy = 1.8
        light.angle = .35
        sun = bpy.data.objects.new("Audit key", light)
        scene.collection.objects.link(sun)
        sun.rotation_euler = Vector((.6, .5, -1)).to_track_quat('-Z', 'Y').to_euler()
    r = scene.render
    r.engine = 'CYCLES'
    scene.cycles.device = 'CPU'
    scene.cycles.samples = args.samples
    scene.cycles.max_bounces = 3
    scene.cycles.use_denoising = True
    r.resolution_percentage = 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1
    r.use_border = r.use_sequencer = r.use_compositing = r.use_multiview = False
    r.use_file_extension = r.film_transparent = True
    r.image_settings.file_format = 'PNG'
    r.image_settings.color_mode = 'RGBA'
    r.image_settings.color_depth = '8'
    out = dict(ppu=ppu, fallback_lighting=fallback, projections={})
    sizes, projected = {}, {}
    points = np.asarray(coords, dtype=float)
    for name, (right, up) in PLANES.items():
        back = right.cross(up)
        obj.matrix_world = Matrix.Translation(center+back*extent*3) @ Matrix((right, up, back)).transposed().to_4x4()
        w, h = (math.ceil(abs(v.dot(span))*ppu)+2*pad for v in (right, up))
        r.resolution_x, r.resolution_y = w, h
        data.ortho_scale = w/ppu
        bpy.context.view_layer.update()
        frame = data.view_frame(scene=scene)
        actual = [max(p[i] for p in frame)-min(p[i] for p in frame) for i in (0, 1)]
        if max(abs(actual[i]*ppu-(w, h)[i]) for i in (0, 1)) > .01:
            raise ValueError("Mismatched orthographic scale")
        basis = np.array(obj.matrix_world.inverted())[:2, :3]
        pixels = (points @ basis.T) * ([w, h] / np.asarray(actual))
        projected[name] = np.ptp(pixels, axis=0).tolist()
        path = args.out/(name+".png")
        r.filepath = str(path)
        bpy.ops.render.render(write_still=True)
        raw, sizes[name] = silhouette(path, w, h)
        out["projections"][name] = dict(frame=[w, h], axis=list(-back), silhouette=raw,
                                        alpha_contour=sizes[name], projected_mesh=projected[name])
    out["extent_difference_px"] = differences(sizes)
    out["geometry_difference_px"] = differences(projected)
    return out
