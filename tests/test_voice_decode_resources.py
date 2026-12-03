"""Native resampling resources must be reclaimed at each request boundary."""
from pathlib import Path
import subprocess
import sys
import pytest


def test_repeated_native_decode_releases_resampler_threads():
    pytest.importorskip('av')
    pytest.importorskip('psutil')
    script = '''
import gc, io, json, math, struct, time, wave
import psutil
from python_controller.voice.transcriber import decode_audio
b=io.BytesIO()
with wave.open(b,'wb') as w:
 w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000)
 w.writeframes(b''.join(struct.pack('<h',int(1000*math.sin(i*.1))) for i in range(24000)))
raw=b.getvalue();p=psutil.Process();decode_audio(raw);gc.collect();gc.disable()
counts=[p.num_threads()]
for _ in range(8):
 audio=decode_audio(raw)
 assert audio.shape==(16000,)
 counts.append(p.num_threads())
before=time.monotonic();gc.collect();cleanup_ms=(time.monotonic()-before)*1000
print(json.dumps(dict(threads=counts,after_collect=p.num_threads(),cleanup_ms=cleanup_ms)),flush=True)
assert max(counts[1:])-counts[0]<=4, 'resampler native threads accumulate between requests'
'''
    result = subprocess.run([sys.executable, '-c', script], cwd=Path(__file__).resolve().parents[1],
                            capture_output=True, text=True, timeout=45)
    assert result.returncode == 0, result.stdout + result.stderr
