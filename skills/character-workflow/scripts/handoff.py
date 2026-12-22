"""Append evidence for a stage and detect edits or superseded dependencies. No approvals."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


def fingerprint(path):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f'Missing or empty file: {path}')
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def current(ledger):
    result={}
    if ledger.exists():
        for i,line in enumerate(ledger.read_text(encoding='utf-8-sig').splitlines(),1):
            item=json.loads(line)
            if item['revision']!=i:
                raise ValueError('Ledger order or revision is invalid.')
            result[item['stage']]=item
    return result


def inspect(ledger, records, stage, trail=()):
    if stage in trail:
        raise ValueError('Cyclic dependency: '+stage)
    if stage not in records:
        return [stage+' is missing']
    row=records[stage]
    if not row['files']:
        raise ValueError('No evidence for '+stage)
    issues=[]
    for key,rev in row['parents'].items():
        if key not in records or records[key]['revision']!=rev:
            issues.append(stage+' used an older revision of '+key)
        else:
            issues.extend(inspect(ledger,records,key,trail+(stage,)))
    for file,expected in row['files'].items():
        try:
            if fingerprint(ledger.parent/file)!=expected:
                issues.append(stage+': changed '+file)
        except (OSError,ValueError):
            issues.append(stage+': missing or unreadable '+file)
    return list(dict.fromkeys(issues))


def record(ledger, stage, files, parents, note):
    if not stage.strip() or not files or stage in parents:
        raise ValueError('Provide a stage, evidence and distinct upstream stages.')
    rows=current(ledger)
    for key in parents:
        issues=inspect(ledger,rows,key,(stage,))
        if issues:
            raise ValueError(str(issues))
    evidence={}
    for path in files:
        if path.resolve()==ledger.resolve():
            raise ValueError('Ledger cannot be evidence for itself.')
        evidence[os.path.relpath(path.resolve(),ledger.parent.resolve())]=fingerprint(path)
    row=dict(stage=stage, revision=max((r['revision'] for r in rows.values()),default=0)+1,
             parents={k:rows[k]['revision'] for k in parents},files=evidence,note=note)
    ledger.parent.mkdir(parents=True,exist_ok=True)
    with ledger.open('a',encoding='utf-8') as stream:
        stream.write(json.dumps(row,ensure_ascii=False)+'\n')
    return row


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('mode',choices=['record','check'])
    ap.add_argument('--ledger',type=Path,required=True)
    ap.add_argument('--stage',required=True)
    ap.add_argument('--file',type=Path,action='append',default=[])
    ap.add_argument('--parent',action='append',default=[])
    ap.add_argument('--note',default='')
    args=ap.parse_args()
    if args.ledger.suffix.lower()!='.jsonl':
        ap.error('Use a dedicated .jsonl ledger.')
    if args.mode=='record':
        result=record(args.ledger,args.stage,args.file,args.parent,args.note)
        print(json.dumps(result))
        return 0
    issues=inspect(args.ledger,current(args.ledger),args.stage)
    print(json.dumps(dict(status='STALE' if issues else 'CURRENT',issues=issues)))
    return 1 if issues else 0


if __name__=='__main__':
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print('ERROR:',exc,file=sys.stderr)
        sys.exit(2)
