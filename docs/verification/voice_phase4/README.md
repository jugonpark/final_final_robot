# 4차 실시간 처리 검증 도구

이 폴더는 기존 실제 `VisionStream`/`DashboardEngine`/`WebDashboard`/`VoiceService`와 `RobotSession`의 계측이다. 모델/해상도/신선도 조건을 완화하지 않는다. `Lab`의 Python UDP audit 차단과 실물 client factory 거부를 유지한다. 모의 통신은 `StationaryWire` 메모리 객체만 사용하며 stop/heartbeat 이외의 패킷을 즉시 거부한다. 실제 물리 정지 성능은 이 시험으로 검증할 수 없다.

## 재현

기존 `.venv`, 로컬 YOLO/MediaPipe 및 Whisper 모델, Phase 2 합성 음원이 필요하다. 프로젝트 루트에서 실행한다.

```powershell
.\.venv\Scripts\python.exe docs/verification/voice_phase4/measure.py --out .tmp/voice-phase4/repeat-short --seconds 60
.\.venv\Scripts\python.exe docs/verification/voice_phase4/acceptance.py --out .tmp/voice-phase4/repeat-long --seconds 1800
.\.venv\Scripts\python.exe docs/verification/voice_phase4/analyze.py .tmp/voice-phase4/repeat-long/events.jsonl --out .tmp/voice-phase4/repeat-long/measurements.json
```

`--smoke --seconds 12`는 연결/정리 사전 점검이며 30분 시험의 대체가 아니다. CPU 후보 옵션은 **계측 프로세스 내부에만** 적용한다. `measure.py --torch-threads 2 --whisper-threads 1|2|4`는 upstream CPU 초기화의 8 thread 재설정까지 제어하는 실험이다. 운영 코드의 최종 영상 CPU 제한은 2이며 Whisper는 기존 2를 유지한다.

## 측정 해석

- 모든 경과 시간은 monotonic이다. 원래 캡처 시각은 OpenCV read **시작 전**이며 드라이버 내부 광학적 캡처 시각을 증명하지 않는다. 카메라 드라이버 버퍼의 실제 지연/지원 여부는 외부 동기 시계 시험 전까지 미검증이다.
- 기존 LatestSlot은 1개 최신 값이며 FIFO 누적이 아니다. producer가 중간 capture version을 건너뛰는 수를 기록한다. 오래된 결과의 capture timestamp는 수정하지 않는다.
- follow는 기존 YOLO+MediaPipe, direct는 기존 MediaPipe-only 추론 분기다. 계측기는 추론 선택만 고정하며 실제 로봇 제어권을 만들지 않는다. 연속 시험의 모의 RobotSession 제어 소유자는 stationary DIRECT_CONTROL이다. 실물 gesture-follow/direct driving 승인 시험은 아니다.
- 화면 FPS는 실제 브라우저 image load 완료 이벤트다. 프레임 중복/토큰 여부와 실제 영상 추론 FPS는 별개다. capture FPS는 1초 간격 version 증가로 계산한다. 짧은 read timestamp 간격의 역수는 버퍼 burst 때문에 실제 FPS로 해석하지 않는다.
- CPU 코어별 백분율과 프로세스별 CPU(한 논리 CPU=100%), Python 부모+자식 RSS를 기록한다. Chrome 자원은 이 RSS 합계에 포함하지 않는다. Windows working set은 모델 할당 크기와 다르다. native thread 수는 실행 중 CPU 코어 수를 뜻하지 않는다.
- HTTP probe heartbeat와 실제 브라우저 heartbeat를 분리한다. 서버 action 도착과 operator_until 갱신도 별도 사건이다. 모의 STOP은 실제 RobotSession의 신뢰된 STOPPED 텔레메트리 검사 결과이며 in-memory protocol-v1 stationary evidence다. v2 watchdog은 기존 모의 회귀 증거로만 판정한다.
- 실행 중 원본 줄을 즉시 저장한다. 실패/예외/429도 삭제하지 않는다. P99는 보간 표본 백분위이며 통계적 hard real-time 보장이 아니다.

## 남은 실제 시험

USB 장치 연결/녹음 중 제거, 여러 실제 화자/속도/20·50·100cm/잡음 조건은 사용자 참여가 필요하다. 동의한 사람의 녹음만 기존 Phase 3 CSV 평가 도구로 비교한다. 모터 잡음은 녹음/스피커 재생으로만 만들고 모터를 구동하지 않는다. 방향/숫자/단위를 자동 보정하지 않는다.

정상 Chrome에서 탭 숨김→마이크 해제→복귀 시 자동 녹음 없음, 권한 거부→텍스트 입력 유지, 한국어 재생 중 마이크 시작과 녹음 중 새 응답의 TTS 억제를 확인한다. 자동화가 native visibility transition이나 speech start를 만들지 못하면 실제 시험 통과로 계산하지 않는다. ESTOP 상태의 TTS 취소는 기존 안전 동작이므로 재생 실패와 혼동하지 않는다.

실물 STOP/watchdog/레이더/제어권/물리 정지 거리는 별도 사용자 승인과 바퀴 부양·통제 공간·독립 ESTOP 준비 후 검증한다. 소프트웨어 통과와 실물 주행 승인은 분리한다.

## 남은 실시간 문제 재현

이번 실행에서 실제 브라우저 heartbeat의 700ms timeout 6건을 확인했다. 단일 운영자 브라우저만 heartbeat를 갱신하고 보조 probe는 상태 GET만 수행하는 조건으로 다시 측정해야 한다. 브라우저 CDP Network requestId별 request/response/loadingFailed, ResourceTiming의 전송 대기/연결/응답 구간, console/long-task, 서버 요청 도착/응답을 같은 monotonic 축으로 기록한다. 이 추가 단일 브라우저 시험과 원인 수정은 아직 미완료다. 제한값을 늘리거나 timeout을 숨기지 않는다. 기존 레이더 해제·새 STOP 확인·운영자 상실 조건을 유지하고 실물은 연결하지 않는다.
