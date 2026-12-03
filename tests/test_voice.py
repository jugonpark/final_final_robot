"""Voice tests use fake models and bounded workers, never hardware or model downloads."""
import importlib
import multiprocessing
import sys
import runpy
import time
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pytest


def voice():
    return importlib.import_module('python_controller.voice.transcriber')


def fake_worker(pipe, model_root, memory_name):
    """Spawn-safe fake protocol; no optional dependencies are required."""
    from multiprocessing.shared_memory import SharedMemory
    memory = SharedMemory(name=memory_name)
    while True:
        request = pipe.recv()
        if request is None:
            return
        token, length, model = request
        raw = bytes(memory.buf[:length])
        if raw == b'hang':
            time.sleep(5)
        if raw == b'crash':
            return
        if raw == b'error':
            pipe.send((token, {'status': 'error', 'code': 'MODEL_ERROR', 'error': '모델 오류'}))
        else:
            pipe.send((token, {'status': 'ready', 'text': '앞으로 10센티미터 이동해.'}))


def service(**kwargs):
    module = importlib.import_module('python_controller.voice.voice_service')
    return module.VoiceService(worker_target=fake_worker, readiness=lambda model: True, **kwargs)


def test_voice_package_is_optional_and_has_structured_errors():
    module = voice()
    error = module.VoiceError('INVALID_AUDIO')
    assert error.http_status == 400
    assert error.payload()['status'] == 'error'
    assert error.payload()['code'] == 'INVALID_AUDIO'


def test_transcriber_loads_once_and_passes_exact_korean_options(tmp_path):
    module = voice()
    model = Mock()
    model.transcribe.side_effect = lambda audio, **opts: (iter([SimpleNamespace(text=' 앞으로 10센티미터 이동해. ')]), None)
    factory = Mock(return_value=model)
    transcriber = module.Transcriber(tmp_path, model_factory=factory,
                                      decoder=lambda raw: np.ones(16000, dtype=np.float32))
    assert transcriber.transcribe(b'audio', 'small') == '앞으로 10센티미터 이동해.'
    transcriber.transcribe(b'audio', 'small')
    assert factory.call_count == 1
    assert factory.call_args.kwargs == {'device': 'cpu', 'compute_type': 'int8', 'cpu_threads': 2, 'local_files_only': True}
    assert model.transcribe.call_args.kwargs == {'language': 'ko', 'task': 'transcribe', 'beam_size': 3,
                                               'vad_filter': True, 'condition_on_previous_text': False}


@pytest.mark.parametrize('samples,code', [(np.zeros(16000, dtype=np.float32), 'EMPTY_TRANSCRIPT'),
                                          (np.ones(240001, dtype=np.float32), 'TOO_LONG'),
                                          (np.array([np.nan], dtype=np.float32), 'INVALID_AUDIO'),
                                          (np.empty(0, dtype=np.float32), 'INVALID_AUDIO')])
def test_transcriber_rejects_silence_length_and_invalid_decode(tmp_path, samples, code):
    module = voice()
    factory = Mock()
    with pytest.raises(module.VoiceError) as exc:
        module.Transcriber(tmp_path, model_factory=factory, decoder=lambda raw: samples).transcribe(b'audio', 'small')
    assert exc.value.code == code
    factory.assert_not_called()


def test_transcriber_empty_long_result_errors_and_model_switch_has_one_cache(tmp_path):
    module = voice()
    model = Mock()
    model.transcribe.side_effect = [(iter([]), None), (iter([SimpleNamespace(text='가' * 351)]), None),
                                  (iter([SimpleNamespace(text='왼쪽 20센티미터')]), None)]
    factory = Mock(return_value=model)
    transcriber = module.Transcriber(tmp_path, model_factory=factory, decoder=lambda raw: np.ones(16000, dtype=np.float32))
    for code in ('EMPTY_TRANSCRIPT', 'TEXT_TOO_LONG'):
        with pytest.raises(module.VoiceError) as exc:
            transcriber.transcribe(b'audio', 'small')
        assert exc.value.code == code
    assert transcriber.transcribe(b'audio', 'base') == '왼쪽 20센티미터'
    assert factory.call_count == 2


def test_corrupt_decoder_and_model_errors_are_structured(tmp_path):
    module = voice()
    for decoder, factory, code in [(Mock(side_effect=ValueError('bad file')), Mock(), 'INVALID_AUDIO'),
                                   (lambda raw: np.ones(16000, dtype=np.float32), Mock(side_effect=RuntimeError('secret path')), 'MODEL_ERROR')]:
        with pytest.raises(module.VoiceError) as exc:
            module.Transcriber(tmp_path, decoder=decoder, model_factory=factory).transcribe(b'audio', 'small')
        assert exc.value.code == code
        assert 'secret path' not in str(exc.value)


def test_missing_model_or_dependency_does_not_import_or_download(tmp_path):
    module = voice()
    with patch.object(module, 'dependencies_ready', return_value=False):
        status = module.model_status(tmp_path, 'small')
    assert status['ready'] is False
    assert status['installed'] is False
    with pytest.raises(module.VoiceError) as exc:
        module.Transcriber(tmp_path).transcribe(b'audio', 'small')
    assert exc.value.code == 'NOT_READY'


def test_official_small_base_file_preflight_requires_local_tokenizer(tmp_path):
    module = voice()
    directory = tmp_path / 'small'
    directory.mkdir()
    for name in ('model.bin', 'config.json', 'tokenizer.json', 'vocabulary.txt'):
        (directory / name).write_bytes(b'local')
    with patch.object(module, 'dependencies_ready', return_value=True):
        assert module.model_status(tmp_path, 'small')['ready']
        (directory / 'tokenizer.json').unlink()
        assert not module.model_status(tmp_path, 'small')['ready']


def test_raw_size_and_model_are_checked_before_worker():
    module = voice()
    with service(timeout_s=2) as current:
        for raw, model, code in [(b'', 'small', 'INVALID_AUDIO'),
                                  (b'x' * (module.MAX_AUDIO_BYTES + 1), 'small', 'TOO_LARGE'),
                                  (b'audio', '../../file', 'INVALID_MODEL')]:
            with pytest.raises(module.VoiceError) as exc:
                current.transcribe(raw, model)
            assert exc.value.code == code
        assert not current.status()['busy']


def test_service_real_spawn_reuses_worker_and_returns_only_text():
    with service(timeout_s=10) as current:
        assert current.transcribe(b'audio')['text'] == '앞으로 10센티미터 이동해.'
        pid = current.worker_pid
        assert current.transcribe(b'audio')['status'] == 'ready'
        assert current.worker_pid == pid
        assert set(current.transcribe(b'audio')) == {'status', 'text'}


def test_service_one_slot_timeout_terminates_actual_worker_before_retry():
    module = voice()
    current = service(timeout_s=.8)
    result = []
    thread = Thread(target=lambda: result.append(pytest.raises(module.VoiceError, current.transcribe, b'hang')))
    thread.start()
    deadline = time.monotonic() + 2
    while not current.status()['busy'] and time.monotonic() < deadline:
        time.sleep(.01)
    with pytest.raises(module.VoiceError) as exc:
        current.transcribe(b'audio')
    assert exc.value.code == 'BUSY'
    thread.join(3)
    assert not thread.is_alive()
    assert result[0].value.code == 'TIMEOUT'
    assert current.worker_pid is None
    current.timeout_s = 10
    assert current.transcribe(b'audio')['status'] == 'ready'
    current.close()
    with pytest.raises(module.VoiceError) as exc:
        current.transcribe(b'audio')
    assert exc.value.code == 'CLOSED'


def test_service_model_failure_crash_and_shutdown_are_bounded():
    module = voice()
    current = service(timeout_s=10)
    with pytest.raises(module.VoiceError) as exc:
        current.transcribe(b'error')
    assert exc.value.code == 'MODEL_ERROR'
    with pytest.raises(module.VoiceError) as exc:
        current.transcribe(b'crash')
    assert exc.value.code == 'MODEL_ERROR'
    current.close()
    current.close()
    assert current.worker_pid is None


def test_decoder_stops_as_soon_as_actual_samples_exceed_limit():
    module = voice()
    frame = SimpleNamespace(samples=16001, to_ndarray=lambda: np.ones((1, 16001), dtype=np.float32))
    decoded = Mock()
    decoded.__iter__ = Mock(return_value=iter([frame] * 30))
    container = Mock()
    container.__enter__ = Mock(return_value=container)
    container.__exit__ = Mock(return_value=False)
    container.decode.return_value = decoded
    resampler = Mock()
    resampler.resample.side_effect = lambda value: [value] if value else []
    fake_av = SimpleNamespace(open=Mock(return_value=container), AudioResampler=Mock(return_value=resampler))
    with patch.dict(sys.modules, {'av': fake_av}):
        with pytest.raises(module.VoiceError) as exc:
            module.decode_audio(b'\x1aE\xdf\xa3compressed')
    assert exc.value.code == 'TOO_LONG'
    assert resampler.resample.call_count == 15


def stalled_worker(pipe, model_root, memory_name):
    time.sleep(10)


def test_large_audio_to_worker_that_never_reads_still_times_out():
    module = importlib.import_module('python_controller.voice.voice_service')
    current = module.VoiceService(worker_target=stalled_worker, readiness=lambda model: True, timeout_s=.4)
    started = time.monotonic()
    with pytest.raises(voice().VoiceError) as exc:
        current.transcribe(b'x' * (5 * 1024 * 1024))
    assert exc.value.code == 'TIMEOUT'
    assert time.monotonic() - started < 2
    assert current.worker_pid is None
    current.close()


def test_shutdown_interrupts_active_job_and_releases_process():
    current = service(timeout_s=10)
    outcome = []
    def run():
        with pytest.raises(voice().VoiceError) as exc:
            current.transcribe(b'hang')
        outcome.append(exc.value.code)
    job = Thread(target=run)
    job.start()
    deadline = time.monotonic() + 2
    while current.worker_pid is None and time.monotonic() < deadline:
        time.sleep(.01)
    current.close()
    job.join(2)
    assert not job.is_alive()
    assert outcome == ['CLOSED']
    assert current.worker_pid is None


def test_untrusted_playlist_or_filename_is_not_opened_by_decoder():
    module = voice()
    fake_av = SimpleNamespace(open=Mock())
    with patch.dict(sys.modules, {'av': fake_av}):
        for raw in (b'#EXTM3U\nhttp://example.invalid/audio.wav', b'C:/private/audio.wav', b'bad audio'):
            with pytest.raises(module.VoiceError) as exc:
                module.decode_audio(raw)
            assert exc.value.code == 'INVALID_AUDIO'
    fake_av.open.assert_not_called()


def test_install_script_check_never_downloads_and_download_is_explicit(tmp_path):
    script = Path(__file__).resolve().parents[1] / 'scripts' / 'install_voice_models.py'
    assert script.is_file(), 'Explicit offline model installer is required'
    functions = runpy.run_path(str(script))
    hub = SimpleNamespace(snapshot_download=Mock())
    with patch.dict(sys.modules, {'huggingface_hub': hub}):
        assert functions['main'](['--check', '--model', 'base', '--model-root', str(tmp_path)]) == 1
        hub.snapshot_download.assert_not_called()
        def download(**kwargs):
            directory = Path(kwargs['local_dir'])
            directory.mkdir(parents=True)
            for name in voice().MODEL_FILES:
                (directory / name).write_bytes(b'local')
        hub.snapshot_download.side_effect = download
        with patch.object(voice(), 'dependencies_ready', return_value=True):
            assert functions['main'](['--download', '--model', 'base', '--model-root', str(tmp_path)]) == 0
        assert hub.snapshot_download.call_args.kwargs['repo_id'] == 'Systran/faster-whisper-base'
        assert 'local_dir_use_symlinks' not in hub.snapshot_download.call_args.kwargs


def test_dead_idle_worker_is_reported_and_first_new_request_recovers():
    with service(timeout_s=10) as current:
        current.transcribe(b'audio')
        old_pid=current.worker_pid
        healthy=current.status()['worker']
        assert healthy['alive'] is True and healthy['pid']==old_pid
        current._process.terminate()
        current._process.join(2)
        assert current.status()['worker']['state']=='dead'
        assert current.transcribe(b'audio')['status']=='ready'
        assert current.worker_pid!=old_pid
        assert current.status()['worker']['alive'] is True


def test_dead_idle_worker_recovers_first_request_without_status_poll():
    with service(timeout_s=10) as current:
        current.transcribe(b'audio')
        current._process.terminate()
        current._process.join(2)
        assert current.transcribe(b'audio')['status']=='ready'


def test_forced_active_worker_death_releases_slot_and_next_request_recovers():
    current=service(timeout_s=10)
    current.transcribe(b'audio')
    outcomes=[]
    def run():
        try:current.transcribe(b'hang')
        except voice().VoiceError as exc:outcomes.append(exc.code)
    job=Thread(target=run);job.start()
    deadline=time.monotonic()+2
    while not current.status()['busy'] and time.monotonic()<deadline:time.sleep(.01)
    current._process.terminate()
    job.join(3)
    assert not job.is_alive() and outcomes==['MODEL_ERROR']
    assert not current.status()['busy']
    assert current.transcribe(b'audio')['status']=='ready'
    current.close()
    assert current.status()['worker']['state']=='closed'
