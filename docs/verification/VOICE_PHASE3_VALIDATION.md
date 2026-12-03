# D.I.G. 음성인식 3차 안정화 검증 — 2026-12-02

최신 4차 실시간 처리 측정과 일부 미달 판정은 [VOICE_PHASE4_VALIDATION.md](VOICE_PHASE4_VALIDATION.md)에 있다. 아래는 당시 기록으로 보존한다.

상태: **실측 및 회귀 완료, 실제 로봇 승인 보류**. 실물 로봇 사용 승인은 보류한다. 하네스 및 서브에이전트를 사용하지 않고 기존 작업을 보존해 직접 검증했다.

## 기존 자료와 기준선

`VOICE_INTEGRATION.md`, `VOICE_VALIDATION.md`, `voice_phase2/README.md`, `voice/CHANGED_FILES.md`와 실제 변경 소스를 확인했다. 기존 작업 트리에 음성 구현과 Phase 2 자료가 있었다. 이를 재작성하거나 정리하지 않았다. 기준 HEAD는 `59ae567`, branch는 `codex/grounded-rag-v3`다.

수정 전 전체 회귀: **462 passed, 1 failed, 1 skipped, 505 subtests, 120.15초**. 실패는 기존 firmware provenance 검사의 로컬 `secrets.h` 존재 검사다. 로컬 파일은 ignore/untracked 상태이며 컴파일용 설정을 요구하는 펌웨어와 배포 검사 조건이 충돌한다. 내용은 열지 않았고 생성·삭제·이동·검사 완화하지 않았다. 최종 회귀도 같은 실패를 별도로 보고한다.

## app.js 초기 로딩 실패 원인

재현: 기본 backlog 5인 서버에서 실제 카메라/추론/제어 loop를 켠 새 브라우저 로딩 **10회 중 2회 app.js가 `net::ERR_CONNECTION_REFUSED`**로 실패했다. 브라우저 JavaScript 예외/stack은 없었고 app.js HTTP 상태 자체가 없었다. 동일 시점 서버 thread/listen 소켓은 살아 있었으며 수동 app.js GET은 HTTP 200으로 약 2.6~3.0 ms에 응답했다. 따라서 JS 구문/실행 예외나 STT API timeout과 구분되는 연결 수락 대기열 문제다. 원본 CDP 네트워크 이벤트/initiator와 실패 시 서버 상태를 보관한다.

Python 3.13의 기본 요청 대기열은 5이며 가득 차면 연결이 거부될 수 있다([Python socketserver 문서](https://docs.python.org/3.13/library/socketserver.html)). Windows는 이미 listen 중인 소켓의 두 번째 `listen(backlog)` 호출이 성공해도 기존 backlog를 변경하지 않는다([Microsoft Winsock listen 문서](https://learn.microsoft.com/en-us/windows/win32/api/winsock2/nf-winsock2-listen)). Phase 2의 **서버 생성 후 `listen(64)` 비교는 Windows에서 유효한 변경 시험이 아니었다**. 당시 원인 미확정 기록은 이 근거로 정정한다.

수정: 공유 서버 class의 `request_queue_size=64`; standalone 서버는 `bind_and_activate=False`로 생성하고 64를 설정한 **뒤 최초 bind/activate**한다. HTTP/음성 timeout, 오류 표시, 안전 lock을 변경하지 않았다. 같은 계측의 수정 후 pilot **20/20 초기화, 네트워크 실패 0**. 실제 공유 서버에서 HTTP loop 시작 전 8개 연결을 쌓는 회귀 시험은 수정 전 3개 연결 timeout으로 실패했고 수정 후 통과했다.

이 수정은 제한된 연결 폭주에 대한 수락 용량을 늘린 것이다. 무제한 동접이나 장시간 지연 제거를 보장하지 않는다.

## STT worker 구조 및 장애 복구

기존 구현은 이미 Windows `spawn` multiprocessing 프로세스였다. 제어권 없는 실제 `VoiceService`/`Transcriber` 구조를 유지했다. 한 프로세스/동시 1건/대기 0건(BUSY 429), shared memory 5 MiB, 추론 CPU thread 2, 작업 제한 30초, 요청 UUID 확인, timeout/종료 시 terminate+join, 서버 close 시 자원 회수를 유지했다. **선택 중인 모델 하나만** 메모리에 유지하며 같은 모델 반복 요청에서는 재로딩하지 않는다. Base/Small을 전환하면 이전 모델을 버리고 새 모델을 로딩한다. 장애 복구 시에도 새 worker에서 다시 로딩한다. 최초 실제 로딩은 Base 0.936초, Small 2.023초였다.

확인한 결함: 유휴 worker를 외부 종료하면 죽은 process/pipe가 남아 다음 첫 요청이 실패했고 그 다음 요청에서야 복구됐다. `_start()`가 죽은 worker를 먼저 정리하도록 수정했다. `status()`에 `worker.pid/alive/state`를 추가해 준비 파일 상태와 실제 프로세스 상태를 구분했다. 진행 중인 요청은 자동 재실행하지 않고 오류로 종료하며 이후 명시적 새 요청에서 복구한다. worker에는 engine/Agent/ESP32 참조나 실행 승인 권한이 없다.

실제 worker 강제 종료 시험: 유휴 종료 상태 `dead` → 첫 새 요청 200(7.19초); 진행 중 종료 503(0.11초), 동시 요청 429(3.75 ms); 이후 상태/Agent/ESTOP 200(3.55/3.13/2.50 ms), 새 추론 200(6.91초). **시험 객체에만** deadline 0.2초를 주입해 504(0.287초), 기존 30초로 복원 후 새 요청 200(8.38초). 기본 timeout은 변경하지 않았다. 전용 회귀 시험 3개를 추가했고 실제 종료 증거와 모의 worker unit test를 분리했다.

## Base/Small 비교

실제 로컬 Whisper + 기존 Heami 합성 한국어 14문장 순환, 각 모델 50회, 총 100회 HTTP 추론이다. 반복 표본이며 서로 다른 100문장/화자가 아니다. Base 다음 Small 순서라 온도/카메라 warmup/Windows working set 영향이 섞인다. 실제 화자 녹음은 **0건, 미검증**이다.

|항목|Base|Small|
|---|---:|---:|
|실제 추론 성공|50/50|50/50|
|HTTP 처리 P50 / P95 / 최대, 초|1.459 / 1.650 / 4.969|2.856 / 2.993 / 5.073|
|문장 오류율(공백/기호/cm 표기 동등)|32%(16/50)|28%(14/50)|
|문장별 CER 평균(같은 동등 기준)|9.93%|2.92%|
|방향 목록 순서 정확|20/20|20/20|
|거리 숫자 정확|24/24|24/24|
|거리 단위 정확|24/24|24/24|
|복합 명령 순서 정확|4/4|4/4|
|부정 표현 명시 단어 보존|0/3|3/3|

기본값 **Small 유지**: 이 제한된 데이터에서는 약 1.4초 추가 지연에 문자 및 부정 표현 보존 이점이 있었다. Base는 지연 우선 수동 선택지로 유지한다. 수치/방향은 자동 보정하지 않는다. Phase 2 잡음 조건의 단위 오인식 위험도 여전히 남아 있으므로 어떤 모델도 음성만으로 이동 승인하지 않는다.

실제 화자 CSV 템플릿/평가 도구를 추가했다. 미녹음 14문장을 실행해 Base/Small 모두 14개 `UNVERIFIED`로 남는 것을 확인했다. 도구 점수는 명시 라벨에 대한 literal 평가이며 한국어 수사/의역은 수동 검토가 필요하다.

## 마이크 및 브라우저 장애

실제 장치 목록은 내장 SoundWire Microphone Array 하나이며 default/communications는 별도 물리 마이크가 아니다. USB 마이크는 확인되지 않았다.

|시험|구분과 결과|
|---|---|
|실제 녹음 중 브라우저 마이크 권한 취소|native CDP 권한 denied, 실제 track ended, UI ERROR 확인|
|새로고침/여러 탭/ESTOP 중 녹음 해제|실제 브라우저에서 app 재초기화, 2탭 상태 조회, ESTOP 후 track ended/IDLE 확인; 다중 운영자 실물 정책은 미검증|
|탭 숨김/최소화/복귀|자동화에서 document.hidden=false가 유지되어 유효한 native 전환 시험 아님. 초기 복합 시험의 browser-fault 단계 assertion 실패를 원본에 보존. 모의 lifecycle 회귀만 통과, 실제 시험은 미검증|
|TTS 중 마이크|Heami 목록 확인. 실제 시험 서버는 ESTOP latched라 app의 기존 TTS 취소가 작동해 speech start를 얻지 못함. 재생 중 마이크 전환은 미검증이며 단순 speaking=false를 통과로 계산하지 않음|
|USB 연결/분리, 녹음 중 USB 분리|실물 없음, unit mock만 검증|
|무음/주변 소음/STT 실패/늦은 결과|기존 모의 회귀와 Phase 2 실제 합성 음원 증거 유지. 이번 실생활 환경 일반화는 미검증|

사용자는 현재 참여가 어렵다고 답했다. 남은 실제 시험은 [재현/참여 절차](voice_phase3/README.md)에 분리했다. 시험 편의를 위해 ESTOP/레이더 조건을 해제하지 않았다.

## 최종 연속 부하 및 회귀

카메라 준비 후 실제 연속 실행 **1800.341초(30.01분)**. 첫 100건은 연속 추론, 이후 Small 요청을 약 10초 대기 간격으로 반복했다. 실제 카메라/영상 추론, 100ms 목표 HTTP heartbeat, 모의 레이더, 로컬 Agent 상태 질문/ESTOP을 함께 실행했다. 외부 LLM·실물 ESP32·모터는 사용하지 않았다. 5개 핵심 소스는 실행 전후 동일 SHA 검사 통과, 종료 후 robot client 없음/실행 false 및 자원 정리 완료를 기록했다.

|초기 로딩 비교|초기화|네트워크 실패|전체 로딩 P50 / P95 / 최대, 초|
|---|---:|---:|---|
|수정 전 backlog 5, 카메라 부하|8/10|44|0.214 / 3.501 / 3.737|
|최초 listen 전 64, pilot|20/20|0|0.252 / 0.625 / 0.782|
|수정 후 복합 부하 100회|100/100|0|0.236 / 0.685 / 1.128|

추가로 같은 연속 부하 서버에 새 브라우저 로딩 **100회**를 실시해 콘솔 error/pageerror/네트워크 실패 모두 0건, 초기화 100/100을 확인했다. 주 100회에는 pageerror stack 및 CDP 네트워크를, 추가 100회에는 콘솔 오류도 수집했다. JS 코드 오류를 숨기거나 재시도로 성공 수를 채우지 않았다. 브라우저 app.js 헤더 지연과 서버 handler 시간은 다른 관측값이다.

|실측 항목|P50 / P95 / 최대|
|---|---|
|브라우저 app.js 응답 헤더, ms|131.469 / 178.646 / 606.158|
|서버 app.js handler, ms|3.403 / 39.932 / 358.283|
|서버 style.css handler, ms|2.653 / 30.517 / 361.319|
|서버 상태 API handler, ms|1.383 / 6.371 / 229.996|
|서버 control API handler, ms|0.885 / 8.411 / 570.108|
|Python CPU, 전체 논리 CPU 대비 %|64.686 / 78.265 / 82.608|
|Python 부모+자식 RSS, MiB|504.695 / 949.217 / 1754.039|
|카메라 캡처 version 증가율, FPS|29.821 / 31.369 / 33.158|
|영상 추론 결과 version 증가율, FPS|14.072 / 18.998 / 21.695|
|새 추론 결과를 제어 loop가 관측한 간격, ms|56.563 / 173.739 / 1891.112|
|제어 loop 주기, ms|55.538 / 74.981 / 406.901|
|제어 tick 자체 작업, ms|0.210 / 0.289 / 5.470|
|engine.control_lock 획득 대기, ms|0.003 / 0.014 / 176.648|
|영상 frame age, ms|156.935 / 414.628 / 2395.232|
|HTTP heartbeat probe 도착 간격, ms|99.110 / 166.024 / 1344.403|
|서버 heartbeat action 간격, ms|97.753 / 160.149 / 855.817|
|HTTP heartbeat 왕복, ms|3.105 / 47.642 / 1343.950|
|활성 HTTP handler thread 수|0.000 / 1.000 / 7.000|
|Python thread 수|12.000 / 14.000 / 22.000|
|Python 트리 native thread 수|460.000 / 793.000 / 865.000|

준비 완료 후 제어 tick 30922개 중 영상 유효 28798개(**93.13%**). 유효시간 설정 350ms는 유지했다. 평균 캡처 약 30FPS만으로 안정성을 판단하지 않았다. 영상 추론의 긴 갱신 공백/만료와 제어·heartbeat tail latency는 남은 문제다. 운영자 lease는 1.5초이며 probe는 브라우저 heartbeat/ESP32 heartbeat의 대체 증명이 아니다. 프로세스 CPU/RSS에는 Chrome을 포함하지 않고 Windows working set 변동이 있어 모델 메모리의 순수 비교값으로 해석하지 않는다. sample/tick/frame 시계 원본을 보존했다.

|주 100건 구간 자원|Base|Small|
|---|---|---|
|CPU % P50/P95/최대|61.937 / 78.388 / 80.797|76.377 / 81.129 / 82.608|
|RSS MiB P50/P95/최대|1606.969 / 1722.153 / 1754.039|890.660 / 974.823 / 1040.078|
|실제 추론 FPS P50/P95/최대|3.313 / 13.367 / 14.092|12.425 / 14.296 / 14.962|
|제어 주기 ms P50/P95/최대|56.970 / 100.165 / 350.624|55.475 / 73.428 / 209.546|

모델별 자원은 해당 모델 요청 시간창에 겹치는 표본이다. Base가 먼저 실행돼 영상 warmup과 겹치므로 FPS 차이를 모델 효과로 단정하지 않는다. 요청마다 CPU/RAM을 정밀 격리한 다화자 교차 시험은 남아 있다.

추가 soak STT 상태 집계 `{'200': 117, '429': 1}`, 주기 ESTOP `{'200': 56}`, Agent `{'200': 56}`, heartbeat `{'200': 18123}`. 서버 예외 0건, 제어 loop 예외 0건. STT busy를 직접 확인한 별도 3회 시험에서 상태/ESTOP/Agent 모두 200, ESTOP 2.33~8.08ms였다([원본](voice_phase3/artifacts/concurrent-http.json)).

전체 실행기의 오류 목록은 **2건**으로 그대로 보존했다. 1건은 native 숨김이 발생하지 않은 자동화 절차의 assertion 실패이며 worker 장애 시험은 그 전에 완료됐다. 나머지 1건은 별도 동시성 probe와 겹쳐 soak 요청이 받은 BUSY 429(5.93ms)로, 동시 1건 제한에 따른 거부다. 주 100건은 모두 200이며 그 외 실패를 성공 처리하지 않았다. 후속 native 권한 취소/새로고침/ESTOP 시험은 별도 기록했다. 시험 도구는 숨김 전환 미발생을 UNVERIFIED로 표시하도록 보완했지만 최초 실패 원본은 삭제하지 않았다. MediaPipe 자체 Clearcut 업로드 경고는 stderr 원본에 남겼으며 앱 JS/HTTP 실패와 구분한다.

연속 부하 종료 후 별도 카메라 OFF/ON + 실제 Small 추론 **5회**에서 전부 HTTP 200 및 추론 version 증가를 확인했다([원본](voice_phase3/artifacts/camera-repeat.json)).

최종 전체 pytest: **1 failed, 469 passed, 1 skipped, 1 warning, 505 subtests passed in 131.37s (0:02:11)**. 수정 전 대비 추가 7개 회귀(유휴/활성 worker 3, 실서버 backlog 1, 평가 점수 3)가 반영됐다. 기존 secrets.h 실패는 유지했고 무력화하지 않았다. pip check: `No broken requirements found.` 핵심/안전 파일 해시 확인 및 git diff --check 통과.

## 판정과 산출물

**음성 전사 → 입력창 확인 → 사람이 전송하는 비구동 관제 검증은 진행 가능**하다. **실제 로봇 주행 승인은 보류**한다. 초기 연결 거부와 유휴 worker 첫 요청 복구는 수정됐지만 복합 부하의 순간 지연, 실화자/잡음·USB·실제 탭 lifecycle·TTS 충돌, 실물 STOP/watchdog/레이더 검증이 남아 있다. 호출어·자동 전송·연속 대화·모터 자동 구동은 추가하지 않았다. 안전 정책·UDP·펌웨어 변경, GitHub push는 없다.

- [원본 압축/JSON/회귀 로그 해시 목록](voice_phase3/artifacts/artifact-index.json)
- [최종 측정 집계](voice_phase3/artifacts/measurements.json), [실제 100건 전사/정답/모델 비교](voice_phase3/artifacts/evaluation-100.json)
- [worker 실제 장애 원본](voice_phase3/artifacts/final-faults.json), [native 브라우저 후속 확인](voice_phase3/artifacts/native-browser.json)
- [수정 파일 목록](voice_phase3/CHANGED_FILES.md), [시험 재현 및 남은 사용자/실물 절차](voice_phase3/README.md)
