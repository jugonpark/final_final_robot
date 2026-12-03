"""Offline Faster-Whisper adapter. Optional native libraries are imported in the worker."""
import importlib.util
import gc
import io
from pathlib import Path


MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_AUDIO_SECONDS = 15
SAMPLE_RATE = 16000
MAX_TEXT = 350
MODELS = ('small', 'base')
MODEL_ROOT = Path(__file__).resolve().parents[2] / '.tmp' / 'voice-models'
MODEL_FILES = ('model.bin', 'config.json', 'tokenizer.json', 'vocabulary.txt')

ERRORS = {
    'INVALID_AUDIO': (400, '오디오를 읽을 수 없습니다. 다시 녹음해 주세요.'),
    'INVALID_MODEL': (400, '지원하는 STT 모델을 선택해 주세요.'),
    'FORBIDDEN': (403, '로컬 관제 화면에서 음성을 요청해 주세요.'),
    'TOO_LARGE': (413, '음성 파일은 5MB 이하여야 합니다.'),
    'UNSUPPORTED_MEDIA': (415, '지원하지 않는 녹음 형식입니다. Chrome 또는 Edge를 사용해 주세요.'),
    'TOO_LONG': (422, '음성은 15초 이내로 다시 녹음해 주세요.'),
    'EMPTY_TRANSCRIPT': (422, '음성을 찾지 못했습니다. 마이크와 주변 소음을 확인해 주세요.'),
    'TEXT_TOO_LONG': (422, '인식 결과가 350자를 넘었습니다. 짧게 다시 녹음하거나 직접 입력해 주세요.'),
    'BUSY': (429, '다른 음성을 인식 중입니다. 잠시 후 다시 시도해 주세요.'),
    'NOT_READY': (503, '음성 의존성과 선택한 모델을 먼저 설치해 주세요. 텍스트 입력은 사용할 수 있습니다.'),
    'MODEL_ERROR': (503, '음성을 인식하지 못했습니다. 모델 준비 상태를 확인해 주세요.'),
    'CLOSED': (503, '음성 서비스가 종료되었습니다.'),
    'TIMEOUT': (504, '음성 처리 시간이 초과되었습니다. 짧게 녹음하거나 Base 모델을 사용해 주세요.'),
}


class VoiceError(Exception):
    def __init__(self, code):
        self.code = code if code in ERRORS else 'MODEL_ERROR'
        self.http_status, message = ERRORS[self.code]
        super().__init__(message)

    def payload(self):
        return {'status': 'error', 'code': self.code, 'error': str(self)}


def dependencies_ready():
    # Avoid native imports (and model loading) in the control process and status route.
    return all(importlib.util.find_spec(name) is not None
               for name in ('faster_whisper', 'av', 'numpy', 'ctranslate2', 'onnxruntime'))


def model_status(model_root, model):
    installed = all((path := Path(model_root) / model / file).is_file() and path.stat().st_size > 0
                    for file in MODEL_FILES)
    deps = dependencies_ready()
    ready = installed and deps
    return {'installed': installed, 'ready': ready,
            'reason': '로컬 파일 준비 완료 · 첫 사용 시 모델 로딩' if ready else
                      '음성 의존성 미설치' if not deps else '모델 파일 미설치 또는 불완전'}


def validate_request(raw, model):
    if model not in MODELS:
        raise VoiceError('INVALID_MODEL')
    if not isinstance(raw, bytes) or not raw:
        raise VoiceError('INVALID_AUDIO')
    if len(raw) > MAX_AUDIO_BYTES:
        raise VoiceError('TOO_LARGE')


def audio_format(raw):
    if raw.startswith(b'\x1aE\xdf\xa3'):
        return 'matroska', 'audio/webm'
    if raw.startswith(b'OggS'):
        return 'ogg', 'audio/ogg'
    if raw.startswith(b'RIFF') and raw[8:12] == b'WAVE':
        return 'wav', 'audio/wav'
    raise VoiceError('INVALID_AUDIO')


def decode_audio(raw):
    """Decode in memory, checking sample budget before appending each resampled frame."""
    import av
    import numpy as np

    resampler = None
    try:
        input_format, _ = audio_format(raw)
        chunks, samples = [], 0
        # Forced demuxers prevent playlist/file/URL resolution from uploaded contents.
        with av.open(io.BytesIO(raw), mode='r', format=input_format,
                     options={'protocol_whitelist': 'pipe'}) as container:
            resampler = av.AudioResampler(format='flt', layout='mono', rate=SAMPLE_RATE)
            for frame in container.decode(audio=0):
                for part in resampler.resample(frame):
                    samples += part.samples
                    if samples > SAMPLE_RATE * MAX_AUDIO_SECONDS:
                        raise VoiceError('TOO_LONG')
                    chunks.append(part.to_ndarray().reshape(-1))
            for part in resampler.resample(None):
                samples += part.samples
                if samples > SAMPLE_RATE * MAX_AUDIO_SECONDS:
                    raise VoiceError('TOO_LONG')
                chunks.append(part.to_ndarray().reshape(-1))
        return np.concatenate(chunks).astype(np.float32, copy=False) if chunks else np.empty(0, dtype=np.float32)
    except VoiceError:
        raise
    except Exception as exc:
        raise VoiceError('INVALID_AUDIO') from exc
    finally:
        if resampler is not None:
            # PyAV resampler graphs retain native threads in reference cycles.
            # Reclaim at the request boundary in the isolated STT worker, rather
            # than accumulating hundreds until an unrelated automatic collection.
            # See SYSTRAN/faster-whisper audio.py and issue #390.
            resampler = None
            gc.collect()


class Transcriber:
    def __init__(self, model_root=MODEL_ROOT, *, model_factory=None, decoder=decode_audio):
        self.model_root = Path(model_root)
        self.model_factory = model_factory
        self.decoder = decoder
        self._model = None
        self._model_name = None

    def transcribe(self, raw, model='small'):
        validate_request(raw, model)
        if self.model_factory is None and not model_status(self.model_root, model)['ready']:
            raise VoiceError('NOT_READY')
        import numpy as np

        try:
            audio = self.decoder(raw)
        except VoiceError:
            raise
        except Exception as exc:
            raise VoiceError('INVALID_AUDIO') from exc
        if (not isinstance(audio, np.ndarray) or audio.ndim != 1 or audio.size == 0 or
                not np.isfinite(audio).all()):
            raise VoiceError('INVALID_AUDIO')
        if audio.size > SAMPLE_RATE * MAX_AUDIO_SECONDS:
            raise VoiceError('TOO_LONG')
        if np.max(np.abs(audio)) < 1e-5:
            raise VoiceError('EMPTY_TRANSCRIPT')
        try:
            if self._model_name != model:
                self._model = None  # Bound memory to one active model, including model switches.
                self._model_name = None
                factory = self.model_factory
                if factory is None:
                    from faster_whisper import WhisperModel
                    factory = WhisperModel
                self._model = factory(str(self.model_root / model), device='cpu', compute_type='int8',
                                      cpu_threads=2, local_files_only=True)
                self._model_name = model
            segments, _ = self._model.transcribe(audio, language='ko', task='transcribe', beam_size=3,
                                                 vad_filter=True, condition_on_previous_text=False)
            text = ''.join(segment.text for segment in segments).strip()
        except Exception as exc:
            raise VoiceError('MODEL_ERROR') from exc
        if not text:
            raise VoiceError('EMPTY_TRANSCRIPT')
        if len(text) > MAX_TEXT:
            raise VoiceError('TEXT_TOO_LONG')
        return text

