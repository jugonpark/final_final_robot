"""Spawn boundary tests use synthetic data and forbid network, never a camera/motor."""
import os
from queue import Queue
import time
from python_controller.config import load_config


def fake_vision(config, capture, results, status, stop, hand_only, target):
    import socket
    import numpy as np
    from python_controller.models import PerceptionFrame
    assert set(config)=={'camera','vision','gesture','safety'}
    assert 'communication' not in config
    try:
        socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    except OSError:
        blocked=True
    else:blocked=False
    timestamp=time.monotonic()-1
    image=np.zeros((2,2,3),dtype=np.uint8)
    capture.put((77,(image,timestamp,0)))
    results.put((81,dict(frame=PerceptionFrame(timestamp,640,480,()),image=image,hands=[],
        timestamps={'captured_at':timestamp},completed_at=timestamp+.1,worker_pid=os.getpid(),network_blocked=blocked)))
    status.put(dict(status='RUNNING',camera_status='CAPTURING',error=None,tracking_error=None))
    stop.wait(10)


def test_latest_ipc_mailbox_is_bounded():
    from python_controller.vision.process_stream import _offer
    q=Queue(maxsize=1)
    for n in range(1000):assert _offer(q,n)
    assert q.qsize()==1 and q.get_nowait()==999


def test_spawn_preserves_capture_age_and_detects_worker_death():
    from python_controller.vision.process_stream import ProcessVisionStream
    stream=ProcessVisionStream(load_config(),worker=fake_vision)
    try:
        stream.target_id=7;stream.hand_only=True;stream.start()
        deadline=time.monotonic()+10
        while stream.latest() is None and time.monotonic()<deadline:time.sleep(.01)
        result=stream.latest();assert result is not None,stream.error
        assert result['worker_pid']!=os.getpid() and result['network_blocked']
        assert time.monotonic()-result['frame'].timestamp>=1
        assert result['timestamps']['captured_at']==result['frame'].timestamp
        assert stream.results.version==81 and stream.capture.version==77
        stream._process.terminate()
        deadline=time.monotonic()+5
        while not stream.error and time.monotonic()<deadline:time.sleep(.01)
        assert 'WORKER_EXITED' in stream.error
        assert stream.camera_status=='CAMERA_ERROR'
    finally:stream.close()
    assert stream.stopped


def test_stop_does_not_wait_for_model_shutdown_under_control_lock():
    from python_controller.vision.process_stream import ProcessVisionStream
    stream=ProcessVisionStream(load_config(),worker=fake_vision)
    stream.start();started=time.monotonic();stream.stop()
    assert time.monotonic()-started<.1
    stream.close();assert stream.stopped


def locked_vision(config,capture,results,status,stop,hand_only,target):
    capture.lock.acquire()
    capture.version.value=1
    status.put(dict(status='LOCK_HELD',camera_status='CAPTURING',error=None,tracking_error=None))
    stop.wait(10)


def test_killed_writer_cannot_strand_control_or_cleanup_on_shared_lock():
    from python_controller.vision.process_stream import ProcessVisionStream
    stream=ProcessVisionStream(load_config(),worker=locked_vision)
    try:
        stream.start();deadline=time.monotonic()+10
        while stream.status!='LOCK_HELD' and time.monotonic()<deadline:time.sleep(.01)
        assert stream.status=='LOCK_HELD',stream.error
        stream._process.terminate()
        deadline=time.monotonic()+5
        while not stream.error and time.monotonic()<deadline:time.sleep(.01)
        assert 'WORKER_EXITED' in stream.error
        started=time.monotonic();stream.hand_only=True;stream.target_id=None;stream.stop()
        assert time.monotonic()-started<.1
    finally:stream.close()
    assert stream.stopped
