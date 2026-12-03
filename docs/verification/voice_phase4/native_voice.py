"""Native Chrome component test: actual mic/TTS, product voice.js, mocked Agent, no motion UI."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import time
from playwright.sync_api import sync_playwright

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--url',required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    profile=a.out.parent/'native-chrome-profile';profile.mkdir(exist_ok=True)
    (profile/'DevToolsActivePort').unlink(missing_ok=True)
    result={'scope':'actual native microphone and Korean speech; product voice.js with component-only mocked Agent; no app.js/motor controls'}
    proc=subprocess.Popen([r'C:\Program Files\Google\Chrome\Application\chrome.exe','--remote-debugging-port=0',
        '--user-data-dir='+str(profile.resolve()),'--no-first-run','--disable-background-networking','about:blank'])
    try:
        active=profile/'DevToolsActivePort';deadline=time.monotonic()+15
        while not active.exists() and time.monotonic()<deadline:time.sleep(.1)
        port=active.read_text().splitlines()[0]
        with sync_playwright() as pw:
            browser=pw.chromium.connect_over_cdp('http://127.0.0.1:'+port,no_defaults=True)
            context=browser.contexts[0];page=context.new_page();cdp=context.new_cdp_session(page)
            cdp.send('Browser.setPermission',{'permission':{'name':'microphone'},'setting':'granted','origin':a.url})
            html=Path('python_controller/web/index.html').read_text(encoding='utf-8').replace('<script src="/app.js" defer></script>','')
            context.route(a.url+'/component-check',lambda route:route.fulfill(status=200,content_type='text/html',body=html))
            page.add_init_script("""window.__tracks=[];window.__speech=[];window.__speaks=0;
              const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
              navigator.mediaDevices.getUserMedia=async c=>{const s=await get(c);window.__tracks.push(...s.getTracks());return s;};
              const speak=speechSynthesis.speak.bind(speechSynthesis);speechSynthesis.speak=u=>{window.__speaks++;
                for(const type of ['start','end','error'])u.addEventListener(type,e=>window.__speech.push({type,error:e.error||null,at:performance.now()}));return speak(u);};""")
            page.goto(a.url+'/component-check');page.bring_to_front()
            def wait(expr,seconds=6):
                end=time.monotonic()+seconds
                while time.monotonic()<end:
                    if page.evaluate(expr):return True
                    page.wait_for_timeout(100)
                return False
            assert wait("!!window.DIGVoice && !document.getElementById('voice-record').disabled")
            assert wait("speechSynthesis.getVoices().some(v=>v.lang.startsWith('ko'))")
            result['voices']=page.evaluate("speechSynthesis.getVoices().filter(v=>v.lang.startsWith('ko')).map(v=>({name:v.name,lang:v.lang}))")
            page.evaluate("document.querySelector('[data-panel=settings]').hidden=false")
            page.locator('#voice-tts-enabled').check()
            page.evaluate("""()=>{const b=document.createElement('button');b.id='native-tts-test';b.textContent='한국어 음성 시험';b.style='position:fixed;left:280px;top:100px;z-index:9999';
              b.onclick=()=>{window.__agentHistory=[{role:'assistant',content:'한국어 재생과 마이크 전환을 검사합니다. '.repeat(12)}];window.DIGVoice.observeAgent({messages:[]});window.DIGVoice.observeAgent({messages:window.__agentHistory});};document.body.append(b);}""")
            page.locator('#native-tts-test').click();result['speech_started']=wait("window.__speech.some(x=>x.type==='start')")
            page.evaluate("document.getElementById('native-tts-test').remove()")
            page.locator('#voice-record').click();assert wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
            result['tts_stopped_by_recording']=not page.evaluate('speechSynthesis.speaking')
            before=page.evaluate('window.__speaks')
            page.evaluate("window.__agentHistory.push({role:'assistant',content:'녹음 중 재생되면 안 됩니다.'});window.DIGVoice.observeAgent({messages:window.__agentHistory})")
            result['tts_suppressed_during_recording']=page.evaluate('window.__speaks')==before
            second=context.new_page();second.goto('about:blank');second.bring_to_front();page.wait_for_timeout(700)
            result['native_hidden']=page.evaluate('document.hidden')
            result['hidden_released']=page.evaluate("window.__tracks.every(t=>t.readyState==='ended')")
            result['hidden_state']=page.locator('#voice-state').get_attribute('data-state')
            page.bring_to_front();page.wait_for_timeout(300);second.close()
            result['reactivated_no_recording']=page.locator('#voice-state').get_attribute('data-state')=='IDLE'
            page.locator('#voice-record').click();assert wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
            page.locator('#prompt').fill('권한 거부 뒤에도 텍스트 입력 유지')
            cdp.send('Browser.setPermission',{'permission':{'name':'microphone'},'setting':'denied','origin':a.url})
            result['permission_released']=wait("window.__tracks.every(t=>t.readyState==='ended')")
            result['permission_state']=page.locator('#voice-state').get_attribute('data-state')
            result['text_preserved']=page.locator('#prompt').input_value()=='권한 거부 뒤에도 텍스트 입력 유지'
            result['speech_events']=page.evaluate('window.__speech')
            result['devices']=page.evaluate("async()=> (await navigator.mediaDevices.enumerateDevices()).filter(d=>d.kind==='audioinput').map(d=>d.label)")
            browser.close()
    except Exception as exc:result['error']=repr(exc)
    finally:
        if proc.poll() is None:proc.terminate()
        a.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False))
