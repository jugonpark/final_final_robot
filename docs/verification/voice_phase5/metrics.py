"""Join by request ID, never subtract browser/CDP clocks from server clocks."""
import argparse
from bisect import bisect_left,bisect_right
from collections import defaultdict,Counter
import gzip
import json
from pathlib import Path


def stats(values):
    a=sorted(v for v in values if v is not None)
    def q(p):
        if not a:return None
        f=(len(a)-1)*p;i=int(f);return a[i]+(a[min(i+1,len(a)-1)]-a[i])*(f-i)
    return dict(n=len(a),p50=q(.5),p95=q(.95),p99=q(.99),max=max(a) if a else None)


def summarize(folder):
    # Skip large stationary telemetry packets and duplicate wrapper diagnostics.
    # This does not exclude failed measurements; it bounds analysis-only RAM use.
    wanted={'normal_start','normal_end','normal_failed','browser_trace','server_trace','network','network_failed','mock_tx','mock_rx',
        'lease_update','lease_expired','sample','vision','consume','stale_consume','browser_load',
        'primary_stt','soak_stt','request_end','gc_interval','observer_error','browser_exception','closed'}
    rows=[];event_rows=defaultdict(list)
    for s in (folder/'events.jsonl').open(encoding='utf-8'):
        r=json.loads(s)
        if r['event'] in ('mock_tx','mock_rx'):
            r={k:r[k] for k in ('event','mono')}|{'packet_type':r['packet']['type']}
        if r['event'] in wanted:rows.append(r);event_rows[r['event']].append(r)
    get=lambda event:event_rows[event]
    begin=get('normal_start')[0]['mono'];end=get('normal_end')
    failure=get('normal_failed')
    if end:stop=end[0]['mono'];boundary='normal_end'
    elif failure:stop=failure[0]['mono'];boundary='normal_failed'
    else:
        # Old failed run predates the explicit failure marker. Preserve all raw
        # data, and mark the first observed continuity failure as its cutoff.
        lost=[r['mono'] for r in get('sample') if r['mono']>=begin and
            (r['camera']['status']=='off' or r['control_error'])]
        stop=min(lost) if lost else rows[-1]['mono'];boundary='first_observed_camera_or_control_loss' if lost else 'last_record_incomplete'
    browser=defaultdict(list);server=defaultdict(list);network=defaultdict(list)
    for r in rows:
        rid=r.get('rid')
        if not rid:continue
        if r['event']=='browser_trace':browser[rid].append(r)
        elif r['event']=='server_trace':server[rid].append(r)
        elif r['event'] in ('network','network_failed'):network[rid].append(r)
    failed=[];browser_rtt=[];normal_browser_rtt=[];header_rtt=[];body_ms=[];server_ms=[];wait_ms=[];unused_aborts=0;echo_bad=0
    for rid,events in browser.items():
        stages={r['stage']:r for r in sorted(events,key=lambda r:r['browser_ms'])}
        call=stages.get('fetch_call');done=stages.get('body_end');headers=stages.get('response_headers')
        error=stages.get('fetch_error') or stages.get('body_error')
        if not call:continue
        if done:browser_rtt.append(done['browser_ms']-call['browser_ms'])
        elif error:browser_rtt.append(error['browser_ms']-call['browser_ms'])
        if headers:
            header_rtt.append(headers['browser_ms']-call['browser_ms']);echo_bad+=headers['echoed_id']!=rid
            if done:body_ms.append(done['browser_ms']-headers['browser_ms'])
        if done and stages.get('abort') and stages['abort']['browser_ms']>done['browser_ms']:unused_aborts+=1
        ss={r['stage']:r for r in server[rid]}
        header_time=ss.get('headers_received',{}).get('parse_ended_s')
        in_normal=header_time is not None and begin<=header_time<=stop
        if in_normal and (done or error):normal_browser_rtt.append((done or error)['browser_ms']-call['browser_ms'])
        if 'control_lock' in ss:wait_ms.append((ss['control_lock']['after_s']-ss['control_lock']['before_s'])*1000)
        if 'headers_received' in ss and 'response_write' in ss:
            server_ms.append((ss['response_write']['after_s']-ss['headers_received']['parse_ended_s'])*1000)
        if error:
            classification=('pre_server_network_or_browser_queue' if 'headers_received' not in ss else
                'control_lock_wait' if 'control_lock' in ss and (ss['control_lock']['after_s']-ss['control_lock']['before_s'])*1000>500 else
                'server_response_delay' if 'response_write' in ss and (ss['response_write']['after_s']-ss['headers_received']['parse_ended_s'])*1000>=700 else
                'pre_handler_or_delivery_delay_unresolved' if 'response_write' in ss else 'server_incomplete')
            tasks=[r for r in get('browser_trace') if r['stage']=='longtask' and r['start_ms']<error['browser_ms'] and r['start_ms']+r['duration_ms']>call['browser_ms']]
            failed.append(dict(rid=rid,classification=classification,server_received_in_normal=in_normal,
                server_received_offset_s=header_time-begin if header_time is not None else None,
                browser_events=events,server_events=server[rid],network=network[rid],overlapping_longtasks=tasks))
    timers=[r for r in get('browser_trace') if r['stage']=='timer']
    calls=sorted((r['browser_ms'] for r in get('browser_trace') if r['stage']=='fetch_call'))
    leases=sorted(r['server_s'] for r in get('lease_update') if r['server_s'] is not None and begin<=r['server_s']<=stop)
    samples=[r for r in get('sample') if begin<=r['mono']<=stop]
    ticks=[t for r in samples for t in r['ticks'] if begin<=t['at']<=stop]
    producer=get('vision');times=[r['published'] for r in producer]
    by_capture={r['captured']:r for r in producer}
    resources=[json.loads(s) for s in (folder/'resources.jsonl').open(encoding='utf-8')];resource_wall=[r['wall'] for r in resources]
    modes={};stale=[]
    for mode in ('follow','direct'):
        consume=[r for r in get('consume') if by_capture.get(r['captured'],r)['mode']==mode and begin<=r['mono']<=stop]
        frames=[r for r in producer if r['mode']==mode and begin<=r['mono']<=stop]
        ages=[r['age_ms'] for r in consume];periods=[];episode=None
        for r in consume:
            if r['age_ms']>350 and episode is None:episode=r['mono']
            elif r['age_ms']<=350 and episode is not None:periods.append((r['mono']-episode)*1000);episode=None
        if episode is not None:periods.append((consume[-1]['mono']-episode)*1000)
        modes[mode]=dict(age_ms=stats(ages),above_limit=sum(v>350 for v in ages),consumes=len(consume),
            exceed_episode_ms=stats(periods),inference_fps=(len(frames)-1)/(frames[-1]['published']-frames[0]['published']) if len(frames)>1 else None,
            yolo_ms=stats((r.get('metrics') or {}).get('yolo_ms') for r in frames),mediapipe_ms=stats((r.get('metrics') or {}).get('mediapipe_ms') for r in frames),
            ipc_relay_ms=stats((r['published']-r['child_published'])*1000 for r in frames if 'child_published' in r),
            publication_to_consume_ms=stats((r['mono']-by_capture[r['captured']]['published'])*1000 for r in consume if r['captured'] in by_capture),
            stale_nonzero=sum(r['age_ms']>350 and any(r['safe'].values()) for r in consume))
        ms=[r for r in samples if consume and consume[0]['mono']<=r['mono']<=consume[-1]['mono']]
        modes[mode]['capture_fps']=stats((b['camera']['capture_version']-a['camera']['capture_version'])/(b['mono']-a['mono'])
            for a,b in zip(ms,ms[1:]) if a['camera'].get('capture_version') is not None and b['camera'].get('capture_version') is not None)
    for r in get('stale_consume'):
        if not begin<=r['mono']<=stop:continue
        i=bisect_right(times,r['mono']);k=bisect_left(resource_wall,r['wall']);near=resources[max(0,k-1):k+1]
        resource=min(near,key=lambda x:abs(x['wall']-r['wall'])) if near else None
        stale.append({**r,'producer':r.get('producer') or by_capture.get(r['captured']),
            'next_published':producer[i] if i<len(producer) else None,'resource_sample':resource,
            'resource_wall_offset_s':resource['wall']-r['wall'] if resource else None,
            'resource_limit':'wall-clock approximate sample, includes query time; not instantaneous CPU causality'})
    with gzip.open(folder/'stale-evidence.jsonl.gz','wt',encoding='utf-8') as f:
        for r in stale:f.write(json.dumps(r,ensure_ascii=False)+'\n')
    loads=get('browser_load');jobs=get('primary_stt')+get('soak_stt')
    rr=[r for r in resources if begin<=r['mono']<=stop]
    resource_metrics=dict(scope='process CPU uses one logical core=100%; sum RSS is not unique physical memory',
        cores={str(i):stats(r['cores'][i] for r in rr) for i in range(len(rr[0]['cores']))} if rr else {},
        python_cpu_one_core_percent=stats(sum(p['cpu_percent_one_core'] for p in r['processes'] if p['group']=='python') for r in rr),
        python_rss_mb=stats(sum(p['rss'] for p in r['processes'] if p['group']=='python')/1048576 for r in rr),
        python_threads_max=max((p['threads'] for r in rr for p in r['processes'] if p['group']=='python'),default=None),
        sample_query_ms=stats(r['sampling_ms'] for r in rr))
    arrivals=sorted(r['parse_ended_s'] for r in get('server_trace') if r['stage']=='headers_received' and begin<=r['parse_ended_s']<=stop)
    endpoints=defaultdict(list)
    concurrency=[]
    for r in get('request_end'):
        if not begin<=r['started_s']<=stop:continue
        path=r['path'] or 'UNPARSED';kind='static' if path in ('/','/app.js','/voice.js','/style.css') else path.split('?')[0]
        endpoints[kind].append((r['ended_s']-r['started_s'])*1000)
        concurrency.extend(((r['started_s'],1),(r['ended_s'],-1)))
    current=peak=0
    for _,delta in sorted(concurrency):current+=delta;peak=max(peak,current)
    tx=[r for r in get('mock_tx') if begin<=r['mono']<=stop];rx=[r for r in get('mock_rx') if begin<=r['mono']<=stop]
    hb=[r for r in tx if r['packet_type']=='heartbeat']
    intervals=lambda items:[(b['mono']-a['mono'])*1000 for a,b in zip(items,items[1:])]
    result=dict(scope='browser/CDP/server durations separate; request ID only joins domains; all failed requests retained',
        observed_seconds=stop-begin,complete=bool(end),boundary=boundary,heartbeat=dict(requests=len(calls),failures=failed,
            failures_server_normal=sum(r['server_received_in_normal'] for r in failed),
            browser_total_normal_server_window_ms=stats(normal_browser_rtt),
            browser_total_ms=stats(browser_rtt),browser_headers_ms=stats(header_rtt),browser_body_ms=stats(body_ms),
            timer_lag_ms=stats(r['lag_ms'] for r in timers),timer_skipped=sum(r['skipped'] for r in timers),
            fetch_interval_ms=stats(b-a for a,b in zip(calls,calls[1:])),server_after_headers_ms=stats(server_ms),control_lock_ms=stats(wait_ms),
            lease_update_interval_ms=stats((b-a)*1000 for a,b in zip(leases,leases[1:])),
            renewal_gaps_over_motor_ui_250ms=sum(b-a>.25 for a,b in zip(leases,leases[1:])),
            server_arrival_interval_ms=stats((b-a)*1000 for a,b in zip(arrivals,arrivals[1:])),
            lease_expiries=[r for r in get('lease_expired') if begin<=r['observed_s']<=stop],
            lease_expiries_outside_normal=[r for r in get('lease_expired') if not begin<=r['observed_s']<=stop],
            unpaired_requests=sum(rid not in server for rid in browser if any(r['stage']=='fetch_call' for r in browser[rid])),
            echo_mismatch=echo_bad,completed_signal_expirations=unused_aborts),modes=modes,
        video_age_ms=stats(r['age_ms'] for r in get('consume') if begin<=r['mono']<=stop),
        warmup_video_age_ms=stats(r['age_ms'] for r in get('consume') if r['mono']<begin),
        control_interval_ms=stats((b['at']-a['at'])*1000 for a,b in zip(ticks,ticks[1:])),control_work_ms=stats(t['work_ms'] for t in ticks),
        control_errors=[r['control_error'] for r in samples if r['control_error']],resources=resource_metrics,
        mock_transport=dict(tx_interval_ms=stats(intervals(tx)),heartbeat_tx_interval_ms=stats(intervals(hb)),
            rx_interval_ms=stats(intervals(rx)),tx_types=dict(Counter(r['packet_type'] for r in tx)),
            tx_gaps_over_legacy_300ms=sum(v>300 for v in intervals(tx))),
        http_handler_ms={k:stats(v) for k,v in endpoints.items()},completed_handler_concurrency_peak=peak,
        web=dict(n=len(loads),initialized=sum(r['initialized'] for r in loads),failed=[r for r in loads if not r['initialized']],
            js_errors=sum(len(r['javascript_errors']) for r in loads),console_errors=sum(len(r.get('console_errors',[])) for r in loads)),
        stt=dict(primary=len(get('primary_stt')),statuses=dict(Counter(str(r['http']) for r in jobs)),seconds=stats(r['seconds'] for r in jobs),
            failed=[r for r in jobs if r['http']!=200]),
        gc_ms=stats((r['ended_s']-r['started_s'])*1000 for r in get('gc_interval') if begin<=r['started_s']<=stop),
        gc_gen2_ms=stats((r['ended_s']-r['started_s'])*1000 for r in get('gc_interval') if r['generation']==2 and begin<=r['started_s']<=stop),
        stale_evidence_count=len(stale),observer_errors=get('observer_error'),browser_exceptions=get('browser_exception'),closed=get('closed'))
    (folder/'metrics.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'complete':result['complete'],'seconds':result['observed_seconds'],'heartbeat_failures':len(failed),
        'lease_expiries':len(result['heartbeat']['lease_expiries']),'modes':modes},ensure_ascii=False))
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path);summarize(p.parse_args().folder)
