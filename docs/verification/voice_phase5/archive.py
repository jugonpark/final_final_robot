"""Lossless measurement archive with hashes; excludes tools, caches and browser profiles."""
import gzip
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3]
SOURCE=ROOT/'.tmp/voice-phase5'
TARGET=ROOT/'docs/verification/voice_phase5/artifacts'


def main():
    entries=[]
    for p in sorted(SOURCE.rglob('*')):
        relative=p.relative_to(SOURCE)
        if not p.is_file() or any(part in ('profiler','__pycache__') for part in relative.parts):continue
        if relative.as_posix()=='archive-result.log':continue  # This command's live stdout is not measurement input.
        if p.suffix not in ('.json','.jsonl','.gz','.log','.txt','.xml','.patch'):continue
        target=TARGET/(str(relative)+('.gz' if p.suffix!='.gz' else ''))
        target.parent.mkdir(parents=True,exist_ok=True);digest=hashlib.sha256();size=0
        with p.open('rb') as src:
            opener=target.open('wb') if p.suffix=='.gz' else gzip.GzipFile(filename=str(target),mode='wb',mtime=0)
            with opener as dst:
                while block:=src.read(1024*1024):digest.update(block);size+=len(block);dst.write(block)
        original=digest.hexdigest();check=hashlib.sha256()
        opener=target.open('rb') if p.suffix=='.gz' else gzip.open(target,'rb')
        with opener as src:
            while block:=src.read(1024*1024):check.update(block)
        assert check.hexdigest()==original,p
        entries.append(dict(path=str(relative).replace('\\','/'),original_bytes=size,original_sha256=original,
            artifact=str(target.relative_to(TARGET)).replace('\\','/'),artifact_bytes=target.stat().st_size,
            artifact_sha256=hashlib.sha256(target.read_bytes()).hexdigest()))
    (TARGET/'index.json').write_text(json.dumps(entries,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(files=len(entries),original_bytes=sum(r['original_bytes'] for r in entries),
        artifact_bytes=sum(r['artifact_bytes'] for r in entries))))


if __name__=='__main__':main()
