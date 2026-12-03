"""Fault injection OUTSIDE normal trials; actual HTTP/STT, stationary memory STOP only."""
import json
import threading
import time
import traceback
from run import TraceLab, ROOT, attach


def main():
    from playwright.sync_api import sync_playwright
    import sys
    sys.path.insert(0,str(ROOT/'docs/verification/voice_phase3'))
    from stress_run import fault_checks
    out=ROOT/'.tmp/voice-phase5/faults';lab=TraceLab(out,isolated=True);session=None;browser=None
    results={'scope':'intentional faults, excluded from normal metrics; no physical UDP','stops':[]}
    try:
        lab.start();session,wire=attach(lab)
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                headless=True,args=['--disable-background-networking'])
            context=browser.new_context();context.add_init_script((ROOT/'docs/verification/voice_phase5/trace.js').read_text())
            page=context.new_page();page.goto('http://'+lab.authority)
            assert lab.browser_ready.wait(10)
            raw=(ROOT/'.tmp/voice-phase2/tts/ko-05.wav').read_bytes()
            warm=lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')
            results['cold_request']=warm
            # Retain cold-start failure, but allow a subsequent request for the fault protocol.
            if warm['http']!=200:
                warm=lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')
                results['cold_retry']=warm
            assert warm['http']==200,warm
            lab.engine.rearm_radar()
            for i in range(3):
                inference=[]
                job=threading.Thread(target=lambda:inference.append(lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')))
                job.start();deadline=time.monotonic()+3
                while not lab.voice.status()['busy'] and time.monotonic()<deadline:page.wait_for_timeout(5)
                session.stop('PHASE5_NEW_STOP_BARRIER')
                started=time.monotonic();busy=lab.voice.status()['busy'];version=lab.web.stream.results.version
                response=lab.command('estop');deadline=started+.85;state=session.snapshot()
                while time.monotonic()<deadline and not (state['stop_verified'] and state['stop_requested_at']>=started):
                    page.wait_for_timeout(5);state=session.snapshot()
                row=dict(case=i+1,stt_busy=busy,http=response['http'],http_ms=response['seconds']*1000,
                    stop_ms=(time.monotonic()-started)*1000,fresh_stop_verified=bool(state['stop_verified'] and state['stop_requested_at']>=started),
                    stop_seq=state['stop_seq'],rx_seq=(state['telemetry'] or {}).get('last_seq'),vision_version=version)
                results['stops'].append(row);lab.log.emit('fault_stop',**row)
                job.join(35);row['stt_result']=inference
                row['vision_version_after']=lab.web.stream.results.version
                assert busy and row['fresh_stop_verified'] and response['http']==200,row
                assert inference and inference[0]['http']==200,inference
            fault_checks(lab,raw)
            results['worker_faults']='PASS: raw faults.json retained'
            # Exercise actual vision-worker death outside the normal workload.
            import psutil
            stream=lab.web.stream;pid=stream.worker_pid;proc=psutil.Process(pid)
            assert proc.ppid()==lab.proc.pid
            proc.kill();proc.wait(3);deadline=time.monotonic()+8
            while not stream.error and time.monotonic()<deadline:page.wait_for_timeout(10)
            results['vision_worker_death']=dict(error=stream.error,state=lab.request('/api/state'),
                agent=lab.command('agent_message',text='현재 로봇 상태 알려줘'),estop=lab.command('estop'))
            assert stream.error and all(results['vision_worker_death'][k]['http']==200 for k in ('state','agent','estop'))
            lab.command('camera_power',viewer='a'*32,enabled=False);page.wait_for_timeout(300)
            lab.command('camera_power',viewer='a'*32,enabled=True);deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                current=lab.web.stream
                if current is not None and current.latest() is not None:break
                page.wait_for_timeout(50)
            results['vision_manual_restart']=bool(lab.web.stream and lab.web.stream.latest())
            assert results['vision_manual_restart']
            page.wait_for_timeout(500);old_until=lab.web.operator_until;old_notice=lab.engine.notice
            started=time.monotonic();context.set_offline(True);page.wait_for_timeout(2300)
            expired=lab.web.operator_until is None;state=session.snapshot()
            results['operator_offline']=dict(started_s=started,previous_deadline_s=old_until,
                observed_s=time.monotonic(),expired=expired,estop_latched=lab.engine.c.estop_latched,
                notice=lab.engine.notice,notice_changed=lab.engine.notice!=old_notice,
                manual_hold=lab.web.manual_hold,pending=lab.engine.pending,stop_verified=state['stop_verified'])
            assert expired and lab.engine.c.estop_latched and state['stop_verified'],results['operator_offline']
            context.set_offline(False);page.wait_for_timeout(600)
            results['recovered_operator']=bool(lab.web.operator_ready)
            results['latch_retained_after_reconnect']=bool(lab.engine.c.estop_latched)
            assert results['recovered_operator'] and results['latch_retained_after_reconnect']
            results['motion_attempts']=wire.motion_attempts;assert wire.motion_attempts==0
            browser.close();browser=None
    except Exception:
        results['failure']=traceback.format_exc()
        raise
    finally:
        if browser:
            try:browser.close()
            except Exception as exc:results['browser_cleanup_error']=str(exc)
        if session:results['release']=session.stop_and_release();lab.engine.client=None
        lab.close();(out/'results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')


if __name__=='__main__':main()
