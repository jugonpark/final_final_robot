"""Actual STT/control-loop/camera timing, with no robot connection or UDP.

Camera/Whisper are real if available. Radar packets are injected in memory.
UnifiedAgent uses its real local greeting path; cloud inference is forbidden.
"""
import argparse
import io
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import threading
import time
import traceback
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.update(DIG_KNOWLEDGE_CLOUD='0', HF_HUB_OFFLINE='1', YOLO_AUTOINSTALL='false')
import numpy as np
import psutil
from python_controller.config import load_config
from python_controller.control.safety_supervisor import SafetySupervisor
from python_controller.dashboard_runtime import DashboardEngine, PreviewStream, VisionStream
from python_controller.llm.unified_agent import UnifiedAgent
from python_controller.voice.transcriber import decode_audio
from python_controller.voice.voice_service import VoiceService
from python_controller.web_dashboard import WebDashboard, handler
from docs.verification.voice_phase2.model_benchmark import wav_bytes

OUT = ROOT / '.tmp/voice-phase2'


class NoCloud:
    def interpret(self, *args, **kwargs):
        raise AssertionError('External LLM not part of this local runtime measurement')

    def respond(self, *args, **kwargs):
        raise AssertionError('External LLM not part of this local runtime measurement')


def summary(values):
    return None if not values else {'n': len(values), 'p50': float(np.percentile(values, 50)),
        'p95': float(np.percentile(values, 95)), 'max': float(max(values)), 'mean': float(np.mean(values))}


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--recording-check',action='store_true')
    parser.add_argument('--startup-check',action='store_true')
    parser.add_argument('--backlog',type=int,default=5)
    args=parser.parse_args()
    output_json=OUT/(f'startup-backlog-{args.backlog}.json' if args.startup_check else
                    'recording-concurrency.json' if args.recording_check else 'runtime-measurements.json')
    original_socket = socket.socket
    forbidden = []

    class LocalSocket(original_socket):
        def __init__(self, family=socket.AF_INET, type=socket.SOCK_STREAM, proto=0, fileno=None):
            if type & 0xf == socket.SOCK_DGRAM:
                forbidden.append({'kind':'UDP','blocked':True})
                raise AssertionError('No UDP or motor transport in this verification')
            super().__init__(family, type, proto, fileno)

        def connect(self, address):
            if isinstance(address, tuple) and address[0] not in ('127.0.0.1', '::1', 'localhost'):
                forbidden.append({'kind':'non_loopback_TCP','blocked':True,
                    'host':str(address[0]),'port':address[1],
                    'stack':[f'{Path(x.filename).name}:{x.name}:{x.lineno}' for x in traceback.extract_stack(limit=7)]})
                raise OSError('Only localhost HTTP is permitted during verification')
            return super().connect(address)

    report = {'scope':'ACTUAL local STT, control loop and camera attempt; SIMULATED in-memory radar; no motor/UDP',
              'logical_cpus':psutil.cpu_count(), 'phases':[], 'blocked_network_attempts':forbidden,
              'cloud_llm_exercised':False, 'camera':{}, 'actions':[]}
    phase = {'name':'warmup'}
    samples, ticks, heartbeat, camera_requests = [], [], [], []
    done = threading.Event()
    radar_state = {'state':'CLEAR', 'epoch':0}
    process = psutil.Process()

    def tree():
        processes = [process, *process.children(recursive=True)]
        result = {}
        for item in processes:
            try:
                cpu = item.cpu_times()
                result[item.pid] = (cpu.user+cpu.system, item.memory_info().rss)
            except psutil.Error:
                pass
        return result

    with patch('socket.socket', LocalSocket), TemporaryDirectory(prefix='dig-runtime-') as folder:
        radar = SafetySupervisor('127.0.0.2')
        config = load_config()
        engine = DashboardEngine(config,Path(folder)/'logs','LIVE_CAMERA',logger=False,radar=radar,
            client_factory=lambda *_a,**_k: (_ for _ in ()).throw(AssertionError('No robot client')))
        agent = UnifiedAgent(engine,NoCloud(),NoCloud())
        voice = VoiceService()
        streams = []
        def stream_factory():
            stream = VisionStream(config)
            streams.append(stream)
            return stream
        web = WebDashboard(engine,stream_factory,agent,control_enabled=True,voice=voice,
                           settings_dir=Path(folder))
        server=ThreadingHTTPServer(('127.0.0.1',0),None)
        server.socket.listen(args.backlog)
        report['test_server_backlog']=args.backlog
        parent=handler(web,server.server_port)
        class Handler(parent):
            def do_POST(self):
                if self.path=='/api/voice/transcribe':
                    report['voice_uploads']=report.get('voice_uploads',0)+1
                if self.path=='/api/control':
                    body=json.loads(self.rfile.read(int(self.headers.get('Content-Length',0))))
                    action=body.get('action')
                    report['actions'].append({'action':action,'phase':phase['name']})
                    if action not in ('operator_heartbeat','estop','camera_power','agent_message'):
                        return self.send_json({'error':'verification forbids physical actions'},403)
                    try:
                        return self.send_json(web.command(body))
                    except ValueError as exc:
                        return self.send_json({'error':str(exc)},400)
                super().do_POST()
        server.RequestHandlerClass=Handler
        Thread=threading.Thread
        Thread(target=server.serve_forever,daemon=True).start()
        authority=f'127.0.0.1:{server.server_port}'
        def request(path,body=None,mime='application/json',extra=None):
            headers={'Origin':f'http://{authority}','Content-Type':mime,**(extra or {})}
            connection=HTTPConnection('127.0.0.1',server.server_port,timeout=40)
            try:
                connection.request('GET' if body is None else 'POST',path,body,headers)
                response=connection.getresponse()
                return response.status,json.loads(response.read())
            finally: connection.close()
        def command(action,**kwargs):
            return request('/api/control',json.dumps({'action':action,**kwargs}).encode())

        original_tick=engine.tick
        def measured_tick(*args,**kwargs):
            started=time.perf_counter()
            value=original_tick(*args,**kwargs)
            ticks.append({'phase':phase['name'],'at':started,'duration_ms':(time.perf_counter()-started)*1000})
            return value
        engine.tick=measured_tick

        def keepalive():
            deadline=time.monotonic()
            while not done.is_set():
                started=time.perf_counter()
                try: status,_=command('operator_heartbeat')
                except Exception: status=0
                heartbeat.append({'phase':phase['name'],'at':started,'ms':(time.perf_counter()-started)*1000,'http':status})
                deadline+=.1
                done.wait(max(0,deadline-time.monotonic()))
        def feed_radar():
            seq=0
            while not done.is_set():
                seq+=1
                packet={'type':'radar_status','protocol_version':1,'boot_id':101,'seq':seq,
                    'hazard_epoch':radar_state['epoch'],'state':radar_state['state'],'sensor_valid':True,
                    'min_distance_m':.2 if radar_state['state']=='EVADE' else 3,'danger_points':1 if radar_state['state']=='EVADE' else 0}
                radar.receive(json.dumps(packet).encode(),'127.0.0.2',time.monotonic())
                done.wait(.1)
        def camera_poll():
            while not done.is_set():
                start=time.perf_counter()
                try:
                    status,data=request('/api/camera?viewer='+'a'*32)
                    camera_requests.append({'phase':phase['name'],'http':status,'image':bool(data.get('image')),
                                            'ms':(time.perf_counter()-start)*1000})
                except Exception: pass
                done.wait(.15)
        def sample():
            psutil.cpu_percent()
            while not done.wait(.1):
                data=tree()
                samples.append({'phase':phase['name'],'at':time.monotonic(),
                    'rss_tree':sum(x[1] for x in data.values()),'host_cpu_percent':psutil.cpu_percent()})
                agent.poll()

        threads=[Thread(target=fn,daemon=True) for fn in (keepalive,feed_radar,camera_poll,sample)]
        try:
            for t in threads:t.start()
            command('camera_power',viewer='a'*32,enabled=True)
            engine.start_control_loop(web.update_camera)
            deadline=time.monotonic()+35
            while time.monotonic()<deadline:
                stream=streams[0]
                if stream.error or stream.results.version>=5:break
                time.sleep(.2)
            stream=streams[0]
            report['camera']={'actual_status':stream.status,'actual_camera_status':stream.camera_status,
                              'error':stream.error,'tracking_error':stream.tracking_error,
                              'actual_capture_frames':stream.capture.version,'actual_inference_frames':stream.results.version}
            if stream.error or not stream.capture.version:
                stream.close()
                web.stream=PreviewStream()
                report['camera']['measurement_mode']='synthetic preview fallback; actual camera FPS UNVERIFIED'
            else:
                report['camera']['measurement_mode']='actual existing VisionStream camera + MediaPipe/YOLO'
            stream=web.stream
            if args.recording_check or args.startup_check:
                from playwright.sync_api import sync_playwright
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                        headless=True,args=['--disable-background-networking'])
                    context=browser.new_context(permissions=['microphone'])
                    page=context.new_page()
                    report['browser_errors']=[]
                    report['browser_console_errors']=[]
                    report['script_responses']=[]
                    report['failed_requests']=[]
                    page.on('pageerror',lambda error:report['browser_errors'].append(str(error)))
                    page.on('console',lambda message:report['browser_console_errors'].append(message.text) if message.type=='error' else None)
                    page.on('response',lambda response:report['script_responses'].append({'url':response.url,'status':response.status,'mime':response.headers.get('content-type')}) if response.request.resource_type=='script' else None)
                    page.on('requestfailed',lambda request:report['failed_requests'].append({'url':request.url,'failure':request.failure}))
                    page.add_init_script("""window.__realTracks=[];
                      const capture=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                      navigator.mediaDevices.getUserMedia=async c=>{const s=await capture(c);
                        window.__realTracks.push(...s.getTracks());return s;};""")
                    page.goto(f'http://{authority}')
                    if args.startup_check:
                        report['startup_checks']=[]
                        for attempt in range(5):
                            if attempt:page.reload()
                            deadline=time.monotonic()+3
                            while time.monotonic()<deadline and page.evaluate('typeof renderPlan')!='function':
                                page.wait_for_timeout(100)
                            report['startup_checks'].append({'attempt':attempt+1,
                                'app_initialized':page.evaluate('typeof renderPlan')=='function'})
                        print('COMPLETED startup '+json.dumps({'backlog':args.backlog,'checks':report['startup_checks'],
                              'failed_requests':report['failed_requests']},ensure_ascii=False),flush=True)
                        browser.close()
                        return
                    page.locator('#voice-record').wait_for(state='visible')
                    deadline=time.monotonic()+10
                    while page.locator('#voice-record').is_disabled() and time.monotonic()<deadline:
                        page.wait_for_timeout(100)
                    page.locator('#voice-record').click()
                    deadline=time.monotonic()+12
                    while time.monotonic()<deadline and page.locator('#voice-state').get_attribute('data-state') not in ('RECORDING','ERROR'):
                        page.wait_for_timeout(100)
                    report['microphone_start']={'state':page.locator('#voice-state').get_attribute('data-state'),
                        'detail':page.locator('#voice-state').inner_text()}
                    assert page.locator('#voice-state').get_attribute('data-state')=='RECORDING'
                    cap_before=getattr(getattr(stream,'capture',None),'version',0)
                    inf_before=getattr(getattr(stream,'results',None),'version',0)
                    hb_before=len(heartbeat)
                    levels=[]
                    for _ in range(20):
                        levels.append(page.locator('#voice-level').evaluate('(m)=>m.value'))
                        page.wait_for_timeout(100)
                    status,_=command('agent_message',text='현재 로봇 상태 알려줘')
                    radar_state.update(state='EVADE',epoch=radar_state['epoch']+1)
                    page.wait_for_timeout(200)
                    report['recording']={'state_before_estop':page.locator('#voice-state').get_attribute('data-state'),
                        'meter_samples':len(levels),'meter_max':max(levels),'agent_http':status,
                        'agent_reply':agent.view()['messages'][-1],
                        'camera_capture_frames_during_recording':getattr(getattr(stream,'capture',None),'version',0)-cap_before,
                        'camera_inference_frames_during_recording':getattr(getattr(stream,'results',None),'version',0)-inf_before,
                        'heartbeat_responses_during_recording':len(heartbeat)-hb_before,
                        'radar':radar.snapshot(time.monotonic())}
                    page.locator('#estop').click()
                    deadline=time.monotonic()+5
                    while time.monotonic()<deadline and not engine.c.estop_latched:
                        page.wait_for_timeout(100)
                    report['recording'].update(estop_latched=engine.c.estop_latched,
                        state_after_estop=page.locator('#voice-state').get_attribute('data-state'),
                        microphone_tracks_ended=page.evaluate("window.__realTracks.every(t=>t.readyState==='ended')"),
                        stop_function=page.evaluate('String(window.stop)'),
                        stop_binding=page.evaluate('String(stop)'),
                        app_render_plan_type=page.evaluate('typeof renderPlan'),
                        announcement=page.locator('#announcement').inner_text())
                    assert report['recording']['state_before_estop']=='RECORDING'
                    assert report['recording']['agent_reply']['role']=='assistant'
                    assert report['recording']['radar']['state']=='EVADE' and report['recording']['radar']['blocked']
                    assert report['recording']['estop_latched'] and report['recording']['microphone_tracks_ended']
                    assert report['recording']['heartbeat_responses_during_recording']>0
                    if report['camera']['measurement_mode'].startswith('actual'):
                        assert report['recording']['camera_capture_frames_during_recording']>0
                        assert report['recording']['camera_inference_frames_during_recording']>0
                    report['final']={'client_is_none':engine.client is None,'executing':engine.language.executing,
                        'approval_calls':sum(x['action']=='agent_approve' for x in report['actions']),
                        'voice_uploads':report.get('voice_uploads',0)}
                    assert report['final']=={'client_is_none':True,'executing':False,'approval_calls':0,'voice_uploads':0}
                    browser.close()
                print('COMPLETED actual recording concurrency '+json.dumps(report['recording'],ensure_ascii=False),flush=True)
                return
            audio=decode_audio((OUT/'tts/ko-01.wav').read_bytes())
            raw=wav_bytes(np.tile(audio,4))

            def measure(name,seconds=6,model=None):
                phase['name']=name
                start=time.monotonic();cpu_before=tree()
                cap_before=getattr(getattr(stream,'capture',None),'version',None)
                inf_before=getattr(getattr(stream,'results',None),'version',None)
                item={'name':name}
                if model:
                    output=[]
                    def infer():
                        now=time.perf_counter()
                        try:
                            status,data=request('/api/voice/transcribe',raw,'audio/wav',{'X-Voice-Model':model})
                            output.append({'http':status,'result':data,'seconds':time.perf_counter()-now})
                        except Exception as exc:output.append({'error':repr(exc)})
                    job=Thread(target=infer)
                    job.start();time.sleep(.5)
                    item['stt_active_during_checks']=job.is_alive()
                    radar_state.update(state='EVADE',epoch=radar_state['epoch']+1)
                    time.sleep(.15)
                    item['radar_evade_snapshot']=radar.snapshot(time.monotonic())
                    started=time.perf_counter();status,_=command('estop')
                    item['estop']={'http':status,'seconds':time.perf_counter()-started,'latched':engine.c.estop_latched}
                    started=time.perf_counter();status,_=command('agent_message',text='현재 로봇 상태 알려줘')
                    item['agent']={'http':status,'seconds':time.perf_counter()-started,
                        'last':agent.view()['messages'][-1] if agent.messages else None}
                    job.join(40)
                    assert not job.is_alive(),'STT HTTP failed to remain bounded'
                    item['stt']=output
                    radar_state['state']='CLEAR'
                else:time.sleep(seconds)
                elapsed=time.monotonic()-start;cpu_after=tree()
                group=[x for x in samples if x['phase']==name]
                ts=[x for x in ticks if x['phase']==name]
                hs=[x for x in heartbeat if x['phase']==name]
                cs=[x for x in camera_requests if x['phase']==name]
                cpu=sum(max(0,v[0]-cpu_before.get(pid,(0,0))[0]) for pid,v in cpu_after.items())
                item.update(wall_seconds=elapsed,cpu_tree_core_percent=cpu/elapsed*100,
                    cpu_tree_host_percent=cpu/elapsed*100/psutil.cpu_count(),
                    rss_tree_peak_bytes=max((x['rss_tree'] for x in group),default=None),
                    host_cpu_percent=summary([x['host_cpu_percent'] for x in group]),
                    control_interval_ms=summary([(b['at']-a['at'])*1000 for a,b in zip(ts,ts[1:])]),
                    control_work_ms=summary([x['duration_ms'] for x in ts]),
                    heartbeat_interval_ms=summary([(b['at']-a['at'])*1000 for a,b in zip(hs,hs[1:])]),
                    heartbeat_http_ms=summary([x['ms'] for x in hs]),heartbeat_http_errors=sum(x['http']!=200 for x in hs),
                    camera_http_requests=len(cs),camera_http_images=sum(x['image'] for x in cs),
                    camera_http_ms=summary([x['ms'] for x in cs]))
                item['capture_fps']=None if cap_before is None else (stream.capture.version-cap_before)/elapsed
                item['inference_fps']=None if inf_before is None else (stream.results.version-inf_before)/elapsed
                report['phases'].append(item)
                assert engine.client is None and not engine.language.executing
                print(json.dumps(item,ensure_ascii=False),flush=True)
                output_json.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            measure('before_stt')
            measure('base_cold_stt',model='base')
            measure('base_warm_stt',model='base')
            measure('after_base')
            measure('small_switch_stt',model='small')
            voice.close()
            voice=VoiceService()
            web.voice=voice
            measure('small_cold_stt',model='small')
            measure('after_small')
            report['final']={'client_is_none':engine.client is None,'executing':engine.language.executing,
                'estop_latched':engine.c.estop_latched,'control_error':engine.control_error,
                'radar':radar.snapshot(time.monotonic()),'approval_calls':sum(x['action']=='agent_approve' for x in report['actions'])}
            assert not any(item['kind']=='UDP' for item in forbidden)
            assert report['final']['approval_calls']==0
        finally:
            done.set()
            engine.request('ESTOP');engine.close()
            web.close_camera();agent.close();voice.close()
            server.shutdown();server.server_close()
            for t in threads:t.join(1)
            output_json.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('COMPLETED runtime measurement; no robot',flush=True)


if __name__=='__main__':main()
