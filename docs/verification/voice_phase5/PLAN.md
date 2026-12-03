# 5차 검증 범위 — 2026-12-03

하네스/서브에이전트 없이 기존 변경을 보존해 직접 수행한다. 실제 ESP32/모터/원격 push는 없다.

1. 수정 전 git status/SHA/전체 회귀와 4차 원본을 보존한다. 4차의 요청 ID 부재 및 clock offset 대조의 한계를 명시한다.
2. 실제 production HTTP parser/인증/dispatch 경로에 계측 전용 subclass를 붙인다. 브라우저 performance, CDP, 서버 monotonic은 서로 빼지 않는다. UUID 요청 ID로 연결한 뒤 각 clock 내부 경과 시간만 계산한다.
3. 정상 부하는 실제 브라우저만 운영자 lease를 갱신한다. 초기 로딩 100회의 임시 탭을 제외하면 한 지속 탭이며 보조 HTTP heartbeat는 없다. 장애 주입은 정상 30분 밖에서 별도로 수행한다.
4. 모든 영상 >350ms 소비 사건을 원래 capture/현재 결과/다음 발행 프레임, STT busy, mode, 외부 CPU/RSS 표본, safe 출력과 연결한다. 준비 중 cold-start와 정상 구간을 모두 보존하고 구분한다.
5. 동일한 workload/계측의 수정 전후 각 1800초, 초기 로딩 100회, Small 100회와 추가 반복, 모의 STOP/실제 lease 만료/전체 회귀로 검증한다. 효과 없는 후보는 운영에 반영하지 않는다.
6. 작은 수의 근거 있는 후보만 비교한다. thread 수 1/2/4의 4차 결과를 재사용한다. resampler 순환 참조 누적을 재현해 요청 경계에서 정리했다. 이후 세대 2 GC 7.49초와 lease/camera 단절을 실제 기록해, 필요한 최소 영상 spawn/shared-memory 경계를 적용했다. 우선순위/timeout/GC threshold 조정은 적용하지 않는다. 남은 GC·OS 한계를 숨기려 임의 튜닝을 반복하지 않는다.

보존할 제한: 350ms perception, 700ms browser heartbeat 응답, 100ms heartbeat 시도, 1.5s web operator lease, 기존 motor UI/transport/레이더/watchdog/STOP 및 실행 승인. 설정/정책/UDP/펌웨어는 변경하지 않는다.

수정 전 회귀에서 Qt 모의 실행의 SDK cold-import 지연과 후속 tempfile 정리 오류가 추가 재현됐다. 원본 traceback을 보존하며 독립 원인 확인 후 필요한 최소 의존성 분리만 검토한다. 기존 secrets.h 실패는 절대 수정/우회하지 않는다.
