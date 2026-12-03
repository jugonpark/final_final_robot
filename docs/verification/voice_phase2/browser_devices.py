"""Actual microphone/browser speech probe, isolated from every robot command.

The STT endpoint and web assets are real. Dashboard state/control are explicitly
simulated; this server cannot connect to ESP32. Raw microphone audio is not saved.
"""
import argparse
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from types import SimpleNamespace
from http.server import ThreadingHTTPServer

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DIG_KNOWLEDGE_CLOUD', '0')
from playwright.sync_api import sync_playwright
from python_controller.config import load_config
from python_controller.dashboard_runtime import DashboardEngine
from python_controller.web_dashboard import WebDashboard, handler
from python_controller.voice.voice_service import VoiceService

OUT = ROOT / '.tmp/voice-phase2'
CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'


def wait_for(page, expression, seconds=8):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if page.evaluate('() => (' + expression + ')'):
            return True
        page.wait_for_timeout(100)
    return False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--interactive-seconds', type=int, default=0)
    args = parser.parse_args()
    result = {'scope': 'ACTUAL mic and Windows/Chrome speech; REAL local STT; SIMULATED dashboard/control; no robot',
              'raw_microphone_saved': False, 'commands': [], 'stt': [], 'page_errors': []}
    voice = VoiceService()
    with TemporaryDirectory(prefix='dig-audio-probe-') as folder:
        engine = DashboardEngine(load_config(), Path(folder), 'SYNTHETIC_PREVIEW', logger=False)
        snapshot = WebDashboard(engine, None).state()
        engine.close()
        snapshot.update(runtime_kind='browser_control', control_available=True, operator_ready=True)
        snapshot['agent'] = {'messages': [], 'busy': False, 'card': None, 'partial_reply': '',
                             'chat_stream_id': None, 'can_approve': False, 'execution': 'IDLE',
                             'navigation_id': 0, 'page': 'ai'}
        web = SimpleNamespace(voice=voice, agent=None)
        server = ThreadingHTTPServer(('127.0.0.1', 0), None)
        parent = handler(web, server.server_port)

        class Handler(parent):
            def do_GET(self):
                if self.path == '/api/state':
                    return self.send_json(snapshot)
                if self.path.startswith('/api/history'):
                    return self.send_json({'run': None, 'runs': [], 'degraded': False})
                super().do_GET()

            def do_POST(self):
                if self.path == '/api/control':
                    body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                    action = body.get('action')
                    result['commands'].append({'action': action, 'at': time.monotonic()})
                    if action == 'estop':
                        snapshot['estop_latched'] = True
                    # Every control action is a recorder only, never forwarded to an engine.
                    if action not in ('operator_heartbeat', 'estop', 'agent_clear_conversation'):
                        return self.send_json({'error': '검증 전용: 제어/전송을 실행하지 않습니다.'}, 403)
                    return self.send_json({'message': '검증 전용 · 실물 통신 없음', 'operator_ready': True})
                super().do_POST()

        server.RequestHandlerClass = Handler
        Thread(target=server.serve_forever, daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=CHROME,
                    headless=not bool(args.interactive_seconds),
                    args=['--disable-background-networking'])
                context = browser.new_context(permissions=['microphone'], viewport={'width': 1320, 'height': 980})
                page = context.new_page()
                page.on('pageerror', lambda exc: result['page_errors'].append(str(exc)))
                page.add_init_script("""window.__micTracks=[]; window.__ttsEvents=[];
                    const capture=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
                    navigator.mediaDevices.getUserMedia=async constraints=>{
                      const stream=await capture(constraints);window.__micTracks.push(...stream.getTracks());return stream;};
                    const speak=speechSynthesis.speak.bind(speechSynthesis);
                    speechSynthesis.speak=utterance=>{
                      for(const name of ['start','end','error'])utterance.addEventListener(name,e=>
                        window.__ttsEvents.push({type:name,error:e.error||null,at:performance.now()}));
                      return speak(utterance);};""")
                def response_received(response):
                    if response.url.endswith('/api/voice/transcribe'):
                        try:
                            result['stt'].append({'http': response.status, 'result': response.json()})
                        except Exception as exc:
                            result['stt'].append({'http': response.status, 'error': type(exc).__name__})
                page.on('response', response_received)
                page.goto(url)
                assert wait_for(page, "!document.getElementById('voice-record').disabled")
                page.evaluate("""() => {const note=document.createElement('p');note.textContent=
                  '실제 마이크·STT 검증 / 로봇·승인·이동 통신 없음 / 원본 녹음 저장 안 함';
                  note.style='position:fixed;bottom:0;left:235px;background:#173552;color:white;padding:8px;z-index:99';
                  document.body.append(note);} """)
                devices = page.evaluate("async()=> (await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='audioinput').map(d=>({label:d.label,kind:d.kind}))")
                result['audio_inputs'] = devices
                print('ACTUAL_AUDIO_INPUTS', json.dumps(devices, ensure_ascii=False), flush=True)
                page.locator('#voice-record').click()
                recording = wait_for(page, "document.getElementById('voice-state').dataset.state==='RECORDING'")
                result['recording_started'] = recording
                levels = []
                if recording:
                    for _ in range(30):
                        levels.append(page.locator('#voice-level').evaluate('(meter)=>meter.value'))
                        page.wait_for_timeout(100)
                    page.locator('#voice-record').click()
                    wait_for(page, "['READY','ERROR'].includes(document.getElementById('voice-state').dataset.state)", 40)
                result['meter'] = {'samples': len(levels), 'min': min(levels, default=0),
                                   'max': max(levels, default=0), 'mean': sum(levels)/max(1,len(levels))}
                result['automatic_capture_status'] = page.locator('#voice-state').inner_text()
                result['tracks_ended'] = page.evaluate('window.__micTracks.every(t=>t.readyState===\'ended\')')
                page.locator('[data-page="settings"]').click()
                wait_for(page, "speechSynthesis.getVoices().length>0")
                result['voices'] = page.evaluate("speechSynthesis.getVoices().map(v=>({name:v.name,lang:v.lang,localService:v.localService}))")
                result['korean_voices'] = [v for v in result['voices'] if v['lang'].lower().startswith('ko')]
                if result['korean_voices']:
                    page.locator('#voice-tts-enabled').check()
                    snapshot['agent']['messages'] = [{'role':'assistant','content':'한국어 음성 응답 재생 테스트입니다.'}]
                    wait_for(page, "window.__ttsEvents.some(e=>e.type==='end'||e.type==='error')", 15)
                result['tts_events'] = page.evaluate('window.__ttsEvents')
                page.screenshot(path=str(OUT/'actual-microphone-settings.png'), full_page=True)
                print('ACTUAL_MIC_TTS_PROBE',json.dumps({k:result[k] for k in ('meter','tracks_ended','korean_voices','tts_events','stt')},ensure_ascii=False),flush=True)

                # A separate real browser permission state; device APIs are not mocked.
                denied_context = browser.new_context()
                denied_page = denied_context.new_page()
                denied_page.goto(url)
                cdp = denied_context.new_cdp_session(denied_page)
                context_id = cdp.send('Target.getTargetInfo')['targetInfo']['browserContextId']
                cdp.send('Browser.setPermission', {'permission': {'name':'microphone'},
                    'setting':'denied', 'origin':url, 'browserContextId':context_id})
                result['denied_permission'] = denied_page.evaluate("""async()=>{
                  try {const stream=await navigator.mediaDevices.getUserMedia({audio:true});
                    stream.getTracks().forEach(t=>t.stop());return {unexpected:'allowed'};}
                  catch(e){return {name:e.name};}}""")
                denied_context.close()
                if args.interactive_seconds:
                    page.locator('[data-page="ai"]').click()
                    (OUT/'probe-url.txt').write_text(url,encoding='utf-8')
                    print('USER_TEST_READY',url,flush=True)
                    before=len(result['stt'])
                    end=time.monotonic()+args.interactive_seconds
                    while time.monotonic()<end:
                        page.wait_for_timeout(250)
                        if len(result['stt'])>before:
                            result['human_reference']='UNVERIFIED until user confirms spoken phrase'
                            break
                    result['interactive_submission_received']=len(result['stt'])>before
                result['no_approval_or_motor_actions'] = not any(x['action'] in ('agent_approve','manual_hold','connect_robot') for x in result['commands'])
                browser.close()
        finally:
            voice.close()
            server.shutdown()
            server.server_close()
            (OUT/'browser-real.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('COMPLETED actual browser probe',flush=True)


if __name__=='__main__':
    main()
