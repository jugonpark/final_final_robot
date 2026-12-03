"""Actual local model rejection of generated noise, not recorded ambient/motor noise."""
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
import numpy as np
from python_controller.voice.transcriber import Transcriber,VoiceError
from model_benchmark import wav_bytes


if __name__=='__main__':
    results=[]
    for model in ('base','small'):
        transcriber=Transcriber()
        for amplitude in (.005,.02,.1):
            noise=np.random.default_rng(20261202).normal(0,amplitude,16000*5).astype(np.float32)
            started=time.perf_counter()
            try:
                text=transcriber.transcribe(wav_bytes(noise),model)
                status='ready'
            except VoiceError as exc:
                text,status='',exc.code
            result={'source':'generated Gaussian noise only, no speech','model':model,
                    'rms_amplitude':amplitude,'seconds':time.perf_counter()-started,'status':status,'text':text}
            results.append(result)
            print(json.dumps(result,ensure_ascii=False),flush=True)
        del transcriber
    (ROOT/'.tmp/voice-phase2/noise-only.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
