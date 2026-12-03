# D.I.G. 음성 3차 안정화 자료

최종 판정은 [VOICE_PHASE3_VALIDATION.md](../VOICE_PHASE3_VALIDATION.md)에 기록한다. 실제 카메라·로컬 Whisper·HTTP와 모의 레이더를 조합한다. Agent는 실제 UnifiedAgent의 로컬 상태 질의 경로를 사용하며 외부 LLM 성능은 측정하지 않는다. 실물 통신 클라이언트 생성과 Python UDP를 시험에서 차단한다. 펌웨어/안전 정책은 변경하지 않는다.

## 반복 시험 재현

프로젝트 루트, 기존 `.venv`, 로컬 Base/Small 모델, Phase 2 Heami WAV가 필요하다. `synthetic_manifest.csv`의 음원은 합성이며 실제 사람 녹음이 아니다. `.tmp` 모델·음원이 없으면 Phase 2 준비 절차로 먼저 생성한다.

```powershell
.\.venv\Scripts\python.exe docs/verification/voice_phase3/stress_run.py --seconds 1800 --out .tmp/voice-phase3/repeat
.\.venv\Scripts\python.exe docs/verification/voice_phase3/analyze_run.py .tmp/voice-phase3/repeat/events.jsonl --output .tmp/voice-phase3/repeat/measurements.json
.\.venv\Scripts\python.exe docs/verification/voice_phase3/evaluate_recordings.py --manifest docs/verification/voice_phase3/synthetic_manifest.csv --responses .tmp/voice-phase3/repeat/events.jsonl --output .tmp/voice-phase3/repeat/evaluation.json
```

`lab.py`는 시험 계측이며 운영 서버를 대체하는 배포 코드가 아니다. 카메라 영상/실제 마이크 음원을 파일로 보관하지 않는다. `events.jsonl`은 매 줄 즉시 저장하며 실패 원인/stack도 남긴다. HTTP handler 시간은 서버 내부 시간, CDP header 시간은 브라우저 관측값으로 구분한다. 자원은 Python 부모+자식 RSS 합계/12 logical CPU 기준이며 Chrome 메모리는 포함하지 않는다. RSS는 Windows resident working set으로 모델 할당 총량과 같지 않다.

## 실제 화자 평가

1. `human_manifest_template.csv`를 복사하고 각 음원을 16 kHz mono PCM WAV로 준비한다. 연령/성별의 추정보다 익명 화자 ID, 실제 발화 속도, 마이크 거리, 잡음 조건을 기록한다. 적어도 여러 화자, 정상/빠른/느린 속도, 20/50/100 cm, 조용함/팬/대화 소음을 교차한다. 조합마다 3회 이상 반복하고 Base/Small 순서를 교차해 온도·캐시 영향을 줄인다.
2. `audio`에 실제 파일 경로를 넣고 `reference`에 원래 발화를 직접 확인한다. 방향/숫자/단위/명령 순서/부정 표현의 명시적 정답 라벨을 입력한다. 녹음이 없으면 도구가 `UNVERIFIED`로 남긴다.
3. `evaluate_recordings.py --manifest <복사본.csv> --infer --output <결과.json>`를 실행한다. 이 명령은 로컬 추론만 수행하며 관제 서버나 로봇을 호출하지 않는다. 별도 terminal에서 Lab 시험을 병행하면 카메라/제어 계측을 함께 수집할 수 있다.
4. 도구는 평가 시 `센티미터`/`cm` 표기와 공백/문장부호만 동등 처리한다. 숫자 값·방향·단위를 고치지 않는다. 한국어 수사/의역은 수동 재검토한다. 정답 라벨 없는 특징은 점수를 계산하지 않는다. WER는 공백 분절 기준이라 한국어 형태소 WER가 아니다.

## 남은 사용자 참여 시험

모든 시험은 ESP32 연결 없이 수행한다. 실제 실행/계획 승인 버튼을 누르지 않는다.

- USB 마이크: 장치 목록에 새 이름이 나타나는지 확인하고 선택한다. 녹음 중 분리해 녹음 해제·오류 표시·재연결 후 새 녹음 복구를 확인한다. Windows 권한/브라우저 권한 거부 후에도 텍스트 입력이 가능한지 확인한다.
- 정상 Chrome 탭: 녹음 시작 → 다른 탭/창 최소화 → 복귀 시 IDLE 및 OS 마이크 표시 해제 확인. 재활성화 때 자동 녹음이 없어야 한다. 여러 관제 탭에서 제어권/heartbeat 정책이 유지되는지 확인한다. 자동화의 `document.hidden=false`는 이 시험의 대체 증거가 아니다.
- TTS: ESTOP이 해제된 **비구동 시험 화면**에서 한국어 Heami 재생을 실제 청취한다. 재생 중 녹음 시작 시 TTS 중단과 마이크 입력을 확인한다. ESTOP 중 TTS 취소는 기존 의도된 동작이다. 시험을 위해 실제 ESTOP 안전 정책을 해제하지 않는다.
- 실제 화자: 거리 숫자/단위/방향/부정 표현을 원래 발화와 직접 대조한다. 틀린 전사는 입력창에서 수정하고 전송 여부는 사람이 결정한다.
- 실물: 별도 사용자 승인, 물리적 ESTOP 준비, 바퀴 부양 상태에서 STOP 증명/레이더/운영자 heartbeat/ESP32 watchdog을 검증한 뒤 별도 주행 판정한다. 이 문서는 실물 구동 승인이 아니다.

## 증거 보존

`artifacts/`의 gzip JSONL은 원본을 무손실 압축한 것이다. `artifact-index.json`의 원본/압축 SHA-256으로 검증한다. 계측/실패 로그와 최종 회귀 결과를 함께 보관한다. 이전 Phase 2 문서는 당시 결과로 유지한다.
