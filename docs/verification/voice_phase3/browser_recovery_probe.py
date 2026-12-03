"""Native Chromium visibility/permission/capture checks against an isolated Phase 3 lab."""
import argparse
import json
from pathlib import Path
import time
from playwright.sync_api import sync_playwright


def run(url,out):
    result={'scope':'native browser + actual microphone; live Phase 3 server has no robot client'}
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                headless=False,args=['--disable-background-networking','--window-position=-32000,-32000'])
            context=browser.new_context(permissions=['microphone']);page=context.new_page()
            page.add_init_script("""window.__tracks=[];const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
              navigator.mediaDevices.getUserMedia=async c=>{const s=await get(c);window.__tracks.push(...s.getTracks());return s;};""")
            page.goto(url)
            cdp=context.new_cdp_session(page)
            cdp.send('Emulation.setFocusEmulationEnabled',{'enabled':False})
            def wait(expression,seconds=10):
                deadline=time.monotonic()+seconds
                while time.monotonic()<deadline:
                    if page.evaluate(expression):return True
                    page.wait_for_timeout(100)
                return False
            def state():return page.locator('#voice-state').get_attribute('data-state')
            def record():
                if state()!='IDLE':page.evaluate('window.DIGVoice.cancel()')
                assert wait("!document.getElementById('voice-record').disabled")
                page.locator('#voice-record').click()
                assert wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
            result['devices']=page.evaluate("async()=> (await navigator.mediaDevices.enumerateDevices()).filter(x=>x.kind==='audioinput').map(x=>({kind:x.kind,label:x.label}))")
            record();second=context.new_page();second.goto(url)
            other=context.new_cdp_session(second);other.send('Emulation.setFocusEmulationEnabled',{'enabled':False})
            second.bring_to_front();page.wait_for_timeout(500)
            result['tab_hide']={'document_hidden':page.evaluate('document.hidden'),'state':state(),
                'tracks_ended':page.evaluate("window.__tracks.every(t=>t.readyState==='ended')")}
            page.bring_to_front();page.wait_for_timeout(200)
            result['tab_reactivate']={'hidden':page.evaluate('document.hidden'),'state':state()}
            second.close()
            record()
            context_id=cdp.send('Target.getTargetInfo')['targetInfo']['browserContextId']
            cdp.send('Browser.setPermission',{'permission':{'name':'microphone'},'setting':'denied','origin':url,'browserContextId':context_id})
            released=wait("window.__tracks.every(t=>t.readyState==='ended')",5)
            result['permission_revoke']={'tracks_ended':released,'state':state(),
                'permission':page.evaluate("async()=> (await navigator.permissions.query({name:'microphone'})).state")}
            page.evaluate('window.DIGVoice.cancel()')
            cdp.send('Browser.setPermission',{'permission':{'name':'microphone'},'setting':'granted','origin':url,'browserContextId':context_id})
            page.reload();result['reload_ready']=wait("typeof renderPlan==='function'")
            cdp=context.new_cdp_session(page);cdp.send('Emulation.setFocusEmulationEnabled',{'enabled':False})
            page.locator('[data-page="settings"]').click()
            wait("speechSynthesis.getVoices().some(v=>v.lang.startsWith('ko'))")
            page.locator('#voice-tts-enabled').check()
            page.evaluate("""()=>{const u=new SpeechSynthesisUtterance('한국어 음성 응답과 마이크 충돌을 검사합니다. '.repeat(12));
              u.voice=speechSynthesis.getVoices().find(v=>v.lang.startsWith('ko'));u.lang='ko-KR';speechSynthesis.speak(u);}""")
            result['tts_started']=wait('speechSynthesis.speaking',4)
            page.locator('[data-page="ai"]').click();record()
            result['tts_cancelled_by_mic']=not page.evaluate('speechSynthesis.speaking')
            page.locator('#estop').click()
            result['estop_capture_released']=wait("window.__tracks.every(t=>t.readyState==='ended')")
            result['final_state']=state()
            browser.close()
    except Exception as exc:
        result['error']=repr(exc)
        raise
    finally:
        out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--url',required=True);parser.add_argument('--out',type=Path,required=True)
    args=parser.parse_args();run(args.url,args.out)
