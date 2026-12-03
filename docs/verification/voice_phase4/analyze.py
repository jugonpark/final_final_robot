"""P50/P95/P99/max from real stage timestamps; no timestamp repair."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'voice_phase3'))
from analyze_run import analyze


def stats(values):
    values=sorted(x for x in values if x is not None)
    def percentile(q):
        if not values:return None
        at=(len(values)-1)*q;i=int(at)
        return values[i]+(values[min(i+1,len(values)-1)]-values[i])*(at-i)
    return {'n':len(values),'p50':percentile(.5),'p95':percentile(.95),'p99':percentile(.99),'max':max(values) if values else None}


def display_rates(records):
    return [1/(b['mono']-a['mono']) for a,b in zip(records,records[1:]) if b['mono']>a['mono']]


def summarize(path):
    rows=[json.loads(x) for x in path.open(encoding='utf-8')]
    resource_path=path.parent/'resources.jsonl'
    if resource_path.exists():rows.extend(json.loads(x) for x in resource_path.open(encoding='utf-8'))
    get=lambda name:[r for r in rows if r['event']==name]
    starts=get('trial_start')+get('acceptance_start');begin=starts[0]['mono'] if starts else 0
    samples=[s for s in get('sample') if s['mono']>=begin]
    mode_changes=get('mode')
    def mode_at(at):
        return next((r['mode'] for r in reversed(mode_changes) if r['mono']<=at),'follow')
    ticks=[t for s in samples for t in s['ticks'] if t['at']>=begin]
    result={'source':str(path),'modes':{},'settings':get('settings'),'events':len(rows)}
    for mode in ('follow','direct'):
        vision=[r for r in get('vision') if r['mode']==mode and r['mono']>=begin]
        consume=[r for r in get('consume') if r['mode']==mode and r['mono']>=begin]
        stt=[r for r in get('trial_stt')+get('acceptance_stt') if r['mode']==mode]
        details=[r for r in get('resource_detail') if r['mode']==mode and r['mono']>=begin]
        intervals=[(b['published']-a['published'])*1000 for a,b in zip(vision,vision[1:])]
        result['modes'][mode]={'vision_frames':len(vision),'inference_interval_ms':stats(intervals),
            'inference_average_fps':(len(vision)-1)/(vision[-1]['published']-vision[0]['published']) if len(vision)>1 else None,
            'inference_fps':stats([1000/x for x in intervals if x>0]),
            'stage_ms':{name:stats([(r[right]-r[left])*1000 for r in vision if r.get(right) is not None and r.get(left) is not None])
                for name,left,right in [('capture_to_inference','captured','inference_started'),('yolo','inference_started','yolo_completed'),
                    ('mediapipe','mediapipe_started','mediapipe_completed'),('publish_delay','mediapipe_completed','published'),('publish_age','captured','published')]},
            'capture_read_ms':stats([(r.get('metrics') or {}).get('capture_ms') for r in vision]),
            'mailbox_wait_estimate_ms':stats([(r.get('metrics') or {}).get('queue_ms') for r in vision]),
            'capture_fps':stats([(r.get('metrics') or {}).get('capture_fps') for r in vision]),
            'consume_age_ms':stats([r['age_ms'] for r in consume]),'consume_after_completion_ms':stats([(r['mono']-r['completed'])*1000 for r in consume]),
            'fresh':sum(bool(r['fresh']) for r in consume),'consumes':len(consume),
            'stale_nonzero_safe':[r for r in consume if not r['fresh'] and any(r['safe'].values())],
            'stt_status':dict(Counter(str(r['http']) for r in stt)),'stt_seconds':stats([r['seconds'] for r in stt]),
            'core_cpu_percent':[stats([r['cores'][i] for r in details]) for i in range(len(details[0]['cores']))] if details else [],
            'process_cpu_one_core_percent':stats([p['cpu_percent_one_core'] for r in details for p in r['processes']]),
            'python_cpu_host_percent':stats([sum(p['cpu_percent_one_core'] for p in r['processes'] if p.get('group','python')=='python')/len(r['cores']) for r in details]),
            'browser_cpu_host_percent':stats([sum(p['cpu_percent_one_core'] for p in r['processes'] if p.get('group')=='browser_helper')/len(r['cores']) for r in details]),
            'resource_sampling_ms':stats([r.get('sampling_ms') for r in details]),
            'rss_tree_MiB':stats([sum(p['rss'] for p in r['processes'] if p.get('group','python')=='python')/1024**2 for r in details])}
        camera_rates=[]
        mode_samples=[s for s in samples if mode_at(s['mono'])==mode]
        for a,b in zip(mode_samples,mode_samples[1:]):
            av=a.get('camera',{}).get('capture_version');bv=b.get('camera',{}).get('capture_version')
            if av is not None and bv is not None:camera_rates.append((bv-av)/(b['mono']-a['mono']))
        result['modes'][mode]['capture_fps_sampled']=stats(camera_rates)
        first={}
        for r in consume:first.setdefault(r['captured'],r)
        result['modes'][mode]['publication_to_first_consume_ms']=stats([(first[r['captured']]['mono']-r['published'])*1000 for r in vision if r['captured'] in first and first[r['captured']]['mono']>=r['published']])
    result['control_period_ms']=stats([(b['at']-a['at'])*1000 for a,b in zip(ticks,ticks[1:])])
    result['control_work_ms']=stats([t['work_ms'] for t in ticks])
    result['lock_wait_ms']=stats([w['wait_ms'] for s in samples for w in s['lock_waits']])
    heart=[r for r in get('heartbeat_client') if r['mono']>=begin and 'test_injected' not in r]
    result['heartbeat_rtt_ms']=stats([r['seconds']*1000 for r in heart])
    result['heartbeat_probe_interval_ms']=stats([(b['mono']-a['mono'])*1000 for a,b in zip(heart,heart[1:])])
    result['heartbeat_http']=dict(Counter(str(r['http']) for r in heart))
    bh=get('browser_heartbeat');result['browser_heartbeat_rtt_ms']=stats([r.get('ms') for r in bh])
    result['browser_heartbeat_failures']=[r for r in bh if r.get('error') or r.get('status',200)!=200]
    transport_heart=[r for r in get('mock_tx') if r['packet']['type']=='heartbeat']
    result['mock_heartbeat_interval_ms']=stats([(b['mono']-a['mono'])*1000 for a,b in zip(transport_heart,transport_heart[1:])])
    result['mock_tx_types']=dict(Counter(r['packet']['type'] for r in get('mock_tx')))
    result['server_exceptions']=get('server_exception');result['control_errors']=[s['control_error'] for s in samples if s['control_error']]
    result['camera_off_samples']=sum(s['camera']['status']=='off' for s in samples)
    for event in ('browser_heartbeat','heartbeat_arrival','operator_updated','mock_tx','mock_rx','mock_stop','display'):
        records=get(event);result[event]={'n':len(records),'interval_ms':stats([(b['mono']-a['mono'])*1000 for a,b in zip(records,records[1:])])}
        if event=='mock_stop':result[event]['rtt_ms']=stats([r.get('ms') for r in records])
        if event=='display':result[event]['fps']=stats(display_rates(records))
    result['end']=get('acceptance_end')+get('trial_end');result['closed']=get('closed')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('events',type=Path);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    result=summarize(a.events);a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('settings','modes')},ensure_ascii=False))
