"""Render tables from measured metrics, keeping failed trials/requests visible."""
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]


def main():
    names=('before','after','final')
    data=[json.loads((ROOT/'.tmp/voice-phase5'/n/'metrics.json').read_text(encoding='utf-8')) for n in names]
    def q(s):return ' / '.join('미검증' if s.get(k) is None else f'{s[k]:.3f}' for k in ('p50','p95','p99','max'))
    lines=['## 정상 부하 수정 전후 확정 측정',
        '', '각 셀의 지연·자원 수치는 P50 / P95 / P99 / 최대다. 실패 요청을 포함한다. 첫 수정 후 실패 실행을 숨기거나 최종 성공 실행과 합쳐 평균 내지 않았다.',
        '', '|항목|수정 전 before|resampler 수정 후 after (중도 실패)|영상 분리 최종 final|','|---|---|---|---|']
    def row(title,values):lines.append('|'+title+'|'+'|'.join(map(str,values))+'|')
    row('관측 초 / 정상 종료',[(f"{d['observed_seconds']:.3f} / {d['complete']}") for d in data])
    row('종료 경계',[d['boundary'] for d in data])
    row('초기 로딩 성공/시도',[f"{d['web']['initialized']}/{d['web']['n']}" for d in data])
    row('초기 로딩 JS 예외/console error',[f"{d['web']['js_errors']}/{d['web']['console_errors']}" for d in data])
    row('브라우저 실패 전체 / 서버 정상 구간에 연결된 실패',[f"{len(d['heartbeat']['failures'])} / {d['heartbeat']['failures_server_normal']}" for d in data])
    row('web 1.5s lease 실제 만료 / 종료 밖 만료',[f"{len(d['heartbeat']['lease_expiries'])} / {len(d['heartbeat']['lease_expiries_outside_normal'])}" for d in data])
    for key,title in (('browser_total_ms','브라우저 RTT ms (observer 전체)'),('browser_total_normal_server_window_ms','브라우저 RTT ms (서버 정상 구간 요청 ID)'),
        ('timer_lag_ms','브라우저 timer 지연 ms'),('fetch_interval_ms','브라우저 fetch 간격 ms'),('server_arrival_interval_ms','서버 header 수신 간격 ms'),
        ('server_after_headers_ms','서버 header 이후 응답 write ms'),('control_lock_ms','heartbeat lock 획득 경과 ms'),('lease_update_interval_ms','실제 web lease 갱신 간격 ms')):
        row(title,[q(d['heartbeat'][key]) for d in data])
    row('갱신 간격 > motor UI lease 250ms (정지 세션, armed 만료 횟수 아님)',[d['heartbeat']['renewal_gaps_over_motor_ui_250ms'] for d in data])
    for key,title in (('control_interval_ms','제어 루프 간격 ms'),('control_work_ms','제어 tick 작업 ms'),('video_age_ms','모든 모드 영상 나이 ms'),('gc_gen2_ms','부모 gen2 GC ms')):
        row(title,[q(d[key]) for d in data])
    for mode in ('follow','direct'):
        row(mode+' 영상 나이 ms',[q(d['modes'][mode]['age_ms']) for d in data])
        row(mode+' 350ms 초과/소비 (빈도)',[f"{d['modes'][mode]['above_limit']}/{d['modes'][mode]['consumes']} ({100*d['modes'][mode]['above_limit']/max(1,d['modes'][mode]['consumes']):.3f}%)" for d in data])
        row(mode+' 연속 초과 구간 ms',[q(d['modes'][mode]['exceed_episode_ms']) for d in data])
        row(mode+' stale 비영 safe 출력',[d['modes'][mode]['stale_nonzero'] for d in data])
        row(mode+' capture FPS (native counter)',[q(d['modes'][mode]['capture_fps']) for d in data])
        row(mode+' 추론 발행 평균 FPS',[f"{d['modes'][mode]['inference_fps']:.3f}" if d['modes'][mode]['inference_fps'] is not None else '미검증' for d in data])
        for key in ('yolo_ms','mediapipe_ms','ipc_relay_ms','publication_to_consume_ms'):
            values=[q(d['modes'][mode][key]) for d in data]
            if mode=='direct' and key=='yolo_ms':values=['해당없음 (기존 단독 분기)']*3
            elif key=='ipc_relay_ms':values[:2]=['해당없음 (스레드)']*2
            row(mode+' '+key,values)
    row('Small 주 요청 수',[d['stt']['primary'] for d in data])
    row('Small 전체 HTTP 결과',[json.dumps(d['stt']['statuses']) for d in data])
    row('Small 전체 처리 초',[q(d['stt']['seconds']) for d in data])
    row('Python CPU % (one logical core=100%)',[q(d['resources']['python_cpu_one_core_percent']) for d in data])
    row('Python 합산 RSS MiB',[q(d['resources']['python_rss_mb']) for d in data])
    row('단일 Python OS threads 최대',[d['resources']['python_threads_max'] for d in data])
    row('모의 송신 간격 ms',[q(d['mock_transport']['tx_interval_ms']) for d in data])
    row('모의 heartbeat 송신 간격 ms',[q(d['mock_transport']['heartbeat_tx_interval_ms']) for d in data])
    row('모의 수신 간격 ms',[q(d['mock_transport']['rx_interval_ms']) for d in data])
    row('모의 송신 > legacy 300ms 간격',[d['mock_transport']['tx_gaps_over_legacy_300ms'] for d in data])
    row('준비 구간 영상 나이 ms (정상과 분리 보존)',[q(d['warmup_video_age_ms']) for d in data])
    lines+=['','CPU/RSS는 계측 자원 sampler를 제외한 Python 트리이며 RSS 합계는 고유 물리 사용량이 아니다. 초과 연속 구간은 소비 관측에 따른 길이이며, tick 자체가 멈춘 구간의 정확한 경계는 더 세밀하게 확정할 수 없다. capture/inference FPS와 실제 화면 표시 FPS를 혼용하지 않는다.',
        '', '### 코어별 CPU %', '', '|논리 코어|before|after 중도 실패|final|','|---|---|---|---|']
    for core in data[0]['resources']['cores']:row(core,[q(d['resources']['cores'][core]) for d in data])
    lines+=['','### HTTP handler 경과 ms','', '|경로|before|after 중도 실패|final|','|---|---|---|---|']
    for path in ('static','/api/state','/api/control','/api/camera','/api/voice/transcribe'):
        row(path,[q(d['http_handler_ms'].get(path,{})) for d in data])
    (ROOT/'.tmp/voice-phase5/results-section.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


if __name__=='__main__':main()
