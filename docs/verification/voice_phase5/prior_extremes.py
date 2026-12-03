"""Reconstruct Phase 4 extremes using only server-clock events; no browser clock subtraction."""
from bisect import bisect_left,bisect_right
import json
from pathlib import Path

root=Path('.tmp/voice-phase4/accepted');producers=[];consumes=[];jobs=[];normal_start=0
for line in (root/'events.jsonl').open(encoding='utf-8'):
    r=json.loads(line)
    if r['event']=='acceptance_start':normal_start=r['mono']
    if r['event']=='vision':producers.append(r)
    elif r['event']=='consume':consumes.append(r)
    elif r['event']=='acceptance_stt':jobs.append(r)
times=[r['published'] for r in producers];by_capture={r['captured']:r for r in producers}
resources=[json.loads(line) for line in (root/'resources.jsonl').open(encoding='utf-8')]
resource_times=[r['mono'] for r in resources]
records=[];warmup=[c for c in consumes if c['mono']<normal_start];normal=[c for c in consumes if c['mono']>=normal_start]
for c in sorted(normal,key=lambda r:r['age_ms'],reverse=True)[:10]:
    i=bisect_right(times,c['mono']);k=bisect_left(resource_times,c['mono']);near=resources[max(0,k-1):k+1]
    records.append({'consume':c,'producer_of_consumed_frame':by_capture.get(c['captured']),
        'next_published_frame':producers[i] if i<len(producers) else None,
        'stt_intervals_overlapping':[r for r in jobs if r['mono']-r['seconds']<=c['mono']<=r['mono']],
        'nearest_resource_sample':min(near,key=lambda r:abs(r['mono']-c['mono'])) if near else None})
out={'scope':'Phase 4 server-side monotonic reconstruction; resource samples approximate; not a causal attribution',
     'above_350ms':sum(c['age_ms']>350 for c in normal),'consumes':len(normal),'warmup_max_age_ms':max(c['age_ms'] for c in warmup),'top10':records}
Path('.tmp/voice-phase5/phase4-extremes.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
for r in records[:3]:
    c=r['consume'];a=r['producer_of_consumed_frame'];b=r['next_published_frame']
    print('AGE',c['age_ms'],'OLD',a['metrics'] if a else None,'NEXT',b['metrics'] if b else None,'STT',bool(r['stt_intervals_overlapping']))
