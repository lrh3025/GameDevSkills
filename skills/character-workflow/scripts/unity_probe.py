"""Offline FBX import and animation probe. Never open the source project with Unity."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time


@contextmanager
def isolated_project():
    # Unity package paths often exceed MAX_PATH. Unity needs a plain path,
    # while Windows cleanup needs the extended-length spelling.
    base = Path(tempfile.gettempdir()).resolve()
    project = Path(tempfile.mkdtemp(prefix='character-unity-', dir=base))
    try:
        yield project
    finally:
        for attempt in range(4):
            if not project.exists():
                break
            if project.parent != base or project.resolve() != project or not project.name.startswith('character-unity-'):
                raise RuntimeError('Temporary project path changed. Stopped cleanup.')
            target = str(project)
            if os.name == 'nt' and not target.startswith('\\\\'):
                target = '\\\\?\\' + target
            try:
                shutil.rmtree(target)
                break
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(1)


def copy_assets(srcs, folder):
    names, guids, records = {}, {}, []
    for src in srcs:
        src = src.resolve(strict=True)
        if not src.is_file() or src.suffix.lower() not in {'.fbx', '.mat', '.png', '.jpg', '.jpeg', '.tga'}:
            raise ValueError(f'Unsupported input: {src}')
        key = src.name.casefold()
        if key in names:
            if src == names[key]:
                continue
            raise ValueError(f'Duplicate file name: {src.name}')
        names[key] = src
        shutil.copyfile(src, folder / src.name)
        data = {'source': str(src), 'sha256': hashlib.sha256(src.read_bytes()).hexdigest()}
        meta = Path(str(src) + '.meta')
        if meta.is_file():
            content = meta.read_bytes()
            match = re.search(rb'(?m)^guid:\s*([a-f0-9]{32})\s*$', content)
            if not match or match[1] in guids:
                raise ValueError(f'Invalid or repeated GUID: {meta}')
            guids[match[1]] = meta
            (folder / meta.name).write_bytes(content)
            data['metaSha256'] = hashlib.sha256(content).hexdigest()
        records.append(data)
    return records


def build_probe(p, args):
    assets = p / 'Assets'
    samples = assets / 'Input'
    samples.mkdir(parents=True)
    (assets / 'Editor').mkdir()
    (p / 'Packages').mkdir()
    (p / 'ProjectSettings').mkdir()
    shutil.copyfile(Path(__file__).with_name('CharacterProbe.cs'), assets / 'Editor' / 'CharacterProbe.cs')
    modules = {f'com.unity.modules.{n}': '1.0.0' for n in ['animation', 'physics', 'imgui', 'jsonserialize']}
    if args.urp_version:
        if not re.fullmatch(r'\d+\.\d+\.\d+', args.urp_version):
            raise ValueError('Use an exact numeric URP version.')
        modules['com.unity.render-pipelines.universal'] = args.urp_version
    (p / 'Packages/manifest.json').write_text(json.dumps({'dependencies': modules}), encoding='utf-8')
    version = args.unity.resolve().parent.parent.name
    if re.fullmatch(r'\d+\.\d+\.\d+[a-z]\d+(?:c\d+)?', version):
        (p / 'ProjectSettings/ProjectVersion.txt').write_text('m_EditorVersion: ' + version + '\n')
    for f in [args.model, *args.clip]:
        if f.suffix.lower() != '.fbx':
            raise ValueError('Model and motion inputs must be FBX files.')
    records = copy_assets([args.model, *args.clip, *args.extra], samples)
    spec = dict(model='Assets/Input/' + args.model.name,
                sources=list(dict.fromkeys('Assets/Input/' + x.name for x in [args.model, *args.clip])),
                loops=args.loop, once=args.once, rig=args.rig, limit=args.limit, samples=args.samples,
                urp=args.urp_version)
    (p / 'request.json').write_text(json.dumps(spec, ensure_ascii=False), encoding='utf-8')
    return records, spec


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--unity', type=Path, required=True)
    ap.add_argument('--model', type=Path, required=True)
    for option in ['clip', 'extra', 'loop', 'once']:
        ap.add_argument('--' + option, action='append', default=[], type=Path if option in ['clip','extra'] else str)
    ap.add_argument('--rig', choices=['humanoid', 'generic', 'auto'], default='auto')
    ap.add_argument('--urp-version', help='Optional exact URP package version, e.g. 17.3.0')
    ap.add_argument('--limit', type=int, default=4)
    ap.add_argument('--samples', type=int, default=9)
    ap.add_argument('--out', required=True, type=Path)
    args = ap.parse_args()
    if args.limit < 1 or not 3 <= args.samples <= 121 or set(args.loop) & set(args.once):
        ap.error('Require a positive bone limit, 3..121 samples and distinct loop/once lists.')
    unity = args.unity.resolve(strict=True)
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with isolated_project() as p:
        records, spec = build_probe(p, args)
        (out / 'inputs.json').write_text(json.dumps({'files':records,'request':spec}, indent=2), encoding='utf-8')
        cmd = [str(unity), '-batchmode', '-nographics', '-quit', '-projectPath', str(p),
               '-executeMethod', 'CharacterProbe.Run', '-logFile', str(out / 'unity.log')]
        result = subprocess.run(cmd, timeout=420, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        report = p / 'result.json'
        if not report.exists():
            raise RuntimeError(f'Unity exited {result.returncode} without a report. See {out / "unity.log"}')
        shutil.copyfile(report, out / report.name)
        data = json.loads(report.read_text(encoding='utf-8-sig'))
        print(data['status'], data['rig'], data['skins'], 'skins,', len(data['clips']), 'clips', out)
        return 1 if result.returncode or data['errors'] else (2 if data['warnings'] else 0)


if __name__ == '__main__':
    raise SystemExit(main())
