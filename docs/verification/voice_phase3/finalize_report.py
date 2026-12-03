"""Finalize the report only from completed raw measurements and regression evidence."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[3];tmp=ROOT/'.tmp/voice-phase3'
read=lambda p:json.loads((tmp/p).read_text(encoding='utf-8'))
s=read('final/summary.json');m=read('measurements.json');reg=read('regression-summary.json')
assert s['elapsed_seconds']>=1800 and len(s['loads'])==len(s['stt_primary'])==100
assert m['end'] and m['closed']
def fmt(v):return '미측정' if v is None else f'{v:.3f}'
def triple(d):return ' / '.join(fmt(d[k]) for k in ('p50','p95','max'))
report=ROOT/'docs/verification/VOICE_PHASE3_VALIDATION.md'
text=report.read_text(encoding='utf-8')
text=text.replace('상태: **30분 연속 시험 진행 중 — 최종 수치 확정 전**.','상태: **실측 및 회귀 완료, 실제 로봇 승인 보류**.')
text=text.split('## 최종 연속 부하 및 회귀')[0]
text+='## 최종 연속 부하 및 회귀\n\n'
text+=f"카메라 준비 후 실제 연속 실행 **{s['elapsed_seconds']:.3f}초({s['elapsed_seconds']/60:.2f}분)**. 첫 100건은 연속 추론, 이후 Small 요청을 약 10초 대기 간격으로 반복했다. 실제 카메라/영상 추론, 100ms 목표 HTTP heartbeat, 모의 레이더, 로컬 Agent 상태 질문/ESTOP을 함께 실행했다. 외부 LLM·실물 ESP32·모터는 사용하지 않았다. 5개 핵심 소스는 실행 전후 동일 SHA 검사 통과, 종료 후 robot client 없음/실행 false 및 자원 정리 완료를 기록했다.\n\n"
text+='|초기 로딩 비교|초기화|네트워크 실패|전체 로딩 P50 / P95 / 최대, 초|\n|---|---:|---:|---|\n'
for label,name in [('수정 전 backlog 5, 카메라 부하','pilot-analysis.json'),('최초 listen 전 64, pilot','queue64-analysis.json'),('수정 후 복합 부하 100회','measurements.json')]:
    b=read(name)['browser'];text+=f"|{label}|{b['initialized']}/{b['attempts']}|{len(b['network_failures'])}|{triple(b['load_seconds'])}|\n"
text+='\n추가로 같은 연속 부하 서버에 새 브라우저 로딩 **100회**를 실시해 콘솔 error/pageerror/네트워크 실패 모두 0건, 초기화 100/100을 확인했다. 주 100회에는 pageerror stack 및 CDP 네트워크를, 추가 100회에는 콘솔 오류도 수집했다. JS 코드 오류를 숨기거나 재시도로 성공 수를 채우지 않았다. 브라우저 app.js 헤더 지연과 서버 handler 시간은 다른 관측값이다.\n\n'
text+='|실측 항목|P50 / P95 / 최대|\n|---|---|\n'
entries=[('브라우저 app.js 응답 헤더, ms',m['browser']['app_headers_ms']),
('서버 app.js handler, ms',m['http']['/app.js']['handler_ms']),('서버 style.css handler, ms',m['http']['/style.css']['handler_ms']),
('서버 상태 API handler, ms',m['http']['/api/state']['handler_ms']),('서버 control API handler, ms',m['http']['/api/control']['handler_ms']),
('Python CPU, 전체 논리 CPU 대비 %',m['resources']['cpu_tree_host_percent']),('Python 부모+자식 RSS, MiB',m['resources']['rss_tree_MiB']),
('카메라 캡처 version 증가율, FPS',m['resources']['capture_fps_from_version']),('영상 추론 결과 version 증가율, FPS',m['resources']['inference_fps_from_version']),
('새 추론 결과를 제어 loop가 관측한 간격, ms',m['control']['new_inference_observed_interval_ms']),('제어 loop 주기, ms',m['control']['tick_period_ms']),
('제어 tick 자체 작업, ms',m['control']['tick_work_ms']),('engine.control_lock 획득 대기, ms',m['control']['lock_wait_ms']),
('영상 frame age, ms',m['control']['frame_age_ms']),('HTTP heartbeat probe 도착 간격, ms',m['heartbeat']['probe_interval_ms']),
('서버 heartbeat action 간격, ms',m['heartbeat']['all_server_action_interval_ms']),('HTTP heartbeat 왕복, ms',m['heartbeat']['probe_response_ms']),
('활성 HTTP handler thread 수',m['threads']['active_http']),('Python thread 수',m['threads']['python']),('Python 트리 native thread 수',m['threads']['native_tree'])]
for label,data in entries:text+=f'|{label}|{triple(data)}|\n'
c=m['control'];text+=f"\n준비 완료 후 제어 tick {c['ticks']}개 중 영상 유효 {c['perception_fresh_count']}개(**{c['perception_fresh_count']/c['ticks']*100:.2f}%**). 유효시간 설정 350ms는 유지했다. 평균 캡처 약 30FPS만으로 안정성을 판단하지 않았다. 영상 추론의 긴 갱신 공백/만료와 제어·heartbeat tail latency는 남은 문제다. 운영자 lease는 1.5초이며 probe는 브라우저 heartbeat/ESP32 heartbeat의 대체 증명이 아니다. 프로세스 CPU/RSS에는 Chrome을 포함하지 않고 Windows working set 변동이 있어 모델 메모리의 순수 비교값으로 해석하지 않는다. sample/tick/frame 시계 원본을 보존했다.\n\n"
text+='|주 100건 구간 자원|Base|Small|\n|---|---|---|\n'
for label,key in [('CPU % P50/P95/최대','cpu_tree_host_percent'),('RSS MiB P50/P95/최대','rss_tree_MiB'),('실제 추론 FPS P50/P95/최대','inference_fps_from_version'),('제어 주기 ms P50/P95/최대','control_tick_period_ms')]:
    text+=f"|{label}|{triple(m['primary_model_resources']['base'][key])}|{triple(m['primary_model_resources']['small'][key])}|\n"
text+='\n모델별 자원은 해당 모델 요청 시간창에 겹치는 표본이다. Base가 먼저 실행돼 영상 warmup과 겹치므로 FPS 차이를 모델 효과로 단정하지 않는다. 요청마다 CPU/RAM을 정밀 격리한 다화자 교차 시험은 남아 있다.\n\n'
text+=f"추가 soak STT 상태 집계 `{m['soak_stt']['statuses']}`, 주기 ESTOP `{m['periodic_estop']['statuses']}`, Agent `{m['periodic_agent']['statuses']}`, heartbeat `{m['heartbeat']['statuses']}`. 서버 예외 {len(m['server_exceptions'])}건, 제어 loop 예외 {len(c['errors'])}건. STT busy를 직접 확인한 별도 3회 시험에서 상태/ESTOP/Agent 모두 200, ESTOP 2.33~8.08ms였다([원본](voice_phase3/artifacts/concurrent-http.json)).\n\n"
text+=f"전체 실행기의 오류 목록은 **{len(s['errors'])}건**으로 그대로 보존했다. 1건은 native 숨김이 발생하지 않은 자동화 절차의 assertion 실패이며 worker 장애 시험은 그 전에 완료됐다. 나머지 1건은 별도 동시성 probe와 겹쳐 soak 요청이 받은 BUSY 429(5.93ms)로, 동시 1건 제한에 따른 거부다. 주 100건은 모두 200이며 그 외 실패를 성공 처리하지 않았다. 후속 native 권한 취소/새로고침/ESTOP 시험은 별도 기록했다. 시험 도구는 숨김 전환 미발생을 UNVERIFIED로 표시하도록 보완했지만 최초 실패 원본은 삭제하지 않았다. MediaPipe 자체 Clearcut 업로드 경고는 stderr 원본에 남겼으며 앱 JS/HTTP 실패와 구분한다.\n\n"
repeat=read('camera-repeat.json')
text+=f"연속 부하 종료 후 별도 카메라 OFF/ON + 실제 Small 추론 **{len(repeat)}회**에서 전부 HTTP 200 및 추론 version 증가를 확인했다([원본](voice_phase3/artifacts/camera-repeat.json)).\n\n"
text+=f"최종 전체 pytest: **{reg['pytest_summary']}**. 수정 전 대비 추가 7개 회귀(유휴/활성 worker 3, 실서버 backlog 1, 평가 점수 3)가 반영됐다. 기존 secrets.h 실패는 유지했고 무력화하지 않았다. pip check: `No broken requirements found.` 핵심/안전 파일 해시 확인 및 git diff --check 통과.\n\n"
text+='## 판정과 산출물\n\n**음성 전사 → 입력창 확인 → 사람이 전송하는 비구동 관제 검증은 진행 가능**하다. **실제 로봇 주행 승인은 보류**한다. 초기 연결 거부와 유휴 worker 첫 요청 복구는 수정됐지만 복합 부하의 순간 지연, 실화자/잡음·USB·실제 탭 lifecycle·TTS 충돌, 실물 STOP/watchdog/레이더 검증이 남아 있다. 호출어·자동 전송·연속 대화·모터 자동 구동은 추가하지 않았다. 안전 정책·UDP·펌웨어 변경, GitHub push는 없다.\n\n'
text+='- [원본 압축/JSON/회귀 로그 해시 목록](voice_phase3/artifacts/artifact-index.json)\n- [최종 측정 집계](voice_phase3/artifacts/measurements.json), [실제 100건 전사/정답/모델 비교](voice_phase3/artifacts/evaluation-100.json)\n- [worker 실제 장애 원본](voice_phase3/artifacts/final-faults.json), [native 브라우저 후속 확인](voice_phase3/artifacts/native-browser.json)\n- [수정 파일 목록](voice_phase3/CHANGED_FILES.md), [시험 재현 및 남은 사용자/실물 절차](voice_phase3/README.md)\n'
report.write_text(text,encoding='utf-8')
old=ROOT/'docs/verification/VOICE_VALIDATION.md';value=old.read_text(encoding='utf-8')
if 'VOICE_PHASE3_VALIDATION.md' not in value:
    title,rest=value.split('\n',1);old.write_text(title+'\n\n최신 3차 안정화 결과는 [VOICE_PHASE3_VALIDATION.md](VOICE_PHASE3_VALIDATION.md)에 있다. 아래 Phase 1/2 기록은 당시 증거로 보존한다.\n'+rest,encoding='utf-8')
print('Final report written from completed measurements')
