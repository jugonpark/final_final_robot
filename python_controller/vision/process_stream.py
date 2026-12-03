"""Keep model/native GC outside the control interpreter; latest-only bounded IPC."""
import copy
import multiprocessing
from multiprocessing.shared_memory import SharedMemory
import pickle
from queue import Empty, Full
import threading
import time

from python_controller.dashboard_runtime import LatestSlot


def _offer(queue, value):
    if hasattr(queue,'write_latest'):return queue.write_latest(value)
    try:
        queue.put_nowait(value)
        return True
    except Full:
        try:queue.get_nowait()
        except Empty:return False  # A feeder is still writing; retry latest next iteration.
        try:
            queue.put_nowait(value)
            return True
        except Full:return False


class _StopFlag:
    # A killed child must not strand a process-shared Event/Value lock in stop().
    def __init__(self,context):self.flag=context.Value('b',False,lock=False)
    def set(self):self.flag.value=True
    def is_set(self):return bool(self.flag.value)
    def wait(self,seconds):
        deadline=time.monotonic()+seconds
        while not self.is_set():
            remaining=deadline-time.monotonic()
            if remaining<=0:return False
            time.sleep(min(.01,remaining))
        return True


class _Mailbox:
    """One shared image + bounded metadata; no pipe read can hang after child death."""
    def __init__(self,context,kind,image_bytes):
        self.kind=kind;self.image_bytes=image_bytes;self.metadata_bytes=256*1024
        self._memory=SharedMemory(create=True,size=image_bytes+self.metadata_bytes);self.name=self._memory.name
        self.lock=context.Lock();self.version=context.Value('Q',0,lock=False)
        self.meta_length=context.Value('I',0,lock=False);self.image_length=context.Value('I',0,lock=False)
        self._seen=0;self._owner=True
    def __getstate__(self):return {k:v for k,v in self.__dict__.items() if k!='_memory'}
    def __setstate__(self,state):
        self.__dict__.update(state);self._owner=False;self._memory=None
    def _buffer(self):
        if self._memory is None:self._memory=SharedMemory(name=self.name)
        return self._memory.buf
    def write_latest(self,value):
        image=None;shape=None;packed=value
        if self.kind!='status':
            version,payload=value
            if self.kind=='capture':image=payload[0];packed=(version,payload[1:])
            else:image=payload['image'];packed=(version,{k:v for k,v in payload.items() if k!='image'})
            import numpy as np
            if not isinstance(image,np.ndarray) or image.dtype!=np.uint8 or image.ndim!=3 or image.shape[2]!=3:
                raise ValueError('Vision IPC requires uint8 BGR frames')
            shape=image.shape;image=image.tobytes()
        raw=pickle.dumps((packed,shape),protocol=5)
        if len(raw)>self.metadata_bytes or image is not None and len(image)>self.image_bytes:
            raise ValueError('Vision IPC frame exceeds configured bound')
        if not self.lock.acquire(False):return False
        try:
            buffer=self._buffer()
            if image is not None:buffer[:len(image)]=image
            buffer[self.image_bytes:self.image_bytes+len(raw)]=raw
            self.image_length.value=len(image) if image is not None else 0;self.meta_length.value=len(raw)
            self.version.value+=1
            return True
        finally:self.lock.release()
    def put(self,value):
        while not self.write_latest(value):time.sleep(.001)
    def get_nowait(self):
        if self._seen==self.version.value or not self.lock.acquire(False):raise Empty
        try:
            version=self.version.value
            if version==self._seen:raise Empty
            buffer=self._buffer();raw=bytes(buffer[self.image_bytes:self.image_bytes+self.meta_length.value])
            image=bytes(buffer[:self.image_length.value]);self._seen=version
        finally:self.lock.release()
        packed,shape=pickle.loads(raw)
        if shape is None:return packed
        import numpy as np
        image=np.frombuffer(image,dtype=np.uint8).reshape(shape)
        version,payload=packed
        if self.kind=='capture':return version,(image,*payload)
        return version,{**payload,'image':image}
    def cancel_join_thread(self):pass
    def close(self):
        if self._memory is not None:
            self._memory.close()
            if self._owner:self._memory.unlink()
            self._memory=None;self._owner=False


def _vision_worker(config, capture, results, status, stop, hand_only, target):
    from python_controller.dashboard_runtime import VisionStream
    stream=VisionStream(config);last_capture=last_result=-1;last_status=None;next_status=0
    try:
        stream.start()
        while not stop.wait(.005):
            stream.hand_only=bool(hand_only.value)
            stream.target_id=None if target.value<0 else target.value
            version,value=stream.capture.get()
            if value is not None and version!=last_capture and _offer(capture,(version,value)):last_capture=version
            version,value=stream.results.get()
            if value is not None and version!=last_result and _offer(results,(version,value)):last_result=version
            state=dict(status=stream.status,camera_status=stream.camera_status,error=stream.error,tracking_error=stream.tracking_error)
            now=time.monotonic()
            if state!=last_status or now>=next_status:
                if _offer(status,state):last_status=state;next_status=now+.1
    finally:stream.close()


def _entry(config, capture, results, status, stop, hand_only, target, worker):
    import socket
    import sys
    def no_network(event,args):
        if event=='socket.__new__' and args[1] in (socket.AF_INET,socket.AF_INET6):
            raise OSError('Vision worker has no network/control authority')
    sys.addaudithook(no_network)
    try:worker(config,capture,results,status,stop,hand_only,target)
    except Exception as exc:
        _offer(status,dict(status='VISION_WORKER_ERROR',camera_status='CAMERA_ERROR',tracking_error=None,
            error=f'VISION_WORKER: {type(exc).__name__}: {exc}'))
    finally:
        # Do not wait for a large stale image feeder when its consumer has stopped.
        for queue in (capture,results,status):queue.cancel_join_thread();queue.close()


class ProcessVisionStream:
    """Same stream interface, no engine/session/approval objects cross the spawn boundary.

    Windows Python monotonic uses the process-independent performance counter.
    Worker timestamps are kept verbatim. A late/dead worker cannot grant freshness.
    Shared memory holds one image per capture/result slot. Locks are acquired
    nonblocking; a dead child holding one cannot stall control or worker cleanup.
    """
    def __init__(self,config,*,worker=_vision_worker):
        self.cfg=copy.deepcopy({key:config[key] for key in ('camera','vision','gesture')})
        self.cfg['safety']={'perception_timeout_s':config['safety']['perception_timeout_s']}
        self.capture,self.results=LatestSlot(),LatestSlot()
        self.error=self.tracking_error=None;self.status='LOADING_VISION_WORKER';self.camera_status='OPENING_CAMERA'
        context=multiprocessing.get_context('spawn')
        image_bytes=config['camera']['width']*config['camera']['height']*3
        if not 0<image_bytes<=16*1024*1024:raise ValueError('Vision IPC image bound invalid')
        self._capture=_Mailbox(context,'capture',image_bytes);self._results=_Mailbox(context,'results',image_bytes)
        self._status=_Mailbox(context,'status',0)
        self._stop=_StopFlag(context);self._hand=context.Value('b',False,lock=False);self._target=context.Value('q',-1,lock=False)
        self._worker=worker;self._process=None;self._thread=None;self._closed=threading.Event();self._pid=None

    @property
    def hand_only(self):return bool(self._hand.value)
    @hand_only.setter
    def hand_only(self,value):self._hand.value=bool(value)
    @property
    def target_id(self):return None if self._target.value<0 else self._target.value
    @target_id.setter
    def target_id(self,value):self._target.value=-1 if value is None else int(value)
    @property
    def worker_pid(self):return self._pid

    def start(self):
        if self._thread is not None or self._closed.is_set():return
        # start() is called by update_camera under control_lock. Spawn and joins
        # belong to this background thread, never the control/HTTP critical path.
        self._thread=threading.Thread(target=self._run,name='vision-process-reader',daemon=True);self._thread.start()

    def _run(self):
        process=None
        try:
            if self._stop.is_set():return
            process=multiprocessing.get_context('spawn').Process(target=_entry,
                args=(self.cfg,self._capture,self._results,self._status,self._stop,self._hand,self._target,self._worker),
                name='dig-vision',daemon=True)
            self._process=process;process.start();self._pid=process.pid
            while not self._stop.is_set():
                for queue,slot in ((self._capture,self.capture),(self._results,self.results)):
                    try:version,value=queue.get_nowait()
                    except Empty:continue
                    if self._stop.is_set():break
                    slot.put(value)
                    with slot.lock:slot.version=version
                try:state=self._status.get_nowait()
                except Empty:state=None
                if state:
                    for key in ('status','camera_status','error','tracking_error'):setattr(self,key,state[key])
                if not process.is_alive():
                    self.error=self.error or f'VISION_WORKER_EXITED: {process.exitcode}'
                    self.camera_status='CAMERA_ERROR';self.status='VISION_WORKER_EXITED';break
                self._stop.wait(.005)
        except Exception as exc:
            self.error=f'VISION_WORKER: {type(exc).__name__}: {exc}'
            self.camera_status='CAMERA_ERROR';self.status='VISION_WORKER_ERROR'
        finally:
            self._stop.set()
            if process is not None and process.pid is not None:
                process.join(2)
                if process.is_alive():process.terminate();process.join(.5)
                if process.is_alive():process.kill();process.join(.5)
                if not process.is_alive():process.close()
            for queue in (self._capture,self._results,self._status):queue.close();queue.cancel_join_thread()
            self._closed.set()

    def latest(self):return self.results.get()[1]
    def latest_capture(self):return self.capture.get()[1]
    @property
    def stopped(self):return self._closed.is_set()
    def stop(self):self._stop.set()
    def close(self):
        self.stop()
        if self._thread is None:self._run()
        else:self._thread.join(4)
