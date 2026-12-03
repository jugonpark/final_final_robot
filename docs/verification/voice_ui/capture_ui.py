"""Synthetic UI evidence: real browser/MediaRecorder, generated audio and fake STT/control.

Run from the repository root with its Python environment. No microphone, robot socket,
model download, or cloud service is used. All captures are explicitly marked synthetic.
"""
import json
import os
import sys
from time import monotonic
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

os.environ.setdefault('DIG_KNOWLEDGE_CLOUD', '0')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from playwright.sync_api import sync_playwright, expect
from python_controller.config import load_config
from python_controller.dashboard_runtime import DashboardEngine
from python_controller.web_dashboard import WebDashboard

OUT = Path(__file__).resolve().parent
CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
FAKE_DEVICES = r"""
window.__spoken = [];
window.__micTracks = [];
const generated = [];
Object.defineProperty(navigator.mediaDevices, 'enumerateDevices', {value: async () => [
 {kind:'audioinput', deviceId:'test-internal', label:'합성 검증 마이크 (실물 아님)'},
 {kind:'audioinput', deviceId:'test-usb', label:'합성 USB 입력 (실물 아님)'}]});
Object.defineProperty(navigator.mediaDevices, 'getUserMedia', {value: async () => {
 const audio = new AudioContext();
 const oscillator = audio.createOscillator();
 const destination = audio.createMediaStreamDestination();
 oscillator.frequency.value = 220;
 oscillator.connect(destination); oscillator.start();
 await audio.resume();
 generated.push(audio);
 window.__micTracks.push(...destination.stream.getTracks());
 return destination.stream;
}});
const speechEvents = {};
Object.defineProperty(window, 'speechSynthesis', {value: {
 getVoices: () => [{voiceURI:'synthetic-ko', name:'합성 한국어 음성', lang:'ko-KR'}],
 addEventListener: (name, fn) => { speechEvents[name] = fn; },
 speak: utterance => { window.__spoken.push(utterance.text); },
 cancel: () => {}
}});
Object.defineProperty(window, 'SpeechSynthesisUtterance', {value: class {
 constructor(text) {this.text = text;}
}});
"""


def wait_until(page, expression):
    # Playwright's string-predicate wait helper uses eval, which this app's CSP forbids.
    deadline = monotonic() + 5
    while monotonic() < deadline:
        if page.evaluate('() => (' + expression + ')'):
            return
        page.wait_for_timeout(100)
    raise AssertionError(expression)


def run():
    print('Starting synthetic voice UI verification', flush=True)
    commands = []
    errors = []
    checks = []
    with TemporaryDirectory(prefix='dig-voice-ui-') as tmp:
        engine = DashboardEngine(load_config(), Path(tmp), 'SYNTHETIC_PREVIEW', logger=False)
        snapshot = WebDashboard(engine, None).state()
        print('Prepared synthetic dashboard state', flush=True)
        # Browser control UI is exercised against an in-memory command recorder only.
        snapshot.update(runtime_kind='browser_control', control_available=True, operator_ready=True,
                        radar_can_rearm=False)
        snapshot['agent'] = {'messages': [], 'busy': False, 'card': None, 'partial_reply': '',
                             'chat_stream_id': None, 'can_approve': False, 'execution': 'IDLE',
                             'navigation_id': 0, 'page': 'ai'}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def send(self, body, mime='application/json', status=200):
                if not isinstance(body, bytes):
                    body = json.dumps(body, ensure_ascii=False).encode()
                self.send_response(status)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Content-Security-Policy', "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass

            def do_GET(self):
                if self.path == '/api/state':
                    return self.send(snapshot)
                if self.path == '/api/voice/status':
                    return self.send({'status': 'ready', 'busy': False, 'default_model': 'small',
                                      'models': {'small': {'installed': True, 'ready': True},
                                                 'base': {'installed': False, 'ready': False, 'reason': '합성 검증: 미설치 상태'}}})
                if self.path.startswith('/api/history'):
                    return self.send({'run': None, 'runs': [], 'degraded': False})
                name = self.path.lstrip('/') or 'index.html'
                path = ROOT / 'python_controller' / 'web' / name
                if name.startswith('icons/'):
                    path = ROOT / 'python_controller' / 'visualization' / 'assets' / name
                if not path.is_file():
                    return self.send({'error': 'not found'}, status=404)
                mime = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
                        '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.svg': 'image/svg+xml'}[path.suffix]
                self.send(path.read_bytes(), mime)

            def do_POST(self):
                data = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                commands.append(data)
                if data['action'] == 'agent_message':
                    snapshot['agent']['messages'].extend([{'role': 'user', 'content': data['text']},
                                                         {'role': 'assistant', 'content': '요청을 확인했습니다. 이동은 기존 계획과 실행 승인을 거쳐야 합니다.'}])
                elif data['action'] == 'estop':
                    snapshot['estop_latched'] = True
                self.send({'message': '합성 검증 요청 기록', 'operator_ready': True})

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                             args=['--disable-background-networking'])
                print('Launched headless Chrome', flush=True)
                page = browser.new_page(viewport={'width': 1320, 'height': 920}, reduced_motion='reduce')
                page.set_default_timeout(10000)
                page.add_init_script(FAKE_DEVICES)
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.on('console', lambda message: errors.append(message.text) if message.type == 'error' else None)
                pending = []
                page.route('**/api/voice/transcribe', lambda route: pending.append(route))
                page.goto(f'http://127.0.0.1:{server.server_port}')
                expect(page.locator('#chat-mode')).to_have_text('Agent 대화')
                print('Loaded synthetic dashboard', flush=True)
                page.evaluate("""document.querySelectorAll('[data-panel]').forEach(panel => {
                  const note = document.createElement('p'); note.className = 'warning';
                  note.textContent = '합성 UI 검증 · 가상 마이크/STT · 실물 미연결';
                  note.style.cssText = 'position:fixed;bottom:8px;left:8px;z-index:9;max-width:160px;padding:8px;background:#0a1424;font-size:12px';
                  panel.prepend(note);
                })""")
                page.locator('#voice-record').click()
                expect(page.locator('#voice-state')).to_have_attribute('data-state', 'RECORDING')
                wait_until(page, "document.getElementById('voice-level').value > 0")
                page.locator('#voice-record').click()
                expect(page.locator('#voice-state')).to_have_attribute('data-state', 'TRANSCRIBING')
                wait_until(page, "window.__micTracks.every(track => track.readyState === 'ended')")
                heartbeat = len([data for data in commands if data['action'] == 'operator_heartbeat'])
                page.wait_for_timeout(450)
                assert len([data for data in commands if data['action'] == 'operator_heartbeat']) > heartbeat
                assert not any(data['action'] in ('agent_message', 'agent_approve', 'plan') for data in commands)
                assert len(pending) == 1
                request = pending.pop()
                request.fulfill(json={'status': 'ready', 'text': '앞으로 10센티미터 이동해.'})
                expect(page.locator('#prompt')).to_have_value('앞으로 10센티미터 이동해.')
                assert not any(data['action'] in ('agent_message', 'agent_approve', 'plan') for data in commands)
                page.locator('#plan-submit').click()
                expect(page.locator('#agent-history')).to_contain_text('요청을 확인했습니다.')
                assert len([data for data in commands if data['action'] == 'agent_message']) == 1
                checks.append('real MediaRecorder with generated audio, actual analyser level, track release before STT, heartbeat while pending, explicit submit only')
                print('Verified recording and explicit submit', flush=True)

                page.locator('[data-page="settings"]').click()
                expect(page.locator('#voice-device')).to_contain_text('합성 검증 마이크')
                page.locator('#voice-device').select_option('test-usb')
                page.locator('#voice-mic-test').click()
                expect(page.locator('#voice-settings-state')).to_contain_text('테스트 중')
                wait_until(page, "document.getElementById('voice-test-level').value > 0")
                page.locator('#voice-mic-test').click()
                expect(page.locator('#voice-settings-state')).to_contain_text('테스트 완료')
                page.locator('#voice-tts-enabled').check()
                snapshot['agent']['messages'].extend([{'role': 'user', 'content': '현재 상태를 알려줘.'},
                                                      {'role': 'assistant', 'content': '합성 검증 환경입니다. 실물은 연결되지 않았습니다.'}])
                wait_until(page, 'window.__spoken.length === 1')
                page.wait_for_timeout(500)
                assert page.evaluate('window.__spoken.length') == 1
                page.locator('#voice-tts-stop').click()
                checks.append('settings device choice and no-upload microphone test, Korean opt-in speech once per completed message')
                print('Verified microphone settings and speech', flush=True)

                for width, height in [(1320, 920), (940, 680), (1600, 980)]:
                    page.set_viewport_size({'width': width, 'height': height})
                    for panel in ('ai', 'settings'):
                        page.locator(f'[data-page="{panel}"]').click()
                        expect(page.locator(f'[data-panel="{panel}"]')).to_be_visible()
                        page.evaluate('window.scrollTo(0, 0)')
                        assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth'), (width, panel, 'horizontal overflow')
                        for selector in ('#estop', '#safety'):
                            bounds = page.locator(selector).bounding_box()
                            assert bounds and bounds['x'] >= 0 and bounds['y'] >= 0
                            assert bounds['x'] + bounds['width'] <= width and bounds['y'] + bounds['height'] <= height
                        if panel == 'ai':
                            bounds = page.locator('#plan-submit').bounding_box()
                            if bounds and bounds['y'] + bounds['height'] > height:
                                page.locator('#plan-submit').scroll_into_view_if_needed()
                                bounds = page.locator('#plan-submit').bounding_box()
                            assert bounds and bounds['y'] + bounds['height'] <= height + 1, (width, height, bounds)
                            topbar = page.locator('.topbar').bounding_box()
                            assert bounds['y'] >= topbar['y'] + topbar['height'], ('send obscured by safety header', bounds, topbar)
                            assert page.locator('#chat-thread').bounding_box()['height'] >= 100
                        page.evaluate('window.scrollTo(0, 0)')
                        page.screenshot(path=OUT / f'{panel}-{width}x{height}.png', full_page=True, animations='disabled')
                checks.append('AI and settings captures: 1320x920, 940x680, 1600x980; no horizontal overflow, visible estop/safety; AI send scroll-reachable and unobscured at compact height')
                print('Captured responsive AI and settings', flush=True)

                page.locator('[data-page="ai"]').click()
                page.locator('#voice-record').click()
                expect(page.locator('#voice-state')).to_have_attribute('data-state', 'RECORDING')
                page.wait_for_timeout(350)
                page.locator('#voice-record').click()
                expect(page.locator('#voice-state')).to_have_attribute('data-state', 'TRANSCRIBING')
                page.locator('#estop').click()
                expect(page.locator('#voice-state')).to_have_attribute('data-state', 'IDLE')
                wait_until(page, 'document.getElementById("radar").textContent.includes("긴급 정지")')
                assert any(data['action'] == 'estop' for data in commands)
                assert not any(data['action'] == 'agent_approve' for data in commands)
                checks.append('actual app estop fetch succeeds during deferred STT, voice cancels; no approval calls')
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
            thread.join(timeout=3)
            server.server_close()
            engine.close()
    report = {'mode': 'SYNTHETIC ONLY; generated audio and fake STT/control, no physical microphone or robot',
              'checks': checks, 'console_errors': errors,
              'commands': {action: len([data for data in commands if data['action'] == action])
                           for action in sorted({data['action'] for data in commands})}}
    (OUT / 'browser-results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    run()
