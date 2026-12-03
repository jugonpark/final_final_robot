# D.I.G. 5차 실시간 안정화 및 원인 분석

검증일: 2026-12-03 KST. **수정·측정·회귀 완료. 실시간 합격 목표 미달로 통합 실사용 및 실물 주행 승인은 보류한다.**

최종 30분: 정상 구간 heartbeat timeout **3건**, web lease 만료 **0건**, follow 영상 나이 P99 **643.456ms**, direct **328.032ms**. Small 주 요청 **99/100 성공**(첫 cold-start 504), 별도 STT 중 모의 STOP **3/3 성공**. 최종 회귀 **478 passed / 기존 secrets.h 1 failed / 1 skipped**다. 평균 FPS가 개선됐어도 지연 목표 통과로 계산하지 않았다.

## 범위와 기준선

하네스 및 서브에이전트 없이 현재 checkout `codex/grounded-rag-v3`, HEAD `59ae567`에서 직접 수행했다. 기존 미커밋 음성/영상/웹 변경을 보존했다. 실제 카메라, YOLO, MediaPipe, Faster-Whisper Small, production HTTP parser/인증/dispatch, 실제 Chrome의 app.js heartbeat, UnifiedAgent 로컬 상태 질의를 사용한다. 레이더는 모의 CLEAR 입력, ESP32는 실제 RobotSession과 **정지 전용 메모리 transport**를 사용한다. 이 transport는 stop/heartbeat 이외 패킷을 거부한다. 네트워크 audit hook은 Python UDP 및 외부 TCP를 차단한다. 외부 LLM 답변 품질이나 실물 정지 성능 시험은 아니다.

4차 원본의 heartbeat 6건에는 요청 ID와 충분한 clock-domain 정보가 없다. 따라서 6건 모두의 단일 원인을 소급 확정하지 않는다. 새 재현에서 요청별 증거를 수집했다. 4차에는 보조 Python heartbeat도 있어 실제 브라우저만의 lease 연속성을 보장하지 못했다. 이번 정상 시험은 지속 브라우저가 lease를 갱신하며 보조 heartbeat는 없다. 초기 로딩 100회 동안 임시 관제 페이지들이 잠깐 추가되고, 이후 지속 탭 하나만 유지한다.

실제 설정은 perception **0.35s**, 브라우저 heartbeat 시도 **100ms**, 응답 제한 **700ms**, web operator lease **1.5s**, camera viewer lease **3s**다. 실제 RobotSession guard, STOP 확인, 레이더, watchdog, UDP/펌웨어, 승인 정책은 수정하지 않았다. CPU YOLO 2 / Whisper 2, Small int8, beam 3, 모델·tracker·confidence·640×480 capture·480 YOLO 입력·최대 손 수 4도 유지했다. direct 측정 구간은 기존 MediaPipe-only 분기를 선택하며, 실제 손동작 제어권을 꾸며내지 않는다. follow에 필요한 사람/손 소유권 인식을 제거하지 않았다.

## 계측과 한계

`voice_phase5/run.py`가 기존 실행 메서드를 감싸 계측한다. 브라우저 performance 시각, CDP 시각, Python monotonic은 **서로 빼지 않는다**. X-DIG-Trace-ID로 연결하고 각 환경 내부의 경과 시간만 계산한다. 브라우저는 예정/실제 timer, fetch, headers/body, abort/error 및 longtask를 기록한다. 서버는 handler 시작, header 파싱, command, control_lock, operator_until로부터 계산한 갱신 시각, 응답 write를 기록한다. header 파싱 시각은 OS 패킷 도착 시각이 아니며 accept 이전 대기나 GIL을 얻기 전 구간을 직접 재지 못한다. CDP callback의 Python 기록 시각도 네트워크 발생 시각으로 간주하지 않는다.

성공 요청 후 AbortSignal.timeout이 만료되는 이벤트는 요청 실패가 아니다. fetch_error/body_error만 실패로 집계한다. 실패 자체와 원본은 제거하지 않는다. 정상 구간과 warm-up/종료 후 lease 만료는 구분한다. 브라우저 수치는 observer의 전체 수명(준비/종료 직전 포함)을 보수적으로 집계한다. GC callback은 수정 후 추가한 진단 계측이며 동일 source workload에 대한 완전히 동일한 계측 조건이라고 주장하지 않는다. 수정 전에는 5분 동안 nonblocking py-spy GIL sampling도 수행했고, 해당 구간은 통계에서 제외하지 않았다.

영상은 실제 캡처 timestamp를 유지한 capacity-one LatestSlot이다. 캡처 대기열 확장이나 오래된 프레임 retimestamp는 하지 않는다. 캡처/read, 대기, YOLO, MediaPipe, 발행, 소비를 기록한다. 350ms 초과 **모든 소비 사건**은 현재 producer와 다음 발행 producer, STT busy, 제어 모드, 안전 출력, 가장 가까운 외부 CPU/RSS 표본을 함께 저장한다. 자원 표본은 wall time 근접 연결이며 약 1~2초 해상도 및 조회 시간이 있어 순간 인과 증거가 아니다. capture timestamp는 기존대로 blocking read 이전 시각이며 실제 센서 exposure/드라이버 내부 버퍼 지연은 분리 실측하지 못했다.

정상 부하의 RobotSession은 ESTOP latch를 유지하며 motion 자체를 허용하지 않는다. stale 사건의 safe 출력 0 관측은 이 범위의 증거이며, 신선한 대상 추종 중 실제 모터가 정지한 증거로 과장하지 않는다. 기존 `test_control`, `test_protocol`, `test_dashboard_runtime`, `test_session_integration`, `test_dashboard_drive`, `test_web_dashboard`의 합성 프레임/가상 시간/모의 transport 회귀에서 별도로 freshness guard와 미인가 실행 차단을 검사한다. 연속 부하에서의 실제 capture/input은 진짜 카메라이지만 이동 목표/제어권을 자동 승인하지 않는다. **freshness를 검사한 tick에서 출력이 0이라는 관측과, GC로 tick이 실행되지 못한 동안 deadline 안에 STOP을 전송했다는 보장은 다르다.** 후자는 실물 watchdog/정지 확인과 별도 검증해야 한다. 화면 표시 FPS는 5차에 독립 기록하지 않아 미검증이고, capture FPS 및 발행된 추론 FPS와 혼용하지 않는다.

## 원인 분석 및 최소 수정

### 오디오 resampler 네이티브 자원 누적 — 재현 확인

기존 decode_audio는 container를 닫지만 PyAV AudioResampler의 순환 참조를 요청 경계에서 정리하지 않았다. 정상 반복 부하에서 같은 STT worker의 OS thread 수가 수백 개까지 늘었다가 일괄 감소하는 양상이 있었다. 별도 fresh subprocess에서 GC 자동 수집만 잠시 끈 재현 시험(정상 부하와 분리) 결과 warm-up 후 **16 → 28 → 40 → 52 → 64 → 76 → 88 → 100 → 112 threads**, 명시 수집 후 16이었다. 재현 RED 로그를 보존했다. 이는 `cpu_threads=2`가 제한하는 Whisper 연산 외의 resampler 자원이다.

[Faster-Whisper 공식 audio.py](https://github.com/SYSTRAN/faster-whisper/blob/master/faster_whisper/audio.py)도 resampler 관련 객체를 명시 수집한다. 기존 decoder의 finally에서 resampler 참조를 해제하고 GC를 실행하도록 최소 수정했다. 성공·예외 경로의 15초/5MB/format/네트워크 demuxer 제한 및 전사 결과는 그대로다. 운영에서는 디코딩과 수집이 기존 spawn STT worker 안에서 일어나며 제어 lock을 얻지 않는다. 전역 GC 비활성화나 주기/timeout 증가는 하지 않았다.

계측 도구도 14개 합성 WAV를 부모 프로세스에서 같은 decoder로 미리 변환한다. 따라서 이 누적은 worker뿐 아니라 **시험 도구의 준비 단계에서 부모에도 생길 수 있었다**. 이를 실제 관제 서버의 모든 heartbeat 실패 원인으로 일반화하지 않는다. 운영 서버는 오디오를 STT 프로세스로 넘기며 부모가 decode하지 않는다. 수정 전후 동일한 준비 작업을 유지해 비교하고 이 경계를 명시한다.

### 재현된 heartbeat 실패 — 처리 전/클라이언트 구간과 handler 내부 구분

수정 전 1800.233초 정상 부하에서 observer fetch 실패 **2건**, 실제 lease 만료 **1건**을 기록했다. 종료 후 만료 1건은 정상 부하 집계 밖이다. 두 실패의 요청 ID에 대응하는 서버는 HTTP 200 write를 완료했다. 첫 요청의 handler 전체는 약 **17.1ms**, control_lock 대기는 **5.68ms**였고 브라우저는 **702.9ms**에 timeout했다. 같은 서버 clock에서 제어 tick/카메라 캡처/계측 callback이 함께 약 **1.4s** 멈춘 구간이 있어 handler 내부 처리 시간만으로 문제를 설명할 수 없다. 둘째 요청은 브라우저 **1044.8ms**에 실패했지만 서버 header 후 write는 약 **1.42ms**, lock 대기는 **0.008ms**였다. 원본 요청과 CDP canceled/ERR_ABORTED를 보존한다.

호스트 RAM은 별도 실제 표본에서 **97.6~98.1% 사용**, available 약 300~400MB였다. 프로세스 working set 변동 및 많은 page fault도 관측했다. page-fault 수에는 soft fault가 포함되어 hard paging 횟수로 바꾸어 해석하지 않는다. 메모리 회수/재적재, native GIL 정지, OS 스케줄링은 잔여 후보이며 **기존 6건 및 새 2건의 정확한 정지 함수/OS 원인을 모두 확정한 것은 아니다**. 실패 구간을 포함하지 않은 5분 py-spy 표본에 GC stack이 없다는 사실로 GC를 배제하지도 않는다. timeout 증가, heartbeat 우회, priority 변경, 근거 없는 추가 프로세스 분리는 하지 않았다.

### 영상 극단 지연

4차 최대 1574.14ms 소비 사건을 원본으로 연결했다. 사용 중인 이전 결과의 capture/read 32.75ms, queue 14.02ms, YOLO 443.79ms, MediaPipe 17.90ms였고, **다음 발행 프레임의 YOLO가 1062.87ms** 걸렸다. 이때 STT 구간이 겹쳤다. 최신 결과의 추론을 기다리며 이전 결과의 나이가 커지는 형태로, unbounded 프레임 queue 누적을 뒷받침하지 않는다. 동시 실행 사실만으로 STT가 단독 원인이라고 단정하지 않는다. 모델/해상도를 낮추거나 타임스탬프를 갱신하지 않고 350ms guard를 유지했다.

### 첫 수정 후 실패에서 GC 정지 직접 확인 → 영상 프로세스 분리

resampler 수정만 적용한 실행은 **약 25분에서 실패**했다. 30분 통과로 계산하지 않으며 `.tmp/voice-phase5/after/` 전체 원본을 보존한다. GC callback에서 세대 2 수집의 시작 **567389.9188932**, 종료 **567397.4100848**, 경과 **7491.19ms**, collected 4190을 기록했다(모두 같은 Python monotonic domain). 앞뒤 sample 간격은 약 8.19초였다. operator deadline **567391.3749678**가 지나 **567397.3808592**에 실제 ESTOP 경로가 실행됐고, camera viewer lease도 만료됐다. 이 사건의 GC 구간과 여러 작업의 긴 정지가 직접 연결된다. GC 중 native finalizer가 GIL을 잠시 놓을 수 있으므로 7.49초 내내 단 한 번도 다른 스레드가 실행되지 않았다는 주장까지 하지는 않는다.

관측 후에만 `vision/process_stream.py`를 추가했다. 기존 VisionStream(모델/스레드/최신 프레임 처리)은 자식 내부에 그대로 두고 웹/Qt live camera factory만 Windows spawn adapter를 사용한다. 부모에는 Engine/HTTP/heartbeat/Agent/UDP/안전 제어가 남는다. 자식에 camera/vision/gesture/350ms 설정만 전달하며 engine, session, communication 주소, 승인 객체는 전달하지 않는다. 자식 Python 네트워크 소켓 생성도 거부한다. 이는 별도 OS 보안 계정/샌드박스라는 의미는 아니다.

capture/result 각각 이미지 한 장과 최대 256KiB metadata의 공유 메모리를 사용한다. 기본 640×480 BGR 크기를 기준으로 고정 할당하며 큰 프레임을 자동 축소하지 않고 오류로 처리한다. 원래 캡처 및 단계 timestamp를 그대로 전달한다. [Python 3.13 monotonic 문서](https://docs.python.org/3.13/library/time.html#time.monotonic)의 프로세스 공통 clock 보장에 따라 Windows Python 부모/자식의 프레임 나이는 비교할 수 있다. 이 보장은 browser/CDP clock에 적용하지 않는다.

IPC lock은 nonblocking으로만 획득하고, stop/mode/target flag에는 자식 종료로 고립될 공유 lock을 사용하지 않는다. spawn/join/terminate와 IPC 복사는 전용 reader thread에서 수행한다. 자식 종료 시 error/camera_error를 발행하고 기존 freshness/pipeline-error 정지 경로를 사용하며 자동 승인/재주행하지 않는다. stop은 기다리지 않으며 close가 자식과 공유 메모리를 회수한다. 자식이 공유 lock을 가진 채 죽는 시험도 포함해 관련 회귀 **23 passed, 5 subtests passed** 및 실제 카메라·Small 45.143초 사전 실행(오류 0, STT 200, motion attempts 0)을 확인했다. 초안의 Queue 기반 실험은 큰 이미지 전송 중 종료 위험 때문에 실제 최종 장기 시험 전에 고정 공유 메모리로 대체했다.

계측 부모에서 단지 설정 출력/합성 WAV 재인코딩 helper를 얻기 위해 Torch/Faster-Whisper를 import하면 분리 효과를 없애므로, 최종 도구는 production처럼 이 라이브러리를 부모에 불러오지 않는다. WAV 변환 연산/입력/HTTP workload는 같고, 실제 단계 시각은 자식의 기존 결과 timestamps에서 수집한다. 계측 차이와 uncontrolled 호스트 부하 때문에 이것을 완전히 동일한 OS 환경의 단일 변수 실험으로 과장하지 않는다. 최종 30분은 별도 `final/`에 저장한다.

### 회귀에서 드러난 SDK cold import

수정 전 전체 회귀는 470 passed, 2 failed, 1 skipped였다. 기존 secrets.h 검사 외 Qt 모의 실행 시험이 추가 실패했다. native traceback에서 승인 후 실행 worker가 설정 helper만 얻으려고 llm_cli를 import하며 OpenAI → httpx → rich를 cold-load하는 것이 확인됐다. 이후 테스트 정리가 실행 중 SQLite를 닫기 전에 일어나 WinError 32가 후속 발생했다. 원본 실패를 보존했다.

기존 환경 읽기/동일한 timing 검증을 가벼운 `llm/environment.py`로 옮기고 실행 경로만 이를 import한다. CLI의 공개 helper 및 dotenv_values patch 호환을 유지한다. 설정 허용값과 승인 절차는 동일하다. remote SDK를 금지한 fresh subprocess 검사와 기존 Qt 모의 실행을 포함한 관련 테스트 **35 passed, 4 subtests passed**를 확인했다. 최종 전체 회귀는 478 passed / 기존 실패 1 / skipped 1로 확정했다.

## 정상 부하 수정 전후 확정 측정

각 셀의 지연·자원 수치는 P50 / P95 / P99 / 최대다. 실패 요청을 포함한다. 첫 수정 후 실패 실행을 숨기거나 최종 성공 실행과 합쳐 평균 내지 않았다.

|항목|수정 전 before|resampler 수정 후 after (중도 실패)|영상 분리 최종 final|
|---|---|---|---|
|관측 초 / 정상 종료|1800.233 / True|1503.218 / False|1800.116 / True|
|종료 경계|normal_end|first_observed_camera_or_control_loss|normal_end|
|초기 로딩 성공/시도|100/100|100/100|100/100|
|초기 로딩 JS 예외/console error|0/0|0/0|0/0|
|브라우저 실패 전체 / 서버 정상 구간에 연결된 실패|2 / 2|6 / 4|4 / 3|
|web 1.5s lease 실제 만료 / 종료 밖 만료|1 / 1|1 / 1|0 / 1|
|브라우저 RTT ms (observer 전체)|7.200 / 26.600 / 71.774 / 1044.800|7.700 / 36.200 / 89.100 / 1346.300|6.200 / 20.000 / 55.253 / 713.100|
|브라우저 RTT ms (서버 정상 구간 요청 ID)|7.200 / 26.400 / 70.482 / 1044.800|7.700 / 35.600 / 84.116 / 1346.300|6.200 / 19.700 / 53.376 / 710.900|
|브라우저 timer 지연 ms|4.100 / 13.900 / 18.256 / 2017.600|5.600 / 14.900 / 20.645 / 1248.600|4.000 / 14.300 / 16.900 / 909.900|
|브라우저 fetch 간격 ms|99.600 / 110.800 / 119.400 / 2115.300|99.700 / 111.500 / 170.003 / 5492.300|99.700 / 111.100 / 115.952 / 1107.000|
|서버 header 수신 간격 ms|99.604 / 111.969 / 139.331 / 2106.656|99.670 / 113.181 / 147.835 / 7819.283|99.673 / 112.051 / 128.132 / 1390.379|
|서버 header 이후 응답 write ms|0.844 / 9.202 / 36.662 / 258.183|1.043 / 17.495 / 53.626 / 224.245|0.816 / 7.461 / 30.804 / 938.149|
|heartbeat lock 획득 경과 ms|0.011 / 0.019 / 0.177 / 28.080|0.011 / 0.023 / 0.664 / 35.597|0.010 / 0.019 / 0.182 / 156.264|
|실제 web lease 갱신 간격 ms|99.595 / 114.178 / 147.088 / 2107.044|99.586 / 119.266 / 158.051 / 7848.431|99.546 / 113.638 / 137.345 / 1395.840|
|갱신 간격 > motor UI lease 250ms (정지 세션, armed 만료 횟수 아님)|25|27|35|
|제어 루프 간격 ms|55.962 / 65.617 / 74.226 / 1415.983|59.805 / 70.201 / 83.643 / 7520.596|56.817 / 66.314 / 78.184 / 1326.822|
|제어 tick 작업 ms|0.460 / 1.035 / 2.353 / 60.443|0.440 / 1.392 / 5.857 / 182.326|0.415 / 1.139 / 3.203 / 402.812|
|모든 모드 영상 나이 ms|127.171 / 352.514 / 529.023 / 1555.816|158.510 / 424.611 / 748.123 / 5189.606|120.853 / 336.603 / 557.084 / 1743.618|
|부모 gen2 GC ms|미검증 / 미검증 / 미검증 / 미검증|7491.192 / 7491.192 / 7491.192 / 7491.192|1124.627 / 1312.754 / 1329.476 / 1333.657|
|follow 영상 나이 ms|197.600 / 423.175 / 591.959 / 1555.816|204.141 / 518.743 / 883.329 / 5189.606|185.903 / 413.229 / 643.456 / 1743.618|
|follow 350ms 초과/소비 (빈도)|1468/15649 (9.381%)|1876/14948 (12.550%)|1239/15235 (8.133%)|
|follow 연속 초과 구간 ms|108.532 / 511.480 / 1258.161 / 2715.576|108.716 / 1036.630 / 2036.427 / 3921.052|114.878 / 680.982 / 1422.900 / 2964.592|
|follow stale 비영 safe 출력|0|0|0|
|follow capture FPS (native counter)|29.855 / 30.890 / 31.764 / 34.393|29.849 / 31.159 / 31.811 / 36.099|29.696 / 31.366 / 32.311 / 37.446|
|follow 추론 발행 평균 FPS|10.722|9.546|11.620|
|follow yolo_ms|69.108 / 151.451 / 236.175 / 1431.901|69.531 / 163.658 / 329.288 / 1333.713|59.490 / 121.907 / 197.689 / 809.891|
|follow mediapipe_ms|14.264 / 33.041 / 45.654 / 184.436|15.136 / 35.103 / 46.644 / 368.806|13.068 / 31.314 / 52.897 / 295.214|
|follow ipc_relay_ms|해당없음 (스레드)|해당없음 (스레드)|6.112 / 10.365 / 13.467 / 113.277|
|follow publication_to_consume_ms|46.803 / 155.291 / 256.164 / 1427.393|53.116 / 190.551 / 397.854 / 1377.627|43.362 / 159.361 / 339.958 / 1461.099|
|direct 영상 나이 ms|85.088 / 155.230 / 317.016 / 830.027|78.577 / 137.509 / 260.108 / 575.242|79.392 / 131.066 / 328.032 / 977.666|
|direct 350ms 초과/소비 (빈도)|123/15563 (0.790%)|35/9938 (0.352%)|140/15558 (0.900%)|
|direct 연속 초과 구간 ms|181.518 / 449.956 / 499.620 / 500.194|113.899 / 202.724 / 244.227 / 254.603|155.852 / 497.868 / 602.180 / 629.744|
|direct stale 비영 safe 출력|0|0|0|
|direct capture FPS (native counter)|29.789 / 30.944 / 31.918 / 33.452|29.785 / 31.161 / 32.798 / 35.434|29.782 / 30.909 / 31.809 / 34.216|
|direct 추론 발행 평균 FPS|27.098|27.228|27.809|
|direct yolo_ms|해당없음 (기존 단독 분기)|해당없음 (기존 단독 분기)|해당없음 (기존 단독 분기)|
|direct mediapipe_ms|20.607 / 42.062 / 60.901 / 297.824|15.527 / 32.503 / 54.951 / 7542.567|12.816 / 31.959 / 42.779 / 281.564|
|direct ipc_relay_ms|해당없음 (스레드)|해당없음 (스레드)|5.870 / 10.036 / 11.803 / 265.270|
|direct publication_to_consume_ms|19.507 / 63.376 / 229.251 / 767.292|19.421 / 60.028 / 175.679 / 531.721|18.818 / 55.252 / 244.733 / 907.829|
|Small 주 요청 수|100|100|100|
|Small 전체 HTTP 결과|{"200": 207}|{"504": 1, "200": 181}|{"504": 1, "200": 210}|
|Small 전체 처리 초|3.110 / 5.884 / 7.347 / 19.045|3.198 / 5.727 / 15.869 / 30.305|2.881 / 4.501 / 7.267 / 30.387|
|Python CPU % (one logical core=100%)|204.285 / 394.656 / 408.246 / 421.026|207.768 / 392.470 / 405.953 / 413.857|201.188 / 407.456 / 419.850 / 429.376|
|Python 합산 RSS MiB|424.754 / 587.933 / 638.805 / 761.383|456.803 / 583.199 / 597.860 / 620.562|454.031 / 589.020 / 616.586 / 638.699|
|단일 Python OS threads 최대|989|100|86|
|모의 송신 간격 ms|298.169 / 411.592 / 424.241 / 1514.337|118.158 / 133.137 / 147.339 / 7515.684|301.720 / 411.174 / 423.597 / 1563.787|
|모의 heartbeat 송신 간격 ms|미검증 / 미검증 / 미검증 / 미검증|118.159 / 133.105 / 146.781 / 7604.663|미검증 / 미검증 / 미검증 / 미검증|
|모의 수신 간격 ms|114.289 / 128.570 / 134.860 / 1415.464|117.005 / 130.443 / 139.176 / 7497.825|113.981 / 127.735 / 132.169 / 1370.282|
|모의 송신 > legacy 300ms 간격|4471|4|4476|
|준비 구간 영상 나이 ms (정상과 분리 보존)|237.575 / 411.750 / 6516.127 / 9401.101|257.036 / 3836.377 / 7553.717 / 9514.821|235.497 / 444.345 / 1131.432 / 5279.234|

CPU/RSS는 계측 자원 sampler를 제외한 Python 트리이며 RSS 합계는 고유 물리 사용량이 아니다. 초과 연속 구간은 소비 관측에 따른 길이이며, tick 자체가 멈춘 구간의 정확한 경계는 더 세밀하게 확정할 수 없다. capture/inference FPS와 실제 화면 표시 FPS를 혼용하지 않는다.

### 코어별 CPU %

|논리 코어|before|after 중도 실패|final|
|---|---|---|---|
|0|68.200 / 94.320 / 99.100 / 100.000|65.150 / 96.300 / 99.973 / 100.000|64.800 / 92.000 / 97.500 / 100.000|
|1|67.000 / 96.760 / 99.476 / 100.000|60.300 / 96.800 / 99.691 / 100.000|65.000 / 93.200 / 98.280 / 100.000|
|2|70.300 / 96.000 / 99.392 / 100.000|66.550 / 97.100 / 99.691 / 100.000|67.600 / 92.900 / 98.480 / 100.000|
|3|67.900 / 95.200 / 99.100 / 100.000|60.500 / 96.855 / 99.691 / 100.000|62.900 / 93.200 / 97.580 / 100.000|
|4|66.100 / 93.760 / 98.984 / 100.000|65.900 / 96.755 / 99.500 / 100.000|55.400 / 87.800 / 96.200 / 98.600|
|5|61.500 / 92.740 / 98.292 / 100.000|61.900 / 96.255 / 99.591 / 100.000|48.300 / 86.700 / 95.780 / 99.600|
|6|61.900 / 93.060 / 98.976 / 100.000|63.350 / 96.110 / 99.391 / 100.000|49.000 / 87.600 / 96.060 / 99.200|
|7|63.300 / 93.200 / 98.692 / 100.000|64.350 / 96.410 / 99.400 / 100.000|49.600 / 87.000 / 96.260 / 99.600|
|8|64.900 / 94.600 / 99.284 / 100.000|66.400 / 96.755 / 99.973 / 100.000|51.800 / 88.600 / 96.700 / 99.200|
|9|64.700 / 94.700 / 98.984 / 100.000|67.600 / 96.755 / 99.700 / 100.000|52.000 / 89.300 / 96.480 / 99.200|
|10|66.900 / 94.400 / 99.292 / 100.000|71.300 / 97.355 / 99.691 / 100.000|54.500 / 91.100 / 97.160 / 99.600|
|11|67.500 / 95.200 / 99.492 / 100.000|70.800 / 97.655 / 99.600 / 100.000|56.700 / 92.200 / 97.440 / 100.000|

### HTTP handler 경과 ms

|경로|before|after 중도 실패|final|
|---|---|---|---|
|static|7.379 / 24.708 / 49.368 / 79.216|5.956 / 26.759 / 45.959 / 74.108|7.370 / 35.496 / 66.856 / 124.200|
|/api/state|2.583 / 6.949 / 17.602 / 182.628|4.092 / 12.437 / 30.856 / 149.641|2.267 / 5.905 / 17.235 / 917.998|
|/api/control|1.320 / 11.537 / 40.624 / 323.651|1.569 / 20.541 / 58.811 / 235.046|1.235 / 9.350 / 33.742 / 940.526|
|/api/camera|2.192 / 6.219 / 17.675 / 225.658|2.280 / 6.985 / 20.054 / 163.220|1.953 / 4.928 / 15.863 / 891.981|
|/api/voice/transcribe|3097.076 / 5882.217 / 7342.149 / 19040.603|3195.807 / 5724.844 / 15830.198 / 30289.201|2878.942 / 4498.882 / 7263.694 / 30378.279|

정상 완료 구간은 before 1800.233초와 final 1800.116초다. final 주 작업 루프는 1800.085초다. after는 첫 카메라 단절 표본까지 1503.218초이며 완료되지 않았다. after 실패 burst의 마지막 두 요청은 그 표본보다 서버 header 파싱이 각각 약 5ms/12ms 늦어 요청 ID 구간 분류에 걸리지 않지만, **실패 총 6건 모두를 유지**하고 이 실행은 전체 실패로 판정한다. final은 observer 전체 실패 4건 중 준비 구간 1건, 서버 정상 구간과 연결된 실패 3건이다. browser/server 시각을 서로 빼서 경계를 만들지 않았다.

최종 capture FPS는 약 30이지만 follow 결과 나이 P99는 643.456ms로 350ms 목표를 넘는다. before 591.974ms보다 악화했고 최대도 1555.816 → 1743.618ms로 악화했다. direct P99 328.032ms는 목표 안이지만 최대 977.666ms와 140개 초과 소비 표본이 남았다. 평균 추론 FPS 개선을 freshness 합격으로 계산하지 않는다.

final의 모의 transport는 정지 latch 상태로 STOP 8943건을 전송했으며 heartbeat 패킷은 0건이다. 그러므로 표의 모의 heartbeat 간격은 미검증이다. STOP 송신/모의 수신 간격을 heartbeat 주행 성능으로 바꾸어 표시하지 않는다. 300ms 초과 STOP 송신 간격도 원본에 남겼으며, 실물 watchdog이 독립적으로 정지했는지는 미검증이다.

## 장애 주입, 회귀 및 판정

장애 주입은 정상 30분이 끝난 뒤 별도 `faults/`에서 실행했고 프로세스 종료 코드 0을 확인했다. 정상 시험의 통계에 섞지 않는다.

|장애/안전 시험|실측/모의 범위와 결과|
|---|---|
|Small 처리 중 HTTP ESTOP → 새 STOP 확인 1|HTTP 2.018ms, 새 모의 STOP 166.142ms, tx/rx STOP seq 55 일치|
|동일 시험 2|HTTP 2.843ms, STOP 72.989ms, seq 77 일치|
|동일 시험 3|HTTP 13.633ms, STOP 69.660ms, seq 101 일치|
|위 세 시험의 영상/STT 동시성|STT busy=true 세 건, 실제 영상 결과 version 각각 166→197, 197→236, 236→271 증가|
|유휴 STT worker 종료|상태 dead 감지, 첫 재시도 200|
|동시 STT 추가 요청|기존 슬롯 한도에 따라 429 BUSY|
|추론 중 STT worker 강제 종료|진행 요청 503 MODEL_ERROR; 상태 조회/로컬 Agent/ESTOP 각각 200, 후속 STT 200|
|STT deadline 강제 축소 주입|시험 인스턴스만 0.2초로 낮춰 504 TIMEOUT, 원래 값 복구 후 새 worker STT 200. 제품 30초는 변경하지 않음|
|실제 영상 worker 종료|VISION_WORKER_EXITED:15 감지; 상태/Agent/ESTOP 각각 200; 기존 camera_power off→on 수동 경로로 실제 캡처 재시작 성공|
|실제 브라우저 offline 주입|1.5s web lease deadline 570371.8820791, 실제 ESTOP 검사 570371.9074855: 약 25.4ms 뒤 실행. manual hold/pending 해제, STOP 확인 상태 유지|
|브라우저 연결 복구|운영자 연결 복구, ESTOP latch 유지, 자동 재주행 없음|
|장애 묶음의 모의 heartbeat|354개 heartbeat, 간격 P50/P95/P99/최대 114.335/128.204/132.464/150.391ms. 의도적 장애·STOP barrier를 포함하는 별도 묶음이며 정상 주행 연속성으로 해석하지 않음|
|비인가 모터 명령|정상/장애 stationary wire motion attempts 0. 실제 ESP32/모터 송수신은 없음|

모의 STOP는 실제 RobotSession 검증을 통과한 **메모리 모의 장치 응답**이며 물리 정지를 증명하지 않는다. 원래 설정의 late STT/token 폐기 및 입력창 보존은 기존 mocked 회귀와 분리해 해석한다. 이번 실제 사용자 입력/USB 분리/실제 탭 숨김·권한/TTS 재시험은 하지 않았다. 4차 사용자 내장 마이크 한 화자 3문장 및 native 탭/권한/TTS는 이전 증거로만 남긴다.

### 회귀 환경 문제와 검증 조건 보존

최초 제한 환경 실행은 474 passed / 4 failed / 2 skipped였다. 기존 secrets.h 외 Git 설정 오류 및 localhost PermissionError 2건을 확인했다. 실제 부하와 같은 권한 재실행은 477 passed / 2 failed / 1 skipped로, socket 검사는 통과했지만 Git provenance가 남았다. 소스 체크를 지우거나 Git 설정을 무력화하지 않았다.

별도 fresh provenance는 통과했다. 기존 `test_llm_cli.py`의 `patch.dict(os.environ, ..., clear=True)` 테스트 전후를 같은 프로세스에서 비교해 Git read가 **exit 0 → CLI tests 6 passed → exit 128(missing GIT_CONFIG_VALUE_0)**으로 바뀌는 것을 재현했다. 명시적인 Python 환경 사전을 넘긴 자식 Git은 0이어서 Windows 빈 환경값 복원의 native 환경 부작용임을 구분했다. CLI 테스트 3곳만 `patch.object(os, 'environ', mapping)`으로 바꿔 읽기 모의를 유지하고 실제 OS 환경을 지우지 않게 했다. 모든 CLI/provenance/자격정보 비노출 assertion은 그대로다. 이후 동일 프로세스의 CLI+provenance **7 passed, 4 subtests passed**, 전후 native Git exit 0을 확인했다. 최종 전체 재실행은 **478 passed / 기존 secrets.h 1 failed / 1 skipped / 505 subtests passed**, 156.73초였다. 새 코드 회귀 실패 0건이다. 건너뜀은 Windows 계정이 symlink를 생성할 수 없는 기존 knowledge scan 시험이다. 기존 TestBook collection warning 1건도 유지했다. 모든 이전 실패 실행 로그/XML을 보존한다.

secrets.h 실패 원인은 원본 firmware provenance 검사의 `assertFalse((reference/'secrets.h').exists())`와 기존 로컬 파일 존재의 충돌이다. 파일 내용은 읽거나 문서에 복사하지 않았고 파일/검사를 변경하지 않았다. 실패를 skip/xfail로 바꾸거나 가짜 파일을 만들지 않았다.

소프트웨어 통합 실시간 합격은 **보류**다. 정상 heartbeat 0건 및 모든 모드 영상 P99≤350ms가 달성되지 않았다. 정지 상태의 개발/수동 전사 입력 범위와 주행 관제 승인을 구분한다. 실제 USB·다화자/잡음, 실제 Qt live camera 새 경로, 물리 정지 성능은 추가 검증이 필요하다. **실물 주행 승인 불가**이며 실제 ESP32/모터 실행과 push는 하지 않았다.

## 추가 튜닝을 중단하는 근거와 다음 확인

현재 호스트는 AMD Ryzen AI 5 435, 물리 6/logical 12 cores, usable RAM 16,279,851,008 bytes(약 15.16GiB)다. read-only GetPerformanceInfo 표본에서 commit 약 35.8GiB / limit 약 38.2GiB, OS 프로세스 약 400개, 매우 작은 가용 물리 메모리를 확인했다. [Microsoft의 메모리 지표 정의](https://learn.microsoft.com/en-us/windows/win32/memory/memory-performance-information)에 따라 commit, RSS/working set, 가용 물리 메모리를 구분한다. commit이 모두 지금 RAM에 상주한다거나 page-fault 수가 모두 디스크 I/O라는 뜻은 아니다. 5초 host-pressure 표본은 수정 후 시험 도중 추가했으므로 수정 전 동일 시점 OS 부하를 완전히 복원하지 못한다.

resampler 자원 누적과 부모 GC 장기 정지는 직접 재현했다. 후자를 근거로 최소 영상 프로세스 분리를 적용했지만, 남은 긴 YOLO/OS 대기를 CPU thread/priority 변경으로 고칠 근거는 부족하다. 프로세스를 계속 추가하면 메모리 부담도 늘 수 있다. 4차 1/2/4 스레드 비교 결과를 유지하고, 원인을 확인하지 못한 채 임의 후보를 반복하지 않는다. 현재 시스템 전체 부하를 고정하지 못한 전후 수치만으로 GC 수정이 영상 성능을 개선/악화시켰다고 단정하지 않는다. 사용자 프로그램을 임의 종료하거나 OS 작업 우선순위를 바꾸지 않았다.

다음 재검증은 사용자가 불필요한 앱을 정리해 메모리 여유를 확보한 별도 작업 환경에서 같은 정상 부하를 반복하는 순서가 적절하다. 그래도 멈추면 WPR/ETW에서 CPU scheduling, hard faults와 stack을 동시에 수집해 Windows/native 구간을 확정해야 한다. 이미 필요한 추론 기능을 가진 모드를 유지하고, 여유가 부족하면 주행 없는 텍스트·음성 작업 시 기존 UI에서 카메라를 끄는 등 **운영상 동시 작업을 줄이는 방안**을 사용한다. 추종에서 YOLO를 제거하거나 자동 모드 제한/새 승인 기능을 추가하지 않았다. RAM 여유 확보 및 더 여유 있는 별도 PC의 효과는 이번에 실측하지 않았으며 개선 보장으로 제시하지 않는다.

## 남은 실제 시험 절차 — 전부 향후 계획

1. **USB 실장치**: 로봇 통신을 분리한 상태에서 장치 선택/권한 → 녹음 → USB 제거를 시험한다. tracks 종료, 오류 안내, 입력창 보존, 재연결 후 수동 재녹음, 늦은 STT 결과가 새 입력을 덮지 않는지 확인한다. 실제 USB가 없으면 모의 devicechange로 대체 통과 처리하지 않는다.
2. **다화자/잡음**: 읽을 정답을 전사 전에 확정하고 화자·거리·속도·소음 조건을 기록한다. 방향/숫자/단위/복합 순서/부정/일반 질문을 포함한다. 합성음 및 기존 한 화자 3문장을 다화자 정확도로 계산하지 않는다. 녹음된 모터 소음의 안전한 재생만 사용하고 시험용 모터 구동은 하지 않는다. 전사를 보정하거나 자동 전송하지 않는다.
3. **실물 연결 사전 조건**: 정상 30분의 목표 미달 및 cold-start timeout을 먼저 해소/재검증한다. 별도 사용자 승인과 현장 운영자 하에 하드웨어/펌웨어/핀맵/제어권, 실제 레이더 차단/복구, STOP 응답, 운영자 단절, ESP32 watchdog, 물리적 비상 차단 및 실제 정지 거리·시간을 확인한다. 텔레메트리 STOPPED와 물리적 정지를 동일시하지 않는다.

## 이번 5차 변경 파일

제품 변경은 아래 일곱 파일이다. 4차 이전 미커밋 파일들을 이번 변경으로 재분류하지 않는다. 재구성한 decoder 수정 전 내용은 시작 시 SHA와 일치함을 확인하고 최소 patch를 저장했다.

- `python_controller/voice/transcriber.py`: 요청 경계 resampler 자원 정리.
- `python_controller/llm/environment.py`: 기존 환경/타이밍 검증 helper, 신규 기능·새 허용값 없음.
- `python_controller/llm_cli.py`: 기존 공개 helper 호환 wrapper/re-export.
- `python_controller/llm/central_control.py`: 승인 후 실행에서 lightweight helper import.
- `python_controller/vision/process_stream.py`: 모델 GC/추론을 Windows spawn으로 분리, bounded shared memory/latest IPC, 자식 종료 감지·정리.
- `python_controller/web_dashboard.py`: live camera factory의 stream import만 process adapter로 변경(기존 음성 통합 변경은 보존).
- `python_controller/visualization/dashboard.py`: Qt live camera도 같은 process adapter 사용.

검증 추가: `tests/test_control_environment.py`, `tests/test_voice_decode_resources.py`, `tests/test_vision_process.py`, `docs/verification/voice_phase5/` 계측/분석/원본 보존 도구와 이 문서. 기존 `tests/test_llm_cli.py`의 환경 모의 3곳을 Windows native 환경 비변경 방식으로 바꿨다(검증 assertion은 보존). 제품 app.js/HTTP parser·timeout/영상 모델/제어·통신·안전 정책에는 5차 수정을 하지 않았다. 기존 secrets.h와 검사를 변경하거나 가짜 비밀정보를 생성하지 않았다. GitHub push 및 실제 ESP32/모터 구동은 수행하지 않았다.

## 최종 heartbeat 증거와 합격 목표 판정

final 정상 구간과 연결된 실패 요청은 ID 끝자리 **5828, 11649, 12433**이다. observer 준비 구간 **8**도 별도 보존한다. 5828은 브라우저 704.2ms timeout, 서버 header 이후 12.765ms이며 직전 부모 GC 1333.657ms와 연결된다. 11649는 브라우저 700.8ms timeout, 서버 header 이후 938.149ms로 부모 GC 915.597ms가 서버 응답 구간을 지연시켰다. 12433은 브라우저 710.9ms timeout/서버 136.244ms이나, 원본만으로 accept 이전 대기·네트워크 전달·Chrome/OS 스케줄링의 원인을 확정하지 못했다. 겹치는 browser longtask는 관측되지 않았으며 이것만으로 OS/렌더러 지연을 배제하지 않는다. 준비 구간 실패는 합성 WAV 전처리의 부모 GC가 포함된 관측이다. 기존 4차 6건을 모두 이 원인으로 소급 확정하지 않는다.

계측 observer도 부모의 Playwright thread이므로 GC/할당에 추가 영향을 줄 수 있다. 실제 제어/HTTP/모델 메서드 경로의 부하 검증이며, 아무 계측도 없는 배포 앱 단독의 동일 지연을 확정한 시험은 아니다. 후속 원인 조사에서는 observer를 별도 계측 프로세스로 분리하고 OS scheduling/hard-fault trace를 함께 비교해야 한다. 이 한계를 숨기기 위해 이번 수치에서 실패를 삭제하지 않았다.

|합격 목표|최종 결과|판정|
|---|---|---|
|정상 heartbeat timeout 0|3건, 준비 구간 별도 1건|미달|
|영상 결과 나이 P99 ≤350ms|follow 643.456ms / direct 328.032ms|follow 미달|
|오래된 결과의 비영 이동 출력 0|모의 정지 부하 관측 0, 기존 합성 안전 회귀 통과|시험 범위 통과; 실제 주행 미검증|
|비인가 이동·음성 자동 승인 0|stationary 정상/장애 motion attempts 0, 수동 확인·전송 유지|시험 범위 통과|
|기존 안전 제한 유지|config·350ms·700ms·1.5s·250ms·600ms 및 프로토콜/펌웨어 유지|변경 없음|
|신규 코드 회귀 실패 0|478 passed, 기존 secrets.h 실패만 1|통과(기존 실패는 미해결)|
|Small 100회 성공|100회 요청 중 99 성공, 첫 cold-start 504|미달; 전체 211회 중 210 성공|
|물리적 정지 성능|실제 ESP32/모터 미구동|미검증, 주행 승인하지 않음|

영상 분리를 유지하는 근거는 resampler 수정만의 중도 실패(부모 GC 7.49초·camera/lease 단절) 이후, 최종 실행의 30분 카메라 연속성 및 web lease 만료 0건, 부모 gen2 최대 1.334초, 자식 종료 후 관제 유지다. **수정 전보다 heartbeat 실패 2→3 및 follow P99/최대가 악화**했으므로 종합 지연 최적화 성공으로 판단하지 않는다. 현재 PC의 전역 메모리/OS 부하가 통제되지 않아 단일 변경의 인과 효과를 수치만으로 확정하지 못한다. 효과 근거가 없는 우선순위·GC threshold·timeout·모델/해상도 변경은 적용하지 않았다. 추가 무작위 최적화를 중단한다.

소프트웨어는 정지된 개발 환경의 수동 전사·확인 기능 및 모의 회귀 범위에서 사용할 수 있다. **동시 부하의 실시간 주행 관제용으로는 승인하지 않는다.** 실물 주행은 별도의 물리적 정지/레이더/watchdog/승인 검증이 끝나기 전까지 미승인이다.

## 원본·재현 자료

- [측정 도구·자료 안내](voice_phase5/README.md)
- [전체 원본 해시 인덱스](voice_phase5/artifacts/index.json): 원본과 압축본 SHA-256 및 크기. 실행 실패·준비·종료 구간도 보존한다.
- before/after/final의 events, resources, worker, summary, metrics와 모든 350ms 초과 사건의 stale-evidence를 lossless gzip으로 보존했다.
- phase5-product.patch는 이번 제품 7개 파일만 비교한다. decoder 원본 LF와 web 원본 CRLF를 재구성해 시작 SHA와 일치함을 확인했다. 기존 음성 통합 변경은 보존했다.
- 정상 종료한 최종 실행의 제품 source_hashes_match=true 및 motion_attempts=0을 확인했다. git diff --check 종료 코드 0이다. 테스트 환경 모의 변경은 정상 부하 이후의 테스트 파일 변경이며 제품 실행 해시에 영향을 주지 않는다.

보관 결과: 원본 117개, 470,799,973 bytes → 압축 57,710,230 bytes. 각 원본의 압축 해제 SHA와 압축본 SHA를 확인했다. archive 명령 자체의 실행 중 stdout과 실행 바이너리/캐시는 제외했다.
