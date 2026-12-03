# 이번 5차 변경 범위

기존 dirty working tree를 보존했다. 전체 시작/종료 상태는 원본 보관물의 git-status-before/after, 제품 최소 diff는 phase5-product.patch에 있다.

제품 7개 파일:

- python_controller/voice/transcriber.py — PyAV resampler 순환 참조/네이티브 thread 누적 정리.
- python_controller/llm/environment.py — 기존 환경/타이밍 helper를 SDK 없는 모듈로 이동.
- python_controller/llm_cli.py — 공개 helper 호환 유지.
- python_controller/llm/central_control.py — 승인 후 실행의 cold SDK import 제거.
- python_controller/vision/process_stream.py — Windows spawn, 최신 공유 메모리 IPC, 종료 감지/자원 정리, 제어 객체 미전달.
- python_controller/web_dashboard.py — live camera factory import만 process adapter로 전환.
- python_controller/visualization/dashboard.py — Qt live camera도 동일 adapter 사용.

검증:

- tests/test_control_environment.py — SDK 없는 구성 import 및 기존 제한값 검증.
- tests/test_voice_decode_resources.py — 실제 native decode 반복의 자원 회수.
- tests/test_vision_process.py — spawn·timestamp 보존·네트워크 거부·종료·잠금 고립 방지.
- tests/test_llm_cli.py — assertion 그대로, native Windows 환경을 지우지 않는 Python 읽기 모의.
- docs/verification/VOICE_PHASE5_VALIDATION.md 및 이 폴더 — 계획, 실행, 계측, 분석, 원본 보존.

5차에서 app.js/voice.js, 안전 제한·제어권·레이더 정책·프로토콜·펌웨어 및 secrets.h/해당 검사는 변경하지 않았다. dashboard_runtime.py/vision CPU 설정 등에 이미 있던 4차 변경을 유지했다. Git push/실물 구동은 없다.
