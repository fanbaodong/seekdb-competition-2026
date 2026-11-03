#!/usr/bin/env python3
from pathlib import Path
import hashlib,io,json,tarfile,time,datetime
ROOT=Path(Path('/workspace/amd-round5-current-path.txt').read_text().strip())
UPLOAD=Path('/workspace/seekdb_hipvs_notebook')
BUNDLE=Path(__file__).resolve().parent
stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
target=UPLOAD/('amd-round5-checkpoint-'+stamp+'.tar.gz')
files={}
for p in ROOT.iterdir():
    if p.is_file() and p.suffix in ('.log','.json','.exit','.txt','.complete'):files['root/'+p.name]=p
for p in BUNDLE.rglob('*'):
    if p.is_file() and p.suffix in ('.py','.sh','.c','.cpp','.h','.json'):files['bundle/'+str(p.relative_to(BUNDLE))]=p
for p in UPLOAD.glob('*round5*.log'):files['scripts/'+p.name]=p
for d in ROOT.glob('sql-*'):
    if d.is_dir():
        for name in ('result.json','lifecycle.log','first-start.log','restart.log'):
            p=d/name
            if p.is_file():files['sql/'+d.name+'/'+name]=p
for directory in ('sift-reference','gaussian-reference','clustered-reference','gaussian256','clustered256'):
    d=ROOT/directory
    if d.exists():
        for p in d.rglob('*.json'):files['data/'+str(p.relative_to(ROOT))]=p
for d in list(ROOT.glob('paired-*'))+[ROOT/'profiler']:
    if d.exists():
        for p in d.rglob('*'):
            if p.is_file() and p.suffix in ('.log','.json','.csv','.txt'):files['extra/'+str(p.relative_to(ROOT))]=p
manifest={}
with tarfile.open(target,'w:gz') as t:
    for name,p in sorted(files.items()):
        raw=p.read_bytes();manifest[name]=dict(bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest())
        info=tarfile.TarInfo(name);info.size=len(raw);t.addfile(info,io.BytesIO(raw))
    raw=json.dumps(manifest,indent=2).encode();info=tarfile.TarInfo('manifest.json');info.size=len(raw);t.addfile(info,io.BytesIO(raw))
print(target.name,hashlib.sha256(target.read_bytes()).hexdigest(),len(manifest),flush=True)
