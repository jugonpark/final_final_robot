"""Actual offline Whisper measurements on clearly labeled Windows TTS speech.

No robot, microphone, remote inference or command parser is used here.
Run from the repository root after explicit dependency/model installation.
"""
import io
import json
import platform
from pathlib import Path
import re
import sys
import threading
import time
import wave

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
import numpy as np
import psutil
from faster_whisper import WhisperModel
from python_controller.voice.transcriber import Transcriber, VoiceError, decode_audio, model_status, MODEL_ROOT

OUT = ROOT / '.tmp/voice-phase2'


def wav_bytes(audio):
    out = io.BytesIO()
    with wave.open(out, 'wb') as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes((np.clip(audio, -1, 1) * 32767).astype('<i2').tobytes())
    return out.getvalue()


def cer(reference, hypothesis):
    # Literal CER only; never rewrite directions, units, numbers or negation.
    clean = lambda text: re.sub(r'[\s.,!?。？！]', '', text)
    a, b = clean(reference), clean(hypothesis)
    row = list(range(len(b) + 1))
    for i, left in enumerate(a, 1):
        new = [i]
        for j, right in enumerate(b, 1):
            new.append(min(row[j] + 1, new[j-1] + 1, row[j-1] + (left != right)))
        row = new
    return row[-1] / max(1, len(a))


def main():
    manifest = json.loads((OUT / 'tts/manifest.json').read_text(encoding='utf-8-sig'))
    assert manifest['korean_available'] and len(manifest['files']) == 14
    assert manifest['files'][0]['reference'] == '앞으로 10센티미터 이동해.'
    process = psutil.Process()
    report = {'scope': 'ACTUAL local Whisper on SYNTHETIC Korean Windows Heami speech; NOT microphone accuracy',
              'platform': platform.platform(), 'logical_cpus': psutil.cpu_count(),
              'physical_cpus': psutil.cpu_count(logical=False), 'cpu_threads': 2,
              'compute_type': 'int8', 'voice': manifest['selected_voice'], 'models': {}}
    for model in ('base', 'small'):
        assert model_status(MODEL_ROOT, model)['ready']
        entry = {'cases': [], 'model_loads': [], 'rss_peak_bytes': 0}
        report['models'][model] = entry
        done = threading.Event()

        def sample():
            while not done.wait(.05):
                entry['rss_peak_bytes'] = max(entry['rss_peak_bytes'], process.memory_info().rss)

        monitor = threading.Thread(target=sample, daemon=True)
        monitor.start()

        def factory(*args, **kwargs):
            start = time.perf_counter()
            loaded = WhisperModel(*args, **kwargs)
            entry['model_loads'].append({'seconds': time.perf_counter() - start,
                                         'options': kwargs})
            return loaded

        transcriber = Transcriber(model_factory=factory)
        try:
            for condition in ('tts_clean', 'tts_generated_noise_10dB'):
                for item in manifest['files']:
                    audio = decode_audio((OUT / 'tts' / item['file']).read_bytes())
                    if condition != 'tts_clean':
                        rng = np.random.default_rng(20261202)
                        rms = float(np.sqrt(np.mean(audio ** 2)))
                        audio = np.clip(audio + rng.normal(0, rms / np.sqrt(10), audio.size), -1, 1).astype(np.float32)
                    raw = wav_bytes(audio)
                    cpu = process.cpu_times()
                    cpu_before = cpu.user + cpu.system
                    start = time.perf_counter()
                    try:
                        text = transcriber.transcribe(raw, model)
                        code = 'ready'
                    except VoiceError as exc:
                        text, code = '', exc.code
                    elapsed = time.perf_counter() - start
                    cpu = process.cpu_times()
                    item_result = {'file': item['file'], 'condition': condition,
                                   'reference': item['reference'], 'text': text, 'status': code,
                                   'audio_seconds': audio.size / 16000, 'seconds': elapsed,
                                   'cpu_seconds': cpu.user + cpu.system - cpu_before,
                                   'rss_bytes': process.memory_info().rss,
                                   'literal_cer': cer(item['reference'], text)}
                    entry['cases'].append(item_result)
                    print(json.dumps({'model': model, **item_result}, ensure_ascii=False), flush=True)
                    (OUT / 'model-benchmark.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            segments, _ = transcriber._model.transcribe(np.zeros(16000 * 3, dtype=np.float32),
                language='ko', task='transcribe', beam_size=3, vad_filter=True,
                condition_on_previous_text=False)
            entry['actual_whisper_silence_text'] = ''.join(segment.text for segment in segments).strip()
            assert entry['actual_whisper_silence_text'] == ''
            entry['negative_inputs'] = {}
            for name, raw in [('silence', wav_bytes(np.zeros(48000, dtype=np.float32))),
                              ('corrupt', b'RIFFxxxxWAVEcorrupt'),
                              ('too_long', wav_bytes(np.zeros(16000 * 16, dtype=np.float32)))]:
                try:
                    transcriber.transcribe(raw, model)
                    entry['negative_inputs'][name] = 'UNEXPECTED_ACCEPT'
                except VoiceError as exc:
                    entry['negative_inputs'][name] = exc.code
            assert entry['negative_inputs'] == {'silence': 'EMPTY_TRANSCRIPT', 'corrupt': 'INVALID_AUDIO', 'too_long': 'TOO_LONG'}
            assert len(entry['model_loads']) == 1
        finally:
            done.set()
            monitor.join(1)
        del transcriber
    (OUT / 'model-benchmark.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('COMPLETED actual base/small model benchmark', flush=True)


if __name__ == '__main__':
    main()
