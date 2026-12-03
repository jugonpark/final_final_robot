"""Optional real PyAV smoke, synthetic tones only: no microphone, models, network or robot."""
import io
import json
from pathlib import Path
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

import av
import ctranslate2
import faster_whisper
import huggingface_hub
import numpy as np
import onnxruntime
import tokenizers

from python_controller.voice.transcriber import VoiceError, decode_audio


def wav_audio(seconds):
    output = io.BytesIO()
    with wave.open(output, 'wb') as writer:
        writer.setnchannels(1)
        writer.setsampwidth(2)
        writer.setframerate(16000)
        writer.writeframes((np.sin(np.arange(16000 * seconds) * .1) * 1000).astype(np.int16).tobytes())
    return output.getvalue()


def main():
    assert len(decode_audio(wav_audio(1))) == 16000
    output = io.BytesIO()
    with av.open(output, mode='w', format='webm') as container:
        stream = container.add_stream('libopus', rate=48000)
        frame = av.AudioFrame.from_ndarray(np.ones((1, 48000), dtype=np.float32) * .01, format='flt', layout='mono')
        frame.sample_rate = 48000
        for packet in [*stream.encode(frame), *stream.encode(None)]:
            container.mux(packet)
    assert len(decode_audio(output.getvalue())) == 16000
    for raw, code in [(wav_audio(16), 'TOO_LONG'), (b'RIFFabcdWAVEbroken', 'INVALID_AUDIO'),
                      (b'#EXTM3U\nhttp://example.invalid/audio.wav', 'INVALID_AUDIO')]:
        try:
            decode_audio(raw)
        except VoiceError as exc:
            assert exc.code == code
        else:
            raise AssertionError('Expected rejection: ' + code)
    print(json.dumps({'result': 'PASS', 'scope': 'synthetic WAV/WebM decode, corruption/duration/playlist rejection; no STT model',
                      'versions': {module.__name__: module.__version__ for module in
                                   (faster_whisper, av, ctranslate2, onnxruntime, tokenizers, huggingface_hub, np)}}))


if __name__ == '__main__':
    main()
