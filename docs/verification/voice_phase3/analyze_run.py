"""Summarize measured JSONL without hiding errors or filling missing evidence."""
import argparse
from collections import Counter
import json
from pathlib import Path
import statistics
from urllib.parse import urlparse


def stats(values):
    values=sorted(x for x in values if x is not None)
    def pct(p):
        if not values:return None
        at=(len(values)-1)*p;lo=int(at)
        return values[lo]+(values[min(lo+1,len(values)-1)]-values[lo])*(at-lo)
    return {'n':len(values),'p50':pct(.5),'p95':pct(.95),'max':max(values) if values else None}


def analyze(path):
    rows=[json.loads(line) for line in path.open(encoding='utf-8')]
    events=lambda name:[r for r in rows if r['event']==name]
    ready=events('ready');start=ready[0]['mono'] if ready else rows[0]['mono']
    samples=[s for s in events('sample') if s['mono']>=start]
    loads=events('browser_load');ticks=[t for s in samples for t in s['ticks'] if t['at']>=start]
    waits=[w for s in samples for w in s['lock_waits'] if w['at']>=start]
    http=events('http');heart=events('heartbeat_client')
    def sample_summary(items):
        frame_rates=[];inference_rates=[]
        for previous,current in zip(items,items[1:]):
            dt=current['mono']-previous['mono']
            for key,target in [('capture_version',frame_rates),('inference_version',inference_rates)]:
                a=previous['camera'].get(key);b=current['camera'].get(key)
                if a is not None and b is not None and b>=a:target.append((b-a)/dt)
        return {'samples':len(items),'cpu_tree_host_percent':stats([s['cpu_tree_host_percent'] for s in items]),
            'rss_tree_MiB':stats([s['rss_tree_bytes']/1024**2 for s in items]),
            'capture_fps_from_version':stats(frame_rates),'inference_fps_from_version':stats(inference_rates)}
    groups={}
    primary=events('stt_primary')
    calls_during=primary+events('soak_stt')
    def during_stt(row):return any(c['mono']-c['seconds']<=row['mono']<=c['mono'] for c in calls_during)
    for model in ('base','small'):
        calls=[r for r in primary if r['model']==model]
        selected=[s for s in samples if any(r['mono']-r['seconds']<=s['mono']<=r['mono'] for r in calls)]
        groups[model]=sample_summary(selected)
        model_ticks=[t for s in selected for t in s['ticks'] if t['at']>=start]
        def inside(at):return any(r['mono']-r['seconds']<=at<=r['mono'] for r in calls)
        groups[model]['control_tick_period_ms']=stats([(b['at']-a['at'])*1000 for a,b in zip(ticks,ticks[1:]) if inside(a['at']) and inside(b['at'])])
        groups[model]['frame_age_ms']=stats([t['frame_age_ms'] for t in model_ticks])
        groups[model]['perception_fresh_rate']=statistics.mean(t['perception_fresh'] for t in model_ticks) if model_ticks else None
    frames=[];last=None
    for t in ticks:
        if t['frame_timestamp'] is not None and t['frame_timestamp']!=last:
            frames.append(t['at']);last=t['frame_timestamp']
    network=[n for r in loads for n in r['network']]
    apps=[n for n in network if urlparse(n.get('url','')).path=='/app.js']
    routes={}
    for route in ('/app.js','/voice.js','/style.css','/api/state','/api/control','/api/camera','/api/voice/transcribe'):
        selected=[r for r in http if r.get('path','') and r['path'].split('?')[0]==route]
        routes[route]={'statuses':dict(Counter(str(r['status']) for r in selected)),'handler_ms':stats([r['ms'] for r in selected])}
    action_heart=[r for r in events('action') if r['action']=='operator_heartbeat']
    def intervals(items):return stats([(b['mono']-a['mono'])*1000 for a,b in zip(items,items[1:])])
    return {'source':str(path),'events':len(rows),'observed_seconds':rows[-1]['mono']-rows[0]['mono'],
        'browser':{'attempts':len(loads),'initialized':sum(r['initialized'] for r in loads),
            'load_seconds':stats([r['seconds'] for r in loads]),'js_errors':[e for r in loads for e in r['javascript_errors']],
            'navigation_errors':[r['navigation_error'] for r in loads if r['navigation_error']],
            'network_failures':[n for n in network if n.get('failure')],
            'app_statuses':dict(Counter(str(n.get('status','NO_HTTP_RESPONSE')) for n in apps)),
            'app_headers_ms':stats([n.get('headers_ms') for n in apps])},
        'resources':sample_summary(samples),'primary_model_resources':groups,'http':routes,
        'control':{'tick_period_ms':stats([(b['at']-a['at'])*1000 for a,b in zip(ticks,ticks[1:])]),
            'tick_work_ms':stats([t['work_ms'] for t in ticks]),'lock_wait_ms':stats([w['wait_ms'] for w in waits]),
            'errors':[s['control_error'] for s in samples if s['control_error']],
            'frame_age_ms':stats([t['frame_age_ms'] for t in ticks]),
            'perception_fresh_count':sum(t['perception_fresh'] for t in ticks),'ticks':len(ticks),
            'new_inference_observed_interval_ms':stats([(b-a)*1000 for a,b in zip(frames,frames[1:])])},
        'heartbeat':{'probe_interval_ms':intervals(heart),'all_server_action_interval_ms':intervals(action_heart),
            'probe_response_ms':stats([r['seconds']*1000 for r in heart]),'statuses':dict(Counter(str(r['http']) for r in heart))},
        'threads':{'python':stats([s['python_threads'] for s in samples]),'native_tree':stats([s['os_threads'] for s in samples]),
            'active_http':stats([len(s['http_active']) for s in samples])},
        'soak_stt':{'n':len(events('soak_stt')),'statuses':dict(Counter(str(r['http']) for r in events('soak_stt')))},
        'periodic_estop':{'n':len(events('periodic_estop')),'statuses':dict(Counter(str(r['http']) for r in events('periodic_estop')))},
        'periodic_estop_during_stt':{'n':sum(during_stt(r) for r in events('periodic_estop')),
            'response_ms':stats([r['seconds']*1000 for r in events('periodic_estop') if during_stt(r)])},
        'periodic_agent':{'n':len(events('periodic_agent')),'statuses':dict(Counter(str(r['http']) for r in events('periodic_agent')))},
        'server_exceptions':events('server_exception'),'end':events('soak_end'),'closed':events('closed')}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('events',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=analyze(args.events)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('http','closed')},ensure_ascii=False,indent=2))
