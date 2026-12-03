"""Finalize only after actual 1800 seconds and fresh regression evidence."""
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from analyze import stats,summarize as summarize_run

ROOT=Path(__file__).resolve().parents[3];folder=ROOT/'.tmp/voice-phase4'
read=lambda name:json.loads((folder/name).read_text(encoding='utf-8'))
s=read('accepted/summary.json');m=read('accepted-measurements.json')
assert s['elapsed_seconds']>=1800 and s['source_hashes_match']
assert len(s['primary'])==100 and len(s['loads'])==100
assert m['closed'] and m['end']
log=(folder/'regression.log').read_text(encoding='utf-8')
summary=next(x for x in reversed(log.splitlines()) if 'passed' in x and 'failed' in x and 'subtests' in x)
xml=ET.parse(folder/'regression.xml').getroot()
failures=[(t.attrib.get('classname'),t.attrib.get('name')) for t in xml.iter('testcase') if t.find('failure') is not None]
assert failures==[('tests.test_firmware.FirmwareTests','test_reference_provenance_and_no_copied_credentials')],failures
(folder/'regression-summary.json').write_text(json.dumps({'summary':summary,'failures':failures,'exit_code':int((folder/'regression-exit.txt').read_text()),
    'baseline':'469 passed, 1 failed, 1 skipped, 505 subtests in 176.72s'},ensure_ascii=False,indent=2),encoding='utf-8')
rows=[json.loads(x) for x in (folder/'accepted/events.jsonl').open(encoding='utf-8')]
loads=[r for r in rows if r['event']=='browser_load']
assert all(r['initialized'] for r in loads)
assert all(r['http']==200 for r in s['primary'])
assert not m['control_errors'] and not m['server_exceptions'] and m['camera_off_samples']==0
assert all(not r['stale_nonzero_safe'] for r in m['modes'].values())
assert s['worker_faults']=='PASS' and not s['operator_expiry']['operator_ready'] and s['operator_expiry']['estop_latched']
stop=read('stop-latency/results.json');assert len(stop)==3 and all(r['fresh_stop_verified'] for r in stop)
heart=read('stop-latency/heartbeat-results.json')
sys.path.insert(0,str(ROOT/'docs/verification/voice_phase3'))
from evaluate_recordings import score_text,summarize
cases=list(csv.DictReader((ROOT/'docs/verification/voice_phase3/synthetic_manifest.csv').open(encoding='utf-8-sig')))
by_id={c['case_id']:c for c in cases};evaluated=[]
for r in s['primary']:
    case=by_id[r['case']]
    for key in ('expected_directions','expected_numbers','expected_units','expected_order','expected_negation_fragments'):
        if isinstance(case.get(key),str):case[key]=json.loads(case[key] or '[]')
    evaluated.append({'case_id':r['case'],'model':'small','status':r['result']['status'],'seconds':r['seconds'],
        **score_text(case['reference'],r['result']['text'],case)})
evaluation={'scope':'actual Small on 14 repeated synthetic Heami sentences, 100 calls; human results separate','rows':evaluated,'summary':summarize(evaluated)}
(folder/'recognition-100.json').write_text(json.dumps(evaluation,ensure_ascii=False,indent=2),encoding='utf-8')
def number(value):return '미측정' if value is None else f'{value:.3f}'
def values(data):return ' / '.join(number(data.get(key)) for key in ('p50','p95','p99','max'))
report=ROOT/'docs/verification/VOICE_PHASE4_VALIDATION.md';text=report.read_text(encoding='utf-8')
text=text.replace('상태: **새 30분 복합 부하 시험 진행 중**.','상태: **실측·회귀 완료, 실시간 조건 일부 미달, 실물 주행 승인 보류**.')
text=text.replace('실제 호출하는 회귀 1개.','실제 호출하는 회귀 1개.')
before,after=text.split('## 최종 30분 측정 및 회귀',1);changes='## 변경 범위'+after.split('## 변경 범위',1)[1]
text=before+'## 최종 30분 측정 및 회귀\n\n'
text+=f"카메라 준비 완료 후 **{s['elapsed_seconds']:.3f}초({s['elapsed_seconds']/60:.2f}분)** 실제 연속 부하를 완료했다. 전반 약 15분은 YOLO+MediaPipe, 후반 약 15분은 기존 MediaPipe-only 추론 분기를 사용했다. 실제 capture/inference, Small, UnifiedAgent 로컬 상태 질의, HTTP, 브라우저 표시/heartbeat, 모의 레이더, stationary RobotSession을 함께 실행했다. 외부 LLM 응답 품질/실물 제어 성능 시험은 아니다.\n\n"
text+=f"웹 초기 로딩 **{sum(r['initialized'] for r in loads)}/100**, 주 Small STT **{sum(r['http']==200 for r in s['primary'])}/100**. 콘솔 error {sum(len(r.get('console_errors',[])) for r in loads)}건, JS 예외 {sum(len(r['javascript_errors']) for r in loads)}건, 해당 로딩 네트워크 실패 {sum(bool(n.get('failure')) for r in loads for n in r['network'])}건. 이후에도 Small 요청을 약 10초 대기 간격으로 반복했다. 카메라 off 표본 0, 제어/서버 예외 0, 실행 전후 핵심 SHA 동일. 원본 오류 목록은 `{s['errors']}`이며 기대한 BUSY/worker 오류/timeout 주입은 별도 fault 결과에 보존했다.\n\n"
text+='### 단기 CPU 비교 및 최적화 전후\n\n|설정|follow 영상 나이 ms P50/P95/P99/최대|follow STT 초 P50/P95/P99/최대|follow Python CPU % P50/P95/P99/최대|\n|---|---|---|---|\n'
for name,label in [('valid-before','기존 YOLO 8 / Whisper 2'),('valid-t2-w1','YOLO 2 / Whisper 1'),
                   ('valid-t2-w2','YOLO 2 / Whisper 2 후보'),('valid-t2-w4','YOLO 2 / Whisper 4'),('production-after','최종 운영 코드 YOLO 2 / Whisper 2')]:
    short=summarize_run(folder/name/'events.jsonl');(folder/(name+'-comparison.json')).write_text(json.dumps(short,ensure_ascii=False,indent=2),encoding='utf-8')
    d=short['modes']['follow'];text+=f"|{label}|{values(d['consume_age_ms'])}|{values(d['stt_seconds'])}|{values(d['python_cpu_host_percent'])}|\n"
text+='\n각 단기 비교는 약 45초(모드당 절반)로 처리 문장 수가 다르고 P99의 표본도 작다. 운영 코드 수정 후 P99는 개선됐지만 **단기 영상 나이 최대값은 약 480ms → 542ms로 악화**했다. 이 값도 숨기지 않는다. 이후 30분 시험은 자원 sampler를 별도로 분리했으므로 3차/단기 시험과 모든 조건이 같은 인과 비교는 아니다. 후반 MediaPipe-only 구간은 YOLO가 이미 초기화·캐시된 뒤의 모드 전환이며, 단독 cold-start 성능/메모리 절약 증거가 아니다.\n\n'
text+='|구간 지표|P50 / P95 / P99 / 최대|\n|---|---|\n'
for label,data in [('제어 loop 간격 ms',m['control_period_ms']),('제어 tick 작업 ms',m['control_work_ms']),('engine.control_lock 대기 ms',m['lock_wait_ms']),
    ('HTTP probe heartbeat RTT ms',m['heartbeat_rtt_ms']),('HTTP probe heartbeat 간격 ms',m['heartbeat_probe_interval_ms']),
    ('실제 브라우저 heartbeat RTT ms',m['browser_heartbeat_rtt_ms']),('실제 브라우저 heartbeat 시도 간격 ms',m['browser_heartbeat']['interval_ms']),
    ('서버 heartbeat 요청 도착 간격 ms',m['heartbeat_arrival']['interval_ms']),('운영자 연결 실제 갱신 간격 ms',m['operator_updated']['interval_ms']),
    ('모의 transport 송신 간격 ms',m['mock_tx']['interval_ms']),('모의 transport 수신 간격 ms',m['mock_rx']['interval_ms']),
    ('새 STOP barrier부터 모의 STOPPED 확인 ms',stats([r['stop_ms'] for r in stop])),('실제 HTTP ESTOP 응답 ms',stats([r['http_ms'] for r in stop])),
    ('별도 stationary heartbeat 간격 ms',heart['heartbeat_intervals_ms']),('브라우저 표시 FPS',m['display']['fps']),
    ('브라우저 이미지 표시 간격 ms',m['display']['interval_ms'])]:
    text+=f'|{label}|{values(data)}|\n'
text+='\n운영자 갱신 간격의 최대값에는 **의도한 2.2초 heartbeat 상실 주입**이 포함된다. HTTP probe의 명시적 test_injected 표본만 정상 RTT에서 제외했으며 원본은 남겼다. 정상/주입 구간을 혼동하지 않는다. 연속 transport 패킷 종류 집계는 `'+str(m['mock_tx_types'])+'`다. 레이더/ESTOP 차단 중 heartbeat/모터 출력이 억제되는 기존 정책을 유지했다. 별도 heartbeat 측정은 기존 fresh CLEAR + 새 STOP 확인의 rearm 경로를 사용한 stationary 메모리 시험이며 motion arm은 하지 않았다.\n\n'
text+=f"**실시간 조건 미달:** 실제 브라우저 heartbeat timeout **{len(m['browser_heartbeat_failures'])}건/{m['browser_heartbeat']['n']}회**가 있었다(약 703~729ms). 전후 서버는 다른 control 요청을 200으로 처리했고 해당 구간 handler 최대는 약 11.7~23.1ms였다. 지속 브라우저 요청 ID/네트워크 trace를 수집하지 않아 전송 대기·연결·브라우저 처리 중 정확한 원인은 미확정이다. timeout을 늘리거나 성공으로 바꾸지 않았다([대조 원본](voice_phase4/artifacts/browser-timeout-analysis.json)). 브라우저의 정상 heartbeat 최대 간격 약 801ms는 RobotSession의 250ms 운영자 UI lease보다 길다. 연속 시험에는 별도 100ms HTTP probe도 있어 정상 구간의 서버 연결 갱신을 보조했다. 단일 실제 운영자 탭에서 모든 시간 조건이 유지된다고 일반화할 수 없으며, 전체 상실 시험은 두 heartbeat 소스를 모두 차단해 별도로 수행했다.\n\n"
for mode,label in [('follow','YOLO + MediaPipe'),('direct','MediaPipe-only')]:
    d=m['modes'][mode];text+=f'### {label} 구간\n\n|지표|P50 / P95 / P99 / 최대|\n|---|---|\n'
    for name,data in [('캡처 version 증가 FPS',d['capture_fps_sampled']),('추론 FPS(발행 간격 역수)',d['inference_fps']),('영상 소비 나이 ms',d['consume_age_ms']),
        ('발행 후 첫 제어 소비 ms',d['publication_to_first_consume_ms']),('카메라 read 소요 ms',d['capture_read_ms']),
        ('최신 capture mailbox 대기 추정 ms',d['mailbox_wait_estimate_ms']),
        ('capture→추론 시작 ms',d['stage_ms']['capture_to_inference']),('YOLO ms',d['stage_ms']['yolo']),('MediaPipe ms',d['stage_ms']['mediapipe']),
        ('추론→발행 지연 ms',d['stage_ms']['publish_delay']),('Small HTTP 처리 초',d['stt_seconds']),
        ('Python 앱 CPU % (전체 논리 CPU 대비)',d['python_cpu_host_percent']),('Chrome/node helper CPU %',d['browser_cpu_host_percent']),
        ('Python 앱 RSS MiB',d['rss_tree_MiB']),('외부 자원 조회 소요 ms',d['resource_sampling_ms'])]:text+=f'|{name}|{values(data)}|\n'
    text+=f"\n추론 평균 throughput **{number(d['inference_average_fps'])} FPS**, 결과 {d['vision_frames']}개. 소비 {d['consumes']}개 중 신선 {d['fresh']}개({d['fresh']/d['consumes']*100:.2f}%). 350ms 초과/실패 소비에서 nonzero safe 출력 **{len(d['stale_nonzero_safe'])}개**. 연속 시험은 무구동/정지 상태이므로 주행 중 물리적 정지를 증명하지 않는다. 활성 제어의 stale/운영자 만료 차단은 기존 모의 회귀와 구분한다.\n\n"
    core_rows=[{'core':i,**x} for i,x in enumerate(d['core_cpu_percent'])]
    (folder/(mode+'-core-cpu.json')).write_text(json.dumps(core_rows,indent=2),encoding='utf-8')
text+='모든 CPU 코어별 분포/프로세스별 원본은 resources.jsonl에 있다. sampler 프로세스는 앱 CPU/RSS에서 제외하고, Chrome/node는 별도 집계했다. 3차 tree 수치 및 이전 단기 비교의 helper 포함 조건과 다른 점을 명시한다. 대기열 지연은 capture→추론 시작에 read 시간을 포함하므로 순수 mailbox 대기와 동일시하지 않는다. 실제 드라이버 내부 지연은 미검증이다.\n\n'
text+='### 안전 및 장애 결과\n\n'
text+=f"worker 실제 장애 시험 `{s['worker_faults']}`. 운영자 상실 주입 결과 `{s['operator_expiry']}`. 기존 만료 조건으로 연결 갱신이 끊기고 ESTOP/비활성/비무장이 확인됐다. 새 STOP 확인 시험 3회는 실제 STT busy 중 실제 HTTP ESTOP→기존 RobotSession의 새 STOP seq→신뢰된 모의 STOPPED telemetry를 확인했다. 물리 정지 시간/거리 증거는 아니다. 늦은 전사 폐기·장치 제거 후 입력 보존은 기존 모의 browser/worker 회귀와 native component 결과를 구분했다.\n\n"
text+=f"최종 전체 pytest: **{summary}**. 기존 secrets.h 실패 1개를 숨기거나 무력화하지 않았다. 새 CPU budget 회귀와 표시 FPS 단위 회귀가 추가됐고 기존 최신 capture 시험의 timestamp 순서 검증도 통과했다. pip check 및 소스 SHA/안전·펌웨어 diff 검사는 별도 원본에 보존한다.\n\n"
text+='### 판정\n\n**기능 회귀·모의 안전 차단 검증은 통과 범위가 있으나, 브라우저 heartbeat 6회 timeout과 follow 영상 나이 P99 350ms 초과로 실시간 조건의 완전 충족은 미달이다. 소프트웨어 실사용 완전 승인과 실물 주행 승인을 모두 보류한다.** 관측한 P99/최대는 해당 PC/부하 조건의 표본이며 Windows hard real-time 보장이나 물리 STOP 증명이 아니다. 실제 USB 제거, 다화자·잡음/속도/거리, 일반 질문·복합/부정 명령의 넓은 평가, 실물 radar/STOP/ESP32 watchdog/물리 정지 검증이 남았다. 모델/영상 크기를 줄이거나 timeout을 늘리지 않았고, 자동 음성 실행·모터 구동·GitHub push를 하지 않았다.\n\n'
text+='원본은 [artifact-index.json](voice_phase4/artifacts/artifact-index.json)에 SHA와 함께 보존한다. [재현 및 남은 실제 시험 절차](voice_phase4/README.md), [실행 계획/범위](voice_phase4/PLAN.md)를 참고한다. 합성 100건과 사용자 확인 3건은 각각 recognition-100.json / human-results.json으로 구분한다.\n\n'+changes
report.write_text(text,encoding='utf-8')
print('Final report written:',summary)
