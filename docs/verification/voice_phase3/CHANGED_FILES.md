# Phase 3 변경 범위

기존 Phase 1/2 변경 목록은 `../voice/CHANGED_FILES.md` 및 `../voice_phase2/source-scope.json`에 보존한다. 전체 작업 트리 diff에는 이전 음성 UI/API 작업도 포함된다. 이 목록은 이번 3차 작업의 추가분이다.

|파일|이번 변경|
|---|---|
|`python_controller/web_dashboard.py`|HTTP backlog 64를 최초 listen 전에 설정; 공유/standalone 서버 모두 적용|
|`python_controller/voice/voice_service.py`|worker pid/alive/state 상태 노출, 죽은 유휴 worker를 첫 새 요청 전에 정리|
|`tests/test_voice.py`|유휴/활성 worker 외부 종료와 첫 요청 복구 3개 회귀|
|`tests/test_voice_api.py`|실제 공유 서버의 serve 시작 전 다중 연결 대기열 회귀 1개|
|`tests/test_voice_evaluation.py`|평가용 단위 오인식·명령 순서·부정 표현 점수 검증 3개|
|`docs/verification/VOICE_PHASE3_VALIDATION.md`|원인/수정/실측/한계/승인 판정|
|`docs/verification/voice_phase3/`|실제 부하 계측·worker 장애·HTTP 동시성·브라우저 확인·평가/원본 보존 도구 및 자료|
|`docs/verification/VOICE_VALIDATION.md`|최신 Phase 3 결과 링크 추가; Phase 2 당시 기록 보존|

기존 `app.js`, `voice.js`, 전사기, UDP/펌웨어, ControlLease, 안전 supervisor, 승인/STOP/레이더 정책은 이번 3차에서 변경하지 않았다. 모델 기본값 Small과 수동 입력 확인/전송 방식은 유지했다. 30분 실행 전후 5개 핵심 파일 SHA가 동일한지 실행기에서 검사한다. 안전 파일은 별도 frozen hash 및 HEAD 비교로 확인한다. commit/push는 수행하지 않는다.
