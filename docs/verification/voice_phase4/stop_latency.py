"""Real HTTP ESTOP -> new stationary STOP barrier -> trusted in-memory STOPPED evidence."""
import json
import threading
import time
from measure import MeasuredLab,ROOT
from mock_transport import attach

if __name__=='__main__':
    out=ROOT/'.tmp/voice-phase4/stop-latency';lab=MeasuredLab(out);session=None;results=[]
    try:
        lab.start();session,wire=attach(lab)
        raw=(ROOT/'.tmp/voice-phase2/tts/ko-05.wav').read_bytes()
        warm=lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')
        assert warm['http']==200,warm
        # Use the existing fresh CLEAR + verified STOP rearm path; never arm motion.
        lab.engine.rearm_radar()
        time.sleep(3)
        inference=[];job=threading.Thread(target=lambda:inference.append(lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')))
        job.start();deadline=time.monotonic()+2
        while not lab.voice.status()['busy'] and time.monotonic()<deadline:time.sleep(.005)
        for i in range(3):
            session.stop('PHASE4_NEW_STOP_BARRIER')
            started=time.monotonic();busy=lab.voice.status()['busy']
            response=lab.command('estop');deadline=started+.85
            state=session.snapshot()
            while time.monotonic()<deadline and not (state['stop_verified'] and state['stop_requested_at']>=started):
                time.sleep(.005);state=session.snapshot()
            row={'case':i+1,'stt_busy':busy,'http':response['http'],'http_ms':response['seconds']*1000,
                'stop_ms':(time.monotonic()-started)*1000,'fresh_stop_verified':bool(state['stop_verified'] and state['stop_requested_at']>=started),
                'stop_seq':state['stop_seq'],'rx_seq':(state['telemetry'] or {}).get('last_seq')}
            results.append(row)
        job.join(35)
        assert inference and inference[0]['http']==200,inference
        assert all(r['http']==200 and r['fresh_stop_verified'] and r['stt_busy'] for r in results),results
        assert wire.motion_attempts==0
        from analyze import stats
        tx=[json.loads(s) for s in (out/'events.jsonl').open(encoding='utf-8')]
        heart=[r['mono'] for r in tx if r['event']=='mock_tx' and r['packet']['type']=='heartbeat']
        extra={'scope':'stationary protocol-v1 memory transport, existing radar rearm path, never armed',
            'heartbeat_intervals_ms':stats([(b-a)*1000 for a,b in zip(heart,heart[1:])]),
            'motion_attempts':wire.motion_attempts,'transport_period_s':session.cfg['communication']['send_period_s'],
            'actual_guard_timeout_s':session.guard.timeout,'operator_ui_lease_s':session.cfg['motor_test']['ui_lease_s']}
        (out/'heartbeat-results.json').write_text(json.dumps(extra,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(results,ensure_ascii=False))
    finally:
        if session:session.stop_and_release();lab.engine.client=None
        lab.close();(out/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
