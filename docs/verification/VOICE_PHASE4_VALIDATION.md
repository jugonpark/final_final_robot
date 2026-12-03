# D.I.G. 4차 실시간 처리 최적화 및 실물 연동 사전 검증 — 2026-12-03

상태: **실측·회귀 완료, 실시간 조건 일부 미달, 실물 주행 승인 보류**. 실측·합성·모의·미검증 항목을 구분한다. 실물 주행 승인은 보류한다. 하네스/서브에이전트를 사용하지 않고 기존 테스트와 실제 중앙관제 경로로 진행했다.

## 기준선과 기존 안전 제한

3차 문서·원본 JSONL, VOICE_VALIDATION/VOICE_INTEGRATION, dashboard_runtime/web_dashboard/app.js, vision/voice/control/communication과 default.json을 확인했다. 시작 git status와 SHA는 원본 자료에 보존한다. 기존 음성 변경을 보존했으며 기준 전체 회귀는 **469 passed, 1 failed, 1 skipped, 505 subtests, 176.72초**였다. 기존 실패는 로컬 ignored `secrets.h` 존재 검사다. 파일 내용/파일 자체/검사를 변경하지 않았다.

|조건|기존 값 및 실제 적용 경로|
|---|---|
|영상 유효시간|350ms, Controller/HandDrive/transport 검사 유지|
|기본 telemetry / 모터·RobotSession telemetry|default 700ms / MotorTestClient 초기화에서 500ms 적용|
|레이더|300ms; 기존 차단/해제와 STOP 증명 정책 유지|
|브라우저 heartbeat|100ms 시도, pending 요청 중 중복 방지, HTTP abort 700ms|
|웹 운영자 연결|1.5초; 만료 시 ESTOP/승인 취소|
|RobotSession 운영자 UI lease|250ms; 활성 제어 중 만료 시 STOP|
|중앙 제어/transport loop|기존 제어 대기 50ms / RobotSession transport 대기 20ms|
|v2 timing|heartbeat 주기 100ms, firmware 만료 600ms, velocity 300ms, controller lease 600ms|
|v1 timing|기존 300ms legacy timing; 이번 연속 시험은 메모리 protocol-v1 stationary telemetry|
|음성|Small 기본, CPU thread 2, 동시 1건/대기 0건, 기존 30초 작업 예산|

v2 timing과 실제 ESP32 watchdog의 물리 동작을 이 v1 모의 실행으로 검증했다고 주장하지 않는다. timeout, STOP/레이더/승인/제어권/프로토콜/펌웨어를 변경하지 않았다.

## 영상 지연과 CPU 경쟁 분석

기존 LatestSlot은 capture/result 각각 1개의 최신 값이며 FIFO가 아니다. 모델 초기화 후 최신 capture를 다시 읽고 중간 version을 버린다. 불필요한 mailbox를 추가하지 않았다. 카메라 read 이전 timestamp를 유지해 막힌 read에 새 lease를 부여하지 않는다. 드라이버 내부 실제 광학 캡처 시각/버퍼 지연은 외부 동기 시계 시험이 없어 미검증이다. read 소요/대기/추론/발행/소비는 분리 계측한다.

캡처, 추론 시작, YOLO 완료, MediaPipe 시작/완료, 결과 발행, 제어 소비 시각을 monotonic으로 기록했다. 초기 단계 실측에서 발행 지연은 수십 μs 수준이고 추론 연산 및 CPU 경쟁의 긴 tail이 주된 영상 지연이었다. 신선도 검사와 원래 frame timestamp는 유지했다.

CPU 설정의 함정: 시작 때 PyTorch thread를 2로 설정하는 것만으로는 부족했다. 설치된 Ultralytics `select_device('cpu')`가 첫 초기화 때 **8개로 다시 설정**했다. [PyTorch 공식 문서](https://docs.pytorch.org/docs/stable/generated/torch.set_num_threads.html)는 CPU 연산 thread 설정과 적용 시점을 설명한다. 설치된 라이브러리 코드에서도 이 재설정을 확인했다. 회귀 시험은 수정 전 실제 select_device에서 `8 != 2`로 실패했다.

수정은 CPU PersonDetector에서 모델 생성 전에 `torch.set_num_threads(2)`를 적용하고, [Ultralytics 공식 API](https://docs.ultralytics.com/reference/utils/torch_utils/#ultralytics.utils.torch_utils.select_device)가 받는 `torch.device('cpu')` 객체를 전달해 8개 재설정을 피하는 것이다. GPU 경로는 기존 설정을 사용한다. YOLO/MediaPipe 모델, 최대 손 개수, tracker, confidence, 640×480 capture/480 inference input은 유지했다. direct 추론 모드는 기존처럼 YOLO를 생략한다. follow에서 YOLO를 생략하면 사람/손 소유권 근거를 잃으므로 적용하지 않았다.

동일 45초 단기 비교에서 follow 결과 나이 P99는 기존 약 457ms → 운영 수정 후 약 324ms였다. 최대값은 여전히 350ms를 넘었다. Whisper 1/2/4 비교에서 4는 빠르지만 follow 영상 지연이 컸고, 1은 음성 처리 시간이 길었다. 영상 CPU 2 + Whisper 2를 선택하고 Small을 유지했다. 단기 결과는 소표본/워크스테이션 부하의 영향을 받으며 hard real-time 보장이 아니다. 최종 30분 수치는 별도로 확정한다.

기존 STT는 이미 Windows spawn 프로세스다. 별도 영상 프로세스가 필요한 정도의 발행/lock 병목은 유효한 단기 시험에서 확인되지 않아 추가하지 않았다. 모델/해상도 축소도 하지 않았다. 다양한 실제 사람/제스처의 정확도 일반화는 미검증이며, thread 변경만으로 정확도 보존을 일반화하지 않는다.

## 잘못된 계측과 재실행

최초 영상 모드 계측은 모의 세션 없이 직접 제어 소유자만 설정해 KeyError를 만들었다. 제품 결함으로 분류하지 않고, 추론 분기만 선택하도록 수정한 뒤 다시 측정했다. 최초 thread=2 후보도 upstream의 8개 재설정 때문에 유효한 2-thread 비교에서 제외했다. 원본은 보존한다.

첫 연속 실행은 별도 실패 자료다. 약 187초 후 카메라 보기 lease가 만료돼 꺼졌으므로 30분 통과로 계산하지 않았다. CPU가 포화되지 않은 상태에서도 제어 tick/lock이 길어져 계측 오버헤드를 재검토했다. 관제 인터프리터의 두 자원 sampler가 Windows 프로세스 트리·native thread·RSS를 반복 조회했고, 조회 한 번에 약 0.6초 이상 걸리는 표본이 있었다. 3차 resource tree 수치도 실행 시점의 브라우저 helper 포함 여부와 조회 오버헤드 영향을 받으므로 순수 모델 RAM/CPU와 동일시하지 않는다.

Windows 자원 조회를 **별도 계측용 spawn 프로세스**로 옮겼다. 운영 STT/영상/안전 구조를 분리한 변경이 아니다. 이 sampler는 관제/ESP32 권한이 없고 Python 앱과 Chrome/node helper의 자원을 구분한다. 45초 재사전 시험에서 카메라 off 표본 0, 제어 tick 작업 최대 17.59ms, 브라우저 observer 예외 0을 확인했다. 실제 화면 표시를 위해 브라우저 카메라 전원도 명시적으로 켰다. 새 실행은 카메라 연속 상태가 사라지면 실패하도록 한다. 자원 조회를 포함한 최초 실패 자료는 삭제하지 않았다.

## 실제 음성 및 장애 시험

사용자가 내장 마이크로 일부 문장을 시험했고 ‘잘된다’고 보고했다. 이후 실제 발화가 안내의 **1·2·5번**임을 명시적으로 확인했다. 원음은 저장하지 않았다.

|확인된 실제 발화|실제 Small 전사|판정|
|---|---|---|
|앞으로 10센티미터 이동해|앞으로 10cm 이동해|방향·숫자·단위 보존|
|뒤로 15센티미터 가|뒤로 15cm가|방향·숫자·단위 보존|
|정지하지 마|정지하지 마|부정 표현 보존|

한 화자 3문장이다. 거리/속도/잡음 조건은 미기재이며 복합 순서/일반 질문·명령 구분/다화자/잡음 일반화/실제 USB 분리는 미검증이다. 정답을 전사에서 역추정하지 않고 사용자 확인을 별도 보존했다. 기본 Small을 유지하고 숫자·방향·단위를 자동 보정하지 않았다.

정상 Chrome을 기존 브라우저에 연결할 때 `no_defaults=True`로 자동 focus emulation을 피했다. 실제 native visibility가 true로 바뀌는 것을 확인했다. 제품 voice.js와 실제 마이크/한국어 SpeechSynthesis를 사용하되 Agent 응답만 모의 입력인 컴포넌트 시험이다. 실제 로봇/ESTOP 상태를 해제하지 않았다.

|시험|확인 결과/경계|
|---|---|
|녹음 중 탭 숨김/복귀|native hidden=true, 실제 tracks ended, IDLE, 복귀 후 자동 녹음 없음|
|TTS 중 녹음 시작|실제 한국어 speech start 후 녹음 시작 시 interrupted/재생 중단|
|녹음 중 TTS 요청|제품 voice.js가 새 재생 요청을 억제|
|녹음 중 브라우저 권한 취소|실제 tracks ended, ERROR, 입력창 텍스트 유지|
|한국어 음성|Microsoft Heami 및 Google 한국어 목록 조회; 실제 한국어 speech start 확인. 사용자 청취 평가는 별도|
|USB 연결/제거|실물 시험 미실시. 제한된 환경의 CIM 조회도 거부됨. 모의 devicechange 회귀만 증거|
|worker 종료/timeout/늦은 STT 결과|실제 worker 시험과 기존 mocked 회귀를 구분해 최종 실행 결과에 기록 예정|

실제 주행·이동 승인은 발생하지 않았으며, 시험용 transport도 stop/heartbeat 이외의 패킷을 거부한다.

## 최종 30분 측정 및 회귀

카메라 준비 완료 후 **1800.265초(30.00분)** 실제 연속 부하를 완료했다. 전반 약 15분은 YOLO+MediaPipe, 후반 약 15분은 기존 MediaPipe-only 추론 분기를 사용했다. 실제 capture/inference, Small, UnifiedAgent 로컬 상태 질의, HTTP, 브라우저 표시/heartbeat, 모의 레이더, stationary RobotSession을 함께 실행했다. 외부 LLM 응답 품질/실물 제어 성능 시험은 아니다.

웹 초기 로딩 **100/100**, 주 Small STT **100/100**. 콘솔 error 0건, JS 예외 0건, 해당 로딩 네트워크 실패 0건. 이후에도 Small 요청을 약 10초 대기 간격으로 반복했다. 카메라 off 표본 0, 제어/서버 예외 0, 실행 전후 핵심 SHA 동일. 원본 오류 목록은 `[]`이며 기대한 BUSY/worker 오류/timeout 주입은 별도 fault 결과에 보존했다.

### 단기 CPU 비교 및 최적화 전후

|설정|follow 영상 나이 ms P50/P95/P99/최대|follow STT 초 P50/P95/P99/최대|follow Python CPU % P50/P95/P99/최대|
|---|---|---|---|
|기존 YOLO 8 / Whisper 2|137.592 / 396.802 / 457.204 / 480.273|2.721 / 5.785 / 6.792 / 7.044|72.617 / 80.486 / 80.589 / 80.614|
|YOLO 2 / Whisper 1|145.483 / 359.036 / 462.347 / 519.901|3.707 / 7.185 / 7.856 / 8.023|25.391 / 26.836 / 27.477 / 27.637|
|YOLO 2 / Whisper 2 후보|157.816 / 289.428 / 333.957 / 375.651|2.429 / 4.943 / 5.971 / 6.228|33.515 / 34.825 / 35.165 / 35.249|
|YOLO 2 / Whisper 4|167.555 / 428.969 / 522.319 / 639.507|1.744 / 4.802 / 6.674 / 7.142|48.065 / 51.850 / 54.791 / 55.526|
|최종 운영 코드 YOLO 2 / Whisper 2|158.042 / 289.298 / 324.474 / 542.150|2.400 / 4.901 / 5.931 / 6.189|33.814 / 34.605 / 34.664 / 34.678|

각 단기 비교는 약 45초(모드당 절반)로 처리 문장 수가 다르고 P99의 표본도 작다. 운영 코드 수정 후 P99는 개선됐지만 **단기 영상 나이 최대값은 약 480ms → 542ms로 악화**했다. 이 값도 숨기지 않는다. 이후 30분 시험은 자원 sampler를 별도로 분리했으므로 3차/단기 시험과 모든 조건이 같은 인과 비교는 아니다. 후반 MediaPipe-only 구간은 YOLO가 이미 초기화·캐시된 뒤의 모드 전환이며, 단독 cold-start 성능/메모리 절약 증거가 아니다.

|구간 지표|P50 / P95 / P99 / 최대|
|---|---|
|제어 loop 간격 ms|57.064 / 66.641 / 75.605 / 154.022|
|제어 tick 작업 ms|0.399 / 0.938 / 1.825 / 72.359|
|engine.control_lock 대기 ms|0.002 / 0.013 / 0.037 / 72.892|
|HTTP probe heartbeat RTT ms|3.397 / 20.305 / 36.748 / 178.239|
|HTTP probe heartbeat 간격 ms|99.382 / 117.810 / 130.821 / 2302.436|
|실제 브라우저 heartbeat RTT ms|5.200 / 19.500 / 37.426 / 729.300|
|실제 브라우저 heartbeat 시도 간격 ms|99.600 / 110.300 / 114.500 / 801.200|
|서버 heartbeat 요청 도착 간격 ms|49.688 / 65.055 / 78.341 / 355.598|
|운영자 연결 실제 갱신 간격 ms|49.673 / 65.539 / 81.560 / 2248.378|
|모의 transport 송신 간격 ms|193.142 / 410.256 / 424.108 / 459.641|
|모의 transport 수신 간격 ms|113.145 / 128.744 / 132.832 / 160.393|
|새 STOP barrier부터 모의 STOPPED 확인 ms|111.657 / 111.906 / 111.929 / 111.934|
|실제 HTTP ESTOP 응답 ms|12.875 / 17.153 / 17.533 / 17.628|
|별도 stationary heartbeat 간격 ms|113.015 / 125.571 / 130.631 / 132.422|
|브라우저 표시 FPS|6.086 / 6.361 / 6.414 / 7.559|
|브라우저 이미지 표시 간격 ms|164.300 / 186.900 / 194.955 / 2146.600|

운영자 갱신 간격의 최대값에는 **의도한 2.2초 heartbeat 상실 주입**이 포함된다. HTTP probe의 명시적 test_injected 표본만 정상 RTT에서 제외했으며 원본은 남겼다. 정상/주입 구간을 혼동하지 않는다. 연속 transport 패킷 종류 집계는 `{'stop': 8947}`다. 레이더/ESTOP 차단 중 heartbeat/모터 출력이 억제되는 기존 정책을 유지했다. 별도 heartbeat 측정은 기존 fresh CLEAR + 새 STOP 확인의 rearm 경로를 사용한 stationary 메모리 시험이며 motion arm은 하지 않았다.

**실시간 조건 미달:** 실제 브라우저 heartbeat timeout **6건/17875회**가 있었다(약 703~729ms). 전후 서버는 다른 control 요청을 200으로 처리했고 해당 구간 handler 최대는 약 11.7~23.1ms였다. 지속 브라우저 요청 ID/네트워크 trace를 수집하지 않아 전송 대기·연결·브라우저 처리 중 정확한 원인은 미확정이다. timeout을 늘리거나 성공으로 바꾸지 않았다([대조 원본](voice_phase4/artifacts/browser-timeout-analysis.json)). 브라우저의 정상 heartbeat 최대 간격 약 801ms는 RobotSession의 250ms 운영자 UI lease보다 길다. 연속 시험에는 별도 100ms HTTP probe도 있어 정상 구간의 서버 연결 갱신을 보조했다. 단일 실제 운영자 탭에서 모든 시간 조건이 유지된다고 일반화할 수 없으며, 전체 상실 시험은 두 heartbeat 소스를 모두 차단해 별도로 수행했다.

### YOLO + MediaPipe 구간

|지표|P50 / P95 / P99 / 최대|
|---|---|
|캡처 version 증가 FPS|29.843 / 30.870 / 31.659 / 32.594|
|추론 FPS(발행 간격 역수)|16.580 / 21.754 / 22.986 / 24.812|
|영상 소비 나이 ms|145.542 / 230.559 / 393.846 / 1574.143|
|발행 후 첫 제어 소비 ms|27.749 / 55.053 / 62.581 / 104.830|
|카메라 read 소요 ms|32.012 / 48.900 / 64.769 / 95.741|
|최신 capture mailbox 대기 추정 ms|17.087 / 36.807 / 50.717 / 90.288|
|capture→추론 시작 ms|50.439 / 77.237 / 91.073 / 123.797|
|YOLO ms|47.820 / 72.092 / 138.540 / 1062.865|
|MediaPipe ms|11.417 / 15.077 / 21.397 / 150.807|
|추론→발행 지연 ms|0.025 / 0.035 / 0.048 / 0.816|
|Small HTTP 처리 초|2.555 / 3.179 / 3.679 / 9.641|
|Python 앱 CPU % (전체 논리 CPU 대비)|19.718 / 34.594 / 35.058 / 35.576|
|Chrome/node helper CPU %|2.880 / 4.688 / 18.079 / 21.568|
|Python 앱 RSS MiB|528.664 / 783.959 / 1018.818 / 1137.828|
|외부 자원 조회 소요 ms|609.475 / 918.993 / 1940.514 / 3345.573|

추론 평균 throughput **15.531 FPS**, 결과 13980개. 소비 15388개 중 신선 15134개(98.35%). 350ms 초과/실패 소비에서 nonzero safe 출력 **0개**. 연속 시험은 무구동/정지 상태이므로 주행 중 물리적 정지를 증명하지 않는다. 활성 제어의 stale/운영자 만료 차단은 기존 모의 회귀와 구분한다.

### MediaPipe-only 구간

|지표|P50 / P95 / P99 / 최대|
|---|---|
|캡처 version 증가 FPS|29.791 / 32.241 / 32.762 / 32.891|
|추론 FPS(발행 간격 역수)|28.664 / 80.279 / 101.440 / 114.516|
|영상 소비 나이 ms|72.592 / 116.448 / 164.168 / 605.189|
|발행 후 첫 제어 소비 ms|21.464 / 50.671 / 58.902 / 95.266|
|카메라 read 소요 ms|31.492 / 49.183 / 93.232 / 281.430|
|최신 capture mailbox 대기 추정 ms|8.181 / 14.511 / 16.778 / 43.023|
|capture→추론 시작 ms|39.191 / 61.592 / 95.510 / 283.890|
|YOLO ms|미측정 / 미측정 / 미측정 / 미측정|
|MediaPipe ms|11.275 / 16.276 / 25.693 / 173.692|
|추론→발행 지연 ms|0.023 / 0.036 / 0.051 / 0.724|
|Small HTTP 처리 초|2.316 / 2.665 / 3.990 / 4.526|
|Python 앱 CPU % (전체 논리 CPU 대비)|4.353 / 19.586 / 21.611 / 23.047|
|Chrome/node helper CPU %|2.855 / 4.217 / 4.837 / 5.756|
|Python 앱 RSS MiB|399.211 / 503.028 / 544.537 / 588.180|
|외부 자원 조회 소요 ms|462.061 / 688.273 / 956.750 / 2561.983|

추론 평균 throughput **19.487 FPS**, 결과 17579개. 소비 15642개 중 신선 15619개(99.85%). 350ms 초과/실패 소비에서 nonzero safe 출력 **0개**. 연속 시험은 무구동/정지 상태이므로 주행 중 물리적 정지를 증명하지 않는다. 활성 제어의 stale/운영자 만료 차단은 기존 모의 회귀와 구분한다.

모든 CPU 코어별 분포/프로세스별 원본은 resources.jsonl에 있다. sampler 프로세스는 앱 CPU/RSS에서 제외하고, Chrome/node는 별도 집계했다. 3차 tree 수치 및 이전 단기 비교의 helper 포함 조건과 다른 점을 명시한다. 대기열 지연은 capture→추론 시작에 read 시간을 포함하므로 순수 mailbox 대기와 동일시하지 않는다. 실제 드라이버 내부 지연은 미검증이다. 원격 LLM 및 문서 임베딩의 동시 중부하도 이번 로컬 상태 질의 시험으로 검증하지 않았다.

### 안전 및 장애 결과

worker 실제 장애 시험 `PASS`. 운영자 상실 주입 결과 `{'before_until': 529218.2619654, 'operator_ready': False, 'operator_until_cleared': True, 'estop_latched': True, 'active': False, 'armed': False, 'reason': 'EMERGENCY_STOP'}`. 기존 만료 조건으로 연결 갱신이 끊기고 ESTOP/비활성/비무장이 확인됐다. 새 STOP 확인 시험 3회는 실제 STT busy 중 실제 HTTP ESTOP→기존 RobotSession의 새 STOP seq→신뢰된 모의 STOPPED telemetry를 확인했다. 물리 정지 시간/거리 증거는 아니다. 늦은 전사 폐기·장치 제거 후 입력 보존은 기존 모의 browser/worker 회귀와 native component 결과를 구분했다.

최종 전체 pytest: **1 failed, 471 passed, 1 skipped, 1 warning, 505 subtests passed in 185.04s (0:03:05)**. 기존 secrets.h 실패 1개를 숨기거나 무력화하지 않았다. 새 CPU budget 회귀와 표시 FPS 단위 회귀가 추가됐고 기존 최신 capture 시험의 timestamp 순서 검증도 통과했다. pip check 및 소스 SHA/안전·펌웨어 diff 검사는 별도 원본에 보존한다.

### 판정

**기능 회귀·모의 안전 차단에서 신규 실패는 없었으나, 브라우저 heartbeat 6회 timeout과 follow 영상 나이 P99 350ms 초과로 실시간 조건의 완전 충족은 미달이다. 소프트웨어 실사용 완전 승인과 실물 주행 승인을 모두 보류한다.** 관측한 P99/최대는 해당 PC/부하 조건의 표본이며 Windows hard real-time 보장이나 물리 STOP 증명이 아니다. 실제 USB 제거, 다화자·잡음/속도/거리, 일반 질문·복합/부정 명령의 넓은 평가, 실물 radar/STOP/ESP32 watchdog/물리 정지 검증이 남았다. 모델/영상 크기를 줄이거나 timeout을 늘리지 않았고, 자동 음성 실행·모터 구동·GitHub push를 하지 않았다.

원본은 [artifact-index.json](voice_phase4/artifacts/artifact-index.json)에 SHA와 함께 보존한다. [재현 및 남은 실제 시험 절차](voice_phase4/README.md), [실행 계획/범위](voice_phase4/PLAN.md)를 참고한다. 합성 100건과 사용자 확인 3건은 각각 recognition-100.json / human-results.json으로 구분한다.

## 변경 범위

- `python_controller/vision/person_detector.py`: CPU 연산 budget 2와 device 객체로 upstream 재설정 방지.
- `python_controller/dashboard_runtime.py`: 영상 단계/소비 monotonic 시각 추가. 기존 timestamp·제어 판단·유효시간 불변.
- `tests/test_realtime_measurements.py`: 초 단위 monotonic 간격의 FPS 변환과 긴 표시 공백 보존 회귀.
- `tests/test_vision_cpu_budget.py`: 라이브러리의 CPU 재설정을 실제 호출하는 회귀 1개.
- `tests/test_dashboard_runtime.py`: 기존 최신 capture 재선택 시험에 시간 순서/원본 timestamp 확인 추가.
- `docs/verification/voice_phase4/`, 본 보고서: 계측/원본/비교/실제 음성/모의 통신 및 재현 절차.

기존 web/app.js, web/voice.js, voice, 제어권/안전 정책/UDP/펌웨어/default.json의 내용은 4차 시작 SHA와 같게 유지한다. GitHub push와 실제 ESP32/모터 구동은 수행하지 않는다.
