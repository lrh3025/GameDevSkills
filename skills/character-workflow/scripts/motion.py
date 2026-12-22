"""Sample an existing rig in a disposable Blender process. Never save or render it."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys


def contact_stats(points, fps, speed):
    """World space offsets, including the host's displacement for an in-place gait."""
    if len(points)<2 or fps<=0 or len(speed)!=2 or not all(math.isfinite(v) for v in speed):
        raise ValueError('Need finite XY speed, FPS and at least two contact frames')
    offsets = [(p[0]+speed[0]*i/fps, p[1]+speed[1]*i/fps, p[2]) for i,p in enumerate(points)]
    return dict(xyDrift=max(math.dist(p[:2], offsets[0][:2]) for p in offsets),
                verticalRange=max(p[2] for p in offsets)-min(p[2] for p in offsets))


def angle(a,b):
    q = a.rotation_difference(b)
    return math.degrees(2*math.atan2(math.sqrt(q.x*q.x+q.y*q.y+q.z*q.z),abs(q.w)))


def get_rig(bpy, source, args):
    ext = source.suffix.lower()
    if ext=='.blend':
        bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)
    elif ext in ('.fbx','.glb'):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if ext=='.fbx':
            bpy.ops.import_scene.fbx(filepath=str(source),use_image_search=False)
        else:
            bpy.ops.import_scene.gltf(filepath=str(source))
    else:
        raise ValueError('Expected FBX, GLB or blend.')
    rigs = [o for o in bpy.context.scene.objects if o.type=='ARMATURE' and
            (not args.armature or args.armature==o.name)]
    if len(rigs)!=1:
        raise ValueError('Specify one valid --armature')
    rig = rigs[0]
    ad = rig.animation_data
    if args.action or args.slot:
        act = bpy.data.actions.get(args.action) if args.action else (ad.action if ad else None)
        if not act:
            raise ValueError('Unknown --action. Available: '+str([a.name for a in bpy.data.actions]))
        ad = rig.animation_data_create()
        slots = list(getattr(act,'slots',[]))
        slot = getattr(ad,'action_slot',None) if ad.action == act else None
        if args.slot:
            slot = next((s for s in slots if s.identifier == args.slot),None)
        if slot is None and (args.slot or len(slots)>1):
            raise ValueError('Select --slot by identifier: '+str([s.identifier for s in slots]))
        ad.use_nla = False
        if ad.action != act:
            ad.action = act
        if slot is not None:
            ad.action_slot = slot
    elif ad and ad.use_nla and any(not t.mute and len(t.strips) for t in ad.nla_tracks):
        raise ValueError('Specify --action to isolate a clip from the NLA tracks.')
    if not ad or not ad.action:
        raise ValueError('No active action. Choose --action among '+str([a.name for a in bpy.data.actions]))
    return rig, ad.action


def sample(bpy, args):
    from mathutils import Vector
    path=args.input.resolve(strict=True)
    rig,act=get_rig(bpy,path,args)
    scene=bpy.context.scene
    fps=scene.render.fps/scene.render.fps_base
    start,end = args.frames or tuple(act.frame_range)
    if start!=int(start) or end!=int(end) or end<=start or end-start>50000:
        raise ValueError('Use --frames with 2 to 50001 consecutive integer samples.')
    start,end=int(start),int(end)
    if args.root and args.root not in rig.pose.bones:
        raise ValueError('Root bone not found: '+args.root)
    names=[b.name for b in rig.data.bones if b.use_deform]
    if not names:
        raise ValueError('No deform bones')
    windows=[]
    if args.contacts:
        windows=json.loads(args.contacts.read_text(encoding='utf-8-sig'))
        if not isinstance(windows,list) or not windows:
            raise ValueError('Expected a non-empty contact list.')
        for item in windows:
            if (item['bone'] not in rig.pose.bones or type(item['start'])!=int or type(item['end'])!=int
                    or not start<=item['start']<item['end']<=end):
                raise ValueError('Unknown contact bone or invalid contact interval')
            item['points']=[]
    if windows and args.mode=='in-place' and args.speed is None:
        raise ValueError('Provide host --speed X Y for in-place contacts. For standing supply 0 0.')
    if args.mode=='root-motion' and args.speed is not None:
        raise ValueError('Do not add engine speed to baked root motion.')
    if args.speed and not all(math.isfinite(v) for v in args.speed):
        raise ValueError('Speed must be finite.')
    report=dict(source=str(path),sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                actionSlot=getattr(getattr(rig.animation_data,'action_slot',None),'identifier',None),
                rig=rig.name,action=act.name,frames=[start,end],fps=fps,samples=end-start+1,
                root=args.root or '(armature object)',mode=args.mode,loop=args.loop,
                bones=len(names),thresholds=dict(distance=args.distance,degrees=args.degrees),
                contacts=[],errors=[],notes=[],maxRootXY=0,maxBoneTravel=0,maxBoneAngle=0,
                maxScaleChange=0,hostSpeed=args.speed)
    if not windows:
        report['notes'].append('Foot contact not measured.')
    deps=bpy.context.evaluated_depsgraph_get()
    unit=scene.unit_settings.scale_length
    report['metresPerUnit']=unit
    if scene.unit_settings.system=='NONE':
        report['notes'].append('Assuming scene scale_length as metres per unit. Confirm asset scale.')
    for frame in range(start,end+1):
        scene.frame_set(frame)
        obj=rig.evaluated_get(deps)
        world=obj.matrix_world
        root=world@obj.pose.bones[args.root].matrix if args.root else world
        pos=root.translation.copy()*unit
        if frame==start:
            origin=pos.copy()
            basis=root.to_quaternion()
        report['maxRootXY']=max(report['maxRootXY'],math.dist(pos[:2], origin[:2]))
        pose={}
        for name in names:
            mat=world@obj.pose.bones[name].matrix
            if not all(math.isfinite(x) for row in mat for x in row):
                raise ValueError(f'Non-finite transform at frame {frame}: {name}')
            pose[name]=(mat.translation.copy()*unit,mat.to_quaternion(),mat.to_scale())
        if frame==start:
            initial=pose
        for name,(loc,rot,scale) in pose.items():
            prev=initial[name]
            report['maxBoneTravel']=max(report['maxBoneTravel'],(loc-prev[0]).length)
            report['maxBoneAngle']=max(report['maxBoneAngle'],angle(rot,prev[1]))
            report['maxScaleChange']=max(report['maxScaleChange'],(scale-prev[2]).length)
        for item in windows:
            if item['start']<=frame<=item['end']:
                bone=obj.pose.bones[item['bone']]
                offset=Vector(item.get('offset',[0,0,0]))
                item['points'].append(tuple((world@bone.matrix@offset)*unit))
    delta=pos-origin
    report['rootDelta']=list(delta)
    report['rootDegrees']=angle(basis,root.to_quaternion())
    if args.mode=='in-place' and report['maxRootXY']>args.distance:
        report['errors'].append('In-place root moved horizontally.')
    if report['maxBoneTravel']<1e-6 and report['maxBoneAngle']<1e-4:
        report['errors'].append('No sampled skeletal motion. Check bindings or intentional hold.')
    if report['maxScaleChange']>.001:
        report['notes'].append('Bone scale changed. Check constraints or scale keys.')
    if args.loop:
        shift=Vector((delta.x,delta.y,0)) if args.mode=='root-motion' else Vector((0,0,0))
        misses=[]
        for name,(loc,rot,scale) in pose.items():
            err=(loc-initial[name][0]-shift).length
            deg=angle(rot,initial[name][1])
            if err>args.distance or deg>args.degrees:
                misses.append(dict(bone=name,distance=err,degrees=deg))
        report['loopErrors']=misses
        if misses:
            report['errors'].append('Loop endpoints differ. Inspect clip range and stride.')
    for item in windows:
        values=contact_stats(item.pop('points'), fps, args.speed or (0,0))
        report['contacts'].append(dict(**item,metrics=values))
        if max(values.values())>args.distance:
            report['errors'].append(f"Review contact {item['bone']} {item['start']}..{item['end']}")
    report['status']='FAIL' if report['errors'] else 'CHECKED'
    return report


def main():
    import bpy
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--input',type=Path,required=True)
    ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--armature')
    ap.add_argument('--action')
    ap.add_argument('--slot',help='Exact action slot identifier, e.g. OBRig')
    ap.add_argument('--frames',type=int,nargs=2)
    ap.add_argument('--root',help='Root motion bone. Defaults to armature object, not pelvis.')
    ap.add_argument('--loop',action='store_true')
    ap.add_argument('--mode',choices=['in-place','root-motion'],required=True)
    ap.add_argument('--distance',type=float,default=.01)
    ap.add_argument('--degrees',type=float,default=2)
    ap.add_argument('--contacts',type=Path)
    ap.add_argument('--speed',nargs=2,type=float)
    args=ap.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not all(math.isfinite(x) and x>=0 for x in (args.distance,args.degrees)):
        raise ValueError('Invalid thresholds')
    out=args.report.resolve()
    if out.exists() or out.suffix.lower()!='.json':
        raise ValueError('Supply a new .json filename.')
    out.parent.mkdir(parents=True,exist_ok=True)
    try:
        report=sample(bpy,args)
        data=json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False)
    except Exception as ex:
        report=dict(status='FAIL',errors=[str(ex)])
        data=json.dumps(report,indent=2)
    with out.open('x',encoding='utf-8') as h:
        h.write(data)
    print('MOTION',report['status'],out)
    if report['errors']:
        raise RuntimeError(str(report['errors']))


if __name__=='__main__':
    main()
