"""30-minute real camera/STT stress run. No ESP32, motors, cloud LLM, or audio retention."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import threading
import time

from lab import Lab,browser_loads,ROOT


def fault_checks(lab,raw):
    import psutil
    rows=[]
    def infer(case):
        result=lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')
        row={'case':case,**result};rows.append(row);lab.log.emit('fault_result',**row)
        return result
    before=lab.voice.status()['worker'];pid=before['pid']
    if pid:
        proc=psutil.Process(pid);assert proc.ppid()==lab.proc.pid
        proc.kill();proc.wait(3)
    rows.append({'case':'idle_death_status','worker':lab.voice.status()['worker']})
    infer('idle_death_first_retry')
    outputs=[]
    job=threading.Thread(target=lambda:outputs.append(infer('active_death_request')));job.start()
    deadline=time.monotonic()+3
    while not lab.voice.status()['busy'] and time.monotonic()<deadline:time.sleep(.01)
    busy=lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')
    rows.append({'case':'one_slot_busy',**busy})
    pid=lab.voice.worker_pid;proc=psutil.Process(pid);assert proc.ppid()==lab.proc.pid
    proc.kill();proc.wait(3);job.join(6)
    assert not job.is_alive()
    rows.append({'case':'services_after_active_death','state':lab.request('/api/state'),
                 'agent':lab.command('agent_message',text='현재 로봇 상태 알려줘'),'estop':lab.command('estop')})
    infer('active_death_retry')
    previous=lab.voice.timeout_s
    lab.voice.timeout_s=.2
    timed=infer('injected_short_deadline')
    lab.voice.timeout_s=previous
    infer('timeout_retry')
    expected={'idle_death_first_retry':200,'active_death_request':503,'active_death_retry':200,
              'injected_short_deadline':504,'timeout_retry':200,'one_slot_busy':429}
    for row in rows:
        if row['case'] in expected:assert row['http']==expected[row['case']],row
    for row in rows:
        if row['case']=='services_after_active_death':
            assert all(row[key]['http']==200 for key in ('state','agent','estop'))
    (lab.out/'faults.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')


def browser_fault_checks(lab):
    from playwright.sync_api import sync_playwright
    result={'scope':'real browser and internal microphone; USB disconnect simulated in unit tests only'}
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-background-networking'])
        context=browser.new_context(permissions=['microphone'])
        page=context.new_page();page.add_init_script("""window.__tracks=[];const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
          navigator.mediaDevices.getUserMedia=async c=>{let s=await get(c);window.__tracks.push(...s.getTracks());return s;};""")
        page.goto(f'http://{lab.authority}')
        def wait(expression,timeout=10):
            end=time.monotonic()+timeout
            while time.monotonic()<end:
                if page.evaluate(expression):return True
                page.wait_for_timeout(100)
            return False
        assert wait("!document.getElementById('voice-record').disabled")
        page.locator('#voice-record').click()
        assert wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
        second=context.new_page();second.goto(f'http://{lab.authority}');second.bring_to_front()
        page.wait_for_timeout(600)
        result['visibility_transition_observed']=page.evaluate('document.hidden')
        result['hidden_capture_released']=page.evaluate("window.__tracks.every(t=>t.readyState==='ended')")
        page.bring_to_front();page.wait_for_timeout(200)
        result['reactivated_no_auto_record']=page.locator('#voice-state').get_attribute('data-state')=='IDLE'
        result['two_tabs_state_http']=lab.request('/api/state')['http']
        # Automation may keep all targets active. Do not count that as a native hide test.
        if not result['visibility_transition_observed']:
            result['hidden_capture_released']='UNVERIFIED: document.hidden never became true'
            result['reactivated_no_auto_record']='UNVERIFIED: no native hide transition'
        page.evaluate('window.DIGVoice.cancel()')
        page.locator('#voice-record').click()
        assert wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
        cdp=context.new_cdp_session(page)
        context_id=cdp.send('Target.getTargetInfo')['targetInfo']['browserContextId']
        cdp.send('Browser.setPermission',{'permission':{'name':'microphone'},'setting':'denied',
            'origin':f'http://{lab.authority}','browserContextId':context_id})
        result['revoked_tracks_released']=wait("window.__tracks.every(t=>t.readyState==='ended')",5)
        result['revoked_ui_state']=page.locator('#voice-state').get_attribute('data-state')
        page.reload();result['reload_app_ready']=wait("typeof renderPlan==='function'")
        # Restore only this isolated browser context, then check TTS/capture conflict.
        context.grant_permissions(['microphone'])
        page.locator('[data-page="settings"]').click()
        assert wait("speechSynthesis.getVoices().some(v=>v.lang.startsWith('ko'))")
        page.locator('#voice-tts-enabled').check()
        page.evaluate("window.DIGVoice.observeAgent({messages:[]});window.DIGVoice.observeAgent({messages:[{role:'assistant',content:'한국어 음성 응답과 마이크 충돌을 확인합니다. 확인합니다. 확인합니다.'}]})")
        result['tts_began']=wait('speechSynthesis.speaking',3)
        page.locator('[data-page="ai"]').click();page.locator('#voice-record').click()
        assert wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
        result['tts_stopped_for_microphone']=not page.evaluate('speechSynthesis.speaking')
        page.locator('#estop').click()
        result['estop_releases_capture']=wait("window.__tracks.every(t=>t.readyState==='ended')")
        result['estop_latched']=lab.engine.c.estop_latched
        browser.close()
    (lab.out/'browser-faults.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    lab.log.emit('browser_faults',**result)
    return result


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=int,default=1800)
    parser.add_argument('--out',type=Path,default=ROOT/'.tmp/voice-phase3/final')
    args=parser.parse_args()
    if args.seconds<1800:parser.error('The requested acceptance run must last at least 1800 seconds')
    lab=Lab(args.out);lab.start()
    started=time.monotonic();deadline=started+args.seconds
    sources=['python_controller/web_dashboard.py','python_controller/voice/voice_service.py','python_controller/voice/transcriber.py','python_controller/web/voice.js','python_controller/web/app.js']
    hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in sources}
    summary={'started_wall':time.time(),'duration_required_seconds':args.seconds,'source_hashes':hashes,
             'stt_primary':[],'loads':[],'faults_complete':False,'errors':[]}
    stop_jobs=threading.Event();primary_done=threading.Event()
    try:
        from python_controller.voice.transcriber import decode_audio
        sys.path.insert(0,str(ROOT/'docs/verification/voice_phase2'))
        from model_benchmark import wav_bytes
        cases=json.loads((ROOT/'.tmp/voice-phase2/tts/manifest.json').read_text(encoding='utf-8-sig'))['files']
        raw=[wav_bytes(decode_audio((ROOT/'.tmp/voice-phase2/tts'/x['file']).read_bytes())) for x in cases]
        def inference_jobs():
            try:
                for model in ('base','small'):
                    for i in range(50):
                        if stop_jobs.is_set():return
                        index=i%len(cases)
                        result=lab.request('/api/voice/transcribe',raw[index],mime='audio/wav',model=model)
                        row={'index':len(summary['stt_primary'])+1,'model':model,'case':cases[index]['file'],
                             'reference':cases[index]['reference'],**result}
                        summary['stt_primary'].append(row);lab.log.emit('stt_primary',**row)
                        if row['http']!=200:summary['errors'].append({'stage':'primary_stt',**row})
                        if len(summary['stt_primary'])%10==0:print('STT',len(summary['stt_primary']),flush=True)
            except Exception:summary['errors'].append({'stage':'primary_thread','stack':__import__('traceback').format_exc()})
            finally:primary_done.set()
        job=threading.Thread(target=inference_jobs,name='phase3-stt-100',daemon=True);job.start()
        lab.log.emit('soak_start',required_seconds=args.seconds)
        summary['loads']=browser_loads(lab,100,fresh=True)
        next_progress=started;next_stt=time.monotonic();next_stop=time.monotonic()+30
        while time.monotonic()<deadline:
            now=time.monotonic()
            if primary_done.is_set() and not summary['faults_complete']:
                try:
                    fault_checks(lab,raw[4]);summary['browser_faults']=browser_fault_checks(lab)
                    summary['faults_complete']=True
                except Exception:
                    summary['errors'].append({'stage':'faults','stack':__import__('traceback').format_exc()})
                    summary['faults_complete']='FAILED'
            if primary_done.is_set() and now>=next_stt:
                result=lab.request('/api/voice/transcribe',raw[0],mime='audio/wav',model='small')
                lab.log.emit('soak_stt',**result);next_stt=time.monotonic()+10
                if result['http']!=200:summary['errors'].append({'stage':'soak_stt',**result})
            if now>=next_stop:
                lab.radar_mode='EVADE';lab.epoch+=1
                result=lab.command('estop');lab.log.emit('periodic_estop',**result)
                agent=lab.command('agent_message',text='현재 로봇 상태 알려줘');lab.log.emit('periodic_agent',**agent)
                lab.radar_mode='CLEAR';next_stop=now+30
            if now>=next_progress:
                print('SOAK',round(now-started), 'STT',len(summary['stt_primary']),'LOAD_OK',sum(x['initialized'] for x in summary['loads']),'ERRORS',len(summary['errors']),flush=True)
                (lab.out/'progress.json').write_text(json.dumps({'elapsed_seconds':now-started,'stt':len(summary['stt_primary']),'loads':len(summary['loads']),'errors':summary['errors']},ensure_ascii=False,indent=2),encoding='utf-8')
                next_progress=now+30
            time.sleep(.5)
        stop_jobs.set();job.join(35)
        summary['elapsed_seconds']=time.monotonic()-started
        summary['final_state']={'client_none':lab.engine.client is None,'executing':lab.engine.language.executing,
            'control_error':lab.engine.control_error,'worker':lab.voice.status(),'camera':lab.camera_state(),
            'actions':dict(lab.actions),'audit_blocks':dict(lab.audit_blocks)}
        assert summary['elapsed_seconds']>=1800
        assert len(summary['loads'])==100 and len(summary['stt_primary'])==100
        assert all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==h for p,h in hashes.items()),'Source changed during acceptance run'
        lab.log.emit('soak_end',elapsed_seconds=summary['elapsed_seconds'])
    finally:
        stop_jobs.set();lab.close()
        (args.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('COMPLETED',summary.get('elapsed_seconds'),flush=True)


if __name__=='__main__':main()
