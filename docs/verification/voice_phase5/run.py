"""Real camera/STT/controller paths; request-ID tracing; no physical UDP/motion."""
import argparse
from collections import OrderedDict, deque
import gc
import functools
import io
import wave
import hashlib
import json
from pathlib import Path
import sys
import threading
import time
import traceback

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'docs/verification/voice_phase4'))
from measure import MeasuredLab, voice_worker
from mock_transport import attach
sys.path.insert(0,str(ROOT/'docs/verification/voice_phase3'))
from lab import Lab,TimedRLock,browser_loads


def wav_bytes(audio):
    import numpy as np
    out=io.BytesIO()
    with wave.open(out,'wb') as stream:
        stream.setnchannels(1);stream.setsampwidth(2);stream.setframerate(16000)
        stream.writeframes((np.clip(audio,-1,1)*32767).astype('<i2').tobytes())
    return out.getvalue()


class TraceLab(MeasuredLab):
    def __init__(self,out,*,isolated=False,**kwargs):
        if not isolated:super().__init__(out,**kwargs)
        else:
            # Do not import Torch/Faster-Whisper in the HTTP/control parent merely
            # for measurement: that would defeat the production process boundary.
            Lab.__init__(self,out)
            self.voice._target=functools.partial(voice_worker,threads=kwargs.get('whisper_threads',2),journal=str(self.out/'worker.jsonl'))
            self.vision_mode='follow';self.pause_heartbeat=False;self.phase4_done=threading.Event()
            self.extra_thread=threading.Thread(target=self._extra_samples,name='phase5-external-sampler',daemon=True)
            self.log.emit('settings',isolated_vision=True,whisper_threads=kwargs.get('whisper_threads',2),config=self.cfg)
            def factory():
                from python_controller.vision.process_stream import ProcessVisionStream
                class ModeProcess(ProcessVisionStream):
                    @property
                    def hand_only(stream):return bool(stream._hand.value)
                    @hand_only.setter
                    def hand_only(stream,value):pass  # Same inference-only comparison as the thread baseline.
                stream=ModeProcess(self.cfg);self.streams.append(stream);original=stream.results.put
                def publish(result):
                    original(result);ts=result['timestamps'];at=time.monotonic()
                    self.log.emit('vision',mode='direct' if result['hand_only'] else 'follow',captured=result['frame'].timestamp,
                        inference_started=ts['inference_started_at'],yolo_completed=ts['yolo_completed_at'],
                        mediapipe_started=ts['mediapipe_started_at'],mediapipe_completed=ts['mediapipe_completed_at'],
                        child_published=ts['published_at'],published=at,metrics=result['metrics'],completed_at=result['completed_at'])
                stream.results.put=publish;stream._hand.value=self.vision_mode=='direct'
                self._isolated_stream=stream
                return stream
            self.web.stream_factory=factory
            original_tick=self.engine.tick
            def tick(*a,**k):
                value=original_tick(*a,**k);r=self.engine.last_result
                if r:self.log.emit('consume',mode=self.vision_mode,captured=r['frame'].timestamp,completed=r['completed_at'],
                    age_ms=(time.monotonic()-r['frame'].timestamp)*1000,fresh=(self.engine.snapshot or {}).get('perception_fresh'),safe=value.get('safe',{}))
                return value
            self.engine.tick=tick
        self.gc_events=deque();self.gc_started={}
        def gc_trace(phase,info):
            now=time.monotonic();key=(threading.get_ident(),info['generation'])
            if phase=='start':self.gc_started[key]=now
            else:
                started=self.gc_started.pop(key,now)
                self.gc_events.append(dict(started_s=started,ended_s=now,generation=info['generation'],thread_id=key[0],collected=info['collected']))
        self.gc_trace=gc_trace;gc.callbacks.append(gc_trace)
        def flush_gc():
            while not self.done.wait(.2):
                while self.gc_events:self.log.emit('gc_interval',**self.gc_events.popleft())
        t=threading.Thread(target=flush_gc,name='phase5-gc-observer',daemon=True);t.start();self.threads.append(t)
        self.context=threading.local();self.browser_ready=threading.Event();self.frames=OrderedDict()
        owner=self;emit=self.log.emit
        def enriched(event,**data):
            if event=='vision':
                self.frames[data['captured']]=dict(data)
                while len(self.frames)>256:self.frames.popitem(last=False)
            elif event=='consume':
                data['stt_busy']=self.voice._slot.locked();data['control_mode']=self.engine.active_control_mode
                if data['age_ms']>350:
                    emit('stale_consume',**data,producer=self.frames.get(data['captured']))
            emit(event,**data)
        self.log.emit=enriched
        current=self.engine.control_lock
        class Lock(TimedRLock):
            def acquire(lock,*a,**k):
                rid=getattr(owner.context,'rid',None);depth=getattr(owner.context,'depth',0)
                before=time.monotonic();ok=super().acquire(*a,**k)
                if ok:owner.context.depth=depth+1
                if rid and depth==0:owner.log.emit('server_trace',rid=rid,stage='control_lock',before_s=before,after_s=time.monotonic())
                return ok
            def release(lock):
                owner.context.depth=max(0,getattr(owner.context,'depth',1)-1)
                return super().release()
        self.engine.control_lock=Lock(current.raw,current.buffer)
        original_command=self.web.command
        def command(body):
            if body.get('action') not in ('operator_heartbeat','camera_power','estop','agent_message','agent_clear_conversation'):
                raise ValueError('Physical commands forbidden in measurement server')
            if body.get('action')=='agent_message' and body.get('text')!='현재 로봇 상태 알려줘':
                raise ValueError('Only local status questions are allowed')
            rid=getattr(self.context,'rid',None);before=time.monotonic()
            if rid:self.log.emit('server_trace',rid=rid,stage='command_start',server_s=before)
            result=original_command(body)
            if body.get('action')=='operator_heartbeat':
                self.log.emit('lease_update',rid=rid,server_s=self.web.operator_until-1.5 if self.web.operator_until else None)
                if rid:self.browser_ready.set()
            if rid:self.log.emit('server_trace',rid=rid,stage='command_end',server_s=time.monotonic())
            return result
        self.web.command=command
        original_supervise=self.web._supervise_operator
        def supervise():
            until=self.web.operator_until;now=time.monotonic();expired=until is not None and now>=until
            original_supervise()
            if expired:self.log.emit('lease_expired',deadline_s=until,observed_s=now,estop=self.engine.c.estop_latched)
        self.web._supervise_operator=supervise
        # Use the production HTTP parser, authentication/framing and dispatch, not the old lab POST shortcut.
        from python_controller.web_dashboard import handler
        base=handler(self.web,self.server.server_port)
        class Handler(base):
            def handle(self):
                self.trace_start=time.monotonic();self.trace_status=None
                try:return super().handle()
                finally:
                    owner.log.emit('request_end',rid=getattr(self,'trace_id',None),path=getattr(self,'path',None),
                        started_s=self.trace_start,ended_s=time.monotonic(),status=self.trace_status)
                    owner.context.rid=None
            def parse_request(self):
                before=time.monotonic();ok=super().parse_request()
                if ok:
                    self.trace_id=self.headers.get('X-DIG-Trace-ID');owner.context.rid=self.trace_id
                    if self.trace_id:owner.log.emit('server_trace',rid=self.trace_id,stage='headers_received',
                        handle_started_s=self.trace_start,parse_started_s=before,parse_ended_s=time.monotonic())
                return ok
            def send_header(self,key,value):
                if key=='Content-Type' and getattr(self,'trace_id',None):super().send_header('X-DIG-Trace-ID',self.trace_id)
                return super().send_header(key,value)
            def send(self,body,kind,status=200):
                self.trace_status=status;rid=getattr(self,'trace_id',None);before=time.monotonic()
                try:return super().send(body,kind,status)
                finally:
                    if rid:owner.log.emit('server_trace',rid=rid,stage='response_write',before_s=before,after_s=time.monotonic(),status=status)
        self.server.RequestHandlerClass=Handler

    def set_mode(self,mode):
        super().set_mode(mode)
        if hasattr(self,'_isolated_stream'):self._isolated_stream._hand.value=mode=='direct'

    def close(self):
        gc.callbacks.remove(self.gc_trace)
        return super().close()

    def start(self):
        # A single sustained browser renews the operator lease. No supplemental HTTP heartbeat.
        def radar():
            while not self.done.is_set():
                self.seq+=1
                packet=dict(type='radar_status',protocol_version=1,boot_id=201,seq=self.seq,hazard_epoch=0,
                    state='CLEAR',sensor_valid=True,min_distance_m=3,danger_points=0)
                self.radar.receive(json.dumps(packet).encode(),'127.0.0.2',time.monotonic());self.done.wait(.1)
        def camera():
            while not self.done.is_set():
                result=self.request('/api/camera?viewer='+'a'*32)
                self.log.emit('camera_http',http=result['http'],seconds=result['seconds'],image=bool(result.get('result',{}).get('image')))
                self.done.wait(.15)
        for fn in (radar,camera):
            t=threading.Thread(target=fn,name='phase5-'+fn.__name__,daemon=True);t.start();self.threads.append(t)
        self.command('camera_power',viewer='a'*32,enabled=True)
        self.engine.start_control_loop(self.web.update_camera)
        self.sample_thread=threading.Thread(target=self._sample_loop,name='phase5-sampler',daemon=True);self.sample_thread.start()
        deadline=time.monotonic()+35
        while time.monotonic()<deadline:
            if self.web.stream and (self.web.stream.error or self.web.stream.results.version>=5):break
            time.sleep(.1)
        self.extra_thread.start();self.log.emit('ready',camera=self.camera_state(),port=self.server.server_port)


def observe(lab,done):
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-background-networking'])
            context=browser.new_context();context.add_init_script(Path(__file__).with_name('trace.js').read_text(encoding='utf-8'))
            page=context.new_page();cdp=context.new_cdp_session(page);cdp.send('Network.enable');requests={}
            def sent(r):
                headers=r['request']['headers'];rid=next((v for k,v in headers.items() if k.lower()=='x-dig-trace-id'),None)
                requests[r['requestId']]=(rid,r['timestamp'])
                if rid:lab.log.emit('network',clock='cdp',rid=rid,stage='request',request_id=r['requestId'],cdp_s=r['timestamp'],initiator=r.get('initiator'))
            def received(r):
                rid,start=requests.get(r['requestId'],(None,None))
                if rid:
                    response=r['response'];lab.log.emit('network',clock='cdp',rid=rid,stage='response',request_id=r['requestId'],
                        cdp_elapsed_ms=(r['timestamp']-start)*1000,status=response['status'],timing=response.get('timing'),
                        connection_reused=response.get('connectionReused'),protocol=response.get('protocol'))
            def failed(r):
                rid,start=requests.get(r['requestId'],(None,None))
                lab.log.emit('network_failed',clock='cdp',rid=rid,request_id=r['requestId'],error=r['errorText'],canceled=r.get('canceled'),blocked_reason=r.get('blockedReason'))
            cdp.on('Network.requestWillBeSent',sent);cdp.on('Network.responseReceived',received);cdp.on('Network.loadingFailed',failed)
            page.on('pageerror',lambda e:lab.log.emit('browser_exception',message=str(e),stack=e.stack))
            page.goto('http://'+lab.authority);page.locator('[data-page="camera"]').click();page.locator('#camera-power').click()
            while not done.is_set():
                for row in page.evaluate('window.__phase5.splice(0)'):lab.log.emit('browser_trace',clock='browser_performance',**row)
                page.wait_for_timeout(200)
            browser.close()
    except Exception:lab.log.emit('observer_error',stack=traceback.format_exc())


def main(args):
    if args.seconds<1800 and not args.smoke:raise ValueError('Normal comparison requires >=1800 seconds')
    lab=TraceLab(args.out,isolated=args.isolated,whisper_threads=args.whisper_threads);session=None;done=threading.Event();observer=None;job=None
    summary={'errors':[],'primary':[],'whisper_threads':args.whisper_threads}
    files=json.loads((ROOT/'.tmp/voice-phase5/source-before.json').read_text())
    files=set(files)|{'python_controller/vision/process_stream.py','python_controller/visualization/dashboard.py',
        'python_controller/llm/environment.py','python_controller/llm/central_control.py','python_controller/llm_cli.py'}
    hashes={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in files if (ROOT/p).exists()}
    try:
        lab.start();session,wire=attach(lab)
        observer=threading.Thread(target=observe,args=(lab,done),name='phase5-browser',daemon=True);observer.start()
        if not lab.browser_ready.wait(25):raise AssertionError('No genuine browser heartbeat received')
        from python_controller.voice.transcriber import decode_audio
        cases=json.loads((ROOT/'.tmp/voice-phase2/tts/manifest.json').read_text(encoding='utf-8-sig'))['files']
        raw=[wav_bytes(decode_audio((ROOT/'.tmp/voice-phase2/tts'/c['file']).read_bytes())) for c in cases]
        started=time.monotonic();deadline=started+args.seconds;lab.log.emit('normal_start',source_hashes=hashes,seconds=args.seconds,
            parent_modules={name:name in sys.modules for name in ('torch','mediapipe','faster_whisper','numpy','av')})
        complete=threading.Event()
        def primary():
            try:
                for i in range(1 if args.smoke else 100):
                    r=lab.request('/api/voice/transcribe',raw[i%len(raw)],mime='audio/wav',model='small')
                    row=dict(index=i+1,case=cases[i%len(raw)]['file'],reference=cases[i%len(raw)]['reference'],mode=lab.vision_mode,**r)
                    summary['primary'].append(row);lab.log.emit('primary_stt',**row)
                    if r['http']!=200:summary['errors'].append({'kind':'primary_stt',**row})
            except Exception:summary['errors'].append({'kind':'primary','stack':traceback.format_exc()})
            finally:complete.set()
        job=threading.Thread(target=primary,daemon=True);job.start()
        summary['loads']=browser_loads(lab,1 if args.smoke else 100,fresh=True)
        next_stt=started+10;next_agent=started;next_progress=started
        while time.monotonic()<deadline:
            now=time.monotonic();elapsed=now-started
            mode='follow' if elapsed<args.seconds/2 else 'direct'
            if lab.vision_mode!=mode:lab.set_mode(mode)
            if complete.is_set() and now>=next_stt:
                r=lab.request('/api/voice/transcribe',raw[0],mime='audio/wav',model='small');lab.log.emit('soak_stt',mode=mode,**r)
                if r['http']!=200:summary['errors'].append({'kind':'soak_stt',**r})
                next_stt=time.monotonic()+10
            if now>=next_agent:
                lab.log.emit('agent_query',**lab.command('agent_message',text='현재 로봇 상태 알려줘'));next_agent=now+30
            if lab.web.stream is None or lab.engine.control_error:raise AssertionError('Camera/control lost')
            if now>=next_progress:
                progress=dict(elapsed_seconds=elapsed,mode=mode,primary=len(summary['primary']),loads=len(summary['loads']),errors=summary['errors'],url='http://'+lab.authority)
                (args.out/'progress.json').write_text(json.dumps(progress,ensure_ascii=False,indent=2),encoding='utf-8')
                print(json.dumps(progress,ensure_ascii=False),flush=True);next_progress=now+30
            time.sleep(.25)
        job.join(35);summary['elapsed_seconds']=time.monotonic()-started
        summary['source_hashes_match']=all(hashlib.sha256((ROOT/p).read_bytes()).hexdigest()==v for p,v in hashes.items())
        summary['motion_attempts']=wire.motion_attempts
        assert summary['source_hashes_match'] and wire.motion_attempts==0
        lab.log.emit('normal_end',elapsed_seconds=summary['elapsed_seconds'])
    except Exception:
        lab.log.emit('normal_failed',stack=traceback.format_exc())
        summary['errors'].append({'kind':'main','stack':traceback.format_exc()});raise
    finally:
        done.set()
        if observer:observer.join(5)
        if session:summary['release']=session.stop_and_release();lab.engine.client=None
        lab.close();(args.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    print('COMPLETED',summary['elapsed_seconds'],flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=int,default=1800)
    p.add_argument('--whisper-threads',type=int,choices=(1,2,4),default=2);p.add_argument('--smoke',action='store_true')
    p.add_argument('--isolated',action='store_true');main(p.parse_args())
