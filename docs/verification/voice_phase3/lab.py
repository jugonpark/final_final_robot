"""Phase 3 measurement fixtures. Real camera/Whisper/HTTP, simulated radar, no robot.

This file deliberately does not subclass or replace socket.socket. An audit hook
blocks Python UDP and external connects without changing HTTP socket ownership.
Heavy controller imports are local so Windows spawn does not reinitialize them.
"""
import collections
import functools
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import traceback
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))


class Journal:
    def __init__(self,path):
        self.file=Path(path).open('a',encoding='utf-8',buffering=1)
        self.lock=threading.Lock()
    def emit(self,event,**data):
        row={'event':event,'mono':time.monotonic(),'wall':time.time(),**data}
        with self.lock:self.file.write(json.dumps(row,ensure_ascii=False)+'\n')
    def close(self):self.file.close()


def measured_worker(pipe,model_root,memory_name,*,journal_path):
    log=Journal(journal_path)
    started=time.monotonic()
    import faster_whisper
    original=faster_whisper.WhisperModel
    def load(*args,**kwargs):
        before=time.monotonic()
        model=original(*args,**kwargs)
        log.emit('model_load',pid=os.getpid(),model=Path(args[0]).name,seconds=time.monotonic()-before,options=kwargs)
        return model
    faster_whisper.WhisperModel=load
    log.emit('worker_import_ready',pid=os.getpid(),seconds=time.monotonic()-started)
    from python_controller.voice.voice_service import _worker
    try:_worker(pipe,model_root,memory_name)
    finally:log.close()


class TimedRLock:
    def __init__(self,raw,buffer):self.raw,self.buffer=raw,buffer
    def acquire(self,*args,**kwargs):
        before=time.monotonic();ok=self.raw.acquire(*args,**kwargs)
        self.buffer.append({'at':before,'thread':threading.current_thread().name,'wait_ms':(time.monotonic()-before)*1000})
        return ok
    def release(self):return self.raw.release()
    def __enter__(self):self.acquire();return self
    def __exit__(self,*args):self.release()
    def _release_save(self):return self.raw._release_save()
    def _acquire_restore(self,state):return self.raw._acquire_restore(state)
    def _is_owned(self):return self.raw._is_owned()


class NoCloud:
    def interpret(self,*a,**k):raise AssertionError('Only local read-only Agent queries are allowed')
    def respond(self,*a,**k):raise AssertionError('Cloud inference is not part of this lab')


class Lab:
    def __init__(self,out,*,camera=True,backlog=None):
        os.environ.update(DIG_KNOWLEDGE_CLOUD='0',HF_HUB_OFFLINE='1',YOLO_AUTOINSTALL='false')
        import psutil
        from python_controller.config import load_config
        from python_controller.control.safety_supervisor import SafetySupervisor
        from python_controller.dashboard_runtime import DashboardEngine,VisionStream,PreviewStream
        from python_controller.llm.unified_agent import UnifiedAgent
        from python_controller.voice.voice_service import VoiceService
        from python_controller.web_dashboard import WebDashboard,handler,VoiceHTTPServer
        self.out=Path(out);self.out.mkdir(parents=True,exist_ok=True)
        self.log=Journal(self.out/'events.jsonl')
        self.done=threading.Event();self.threads=[];self.ticks=collections.deque();self.waits=collections.deque()
        self.actions=collections.Counter();self.radar_mode='CLEAR';self.seq=0;self.epoch=0
        self.capture=camera;self.streams=[];self.http_active={};self.http_lock=threading.Lock()
        self.tmp=tempfile.TemporaryDirectory(prefix='dig-phase3-')
        self.proc=psutil.Process();self.psutil=psutil;self.previous_cpu={};self.previous_sample=time.monotonic()
        self.audit_blocks=collections.Counter()
        def audit(event,args):
            if event=='socket.__new__' and args[2]&0xf==socket.SOCK_DGRAM:
                self.audit_blocks['UDP']+=1
                raise OSError('Phase 3 forbids UDP')
            if event=='socket.connect' and isinstance(args[1],tuple) and args[1][0] not in ('127.0.0.1','::1','localhost'):
                self.audit_blocks['external_TCP']+=1
                raise OSError('Phase 3 permits only localhost TCP')
        sys.addaudithook(audit)
        self.radar=SafetySupervisor('127.0.0.2')
        cfg=load_config();cfg['communication']['host']=''
        self.cfg=cfg
        def forbidden_client(*a,**k):raise AssertionError('Robot client construction forbidden')
        self.engine=DashboardEngine(cfg,Path(self.tmp.name)/'logs','LIVE_CAMERA',client_factory=forbidden_client,logger=False,radar=self.radar)
        self.engine.control_lock=TimedRLock(self.engine.control_lock,self.waits)
        self.agent=UnifiedAgent(self.engine,NoCloud(),NoCloud())
        self.voice=VoiceService(worker_target=functools.partial(measured_worker,journal_path=str(self.out/'worker.jsonl')))
        def factory():
            value=VisionStream(cfg) if camera else PreviewStream()
            self.streams.append(value);return value
        self.web=WebDashboard(self.engine,factory,self.agent,control_enabled=True,voice=self.voice,settings_dir=Path(self.tmp.name))
        owner=self
        class Server(VoiceHTTPServer):
            def handle_error(self,request,address):owner.log.emit('server_exception',stack=traceback.format_exc())
        if backlog is not None:Server.request_queue_size=backlog
        self.server=Server(('127.0.0.1',0),None)
        self.authority=f'127.0.0.1:{self.server.server_port}'
        base=handler(self.web,self.server.server_port)
        class Handler(base):
            def handle(self):
                tid=threading.get_ident()
                with owner.http_lock:owner.http_active[tid]={'start':time.monotonic(),'thread':threading.current_thread().name}
                self.phase3_started=time.monotonic();self.phase3_status=None
                try:return super().handle()
                finally:
                    with owner.http_lock:owner.http_active.pop(tid,None)
                    owner.log.emit('http',path=getattr(self,'path',None),status=self.phase3_status,
                        ms=(time.monotonic()-self.phase3_started)*1000,thread=threading.current_thread().name)
            def send(self,body,kind,status=200):
                self.phase3_status=status
                return super().send(body,kind,status)
            def do_POST(self):
                if self.path=='/api/control':
                    body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))))
                    action=body.get('action');owner.actions[action]+=1
                    owner.log.emit('action',action=action,source='browser' if 'Mozilla' in self.headers.get('User-Agent','') else 'probe')
                    if action not in ('operator_heartbeat','camera_power','estop','agent_message','agent_clear_conversation'):
                        return self.send_json({'error':'No physical actions allowed in Phase 3'},403)
                    if action=='agent_message' and body.get('text')!='현재 로봇 상태 알려줘':
                        return self.send_json({'error':'Only the local state query is allowed'},403)
                    try:return self.send_json(owner.web.command(body))
                    except ValueError as exc:return self.send_json({'error':str(exc)},400)
                return super().do_POST()
        self.server.RequestHandlerClass=Handler
        self.server_thread=threading.Thread(target=self.server.serve_forever,name='phase3-http',daemon=True)
        self.server_thread.start()
        self.tick_original=self.engine.tick
        def tick(*a,**k):
            before=time.monotonic();result=self.tick_original(*a,**k)
            frame=self.engine.last_result['frame'] if self.engine.last_result else None
            self.ticks.append({'at':before,'work_ms':(time.monotonic()-before)*1000,
                'frame_timestamp':frame.timestamp if frame else None,
                'frame_age_ms':max(0,(time.monotonic()-frame.timestamp)*1000) if frame else None,
                'perception_fresh':bool((self.engine.snapshot or {}).get('perception_fresh'))})
            return result
        self.engine.tick=tick

    def request(self,path,body=None,*,mime='application/json',model=None,timeout=35):
        start=time.monotonic();conn=HTTPConnection('127.0.0.1',self.server.server_port,timeout=timeout)
        headers={'Origin':f'http://{self.authority}','Content-Type':mime}
        if model:headers['X-Voice-Model']=model
        try:
            conn.request('GET' if body is None else 'POST',path,body,headers)
            response=conn.getresponse();raw=response.read()
            result=json.loads(raw) if 'application/json' in response.getheader('Content-Type','') else {'bytes':len(raw)}
            return {'http':response.status,'seconds':time.monotonic()-start,'result':result}
        except Exception as exc:return {'http':0,'seconds':time.monotonic()-start,'error':repr(exc)}
        finally:conn.close()

    def command(self,action,**kwargs):return self.request('/api/control',json.dumps({'action':action,**kwargs}).encode())

    def start(self):
        def heartbeat():
            deadline=time.monotonic()
            while not self.done.is_set():
                result=self.command('operator_heartbeat');self.log.emit('heartbeat_client',**result)
                deadline+=.1;self.done.wait(max(0,deadline-time.monotonic()))
        def radar():
            while not self.done.is_set():
                self.seq+=1;state=self.radar_mode
                value={'type':'radar_status','protocol_version':1,'boot_id':201,'seq':self.seq,'hazard_epoch':self.epoch,
                    'state':state,'sensor_valid':True,'min_distance_m':.2 if state=='EVADE' else 3,'danger_points':int(state=='EVADE')}
                self.radar.receive(json.dumps(value).encode(),'127.0.0.2',time.monotonic());self.done.wait(.1)
        def camera():
            while not self.done.is_set():
                result=self.request('/api/camera?viewer='+'a'*32)
                image=bool(result.get('result',{}).get('image'))
                self.log.emit('camera_http',http=result['http'],seconds=result['seconds'],image=image)
                self.done.wait(.15)
        for fn in (heartbeat,radar,camera):
            t=threading.Thread(target=fn,name='phase3-'+fn.__name__,daemon=True);t.start();self.threads.append(t)
        self.command('camera_power',viewer='a'*32,enabled=True)
        self.engine.start_control_loop(self.web.update_camera)
        self.sample_thread=threading.Thread(target=self._sample_loop,name='phase3-sampler',daemon=True);self.sample_thread.start()
        deadline=time.monotonic()+35
        while time.monotonic()<deadline:
            stream=self.web.stream
            if stream and (stream.error or not self.capture or stream.results.version>=5):break
            time.sleep(.2)
        self.log.emit('ready',camera=self.camera_state(),port=self.server.server_port,worker=self.voice.status())

    def camera_state(self):
        stream=self.web.stream
        if not stream:return {'status':'off'}
        result=stream.latest()
        return {'status':stream.status,'error':stream.error,
            'capture_version':getattr(getattr(stream,'capture',None),'version',None),
            'inference_version':getattr(getattr(stream,'results',None),'version',None),
            'frame_age_ms':(time.monotonic()-result['frame'].timestamp)*1000 if result else None}

    def _sample_loop(self):
        self.psutil.cpu_percent()
        while not self.done.wait(1):
            current={};rss=0;thread_count=0
            for proc in [self.proc,*self.proc.children(recursive=True)]:
                try:
                    cpu=proc.cpu_times();current[proc.pid]=cpu.user+cpu.system
                    rss+=proc.memory_info().rss;thread_count+=proc.num_threads()
                except self.psutil.Error:pass
            now=time.monotonic();delta=sum(max(0,v-self.previous_cpu.get(pid,v)) for pid,v in current.items())
            waits=[];ticks=[]
            while self.waits:waits.append(self.waits.popleft())
            while self.ticks:ticks.append(self.ticks.popleft())
            with self.http_lock:active=list(self.http_active.values())
            self.agent.poll()
            self.log.emit('sample',cpu_tree_host_percent=delta/max(.001,now-self.previous_sample)*100/self.psutil.cpu_count(),
                host_cpu_percent=self.psutil.cpu_percent(),rss_tree_bytes=rss,os_threads=thread_count,
                http_active=active,python_threads=len(threading.enumerate()),control_error=self.engine.control_error,
                camera=self.camera_state(),lock_waits=waits,ticks=ticks,worker=self.voice.status())
            self.previous_cpu=current;self.previous_sample=now

    def health(self):
        with self.http_lock:active=dict(self.http_active)
        frames=sys._current_frames()
        return {'server_thread_alive':self.server_thread.is_alive(),'server_shutdown_requested':self.server._BaseServer__shutdown_request,
            'listen_fileno':self.server.socket.fileno(),'active':active,
            'stacks':{str(tid):[f'{Path(x.filename).name}:{x.name}:{x.lineno}' for x in traceback.extract_stack(frames[tid])[-8:]] for tid in active if tid in frames},
            'manual_app':self.request('/app.js',timeout=4),'manual_state':self.request('/api/state',timeout=4)}

    def close(self):
        self.log.emit('closing',stack=[f'{Path(x.filename).name}:{x.name}:{x.lineno}' for x in traceback.extract_stack(limit=4)])
        self.done.set()
        try:
            self.engine.request('ESTOP');self.engine.close()
        finally:
            self.web.close_camera();self.agent.close();self.voice.close();self.server.shutdown();self.server.server_close()
            for t in self.threads:t.join(1)
            self.sample_thread.join(2)
            self.log.emit('closed',actions=dict(self.actions),audit_blocks=dict(self.audit_blocks),client_none=self.engine.client is None,executing=self.engine.language.executing)
            self.log.close();self.tmp.cleanup()


def browser_loads(lab,count,*,fresh=False):
    from playwright.sync_api import sync_playwright
    output=[]
    with sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True,args=['--disable-background-networking'])
        context=browser.new_context();page=context.new_page();network={};failures=[];errors=[];console_errors=[]
        cdp=context.new_cdp_session(page);cdp.send('Network.enable')
        def sent(event):
            network[event['requestId']]={'url':event['request']['url'],'start':event['timestamp'],'type':event['type'],'initiator':event.get('initiator')}
        def received(event):
            item=network.setdefault(event['requestId'],{});item.update(status=event['response']['status'],headers_ms=(event['timestamp']-item.get('start',event['timestamp']))*1000)
        def failed(event):
            item=network.setdefault(event['requestId'],{});item.update(failure=event['errorText'],blocked_reason=event.get('blockedReason'),canceled=event.get('canceled'))
        cdp.on('Network.requestWillBeSent',sent);cdp.on('Network.responseReceived',received);cdp.on('Network.loadingFailed',failed)
        page.on('pageerror',lambda e:errors.append({'message':str(e),'stack':e.stack}))
        page.on('console',lambda m:console_errors.append({'text':m.text,'location':m.location}) if m.type=='error' else None)
        for i in range(count):
            network.clear();errors.clear();console_errors.clear();started=time.monotonic();navigation_error=None
            try:page.goto(f'http://{lab.authority}/',wait_until='load',timeout=30000)
            except Exception as exc:navigation_error=str(exc)
            deadline=time.monotonic()+3
            while time.monotonic()<deadline and page.evaluate('typeof renderPlan')!='function':page.wait_for_timeout(100)
            initialized=page.evaluate("typeof renderPlan==='function' && !!window.DIGVoice")
            row={'attempt':i+1,'seconds':time.monotonic()-started,'initialized':initialized,'navigation_error':navigation_error,
                'javascript_errors':list(errors),'console_errors':list(console_errors),'network':[dict(x) for x in network.values() if x.get('type') in ('Document','Script') or x.get('failure')]}
            if not initialized:row['server_health']=lab.health()
            lab.log.emit('browser_load',**row);output.append(row)
            print('BROWSER',i+1,initialized,round(row['seconds'],3),flush=True)
            if fresh:
                cdp.detach();page.close();page=context.new_page()
                # Same-origin fresh navigation still bypasses cache via production no-store headers.
                cdp=context.new_cdp_session(page);cdp.send('Network.enable')
                cdp.on('Network.requestWillBeSent',sent);cdp.on('Network.responseReceived',received);cdp.on('Network.loadingFailed',failed)
                page.on('pageerror',lambda e:errors.append({'message':str(e),'stack':e.stack}))
                page.on('console',lambda m:console_errors.append({'text':m.text,'location':m.location}) if m.type=='error' else None)
        browser.close()
    return output
