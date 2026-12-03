# D.I.G. Voice Validation — 2026-12-02

최신 4차 실시간 처리 측정과 일부 미달 판정은 [VOICE_PHASE4_VALIDATION.md](VOICE_PHASE4_VALIDATION.md)에 있다. 아래는 당시 기록으로 보존한다.

최신 3차 안정화 결과는 [VOICE_PHASE3_VALIDATION.md](VOICE_PHASE3_VALIDATION.md)에 있다. 아래 Phase 1/2 기록은 당시 증거로 보존한다.

최신 결과는 아래 [Phase 2 실사용 검증](#phase-2--실사용-검증)에 있다. 앞부분의 미설치·미검증 표시는 1차 구현 완료 시점의 기록이며, 2차 결과로 덮어 쓰지 않고 보존한다.

## Scope and safety

Windows PC 마이크 STT와 브라우저 한국어 TTS의 구현 검증이다. STT API는 전사만 반환하고 Agent/엔진을 호출하지 않는다. 기존 제어 lock, ControlLease, STOP/레이더/승인/버전/watchdog 및 UDP/펌웨어는 변경하지 않았다. 실제 ESP32·모터를 연결/구동하지 않았다. 원격 push도 수행하지 않았다.

## Baseline

시작 branch `codex/grounded-rag-v3`, HEAD `59ae567`, clean. Windows Python 3.13.14, pytest 9.1.1; 기존 venv에는 faster_whisper/av가 없었다.

독립 baseline 명령: `python -m pytest -q` (`QT_QPA_PLATFORM=offscreen`, `DIG_KNOWLEDGE_CLOUD=0`). **407 passed, 2 failed, 2 skipped, 505 subtests passed**, 148.10s, exit 1. 원본 evidence: `.tmp/voice-baseline/pytest.log`, `pytest.xml`.

- 기존 firmware provenance 검사: ignored local `secrets.h` 존재로 실패. 파일 내용을 읽거나 삭제하지 않았다.
- 기존 RAG calibration provenance 검사: inherited Git config 환경이 잘못되어 실패. `GIT_CONFIG_COUNT=0`를 해당 subprocess 환경에만 적용해 재검사하면 **1 passed**, 5.12s. 사용자 Git 설정을 변경하지 않았다.

## Backend implementation checks

격리 worktree `.tmp/voice-backend`, branch `codex/voice-backend`, 기존 `.venv/Scripts/python.exe` 사용.

| 실제 실행 | 결과 | 범위/제한 |
| --- | --- | --- |
| 최초 `pytest -q tests/test_voice.py` | 14 failed, exit 1 | voice package 미구현 RED 확인 |
| 최초 `pytest -q tests/test_voice_api.py` | 26 failed, exit 1 | 음성 API 404 등 미구현 RED. loopback는 sandbox WinError10013도 관찰 |
| `pytest -q tests/test_voice.py tests/test_voice_api.py tests/test_web_dashboard.py tests/test_web_control_runtime.py` | 71 passed +14 subtests, 8.42s, exit 0 | 당시 unit/API+기존 웹 회귀. loopback/fake 사용 |
| 이후 `pytest -q tests/test_voice.py tests/test_voice_api.py -k 'not heartbeat_and_estop and not server_close'` | 44 passed, 2 deselected, 8.40s, exit 0 | installer/preflight/예외 JSON 테스트 추가 후. loopback 2개는 이 명령에서 제외 |
| 최종 `pytest -q tests/test_voice.py tests/test_voice_api.py tests/test_web_dashboard.py tests/test_web_control_runtime.py` | **74 passed +14 subtests, 8.57s, exit 0** | 최종 backend slice. [실행 로그](voice/backend-tests.log) |
| `python scripts/install_voice_models.py --check` | installed=false, ready=false, exit 1 | 의존성/모델 미설치가 정상 표시되고 다운로드 없음 |

첫 combined 회귀 중 기존 테스트의 `ThreadingHTTPServer` mock과 새 subclass factory가 맞지 않아 실행을 중단한 적이 있다. 독립 웹 factory를 기존대로 유지하고 finally에서 음성을 정리하도록 수정한 뒤 위 combined run을 통과했다. 공유 Qt 서버는 lifecycle subclass의 server_close로 정리한다.

## Integration RAG regression and source-preserving fix

통합 검사에서 기존 대화/RAG 회귀가 발견됐다. 기존 `PROGRAM_KNOWLEDGE`의 README 근거 8개는 발췌뿐 아니라 파일 전체 해시에 연결된다. 선택 사항인 README의 음성 안내 2행 추가가 해시를 바꾸어, 발췌 내용이 같아도 원문 검증이 거부되고 프로그램 설명이 structured/template에서 partial로 바뀌었다. Agent/RAG 코드와 승인된 catalog 해시를 수정하거나 검증을 완화하지 않고 **추가했던 README 안내만 원복**했다. 음성 설치 문서는 별도 `docs/VOICE_INTEGRATION.md`에 유지한다.

수정 전 독립 worktree 재현 명령:

```powershell
python -m pytest -q tests/test_conversational_recovery.py tests/test_unified_agent.py -k 'test_all_overview_scopes_work_in_actual_graph_without_model or test_program_and_qt_questions_use_sources_without_control_calls or test_program_explanation_waits_for_document_worker_and_cites_source'
```

실제 결과: **8 failed (6 subtest failures + 2 Agent failures), 1 passed, 56 deselected**, 23.04s, exit 1. [RED 로그](voice/readme-rag-red.log).

README는 `git show 59ae567:README.md`의 stdout bytes를 그대로 write_bytes하여 복원했다. 복원본은 **25,102 bytes**, SHA-256 **`13f55ce2b5c94d059b2dc17b2734128831ae7efd641a60531789b084eea09afd`**이며 Git 원본과 바이트 단위 일치를 확인했다. 원복 전 SHA-256은 `11e5aa352f6cf817375dc826c87811123760f9b57de6e48ae5195d16c8a3d950`였다.

수정 후 전체 `tests/test_conversational_recovery.py`와 실패했던 두 `AgentIntegrationTests`를 재실행한 결과: **10 passed, 6 subtests passed**, 26.49s, exit 0. [GREEN 로그](voice/readme-rag-green.log). `QT_QPA_PLATFORM=offscreen`, `DIG_KNOWLEDGE_CLOUD=0`, `GIT_CONFIG_COUNT=0`를 해당 실행 환경에만 사용했다. 이 수정만으로 통합 전체 회귀 통과를 주장하지 않으며 최종 전체 검사는 독립 tester의 후속 결과로 남긴다.

가짜 model/transcriber/worker를 사용해 로딩 1회, ko/options, silence/손상/길이/크기/빈 결과/350자 초과/모델 부재/모델 오류/교체, busy, timeout 후 실제 프로세스 종료와 재시작, 읽지 않는 worker에 5MiB 입력해도 bounded timeout, active shutdown, 디코딩 sample 상한, playlist 거부를 검사했다. HTTP 검사는 Host/Origin 중복·불일치, MIME/실제 컨테이너, body framing, slow/short upload, filename/path 차단, JSON 오류와 기존 4096 제한, STT 동안 별도 heartbeat·estop HTTP 처리 및 control 호출 없음이다.

## Review finding: safety-first standalone shutdown

리뷰에서 `run_web_dashboard`의 finally가 `web.voice.close()`를 ESTOP/엔진 종료보다 먼저 호출하는 문제를 발견했다. 음성 정리는 프로세스 join이나 lifecycle lock을 기다릴 수 있고 예외를 낼 수 있어 안전 정지를 지연/누락할 수 있었다. 수정 전 가짜 엔진과 서버로 이 문제를 재현했다. 대기 중인 음성 정리보다 ESTOP·엔진 종료가 먼저 관찰되는지, ESTOP/engine/camera/Agent/voice 각 단계의 예외가 후속 정리를 누락하지 않는지 검사했다.

- RED: `pytest -q tests/test_voice_api.py -k shutdown` → **6 failed, 27 deselected**, 1.20s, exit 1. [로그](voice/shutdown-order-red.log).
- 수정: 표준 라이브러리 ExitStack에 자원 정리를 등록하고 ESTOP을 먼저 요청한다. 정상/예외 경로 모두 engine.close→camera.close→agent.close→voice.close 순서로 정리를 시도한다. 음성 정리가 지연되거나 실패해도 ESTOP과 엔진 종료를 건너뛰지 않는다. 실제 제어 로직은 변경하지 않았다.
- 실제 Python 3.13.14에서 `http.server.ThreadingHTTPServer.daemon_threads is True`를 확인했다. 기존 서버 factory와 mock 경로는 유지하며 새 handler join을 안전 정지 앞에 추가하지 않았다.
- GREEN: 동일 `-k shutdown` 검사 → **6 passed, 27 deselected**, 1.05s, exit 0. [로그](voice/shutdown-order-green.log).
- 관련 회귀: `pytest -q tests/test_voice.py tests/test_voice_api.py tests/test_web_dashboard.py tests/test_web_control_runtime.py` → **80 passed, 14 subtests passed**, 6.58s, exit 0. [로그](voice/shutdown-regression.log). fake STT/엔진과 loopback HTTP만 사용했다. 이 수정 이후 최종 통합 결과는 아래에 기록했다.

## Optional package and real decoder validation

공유 `.venv`를 수정하지 않고 `.tmp/voice-backend/.tmp/voice-deps-venv`를 새로 만들어 검증했다. 최초 sandbox DNS 차단 후 패키지 wheel download만 좁게 권한을 높여 재시도했다. **음성 모델은 다운로드하지 않았다.**

실행: `pip download --only-binary=:all: ... faster-whisper==1.2.1`, 기존 numpy 2.5.3 wheel 추가, 격리 venv에 `pip install --no-index --find-links .tmp/voice-wheels -r requirements-voice.txt` 성공. Windows cp313 또는 호환 abi3 binary 사용.

실제 import 검증: Faster-Whisper **1.2.1**, CTranslate2 **4.9.1**, PyAV **19.0.2**, ONNX Runtime **1.32.0**, tokenizers **0.23.3**, Hugging Face Hub **2.5.0**, numpy **2.5.3**.

격리 환경 `pip check`: **No broken requirements found**, exit 0.

실행: 격리 Python으로 `docs/verification/voice/decoder_smoke.py`. **PASS, exit 0**. 합성 1초 WAV와 WebM/Opus 각각 16000 samples, 16초 WAV 거부, 손상 WAV와 playlist 거부를 실제 PyAV로 확인했다. 이 결과는 실제 Whisper 모델 로딩/한국어 인식/마이크 시험을 의미하지 않는다.

원본 출력: [decoder-validation.json](voice/decoder-validation.json).

## Frontend and integrated verification

최종 전체 실행이 완료된 로그와 JUnit을 직접 확인했다. 전체 검사가 모두 통과한 것은 아니며, 기존 firmware provenance 실패 1건이 남아 있다.

| 실제 실행/확인 | 결과 | 근거와 범위 |
| --- | --- | --- |
| 최종 `python -m pytest -q --junitxml=.tmp/voice-final-tests/final-after-review.xml` | **462 passed, 1 failed, 1 skipped, 505 subtests passed**, 172.85s | [완료 로그](voice/final-tests.log), [JUnit](voice/final-tests.xml). loopback 권한을 좁혀 허용하고 scoped QT/cloud/Git 환경을 사용 |
| 같은 전체 실행의 신규 음성 파일 집계 | **53 passed**, 실패/건너뜀 0 | `test_voice.py` 19, `test_voice_api.py` 33, `test_voice_assets.py` 1. [집계](voice/final-counts.json); 별도 테스트 실행 횟수로 중복 계산하지 않음 |
| 같은 전체 실행의 요청된 기존 네 파일 | **81 passed**, 실패/건너뜀 0 | web_dashboard 12, web_control_assets 2, web_control_runtime 16, unified_agent 51 |
| 통합 Chrome 합성 시나리오 재실행 | **PASS, exit 0**, console errors 0 | [결과 JSON](voice/independent-browser-results.json), [화면 6개와 재현 스크립트](voice_ui/README.md). 실제 MediaRecorder/분석기에 생성 음원을 입력하고 STT/제어는 fake 사용 |
| 위 Chrome 시나리오의 제어 요청 기록 | heartbeat **59**, 명시적 agent_message **1**, estop **1**, 승인 **0** | 전사 대기 중 heartbeat/비상 정지, 트랙 해제, 수정 보호, 명시적 전송과 TTS 중복 방지 확인. 물리 로봇 요청 아님 |
| 통합 소스의 실제 PyAV 합성 디코딩 | **PASS, exit 0** | [출력](voice/independent-decoder.log). WAV/WebM, 손상/길이/playlist 거부; Whisper 모델 없음 |
| 의존성 미설치 상태의 실제 서비스/HTTP handler probe | **PASS, exit 0** | [출력](voice/optional-missing.log). status not_ready, 전사 503 NOT_READY, worker 미시작, 기존 state 200, 로봇 소켓 호출 0 |
| JS 문법 및 `git diff --check` | **exit 0** | voice.js/app.js 문법, 공백 검사. 40개 이력 테스트 추가 후에도 기존 실행형 Node 검증 통과 |

전체 실행의 부모 세션 종료 코드는 세션 종료 후 직접 재조회할 수 없었다. 위 최종 수치는 완료 요약과 JUnit 양쪽으로 확인했으며, 실패 1건이 있으므로 성공 실행이나 전체 PASS로 표시하지 않는다.

남은 실패는 `tests/test_firmware.py::FirmwareTests::test_reference_provenance_and_no_copied_credentials`의 기존 ignored `secrets.h` 존재 검사다. 파일을 읽거나 삭제하지 않았다. 최종 skip은 Windows 계정의 symlink 생성 제한에 따른 기존 검사 1건이다. 기준선에서 건너뛴 C++ clock/encoder 소프트웨어 검사는 권한을 허용한 최종 실행에서 통과했으며, 펌웨어 업로드나 모터 동작 시험은 아니다.

처음 통합한 전체 실행은 **11 failed, 451 passed, 2 skipped, 499 subtests passed**, 204.24s였다. README 추가로 인한 출처 해시 회귀는 원문 복구로 해결했다. 음성 HTTP 테스트의 업로드 스레드에는 sandbox `WinError 10013`이 기록됐고, 권한을 좁혀 재실행한 신규 47개 검사는 전부 통과했다. 이후 리뷰 수정 전에 시작한 전체 실행 한 번은 중단했으며 PASS/완료 결과에 포함하지 않는다. 최종 표는 종료 순서 수정과 40개 이력 검사를 통합한 뒤 완료된 실행만 사용한다.

리뷰 재검토에서 종료 순서 지적이 해결됐고 다른 조치가 필요한 결함은 없음을 확인했다. ESTOP 및 엔진 종료가 음성 정리보다 먼저이며, 정리 단계의 예외에도 나머지 자원 정리를 시도한다. Agent/안전 제어/ControlLease/통신·펌웨어/기존 launcher/NVIDIA 설정은 변경하지 않았다. README는 HEAD와 내용이 같아 RAG 출처 검증도 유지한다. [변경 파일 목록](voice/CHANGED_FILES.md)을 참고한다.

리뷰에서 확인한 TTS 한계: 기존 Agent는 ID 없이 최근 40개 role/content만 제공한다. 같은 대화가 반복되어 새 40개 window가 이전 window와 완전히 동일하면 새 동일 응답을 구분할 수 없어 과거 기록 재생을 막기 위해 자동 TTS를 생략할 수 있다. 텍스트 응답은 유지한다. 이는 보수적인 중복 방지의 한계이며 Agent 메시지 ID 도입은 별도 후속 과제다.

## Unverified measurements and next steps

실제 마이크 권한/녹음과 USB 제거, 실제 한국어 OS 음성 재생, 실모델 small/base 추론, quiet/conversation/motor-noise/silence 한국어 정확도, 방향·거리·순서·부정 보존, latency/CPU/RAM/camera FPS/control-cycle 변화와 실제 ESP32·모터 시험은 **UNVERIFIED**다.

[112개 평가 슬롯](voice/evaluation_cases.csv)과 [평가 절차](voice/README.md)를 준비했으며 실제 녹음과 측정값은 없다. fake 단위/HTTP 검증을 하드웨어나 실모델 성능 PASS로 바꾸지 않는다. 후속은 녹음 확보 및 Base/Small 비교, 실관제 부하 측정이다. 음성 자동 긴급 정지/호출어/상시 청취는 별도 후속 범위다.

## Phase 2 — 실사용 검증

**판정: 실제 내장 마이크·로컬 Whisper·한국어 TTS의 동작은 확인했다. 확인 후 전송하는 보조 입력으로는 조건부 사용 가능하다. 다만 복합 부하 중 브라우저 초기화 실패가 재현돼 정식 실물 연동 운영 승인은 보류한다.** 잡음 오인식도 있어 자동 전송·승인으로 확대하면 안 된다. 이번 검증에서 ESP32 연결, 모터 구동, 안전 정책 변경, 원격 push는 수행하지 않았다.

실제 모델에 합성 음원을 넣은 시험과 실제 마이크 시험을 구분한다. 카메라·기존 제어 루프는 실제 구현을 실행했고, 레이더는 메모리 내 모의 패킷이며 Agent는 기존의 읽기 전용 상태 조회 경로를 사용했다. NVIDIA 클라우드 추론과 실물 STOP 응답 지연은 이번에 측정하지 않았다. [재현 방법과 자료](voice_phase2/README.md).

### 1. 기존 가상환경 의존성

기존 `.venv`에 `requirements-voice.txt`를 실제 설치했다. 처음 고정된 Hub 2.5.0은 기존 fastembed 0.9.1의 `huggingface-hub<2.0` 요구사항과 충돌했다. **Hub를 기존 환경과 같은 1.33.0으로 수정**한 뒤 재설치했고 `pip check`가 통과했다. 모델/안전/Agent 코드 리팩토링은 없다. 환경은 Python 3.13.14, 논리 CPU 12개/물리 코어 6개이며 설치 버전과 모델 해시는 [환경 기록](voice_phase2/environment-models.json)에 있다. [충돌 확인](voice_phase2/pip-check-before-fix.log), [수정 후 검사](voice_phase2/pip-check-final.log).

### 2. Small 모델 다운로드와 로딩

공식 `Systran/faster-whisper-small`과 비교용 `Systran/faster-whisper-base`를 `.tmp/voice-models/`에 다운로드했다. 두 설치 명령이 exit 0이었고 파일 검사와 실제 로딩/추론이 성공했다. CPU INT8/2 threads, ko, beam 3, Silero VAD, 이전 텍스트 조건부 생성 해제 설정을 유지했다. 벤치마크의 최초 모델 로딩은 Base **1.905초**, Small **3.312초**였다. 각 모델의 동일 인스턴스를 28개 음성 사례에 재사용했고 로딩 횟수는 각각 1회였다. 설치 완료 표시는 추론 성공과 별도로 기록했다.

### 3. 실제 Whisper의 한국어 변환

Windows **Microsoft Heami Desktop - Korean**으로 요청된 14문장을 생성했다. 사람이 말한 데이터셋이 아니라 **합성 한국어**다. 깨끗한 TTS와 생성 백색잡음 10dB 혼합의 2조건×14문장×2모델, 총 **56회 실제 추론**을 실행했다. [원문·인식문·시간 CSV](voice_phase2/recognition-results.csv), [원본 측정 JSON](voice_phase2/model-benchmark.json).

실제 마이크의 추가 사용자 조작 녹음 1회에서도 HTTP 200과 `앞으로 10cm 이동해`를 받았다. 원래 말한 문장을 사용자가 별도로 확인한 응답은 수집하지 못해 정답 기반 정확도 표에는 넣지 않았다. 자동 주변음 녹음은 정답 발화가 불명확하므로 무음 오탐률이나 사람 발화 정확도로 계산하지 않는다. 마이크 원본 오디오는 저장하지 않았다.

### 4. Windows 내장·USB 마이크 인식

Windows와 Chrome에서 **Microphone Array(4- SoundWire Audio)** 입력을 확인했다. Chrome의 기본값·커뮤니케이션·명시 장치 항목은 같은 물리 입력의 별칭이며 마이크 3대로 계산하지 않는다. 현재 정상 열거된 입력에서 USB 마이크는 발견되지 않았다. **USB 마이크 인식·실물 분리는 미검증**이다. 연결되지 않은 USB를 가상으로 추가하지 않았다. [장치/브라우저 기록](voice_phase2/browser-real-redacted.json).

### 5. 실제 녹음과 음량 표시

장치 API를 가짜로 바꾸지 않은 Chrome에서 기존 `voice.js`와 MediaRecorder로 녹음했다. 실제 analyser 음량 30회 표본은 0~1 사이에서 변했고 두 번째 자동 측정의 평균은 **0.1009**, 최대 **1.0**이었다. 이 값은 UI의 정규화 표시이며 보정된 dB나 오디오 클리핑 측정이 아니다. 녹음 종료 후 트랙이 ended가 됐고 실제 Small API로 전사됐다. 사용자 발화 창을 제공했고 추가 녹음이 도착했다. [실제 장치 설정 화면](voice_phase2/actual-microphone-settings.png).

### 6. 한국어 TTS 목록과 재생

SAPI의 **Microsoft Heami Desktop - Korean**, Chrome의 **Microsoft Heami - Korean (Korean), ko-KR, localService=true**를 확인했다. 실제 SpeechSynthesis의 start→end 이벤트가 정상 반환됐고 해당 발화에는 error 이벤트가 없었다. 사람의 실제 청취 확인은 아직 없다. OS 음성 생성/브라우저 재생 가능과 물리 스피커에서 들렸다는 사용자 확인을 구분한다.

### 7. Base와 Small 정확도·처리 시간 비교

| 합성 음원 조건 (각 14문장) | Base 중앙값 | Small 중앙값 | Base 원문 CER | Small 원문 CER | Base 표기 통일 CER | Small 표기 통일 CER |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 깨끗한 Heami TTS | 1.350s | 4.493s | 26.38% | 17.63% | 11.56% | 2.95% |
| TTS + 생성 잡음 10dB | 1.617s | 2.487s | 61.18% | 39.88% | 57.47% | 31.98% |

CER는 공백·문장부호를 제외한 **문장별 문자 오류율의 산술평균**이며 낮을수록 좋다. 확률/신뢰도나 사람 발화 정확도가 아니다. 원문 CER에는 `센티미터`→`cm`의 올바른 약어 표기도 오류로 들어간다. 표기 통일 CER는 **평가에만** 이 두 표기를 같게 보며 원본 인식문·방향·숫자는 바꾸지 않는다. 첫 요청에는 로딩이 포함되고, 모델별·조건별 표본 수는 14다. 잡음에서 출력 길이·내용이 달라 시간만으로 품질 향상을 판단하지 않는다.

깨끗한 TTS의 첫 6문장에서 두 모델 모두 방향·거리·순서/수정 대상 수치를 유지했으나 어미 오류가 있었다. Base는 `카메라`→`다메라`, `정지하지 마`→`청지하지 마` 사례가 있었다. 잡음 조건에서는 Small도 `뒤로 15센티미터`→`뒤로 15km 이동백`, `긴급 정지`→`흰국청지`로 잘못 인식했다. Base의 잡음 결과에는 `왼쪽으로 20,000km가`도 있었다. **잡음에서 수치·단위·부정/명령 보존을 신뢰할 수 없다.** 실제 모터 소음과 주변 대화 녹음에 대한 비교는 미검증이다.

모델 단독 벤치마크 프로세스의 RSS 최고값은 Base **447.1 MiB**, Small **904.0 MiB**였다. 같은 프로세스에서 순차 측정해 런타임/할당기 캐시가 포함되므로 순수 모델 크기나 독립 프로세스 메모리 차이로 해석하지 않는다.

### 8. CPU·RAM·카메라 FPS·제어 루프·heartbeat

실제 `VisionStream`의 카메라+MediaPipe/YOLO, 기존 DashboardEngine 감독 루프, 기존 HTTP API와 실제 VoiceService 별도 프로세스를 함께 실행했다. STT 입력은 TTS 구문을 반복한 **10.796초** 음원이며 시간/부하 측정용으로, 반복 구문 전체의 의미 정확도를 평가하는 자료가 아니다. 각 단계 1회/짧은 구간이며 콜드·웜·모델 전환 조건을 구분했다. [전체 측정값](voice_phase2/runtime-measurements.json).

| 구간 | 관제+STT CPU/호스트 | RSS 최고 MiB | 캡처 FPS | 인식 FPS | 제어 주기 p95 / 50ms 초과분 | heartbeat 간격 p95 / 최대 | STT HTTP 전체 시간 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| STT 전 | 65.4% | 620.7 | 30.3 | 13.6 | 87.6 / 37.6ms | 118.3 / 130.4ms | — |
| Base 콜드 | 69.5% | 1068.5 | 30.2 | 11.5 | 92.4 / 42.4ms | 130.6 / 142.4ms | 11.303s |
| Base 웜 | 75.7% | 1071.5 | 30.2 | 8.9 | 91.2 / 41.2ms | 136.1 / 140.1ms | 2.851s |
| Base 후 | 64.9% | 884.8 | 30.3 | 14.6 | 85.5 / 35.5ms | 131.1 / 146.5ms | — |
| Small로 전환 | 72.7% | 1268.9 | 29.8 | 13.4 | 91.4 / 41.4ms | 130.1 / 133.9ms | 4.426s |
| Small 콜드 | 68.8% | 1291.2 | 30.1 | 14.1 | 91.1 / 41.1ms | 134.8 / 145.8ms | 11.620s |
| Small 후 | 65.0% | 1058.7 | 30.0 | 15.9 | 84.0 / 34.0ms | 115.8 / 132.1ms | — |

CPU는 관제 프로세스와 자식 STT 프로세스의 CPU 시간을 논리 CPU 12개 기준으로 나눈 호스트 대비 점유율이다. RAM은 그 프로세스 트리의 RSS 최고값이다. 원본 카메라 캡처 FPS와 인식 완료 FPS를 구분했다. 제어 주기는 50ms 대기 외 작업/OS 스케줄링을 포함하며 지연은 이 주기에서 50ms를 뺀 값이다. 모델 캐시 때문에 추론 후 RAM이 시작 전으로 바로 돌아오지 않는다. 장시간 누수/열 안정성 검사는 하지 않았다.

HTTP heartbeat는 100ms 스케줄 검증 클라이언트→실제 API에서 측정했고 오류는 전 단계 0이었다. 별도 **실제 Chrome** 장치 검증의 heartbeat 2,351회는 중앙 간격 **98.47ms**, 최대 **374.02ms**였다. 후자는 모의 관제 상태와 실제 마이크/STT 조합이며 위 실제 엔진 측정과 구분한다. 호스트 배경 CPU 부하도 존재한 짧은 1회 측정이므로 모델만의 인과적 영향이나 모든 상황의 지연 상한을 주장하지 않는다.

실제 STT 동작 중 ESTOP HTTP 완료는 **2.77~3.10ms**, 엔진 latch=true였다. 이것은 소프트웨어 요청/래치 지연이며 **모터의 물리 정지 또는 ESP32 STOP 확인 시간은 아니다**.

### 9. 실제 녹음 중 동시 동작

실제 Chrome 내장 마이크가 RECORDING인 동안 카메라 캡처 **97프레임**, 인식 **35프레임**, 검증 클라이언트 heartbeat 응답 **33회**가 진행됐다. 음량 20회 표본의 최대는 **0.1815**였다. 실제 Agent 상태 조회 HTTP 200/runtime_snapshot, 모의 레이더 EVADE/blocked=true를 확인한 뒤 **기존 화면 ESTOP 버튼**을 눌렀다. 엔진 latch=true, 음성 상태 IDLE, 실제 마이크 트랙 ended였으며 음성 업로드·승인·이동 실행은 0이었다. [동시 녹음 기록](voice_phase2/recording-concurrency.json).

Agent는 실제 UnifiedAgent/상태 조회 경로의 runtime_snapshot 답변이다. NVIDIA 외부 LLM은 호출하지 않았다. 레이더는 실제 SafetySupervisor에 유효한 패킷을 메모리로 주입한 모의 입력이며 실제 Pi 센서 시험이 아니다. EVADE 뒤 CLEAR가 와도 latch가 남는 기존 정책을 유지했다.

### 10. 무음·소음·분리·권한·실패

실제 두 Whisper 모델의 3초 영점 무음은 빈 결과였다. 실제 모델에 넣은 5초 Gaussian 잡음 3진폭×2모델, **6회 모두 EMPTY_TRANSCRIPT**였다. 이는 생성 잡음이며 실제 주변 대화/모터 소음은 아니다. [잡음 단독 결과](voice_phase2/noise-only.json). 손상 WAV는 INVALID_AUDIO, 16초 입력은 TOO_LONG으로 거부됐다. 실제 별도 Chrome 권한을 denied로 설정했을 때 getUserMedia는 **NotAllowedError**였다. 전역 Windows 권한은 바꾸지 않았다.

장치 제거·늦은 응답·취소·timeout 등의 모의 회귀도 기존 신규 53개 검사에서 통과했다. 실제 USB 분리와 장치가 없는 상태의 OS 시험은 수행하지 않았다. 자동 주변음 녹음은 정답이 없어 무음/잡음 판정으로 단정하지 않는다.

### 11. 음성만으로 이동 승인·모터 구동 없음

실제 마이크/STT 검증에서 브라우저의 control 요청은 heartbeat뿐이고 agent_message/agent_approve/이동 호출은 없었다. 별도 동시 녹음 검사에서는 ESTOP을 명시적으로 눌렀다. 실제 런타임 측정의 최종 client=None, language.executing=false, 승인 호출 0이었고, Python UDP 소켓 생성은 차단해 시도 0을 확인했다. 기존 연결/제어권/레이더/STOP/계획 버전/운영자 승인 정책은 수정하지 않았다. 센서·모터 하드웨어의 성능 증거로 해석하지 않는다.

### 12. secrets.h 실패 원인

기존 파일은 74바이트의 Git 미추적·무시 대상이며, 테스트 17행이 **파일 내용과 무관하게 경로가 존재하지 않아야 한다고 검사**해서 실패한다. 원본 ZIP 해시는 manifest와 같고 펌웨어는 별도 로컬 secrets.h를 요구한다. 로컬 개발 파일과 배포용 provenance 위생 조건의 충돌이지 STT 오류가 아니다. **파일 내용은 읽지 않았고 생성·삭제·이동·수정하지 않았으며, 테스트도 수정/skip 처리하지 않았다.** 가짜 비밀정보를 생성하지 않았다. 현재 실패가 실제 자격 증명 유출을 입증하는 것도 아니며 그 내용에 대한 감사를 수행한 것도 아니다. [분석 기록](voice_phase2/secrets-analysis.json).

### 13. 전체 회귀 재실행

설치된 실제 `.venv`에서 scoped offscreen/클라우드 비활성/Git 환경과 loopback 권한을 적용해 전체 pytest를 재실행했다. **462 passed, 1 failed, 1 skipped, 505 subtests passed**, **139.55초**, **실제 종료 코드 1**이다. 신규 음성 53개는 모두 통과했다. 실패는 위 기존 firmware provenance 1건이며 skip은 기존 symlink 계정 제한이다. [로그](voice_phase2/regression.log), [JUnit](voice_phase2/regression.xml), [집계](voice_phase2/regression-summary.json). 전체 PASS로 표기하지 않는다.

### 14. 수정·남은 문제·실사용 판정

제품/테스트 소스 14개를 1차 최종 해시와 비교했으며 변경은 **requirements-voice.txt의 Hub 호환 고정값 1건뿐**이다. 가이드와 재현/측정 문서를 갱신했다. [변경 범위 확인](voice_phase2/source-scope.json).

**미해결 초기화 문제:** 실제 카메라·제어 부하를 먼저 켠 검증 서버에서 Chrome 반복 로딩 5회 중 1회 `app.js` 연결 거부와 앱 미초기화를 재현했다. 대기열을 5→64로만 바꾼 비교도 5회 중 1회 실패해 대기열 원인 가설은 확인되지 않았다. 대기열이나 안전 코드는 바꾸지 않았다. 카메라/엔진/socket guard가 없는 정적 파일 대조군은 6/6 초기화 성공, 요청 실패 0이었다. [기본 대기열](voice_phase2/startup-backlog-5.json), [비교 대기열](voice_phase2/startup-backlog-64.json), [정적 대조군](voice_phase2/startup-isolation.json). 원인은 부하/검증 환경/Windows 네트워크 경로 중 분리가 더 필요하다. 제품의 정상 launcher 전체에 동일한 실패율이 있다고 단정하지 않으나, 이 조건에서의 완전한 실사용 승인은 보류한다.

최종 녹음 동시 동작 실행에서는 app.js 로딩과 ESTOP 기능이 성공했지만 일부 아이콘 연결 거부가 남아 **콘솔까지 완전 무오류라고 표기하지 않는다**. 실패했던 초기 녹음 검사들은 성공 집계에 넣지 않았다. 측정용 네트워크 격리는 외부 TCP를 거부하며 차단된 외부 HTTPS 시도도 JSON에 남겼다. 이것을 실제 ESP32 통신으로 계산하지 않았다.

후속 항목은 복합 부하 초기화 실패의 원인 분리, 다양한 사용자/실제 주변 대화·모터 소음 녹음, USB 연결·실물 분리, 최대 길이의 다양한 발화, 장시간 CPU/열/RAM·카메라·제어 지연, 사용자 TTS 청취 확인이다. 기존 실제 하드웨어 안전 절차를 거치기 전에는 실물 구동 승인으로 삼지 않는다. 음성 자동 전송/자동 승인/호출어/음성 긴급 정지는 추가하지 않았다.
