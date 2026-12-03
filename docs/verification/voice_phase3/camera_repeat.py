"""Separate post-soak camera on/off + actual STT cycles. Never drives hardware."""
import json
from pathlib import Path
import time
from lab import Lab,ROOT

if __name__=='__main__':
    out=ROOT/'.tmp/voice-phase3/camera-repeat'
    lab=Lab(out);rows=[]
    try:
        lab.start();raw=(ROOT/'.tmp/voice-phase2/tts/ko-01.wav').read_bytes()
        for i in range(5):
            off=lab.command('camera_power',viewer='a'*32,enabled=False)
            deadline=time.monotonic()+10
            while time.monotonic()<deadline and lab.web.stream is not None:time.sleep(.1)
            stopped=lab.web.stream is None
            on=lab.command('camera_power',viewer='a'*32,enabled=True)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline and (lab.camera_state().get('inference_version') or 0)<3:time.sleep(.1)
            before=lab.camera_state()
            stt=lab.request('/api/voice/transcribe',raw,mime='audio/wav',model='small')
            after=lab.camera_state()
            rows.append({'cycle':i+1,'off_http':off['http'],'on_http':on['http'],'stopped_before_restart':stopped,'before':before,'after':after,
                'inference_advanced':after.get('inference_version',0)>before.get('inference_version',0),'stt':stt})
        assert all(r['off_http']==r['on_http']==r['stt']['http']==200 and r['inference_advanced'] and r['stopped_before_restart'] for r in rows)
    finally:
        lab.close();(ROOT/'.tmp/voice-phase3/camera-repeat.json').write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(rows,ensure_ascii=False))
