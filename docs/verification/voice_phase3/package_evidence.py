"""Copy measurement evidence and losslessly compress raw journals; never copies audio/secrets."""
import gzip
import hashlib
import json
from pathlib import Path
import shutil

ROOT=Path(__file__).resolve().parents[3]
source=ROOT/'.tmp/voice-phase3';target=Path(__file__).resolve().parent/'artifacts'
target.mkdir(exist_ok=True)
index=[]
files=['final/events.jsonl','final/worker.jsonl','pilot/events.jsonl','queue64/events.jsonl',
    'final/summary.json','final/faults.json','measurements.json','pilot-analysis.json','queue64-analysis.json',
    'evaluation-100.json','human-unverified.json','native-browser.json','interactive-checks.json',
    'interactive-checks.log','interactive-checks-retry.json','interactive-checks-retry.log','concurrent-http.json',
    'baseline.log','baseline.xml','final-regression.log','final-regression.xml','regression-summary.json',
    'startup-red.log','worker-red.log','worker-recovery-red.log','worker-green.log','target-green.log',
    'evaluation-red.log','evaluation-green.log','frozen-source-hashes.json','final-run.log','environment-checks.json',
    'camera-repeat.json','camera-repeat.log','camera-repeat/events.jsonl','camera-repeat/worker.jsonl',
    'console-loads.jsonl','console-loads.log','audio-devices.json','recognition-100.csv']
for name in files:
    path=source/name
    if not path.is_file():continue
    raw=path.read_bytes();output=target/name.replace('/','-')
    if path.suffix=='.jsonl':
        output=output.with_suffix(output.suffix+'.gz')
        with gzip.GzipFile(filename=str(output),mode='wb',mtime=0) as f:f.write(raw)
    else:shutil.copyfile(path,output)
    index.append({'source':'.tmp/voice-phase3/'+name,'artifact':output.name,'raw_bytes':len(raw),
        'raw_sha256':hashlib.sha256(raw).hexdigest(),'artifact_sha256':hashlib.sha256(output.read_bytes()).hexdigest()})
(target/'artifact-index.json').write_text(json.dumps(index,ensure_ascii=False,indent=2),encoding='utf-8')
print('Packaged',len(index),'artifacts',sum(p.stat().st_size for p in target.iterdir()),'bytes')
