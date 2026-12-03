"""Static-assets-only control for the observed browser startup failure.

No camera, STT, robot engine, UDP guard or control command is involved.
"""
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
import json
import time
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[3]
OUT=ROOT/'.tmp/voice-phase2'


if __name__=='__main__':
    class Handler(SimpleHTTPRequestHandler):
        def log_message(self,*args):pass
    server=ThreadingHTTPServer(('127.0.0.1',0),partial(Handler,directory=str(ROOT/'python_controller/web')))
    Thread(target=server.serve_forever,daemon=True).start()
    result={'scope':'static assets only; default Python HTTP server; no camera/engine/socket guard',
            'attempts':[],'failed_requests':[]}
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',headless=True)
            page=browser.new_page()
            page.on('requestfailed',lambda req:result['failed_requests'].append({'url':req.url,'failure':req.failure}))
            for i in range(6):
                page.goto(f'http://127.0.0.1:{server.server_port}')
                deadline=time.monotonic()+3
                while time.monotonic()<deadline and page.evaluate('typeof renderPlan')!='function':
                    page.wait_for_timeout(100)
                result['attempts'].append({'attempt':i+1,'app_initialized':page.evaluate('typeof renderPlan')=='function'})
            browser.close()
    finally:
        server.shutdown();server.server_close()
        (OUT/'startup-isolation.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result),flush=True)
