"""Run in a fresh background Blender. Audit by default. Writing requires --save-new and named meshes."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys


def weights(pairs, limit, eps):
    """Only deform weights enter this function. Keep indices deterministic when tied."""
    valid = [(k,w) for k,w in pairs if w > 0 and math.isfinite(w)]
    total = sum(w for k,w in valid)
    issues = []
    if any(not math.isfinite(w) or w < 0 or w > 1 for k,w in pairs):
        issues.append('invalid')
    if not valid:
        issues.append('unweighted')
    elif abs(total-1) > eps:
        issues.append('sum')
    if len(valid) > limit:
        issues.append('tooMany')
    keep = sorted(valid, key=lambda item: (-item[1],item[0]))[:limit]
    norm = sum(w for _,w in keep)
    return issues, {k:w/norm for k,w in keep}


def load(bpy, p):
    ext = p.suffix.lower()
    if ext == '.blend':
        bpy.ops.wm.open_mainfile(filepath=str(p),load_ui=False,use_scripts=False)
    elif ext in ('.fbx','.glb'):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if ext == '.fbx':
            bpy.ops.import_scene.fbx(filepath=str(p),use_image_search=False)
        else:
            bpy.ops.import_scene.gltf(filepath=str(p))
    else:
        raise ValueError('Expected a blend, FBX or GLB file.')


def inspect(mesh, rig, args, repair=False):
    mods = [m for m in mesh.modifiers if m.type == 'ARMATURE']
    if (len(mods)!=1 or mods[0].object != rig or not mods[0].show_viewport or
            not mods[0].use_vertex_groups or mods[0].vertex_group or mods[0].use_bone_envelopes):
        raise ValueError(f'{mesh.name}: expected one enabled, unmasked vertex-group armature on selected rig')
    groups = {g.index:g for g in mesh.vertex_groups
              if g.name in rig.data.bones and rig.data.bones[g.name].use_deform}
    if repair and (mesh.data.users > 1 or any(g.lock_weight for g in groups.values())):
        raise ValueError(f'{mesh.name}: shared data or locked deform group. Inspect manually.')
    info = dict(mesh=mesh.name, vertices=len(mesh.data.vertices), maxInfluences=0,
                counts={}, examples={}, nonDeformGroups=[g.name for g in mesh.vertex_groups if g.index not in groups],
                changed=0)
    if not info['vertices']:
        raise ValueError(f'{mesh.name}: empty mesh')
    for v in mesh.data.vertices:
        pairs = [(g.group,g.weight) for g in v.groups if g.group in groups]
        errors, fixed = weights(pairs, args.limit, args.tolerance)
        info['maxInfluences'] = max(info['maxInfluences'],sum(w>0 for k,w in pairs))
        for key in errors:
            info['counts'][key] = info['counts'].get(key,0)+1
            examples = info['examples'].setdefault(key,[])
            if len(examples)<8:
                descending = sorted(pairs, key=lambda item: -item[1])
                examples.append(dict(vertex=v.index, weights={groups[k].name: w if math.isfinite(w) else None
                                                             for k,w in descending},
                                     overflowSum=sum(w for k,w in descending[args.limit:] if math.isfinite(w))))
        if repair and errors and fixed and 'invalid' not in errors:
            for index,_ in pairs:
                if index in fixed:
                    groups[index].add([v.index],fixed[index],'REPLACE')
                else:
                    groups[index].remove([v.index])
            info['changed'] += 1
    return info


def run(bpy, args, p):
    load(bpy, p)
    s = bpy.context.scene
    rigs = [o for o in s.objects if o.type == 'ARMATURE' and (not args.armature or args.armature == o.name)]
    if len(rigs)!=1:
        raise ValueError('Specify exactly one valid --armature.')
    rig = rigs[0]
    all_meshes = [o for o in s.objects if o.type == 'MESH']
    selected = [o for o in all_meshes if any(m.type=='ARMATURE' and m.object==rig for m in o.modifiers)]
    if args.mesh:
        if len(set(args.mesh))!=len(args.mesh) or not set(args.mesh).issubset(o.name for o in all_meshes):
            raise ValueError('Missing or repeated --mesh name.')
        selected = [s.objects[name] for name in args.mesh]
    if not selected:
        raise ValueError('No skinned mesh found. An animation-only file is insufficient.')
    report = dict(source=str(p), sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                  rig=rig.name, bones=len(rig.data.bones), mode=args.mode,
                  limit=args.limit, tolerance=args.tolerance, meshes=[],
                  outsideScope=[o.name for o in all_meshes if o not in selected])
    if args.mode != 'audit':
        if not args.mesh or not args.save_new or p.suffix.lower()!='.blend':
            raise ValueError('Editing requires a .blend input, explicit --mesh and --save-new.')
        dst=args.save_new.resolve()
        if dst.exists() or dst.suffix.lower()!='.blend' or not dst.parent.is_dir():
            raise ValueError('Supply an unused .blend destination in an existing directory.')
        if bpy.context.mode!='OBJECT':
            raise ValueError('Save the working copy in object mode before editing.')
        if args.mode=='auto':
            if any(b.matrix_basis != __import__('mathutils').Matrix.Identity(4) or b.constraints for b in rig.pose.bones):
                raise ValueError('Auto requires an unposed, unconstrained deform skeleton.')
            for o in selected:
                if o.parent or o.data.users>1 or o.vertex_groups or any(m.type=='ARMATURE' for m in o.modifiers):
                    raise ValueError(f'{o.name}: auto only accepts fresh, single-user meshes.')
                bpy.ops.object.select_all(action='DESELECT')
                rig.select_set(True)
                o.select_set(True)
                bpy.context.view_layer.objects.active=rig
                if 'FINISHED' not in bpy.ops.object.parent_set(type='ARMATURE_AUTO'):
                    raise ValueError(f'{o.name}: automatic weighting failed')
        report['beforeCleanup'] = [inspect(o,rig,args,True) for o in selected]
    report['meshes'] = [inspect(o,rig,args) for o in selected]
    report['status'] = 'FAIL' if any(m['counts'] for m in report['meshes']) else 'CHECKED'
    if report['status']=='CHECKED' and args.mode!='audit':
        if dst.exists() or 'FINISHED' not in bpy.ops.wm.save_as_mainfile(filepath=str(dst),copy=True,relative_remap=True):
            raise RuntimeError('Could not save a new copy.')
        report['saved']=str(dst)
    return report


def main():
    import bpy
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input', type=Path, required=True)
    ap.add_argument('--report', type=Path, required=True)
    ap.add_argument('--armature')
    ap.add_argument('--mesh', action='append')
    ap.add_argument('--limit', type=int, default=4)
    ap.add_argument('--tolerance', type=float, default=.001)
    ap.add_argument('--mode', choices=['audit','auto','clean'],default='audit')
    ap.add_argument('--save-new', type=Path)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    if args.limit<1 or not 0<=args.tolerance<1 or (args.mode=='audit' and args.save_new):
        raise ValueError('Invalid audit parameters.')
    path=args.report.resolve()
    if path.exists() or path.suffix.lower()!='.json':
        raise ValueError('Use a fresh .json path.')
    path.parent.mkdir(parents=True,exist_ok=True)
    try:
        data=run(bpy,args,args.input.resolve(strict=True))
    except Exception as ex:
        data=dict(status='FAIL',error=str(ex))
    with path.open('x',encoding='utf-8') as out:
        json.dump(data,out,indent=2,ensure_ascii=False,allow_nan=False)
    print('SKIN',data['status'],path)
    if data['status']!='CHECKED':
        raise RuntimeError(data.get('error','Weight audit failed. See report.'))


if __name__=='__main__':
    main()
