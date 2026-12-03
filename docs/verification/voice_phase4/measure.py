"""Real controller measurement, synthetic speech/radar, no physical robot sockets."""
import argparse
from collections import deque
import functools
import hashlib
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT/'docs/verification/voice_phase3'))
from lab import Lab,Journal,browser_loads


def voice_worker(pipe,model_root,memory_name,*,threads,journal):
    import faster_whisper
    from python_controller.voice.voice_service import _worker
    original=faster_whisper.WhisperModel;log=Journal(journal)
    def factory(*args,**kwargs):
        kwargs['cpu_threads']=threads
        before=time.monotonic();model=original(*args,**kwargs)
        log.emit('model_load',pid=os.getpid(),threads=threads,seconds=time.monotonic()-before,options=kwargs)
        return model
    faster_whisper.WhisperModel=factory
    try:_worker(pipe,model_root,memory_name)
    finally:log.close()


class MeasuredLab(Lab):
    def __init__(self,out,*,torch_threads=None,whisper_threads=2):
        if torch_threads:
            import torch
            torch.set_num_threads(torch_threads)
            # Trial only: upstream select_device would otherwise reset this to 8.
            import ultralytics.utils.torch_utils as torch_utils
            torch_utils.NUM_THREADS=torch_threads
        super().__init__(out)
        self.voice._target=functools.partial(voice_worker,threads=whisper_threads,journal=str(self.out/'worker.jsonl'))
        self.vision_mode='follow';self.pause_heartbeat=False;self.phase4_done=threading.Event()
        self.model_settings={'torch_threads':torch_threads,'whisper_threads':whisper_threads}
        import torch,cv2
        self.log.emit('settings',**self.model_settings,torch_actual=torch.get_num_threads(),torch_interop=torch.get_num_interop_threads(),
            cv_threads=cv2.getNumThreads(),config=self.cfg)
        original_factory=self.web.stream_factory
        def factory():
            from python_controller.dashboard_runtime import VisionStream
            owner=self
            class ModeStream(VisionStream):
                @property
                def hand_only(self):return owner.vision_mode=='direct'
                @hand_only.setter
                def hand_only(self,value):pass  # Inference-only mode comparison; no invented control owner.
            stream=ModeStream(self.cfg);self.streams.append(stream);stages={};original_put=stream.results.put
            # Measure boundaries around the unmodified real inference methods.
            from python_controller.vision.person_detector import PersonDetector
            from python_controller.vision.gesture_recognizer import GestureRecognizer
            original_detect=PersonDetector.detect;original_recognize=GestureRecognizer.recognize
            # One stream per Lab; wrappers restored on close, never change source timestamps.
            self._restore=(PersonDetector,original_detect,GestureRecognizer,original_recognize)
            def detect(detector,*a,**k):
                if 'native_settings' not in stages:
                    self.log.emit('inference_native_settings',torch_threads=torch.get_num_threads(),cv_threads=cv2.getNumThreads())
                    stages['native_settings']=True
                stages['inference_started']=time.monotonic()
                try:return original_detect(detector,*a,**k)
                finally:
                    stages['yolo_completed']=time.monotonic()
                    if not stages.get('native_after'):
                        self.log.emit('inference_native_after',torch_threads=torch.get_num_threads());stages['native_after']=True
            def recognize(recognizer,*a,**k):
                stages['mediapipe_started']=time.monotonic()
                try:return original_recognize(recognizer,*a,**k)
                finally:stages['mediapipe_completed']=time.monotonic()
            PersonDetector.detect=detect;GestureRecognizer.recognize=recognize
            def published(result):
                at=time.monotonic();mode='direct' if result.get('hand_only') else 'follow'
                original_put(result)
                self.log.emit('vision',mode=mode,captured=result['frame'].timestamp,
                    inference_started=stages.get('mediapipe_started') if mode=='direct' else stages.get('inference_started'),
                    yolo_completed=None if mode=='direct' else stages.get('yolo_completed'),
                    mediapipe_started=stages.get('mediapipe_started'),mediapipe_completed=stages.get('mediapipe_completed'),
                    published=at,metrics=result.get('metrics'),completed_at=result['completed_at'])
            stream.results.put=published
            return stream
        self.web.stream_factory=factory
        original_tick=self.engine.tick
        def tick(*a,**k):
            result=original_tick(*a,**k)
            r=self.engine.last_result
            if r:
                age=time.monotonic()-r['frame'].timestamp
                safe=result.get('safe',{}) if isinstance(result,dict) else {}
                self.log.emit('consume',mode=self.vision_mode,captured=r['frame'].timestamp,
                    completed=r['completed_at'],age_ms=age*1000,fresh=(self.engine.snapshot or {}).get('perception_fresh'),safe=safe)
            return result
        self.engine.tick=tick
        self.extra_thread=threading.Thread(target=self._extra_samples,name='phase4-resource-sampler',daemon=True)
        # Gate only this measurement client's heartbeat for operator-expiry fault injection.
        original_web_command=self.web.command
        def web_command(body):
            if body.get('action')=='operator_heartbeat':
                self.log.emit('heartbeat_arrival',source='HTTP')
                if self.pause_heartbeat:return {'operator_ready':False,'test_injected':'heartbeat_loss'}
            value=original_web_command(body)
            if body.get('action')=='operator_heartbeat':self.log.emit('operator_updated',until=self.web.operator_until)
            return value
        self.web.command=web_command
        base_handler=self.server.RequestHandlerClass;owner=self
        class ResultHandler(base_handler):
            def send(self,body,kind,status=200):
                if getattr(self,'path',None)=='/api/voice/transcribe':
                    try:
                        value=json.loads(body)
                        owner.log.emit('voice_http_result',http=status,result=value,
                            source='browser' if 'Mozilla' in self.headers.get('User-Agent','') else 'automated',model=self.headers.get('X-Voice-Model'))
                    except (ValueError,TypeError):pass
                return super().send(body,kind,status)
        self.server.RequestHandlerClass=ResultHandler
        original_command=self.command
        def command(action,**kwargs):
            if action=='operator_heartbeat' and self.pause_heartbeat:return {'http':0,'seconds':0,'test_injected':'heartbeat_paused'}
            return original_command(action,**kwargs)
        self.command=command

    def _extra_samples(self):
        import multiprocessing
        from resource_sampler import sample
        ctx=multiprocessing.get_context('spawn');stop=ctx.Event()
        proc=ctx.Process(target=sample,args=(self.proc.pid,str(self.out),stop),name='phase4-external-sampler',daemon=True)
        proc.start()
        self.phase4_done.wait();stop.set();proc.join(5)
        if proc.is_alive():proc.terminate();proc.join(2)

    def _sample_loop(self):
        # Windows tree/resource queries are measured by a different interpreter.
        while not self.done.wait(1):
            waits=[];ticks=[]
            while self.waits:waits.append(self.waits.popleft())
            while self.ticks:ticks.append(self.ticks.popleft())
            with self.http_lock:active=list(self.http_active.values())
            self.agent.poll()
            self.log.emit('sample',http_active=active,python_threads=len(threading.enumerate()),
                control_error=self.engine.control_error,camera=self.camera_state(),lock_waits=waits,ticks=ticks,worker=self.voice.status())

    def start(self):super().start();self.extra_thread.start()
    def set_mode(self,mode):
        with self.engine.control_lock:
            self.vision_mode=mode
        (self.out/'mode.txt').write_text(mode,encoding='utf-8')
        self.log.emit('mode',mode=mode)
    def close(self):
        self.phase4_done.set()
        if self.extra_thread.is_alive():self.extra_thread.join(8)
        try:super().close()
        finally:
            if hasattr(self,'_restore'):
                detector,detect,recognizer,recognize=self._restore
                detector.detect=detect;recognizer.recognize=recognize


def short_run(args):
    lab=MeasuredLab(args.out,torch_threads=args.torch_threads,whisper_threads=args.whisper_threads)
    try:
        lab.start();lab.log.emit('trial_start',seconds=args.seconds)
        from python_controller.voice.transcriber import decode_audio
        sys.path.insert(0,str(ROOT/'docs/verification/voice_phase2'))
        from model_benchmark import wav_bytes
        manifest=json.loads((ROOT/'.tmp/voice-phase2/tts/manifest.json').read_text(encoding='utf-8-sig'))['files']
        raw=[wav_bytes(decode_audio((ROOT/'.tmp/voice-phase2/tts'/r['file']).read_bytes())) for r in manifest]
        start=time.monotonic();n=0
        for mode in ('follow','direct'):
            lab.set_mode(mode)
            deadline=time.monotonic()+args.seconds/2
            while time.monotonic()<deadline:
                result=lab.request('/api/voice/transcribe',raw[n%len(raw)],mime='audio/wav',model='small')
                lab.log.emit('trial_stt',mode=mode,index=n,case=manifest[n%len(raw)]['file'],reference=manifest[n%len(raw)]['reference'],**result)
                n+=1
                lab.command('agent_message',text='현재 로봇 상태 알려줘')
        lab.log.emit('trial_end',elapsed=time.monotonic()-start,stt=n)
    finally:lab.close()


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);p.add_argument('--seconds',type=int,default=60)
    p.add_argument('--torch-threads',type=int,choices=(1,2,4,6));p.add_argument('--whisper-threads',type=int,choices=(1,2,4),default=2)
    short_run(p.parse_args())
