"""At least 30 minutes through real central-control paths; stationary memory transport only."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
import traceback
from measure import MeasuredLab,ROOT
from mock_transport import attach
sys.path.insert(0,str(ROOT/'docs/verification/voice_phase3'))
from lab import browser_loads
from stress_run import fault_checks


def browser_observer(lab,done):
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,
                args=['--disable-background-networking'])
            page=browser.new_page()
            page.on('pageerror',lambda e:lab.log.emit('browser_exception',message=str(e),stack=e.stack))
            page.goto('http://'+lab.authority)
            page.locator('[data-page="camera"]').click()
            page.locator('#camera-power').click()
            offset=time.monotonic()-page.evaluate('performance.now()')/1000
            page.evaluate("""()=>{window.__measure=[];const original=window.fetch;
              window.fetch=async(...args)=>{const heartbeat=String(args[0])==='/api/control'&&String(args[1]?.body).includes('operator_heartbeat');
                const start=performance.now();try{const r=await original(...args);if(heartbeat)window.__measure.push({type:'heartbeat',at:start,ms:performance.now()-start,status:r.status});return r;}
                catch(e){if(heartbeat)window.__measure.push({type:'heartbeat',at:start,ms:performance.now()-start,error:String(e)});throw e;}};
              const render=renderFrame;renderFrame=d=>{window.__frameAt=d.frame;return render(d);};
              document.getElementById('frame').addEventListener('load',()=>window.__measure.push({type:'display',at:performance.now(),frame:window.__frameAt}));}""")
            while not done.is_set():
                records=page.evaluate('window.__measure.splice(0)')
                for r in records:
                    event='browser_heartbeat' if r.pop('type')=='heartbeat' else 'display'
                    lab.log.emit(event,mono=offset+r.pop('at')/1000,**r)
                page.wait_for_timeout(500)
            browser.close()
    except Exception:lab.log.emit('browser_observer_error',stack=traceback.format_exc())


def main(args):
    if args.seconds<1800 and not args.smoke:raise ValueError('Acceptance requires at least 1800 seconds')
    lab=MeasuredLab(args.out);session=None;observer_done=threading.Event();worker_done=threading.Event()
    summary={'errors':[],'primary':[],'required_seconds':args.seconds}
    sources=['python_controller/dashboard_runtime.py','python_controller/vision/person_detector.py','python_controller/voice/transcriber.py',
        'python_controller/web/app.js','python_controller/web/voice.js','python_controller/web_dashboard.py',
        'python_controller/communication/robot_session.py','python_controller/control/safety_supervisor.py','python_controller/config/default.json']
    hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in sources}
    observer=None;job=None
    try:
        lab.start();session,wire=attach(lab)
        lab.log.emit('acceptance_start',seconds=args.seconds,source_hashes=hashes)
        started=time.monotonic();deadline=started+args.seconds
        observer=threading.Thread(target=browser_observer,args=(lab,observer_done),name='phase4-browser',daemon=True);observer.start()
        from python_controller.voice.transcriber import decode_audio
        sys.path.insert(0,str(ROOT/'docs/verification/voice_phase2'))
        from model_benchmark import wav_bytes
        cases=json.loads((ROOT/'.tmp/voice-phase2/tts/manifest.json').read_text(encoding='utf-8-sig'))['files']
        audio=[wav_bytes(decode_audio((ROOT/'.tmp/voice-phase2/tts'/c['file']).read_bytes())) for c in cases]
        def primary():
            try:
                for i in range(1 if args.smoke else 100):
                    r=lab.request('/api/voice/transcribe',audio[i%len(audio)],mime='audio/wav',model='small')
                    row={'index':i+1,'mode':lab.vision_mode,'model':'small','case':cases[i%len(cases)]['file'],'reference':cases[i%len(cases)]['reference'],**r}
                    summary['primary'].append(row);lab.log.emit('acceptance_stt',primary=True,**row)
                    if r['http']!=200:summary['errors'].append({'stage':'primary',**row})
                    if (i+1)%10==0:print('STT',i+1,flush=True)
            except Exception:summary['errors'].append({'stage':'primary','stack':traceback.format_exc()})
            finally:worker_done.set()
        job=threading.Thread(target=primary,name='phase4-primary',daemon=True);job.start()
        summary['loads']=browser_loads(lab,1 if args.smoke else 100,fresh=True)
        next_progress=0;next_stt=started+400;next_estop=started+20;faults=False;expiry=False
        camera_off_since=None
        while time.monotonic()<deadline:
            now=time.monotonic();elapsed=now-started
            mode='follow' if elapsed<args.seconds/2 else 'direct'
            if lab.vision_mode!=mode:lab.set_mode(mode)
            if lab.web.stream is None:
                camera_off_since=camera_off_since or now
                if now-camera_off_since>3:raise AssertionError('Continuous camera was lost; this run is invalid')
            else:camera_off_since=None
            if worker_done.is_set() and not faults and not args.smoke:
                try:fault_checks(lab,audio[4]);summary['worker_faults']='PASS'
                except Exception:summary['errors'].append({'stage':'worker_faults','stack':traceback.format_exc()})
                faults=True;lab.log.emit('human_window_ready',url='http://'+lab.authority)
                next_stt=time.monotonic()+10
            if worker_done.is_set() and now>=next_stt:
                r=lab.request('/api/voice/transcribe',audio[0],mime='audio/wav',model='small')
                lab.log.emit('acceptance_stt',primary=False,mode=mode,model='small',case=cases[0]['file'],reference=cases[0]['reference'],**r)
                if r['http']!=200:summary['errors'].append({'stage':'soak_stt',**r})
                next_stt=time.monotonic()+10
            if now>=next_estop:
                lab.radar_mode='EVADE';lab.epoch+=1
                r=lab.command('estop');lab.log.emit('periodic_estop',**r)
                agent=lab.command('agent_message',text='현재 로봇 상태 알려줘');lab.log.emit('periodic_agent',**agent)
                lab.radar_mode='CLEAR';next_estop=now+30
            if not expiry and elapsed>args.seconds*.8:
                lab.pause_heartbeat=True;before=lab.web.operator_until
                time.sleep(2.2)
                state=lab.request('/api/state')['result']
                summary['operator_expiry']={'before_until':before,'operator_ready':state.get('operator_ready'),
                    'operator_until_cleared':lab.web.operator_until is None,'estop_latched':state.get('estop_latched'),
                    'active':session.active,'armed':session.armed,'reason':session.reason}
                lab.log.emit('operator_expiry',**summary['operator_expiry']);lab.pause_heartbeat=False;expiry=True
                assert not state['operator_ready'] and state['estop_latched'] and not session.active and not session.armed
            if now>=next_progress:
                progress={'elapsed_seconds':elapsed,'primary':len(summary['primary']),'loads':len(summary['loads']),
                    'errors':summary['errors'],'mode':mode,'url':'http://'+lab.authority,'human_ready':faults,'control_error':lab.engine.control_error}
                (args.out/'progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
                print('SOAK',round(elapsed),mode,'STT',len(summary['primary']),'ERRORS',len(summary['errors']),flush=True);next_progress=now+30
            time.sleep(.25)
        if job:job.join(35)
        summary['elapsed_seconds']=time.monotonic()-started
        summary['source_hashes_match']=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
        summary['control_error']=lab.engine.control_error
        summary['motion_command_attempts']=wire.motion_attempts
        assert wire.motion_attempts==0
        assert summary['source_hashes_match'] and not lab.engine.control_error
        assert len(summary['primary'])==(1 if args.smoke else 100)
        lab.log.emit('acceptance_end',elapsed_seconds=summary['elapsed_seconds'],source_hashes_match=summary['source_hashes_match'])
    except Exception:
        summary['errors'].append({'stage':'main','stack':traceback.format_exc()});raise
    finally:
        observer_done.set()
        if observer:observer.join(5)
        if session:
            summary['mock_release']=session.stop_and_release();lab.engine.client=None
        lab.close()
        (args.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('COMPLETED',summary['elapsed_seconds'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=int,default=1800)
    p.add_argument('--smoke',action='store_true');main(p.parse_args())
