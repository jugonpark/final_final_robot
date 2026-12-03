"""One spawn worker isolates native decoding/STT from robot control and permits bounded shutdown."""
import multiprocessing
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path
from threading import Event, Lock
from time import monotonic
from uuid import uuid4

from .transcriber import MAX_AUDIO_BYTES, MODEL_ROOT, MODELS, VoiceError, model_status, validate_request


def _worker(pipe, model_root, memory_name):
    from .transcriber import Transcriber
    transcriber = Transcriber(model_root)
    memory = SharedMemory(name=memory_name)
    try:
        while True:
            request = pipe.recv()
            if request is None:
                return
            token, length, model = request
            raw = bytes(memory.buf[:length])
            try:
                result = {'status': 'ready', 'text': transcriber.transcribe(raw, model)}
            except VoiceError as exc:
                result = exc.payload()
            except Exception:
                result = VoiceError('MODEL_ERROR').payload()
            pipe.send((token, result))
    except (EOFError, BrokenPipeError, OSError):
        return
    finally:
        pipe.close()
        memory.close()


class VoiceService:
    def __init__(self, model_root=MODEL_ROOT, *, timeout_s=30, worker_target=_worker, readiness=None):
        self.model_root = Path(model_root)
        self.timeout_s = timeout_s
        self._target = worker_target
        self._readiness = readiness
        self._slot = Lock()
        self._lifecycle = Lock()
        self._closed = Event()
        self._process = None
        self._pipe = None
        self._memory = None

    @property
    def worker_pid(self):
        with self._lifecycle:
            return self._process.pid if self._process is not None else None

    def status(self):
        models = {name: model_status(self.model_root, name) for name in MODELS}
        with self._lifecycle:
            process=self._process
            alive=bool(process is not None and process.is_alive())
            worker={'pid':process.pid if process is not None else None,'alive':alive,
                    'state':'closed' if self._closed.is_set() else 'not_started' if process is None
                            else 'dead' if not alive else 'busy' if self._slot.locked() else 'idle'}
        return {'status': 'closed' if self._closed.is_set() else 'ready' if models['small']['ready'] else 'not_ready',
                'busy': self._slot.locked(), 'default_model': 'small', 'models': models,'worker':worker}

    def _start(self):
        with self._lifecycle:
            dead=self._process is not None and not self._process.is_alive()
        # An externally killed idle worker has no in-flight result to preserve.
        if dead and not self._stop():
            raise VoiceError('MODEL_ERROR')
        with self._lifecycle:
            if self._closed.is_set():
                raise VoiceError('CLOSED')
            if self._process is None:
                context = multiprocessing.get_context('spawn')
                parent, child = context.Pipe()
                memory = SharedMemory(create=True, size=MAX_AUDIO_BYTES)
                process = context.Process(target=self._target, args=(child, self.model_root, memory.name),
                                          name='dig-voice', daemon=True)
                try:
                    process.start()
                except Exception:
                    parent.close()
                    child.close()
                    memory.close()
                    memory.unlink()
                    raise VoiceError('MODEL_ERROR')
                child.close()
                self._process, self._pipe, self._memory = process, parent, memory
            return self._process, self._pipe, self._memory

    def _stop(self):
        with self._lifecycle:
            process, pipe = self._process, self._pipe
            if process is None:
                return True
            if process.is_alive():
                process.terminate()
            process.join(timeout=.5)
            if process.is_alive():
                process.kill()
                process.join(timeout=.5)
            if process.is_alive():
                # Fail closed: keep the process and occupied slot; never stack workers.
                return False
            if pipe:
                pipe.close()
            process.close()
            self._memory.close()
            self._memory.unlink()
            self._memory = None
            self._process = self._pipe = None
            return True

    def transcribe(self, raw, model='small', *, timeout_s=None):
        validate_request(raw, model)
        if self._closed.is_set():
            raise VoiceError('CLOSED')
        if not self._slot.acquire(blocking=False):
            raise VoiceError('BUSY')
        release = True
        try:
            ready = self._readiness(model) if self._readiness else model_status(self.model_root, model)['ready']
            if not ready:
                raise VoiceError('NOT_READY')
            deadline = monotonic() + (self.timeout_s if timeout_s is None else min(timeout_s, self.timeout_s))
            process, pipe, memory = self._start()
            token = uuid4().hex
            with self._lifecycle:
                if self._closed.is_set():
                    raise VoiceError('CLOSED')
                memory.buf[:len(raw)] = raw
                # Only this small descriptor uses IPC. Audio never blocks a pipe send.
                pipe.send((token, len(raw), model))
            while True:
                if self._closed.is_set():
                    raise VoiceError('CLOSED')
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise VoiceError('TIMEOUT')
                if pipe.poll(min(.05, remaining)):
                    response_token, result = pipe.recv()
                    with self._lifecycle:
                        if self._memory is not None:
                            self._memory.buf[:len(raw)] = b'\0' * len(raw)
                    if response_token != token or monotonic() > deadline:
                        raise VoiceError('TIMEOUT')
                    if result.get('status') == 'error':
                        raise VoiceError(result.get('code', 'MODEL_ERROR'))
                    text = result.get('text')
                    if not isinstance(text, str) or not 0 < len(text.strip()) <= 350:
                        raise VoiceError('MODEL_ERROR')
                    return {'status': 'ready', 'text': text}
                if not process.is_alive():
                    raise VoiceError('MODEL_ERROR')
        except VoiceError as exc:
            if exc.code in ('TIMEOUT', 'CLOSED', 'MODEL_ERROR'):
                release = self._stop()
            raise
        except (EOFError, OSError, ValueError) as exc:
            release = self._stop()
            raise VoiceError('CLOSED' if self._closed.is_set() else 'MODEL_ERROR') from exc
        finally:
            if release:
                self._slot.release()

    def close(self):
        self._closed.set()
        self._stop()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
