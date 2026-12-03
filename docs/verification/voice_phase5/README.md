# 5차 원본 자료와 재현

최종 판정: [VOICE_PHASE5_VALIDATION.md](../VOICE_PHASE5_VALIDATION.md). 실시간 합격 미달, 실물 주행 미승인이다.

하네스 기능/오케스트레이션·서브에이전트를 사용하지 않았다. 기존 3·4차 측정 helper와 실제 DashboardEngine, VisionStream, VoiceService, UnifiedAgent, production HTTP parser/dispatch 및 app.js를 직접 실행했다. 레이더는 모의 입력, RobotSession은 정지 전용 메모리 transport다. 실제 ESP32/모터/외부 LLM은 사용하지 않는다.

## 자료 구분

|폴더/파일|범위|
|---|---|
|before/|수정 전 1800초, Small 100회 + 추가 반복, 웹 100회; 실패 포함|
|after/|resampler 정리 후 첫 실행; 1503초 지점 camera/lease 단절, 30분 실패|
|final/|영상 spawn/shared memory 분리 후 1800초, Small 100회 + 추가 반복, 웹 100회; 목표 미달 포함|
|faults/|정상 시험 후 별도 STT/영상 worker 종료·timeout·ESTOP·offline 주입|
|process-smoke/|실제 카메라/Small 45초 사전 실행. 당시 모드 선택 계측의 한계로 direct 성능 근거로 쓰지 않음|
|baseline-regression.*|코드 수정 전 전체 회귀와 SDK cold-import 실패|
|final-regression.*|제한 환경 첫 회귀; socket 권한/Git 환경 오류 포함|
|regression-elevated.*|동일 권한 재회귀; Git native 환경 부작용 1건 잔존|
|regression-final.*|환경 모의 부작용 수정 후 최종 478 passed, secrets.h 1 failed, 1 skipped|
|environment-repro-red/green.*|CLI 검사 전후 native Git 0→128 재현 및 비변경 모의 후 0→0 확인|
|phase5-product.patch|제품 7개 파일의 이번 변경만 비교한 patch|
|phase5-tests.patch|신규 테스트 3개 파일과 기존 CLI 환경 모의 수정|
|source-before/git-status-before/versions/tts-manifest|시작 provenance, 설치 버전, 기존 Heami 합성 14문장. 실제 다화자 음성 아님|

`vision-process-green.log`의 Queue 초안 검증은 중단된 자료이며 통과 집계에 쓰지 않는다. 공유 메모리 최종 경계는 `vision-process-ipc.log`, `process-targeted.log`와 최종 회귀/실행을 근거로 한다. py-spy는 비차단 5분 진단이며 해당 구간에 실패 사건을 포착하지 못했다. 이 표본으로 GC 원인을 배제하지 않는다.

## 원본 보존

`artifacts/index.json`에 각 원본 경로·크기·SHA-256과 압축본 크기·SHA-256을 기록한다. JSON/JSONL 측정 원본은 UTF-8이며 native 콘솔 로그는 Windows 인코딩을 포함할 수 있어 원래 바이트를 보존한다. 전사 텍스트의 근거는 구조화된 UTF-8 이벤트이며 콘솔의 인코딩 변환 문자열이 아니다.

events/resources/worker 및 실패 로그는 lossless gzip이다. 기존 `.gz`는 재압축하지 않고 복사한다. 압축 해제 재해시로 원본 SHA 일치를 검사했다. `stale-evidence.jsonl.gz`는 모든 정상 구간 350ms 초과 소비 사건과 단계·다음 결과·STT·모드·안전 출력·근접 자원 표본을 연결한다. 자원 표본은 순간 CPU 원인으로 확정할 수 없다. 모델 바이너리, profiler 실행 바이너리, 브라우저 프로필 및 실제 사용자 원음/비밀정보는 보관물에 포함하지 않는다.

## 재현 도구

실행 조건은 기존 `.venv`, 로컬 Small 모델, 카메라, 기존 `.tmp/voice-phase2/tts/manifest.json` 및 합성 WAV 14개다. 명령은 repo 루트 기준이며 새 출력 폴더를 사용한다.

```powershell
.venv/Scripts/python.exe docs/verification/voice_phase5/run.py --isolated --out .tmp/voice-phase5/recheck --seconds 1800
.venv/Scripts/python.exe docs/verification/voice_phase5/metrics.py .tmp/voice-phase5/recheck
.venv/Scripts/python.exe docs/verification/voice_phase5/faults.py
.venv/Scripts/python.exe -m pytest -q
```

`--isolated`는 현재 제품의 영상 process adapter 경로다. 미지정 경로는 비교를 위한 기존 threaded inference이며 실제 제품 기본 선택과 혼동하지 않는다. `faults.py`는 의도적 실패를 주입하므로 정상 부하에 합치지 않는다. HTTP·모의 localhost 검사가 제한 환경에서 거부될 수 있어 실행 권한 환경을 함께 기록한다. secrets.h 검사 실패는 남겨야 하며 가짜 파일/skip/xfail로 통과시키지 않는다.

브라우저 performance/CDP와 Python monotonic은 요청 ID로만 연결하고 서로 빼지 않는다. Windows Python 부모·자식 프레임 시각의 공통 monotonic 보장은 별도이며 원래 캡처 timestamp를 유지한다. 부모에 모델 라이브러리를 계측 편의상 import하지 않는다.

최종 보관: 117개 원본, 470,799,973 bytes, 압축본 57,710,230 bytes. 해시 인덱스에 포함된 모든 압축본을 재확인했다.
