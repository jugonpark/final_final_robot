"""Probe real HTTP state/ESTOP while a real STT request owns the slot. No movement actions."""
import argparse
from http.client import HTTPConnection
import json
from pathlib import Path
import threading
import time
from urllib.parse import urlparse

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--url',required=True);p.add_argument('--out',type=Path,required=True);args=p.parse_args()
    url=urlparse(args.url);records=[]
    def request(path,body=None,mime='application/json'):
        conn=HTTPConnection(url.hostname,url.port,timeout=35);start=time.monotonic()
        try:
            conn.request('GET' if body is None else 'POST',path,body,
                {'Origin':args.url,'Content-Type':mime,'X-Voice-Model':'small'})
            r=conn.getresponse();data=json.loads(r.read());return {'http':r.status,'seconds':time.monotonic()-start,'result':data}
        finally:conn.close()
    audio=Path('.tmp/voice-phase2/tts/ko-05.wav').read_bytes()
    for attempt in range(3):
        while request('/api/voice/status')['result']['busy']:time.sleep(.1)
        output=[];job=threading.Thread(target=lambda:output.append(request('/api/voice/transcribe',audio,'audio/wav')));job.start()
        deadline=time.monotonic()+3
        while time.monotonic()<deadline and not request('/api/voice/status')['result']['busy']:time.sleep(.01)
        for action in ('state','estop','agent_message'):
            active=request('/api/voice/status')['result']['busy']
            r=request('/api/state') if action=='state' else request('/api/control',json.dumps({'action':action,'text':'현재 로봇 상태 알려줘'}).encode())
            records.append({'attempt':attempt+1,'action':action,'stt_busy_before':active,'http':r['http'],'seconds':r['seconds']})
        job.join(35);records.append({'attempt':attempt+1,'action':'transcribe',**output[0]})
    args.out.write_text(json.dumps(records,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(records,ensure_ascii=False))
