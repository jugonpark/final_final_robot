# 4차 실행 범위 — 2026-12-03

사용자 요구대로 하네스/서브에이전트 없이 기존 코드와 실제 중앙관제 경로를 직접 계측한다. 기존 변경을 보존한다. ESP32/모터/원격 push는 없다.

1. 변경 전 git status·핵심 소스 SHA·전체 회귀·실제 적용 안전 설정을 저장한다.
2. 기존 LatestSlot, Camera, VisionStream, WebDashboard, RobotSession의 시간 경계를 확인한다. 실제 카메라/YOLO/MediaPipe/Small 기준선을 측정한다.
3. 모델/입력 크기를 유지하고 CPU 경쟁 가설을 단일 변수로 비교한다. YOLO 기존 CPU 설정과 제한 설정, Whisper 1/2/4를 비교한다. 근거가 있을 때만 최소 수정하고 실패→수정→회귀를 확인한다.
4. 실제 영상 단계·브라우저/서버 heartbeat·운영자 갱신·lock·제어 주기·메모리/코어별 CPU를 기록한다. 모의 ESP32는 기존 RobotSession을 사용하고 원격 UDP 없이 STOP/heartbeat만 처리한다. 신선도 만료와 운영자 만료 차단을 검증한다.
5. 최종 소스를 고정해 영상 모드별 최소 30분 연속 부하, 웹 초기 로딩 100회, 실제 STT 100회, 장애 복구, 전체 회귀를 실행한다. 실제 사람/USB가 없으면 미검증으로 남긴다.
6. 원본 JSONL 및 P50/P95/P99/최대 집계, 변경 목록, 남은 절차와 소프트웨어/실물 판정을 VOICE_PHASE4_VALIDATION.md에 기록한다.

절대 변경하지 않는 값: perception 0.35s, telemetry 0.7s, radar 0.30s, operator 1.5s, browser heartbeat 100ms/HTTP abort 700ms, protocol v2 heartbeat 600ms/velocity 300ms/controller lease 0.6s, 제어권/레이더 해제/STOP/실행 승인/ESTOP/UDP/펌웨어. 모터 시험의 별도 telemetry 0.5s, UI lease 0.25s도 보존한다. 실제 카메라 드라이버의 광학적 지연은 별도 외부 시계 시험 없이는 완전 측정했다고 주장하지 않는다.
