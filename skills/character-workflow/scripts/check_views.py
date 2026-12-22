"""Check hand-marked common-canvas landmarks. No image generation, editing or landmark inference."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct

POINTS = ('top', 'chin', 'shoulder', 'elbow', 'wrist', 'hip', 'knee', 'ankle', 'sole')
ORDERS = {'left': ['front', 'left', 'back'], 'right': ['front', 'right', 'back'],
          'both': ['front', 'left', 'right', 'back']}


def identity(anchor, sheet):
    image = sheet.read_bytes()
    if len(image) < 33 or not image.startswith(b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR'):
        raise ValueError('The sheet must be a PNG with an IHDR header.')
    w, h = struct.unpack('>II', image[16:24])
    if not w or not h or not anchor.stat().st_size:
        raise ValueError('Empty input.')
    return dict(anchor=hashlib.sha256(anchor.read_bytes()).hexdigest(),
                sheet=hashlib.sha256(image).hexdigest(), size=[w, h])


def template(source, side):
    return {'input': source, 'side': side,
            'views': {k: {'x': [None, None], **dict.fromkeys(POINTS)} for k in ORDERS[side]}}


def pixel(n, size):
    return type(n) in (int, float) and math.isfinite(n) and 0 <= n < size


def check(data, source, tolerance):
    if not 0 <= tolerance < 1:
        raise ValueError('Tolerance must be a fraction from 0 to less than 1.')
    if data['input'] != source:
        return {'status': 'FAIL', 'errors': ['Input changed. Mark the correct revision again.']}
    order = ORDERS[data['side']]
    views = data['views']
    if set(views) != set(order):
        raise ValueError('Unexpected or missing view.')
    w, h = source['size']
    errors, missing, offsets, widths = [], [], {}, {}
    last = -1
    for name in order:
        view = views[name]
        l, r = view['x']
        if l is None or r is None:
            missing.append(name+'.x')
        elif not all(pixel(x, w) for x in (l, r)) or not last < l < r:
            errors.append(name+': horizontal bounds, overlap or order')
        else:
            widths[name] = r-l
            last = r
            if l == 0 or r == w-1:
                errors.append(name+': horizontal crop risk')
        for field in POINTS:
            y = view[field]
            if y is None:
                missing.append(name+'.'+field)
            elif not pixel(y, h):
                errors.append(name+'.'+field+': outside canvas')
            elif y in (0, h-1):
                errors.append(name+'.'+field+': crop risk')
        for chain in (('top','chin','shoulder','hip','knee','ankle','sole'),
                      ('shoulder','elbow','wrist')):
            ys = [view[k] for k in chain if pixel(view[k], h)]
            if any(b < a for a, b in zip(ys, ys[1:])):
                errors.append(name+': check landmark order '+str(chain))
    ref = views['front']
    if pixel(ref['top'],h) and pixel(ref['sole'],h):
        height = ref['sole']-ref['top']
        if height <= 0:
            errors.append('Front view must have positive height.')
        else:
            for key in POINTS:
                ys = [v[key] for v in views.values() if pixel(v[key],h)]
                if len(ys) >= 2:
                    offsets[key] = (max(ys)-min(ys))/height
            if 'front' in widths and 'back' in widths:
                offsets['frontBackWidth'] = abs(widths['front']-widths['back'])/height
            errors.extend(k+' exceeds tolerance' for k,v in offsets.items() if v > tolerance)
    return dict(status='FAIL' if errors else ('REVIEW' if missing else 'CHECKED'), input=source,
                errors=errors, missing=missing, tolerance=tolerance, offsets=offsets,
                scope='Supplied annotations only. Inspect character, pose, side and clothing separately.')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mode', choices=['init','check'])
    for name in ['anchor','sheet','data']:
        ap.add_argument('--'+name, type=Path, required=True)
    ap.add_argument('--side', choices=ORDERS, default='left')
    ap.add_argument('--tolerance', type=float, default=0.015)
    args = ap.parse_args()
    try:
        source = identity(args.anchor,args.sheet)
        if args.mode == 'init':
            with args.data.open('x',encoding='utf-8') as out:
                json.dump(template(source,args.side),out,indent=2)
            print('Unmeasured template:',args.data)
            return 0
        result = check(json.loads(args.data.read_text(encoding='utf-8-sig')), source, args.tolerance)
    except (OSError,TypeError,KeyError,ValueError) as ex:
        result = {'status':'REVIEW','reason':str(ex)}
    print(json.dumps(result,indent=2,allow_nan=False))
    return {'CHECKED':0,'FAIL':1,'REVIEW':2}[result['status']]


if __name__ == '__main__':
    raise SystemExit(main())
