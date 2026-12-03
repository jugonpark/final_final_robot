"""Visible, no-robot browser for native window visibility and audible TTS participation."""
import argparse
import json
from pathlib import Path
import time
from playwright.sync_api import sync_playwright


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--url',required=True);parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--seconds',type=int,default=240);args=parser.parse_args()
    result={'scope':'real microphone and native visibility/speech; physical robot forbidden by test server','events':[]}
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(executable_path=r'C:\Program Files\Google\Chrome\Application\chrome.exe',
                headless=False,args=['--disable-background-networking','--window-position=100,100'])
            context=browser.new_context(permissions=['microphone']);page=context.new_page()
            page.add_init_script("""window.__testEvents=[];window.__testTracks=[];
              document.addEventListener('visibilitychange',()=>window.__testEvents.push({type:'visibility',hidden:document.hidden,at:performance.now()}));
              const get=navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
              navigator.mediaDevices.getUserMedia=async c=>{const s=await get(c);window.__testTracks.push(...s.getTracks());return s;};
              const speak=speechSynthesis.speak.bind(speechSynthesis);
              speechSynthesis.speak=u=>{for(let type of ['start','end','error'])u.addEventListener(type,e=>window.__testEvents.push({type:'speech_'+type,error:e.error||null,at:performance.now()}));return speak(u);};""")
            page.goto(args.url)
            cdp=context.new_cdp_session(page);cdp.send('Emulation.setFocusEmulationEnabled',{'enabled':False})
            def wait(expr,seconds=10):
                deadline=time.monotonic()+seconds
                while time.monotonic()<deadline:
                    if page.evaluate(expr):return True
                    page.wait_for_timeout(100)
                return False
            wait("!document.getElementById('voice-record').disabled")
            page.locator('#voice-record').click()
            wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
            window_id=cdp.send('Browser.getWindowForTarget')['windowId']
            cdp.send('Browser.setWindowBounds',{'windowId':window_id,'bounds':{'windowState':'minimized'}})
            page.wait_for_timeout(700)
            result['minimize']={'hidden':page.evaluate('document.hidden'),'state':page.locator('#voice-state').get_attribute('data-state'),
                'tracks_ended':page.evaluate("window.__testTracks.every(t=>t.readyState==='ended')")}
            cdp.send('Browser.setWindowBounds',{'windowId':window_id,'bounds':{'windowState':'normal'}})
            page.bring_to_front();page.wait_for_timeout(300)
            result['restored']={'hidden':page.evaluate('document.hidden'),'state':page.locator('#voice-state').get_attribute('data-state')}
            page.evaluate('window.DIGVoice.cancel()')
            page.locator('[data-page="settings"]').click()
            wait("speechSynthesis.getVoices().some(v=>v.lang.startsWith('ko'))")
            result['korean_voices']=page.evaluate("speechSynthesis.getVoices().filter(v=>v.lang.startsWith('ko')).map(v=>({name:v.name,lang:v.lang}))")
            page.locator('#voice-tts-enabled').check()
            # A real click listener gives the native speech engine an explicit user gesture.
            page.evaluate("""()=>{const button=document.createElement('button');button.id='phase3-speech-test';button.textContent='한국어 재생 테스트';
              button.style='position:fixed;left:270px;top:90px;z-index:1000;padding:12px';
              button.onclick=()=>{const u=new SpeechSynthesisUtterance('한국어 재생과 마이크 충돌을 확인합니다. '.repeat(12));u.lang='ko-KR';
              u.voice=speechSynthesis.getVoices().find(v=>v.lang.startsWith('ko'));speechSynthesis.speak(u);};document.body.prepend(button);}""")
            page.locator('#phase3-speech-test').click()
            result['speech_started']=wait("window.__testEvents.some(x=>x.type==='speech_start')",5)
            page.locator('[data-page="ai"]').click();page.locator('#voice-record').click()
            wait("document.getElementById('voice-state').dataset.state==='RECORDING'")
            result['speech_stopped_on_record']=not page.evaluate('speechSynthesis.speaking')
            page.locator('#estop').click()
            result['events']=page.evaluate('window.__testEvents')
            page.evaluate("""()=>{const note=document.createElement('p');note.textContent='사용자 확인: 마이크 시작 후 창 최소화/복귀를 해 보세요. 전송/이동은 하지 마세요.';
              note.style='position:fixed;top:0;left:250px;padding:10px;background:#173552;color:white;z-index:999';document.body.append(note);}""")
            print('PARTICIPATION_READY',json.dumps(result,ensure_ascii=False),flush=True)
            deadline=time.monotonic()+args.seconds
            while time.monotonic()<deadline:page.wait_for_timeout(500)
            result['events']=page.evaluate('window.__testEvents');result['final_state']=page.locator('#voice-state').get_attribute('data-state')
            browser.close()
    finally:
        args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(result,ensure_ascii=False),flush=True)
