"""Losslessly preserve selected measurements/logs, never profiles, raw audio, or secrets."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[3];source=ROOT/'.tmp/voice-phase4';target=Path(__file__).resolve().parent/'artifacts'
target.mkdir(exist_ok=True);index=[]
allowed={'.json','.jsonl','.log','.xml','.csv','.png','.txt'}
for p in sorted(source.rglob('*')):
    if not p.is_file() or p.suffix not in allowed or 'native-chrome-profile' in p.parts:continue
    if p.name.endswith('interim.json'):continue
    relative=p.relative_to(source);output=target/str(relative).replace('\\','-').replace('/','-');raw=p.read_bytes()
    if p.suffix=='.jsonl':
        output=output.with_suffix(output.suffix+'.gz')
        with gzip.GzipFile(filename=str(output),mode='wb',mtime=0) as f:f.write(raw)
    else:shutil.copyfile(p,output)
    index.append({'source':str(relative),'artifact':output.name,'raw_bytes':len(raw),'raw_sha256':hashlib.sha256(raw).hexdigest(),
        'artifact_sha256':hashlib.sha256(output.read_bytes()).hexdigest()})
(target/'artifact-index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8')
print('Packaged',len(index),'artifacts',sum(p.stat().st_size for p in target.iterdir()),'bytes')
