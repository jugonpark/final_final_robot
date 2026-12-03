# 음성 UI 검증 · 2026-12-02

이 폴더의 화면은 **합성 검증**이다. 실제 마이크, USB 장치, 음성 모델, 한국어 시스템 음성 또는 로봇을 연결한 결과가 아니다. 각 화면 왼쪽 아래에도 이를 표시한다.

`capture_ui.py`는 로컬 HTTP 서버와 실제 설치된 Chrome을 사용한다. AudioContext의 발진기로 만든 오디오를 실제 MediaRecorder로 녹음한다. 장치 목록, STT 결과, 한국어 음성 재생 및 제어 응답은 검증용 대체 구현이다. 기존 `app.js`의 heartbeat, 전송 및 긴급 정지 fetch 경로를 실행하며 모터·ESP32·레이더에는 접근하지 않는다. 서버와 브라우저는 종료 시 정리한다.

실행 명령(저장소 루트):

```powershell
.venv\Scripts\python.exe docs/verification/voice_ui/capture_ui.py
.venv\Scripts\python.exe -m pytest -q tests/test_voice_assets.py tests/test_web_control_assets.py
node --check python_controller/web/voice.js
node --check python_controller/web/app.js
git diff --check
```

브라우저 실행은 제한된 Windows sandbox에서 시작되지 않아 scoped escalation으로 실행했다. 일반 로컬 콘솔에서는 위 명령을 사용할 수 있다. 앱의 CSP를 완화하지 않았으며, 검증 스크립트는 CSP에서 금지한 문자열 eval 기반 대기 대신 함수 평가로 상태를 확인한다.

실행된 검증:

- Node 기반 실제 `voice.js` 실행: 권한 거부, 늦은 권한 허용 후 트랙 해제, 장치 미검출·분리·ended, 녹음 종료·취소·탭 숨김·pagehide, 늦은 STT 결과와 클라이언트 시간 초과 결과 폐기, 수동 편집 보호, 수정 결과의 명시적 적용, 350자 초과 결과 보존, 녹음 종료 이벤트 누락의 제한된 복구, 마이크 테스트 시 업로드 없음.
- TTS: 최초 기록 미재생, SSE 부분 응답 미재생, 완료 답변 중복 방지, 동일 문장의 새 답변 구분, 최근 40개 기록의 이동 중 새 완료 답변 1회 재생, 동일한 40개 스냅숏의 반복 재생 방지, 녹음 충돌 방지, 서버 긴급 정지 상태와 수동 취소, 한국어 음성 미설치 처리.
- Chrome: 실제 생성 오디오의 입력 음량 측정, STT 대기 전에 마이크 트랙 종료, STT 대기 중 operator heartbeat 진행, 인식 후 자동 전송 없음, 기존 전송 버튼으로만 `agent_message`, 설정에서 장치 선택·마이크 테스트·TTS 사용, 지연 STT 중 긴급 정지 요청과 음성 취소. 실제 최종 요청 횟수와 console error 결과는 `browser-results.json`에 있다.
- AI/설정의 1320×920, 940×680, 1600×980 캡처: 수평 넘침 없음, 공통 안전 표시와 비상 정지 노출, 입력 컨트롤 접근 가능. 940×680에서는 본문을 세로로 스크롤해 전송 버튼을 사용하며 sticky 안전 헤더에 가려지지 않는지 확인한다.

`tests/test_voice_assets.py`와 기존 `tests/test_web_control_assets.py`: **3 passed**. 두 JS 문법 검사 및 `git diff --check`: exit 0. 실제 음성 인식 정확도, 시스템 음성 출력, 실제 장치 권한·분리, 하드웨어 안전 동작과 카메라·제어 주기 성능은 **미검증**이다.

기존 대화 스냅숏에는 고유 메시지 ID 없이 최근 40개의 role/content가 있다. 창이 이동한 뒤에도 질문과 답변이 모두 동일하면 새 대화와 이전 기록을 구별할 수 없다. 이 경우 과거 답변의 재생을 막도록 보수적으로 건너뛰므로 실제로 새로 발생한 동일 문답의 음성이 누락될 수 있다. 텍스트 답변은 그대로 표시한다. 이 한계와 일반적인 40개 창 이동 동작을 실제 `voice.js` 실행 테스트로 확인했다.

Impeccable detector는 한 번 실행했다. 경고 3개는 기존 숨긴 카메라 img의 src 부재, 기존 brand 하단 여백, 기존 이력의 2px 테두리이며 새 음성 UI에서 발생한 경고는 없었다. PRODUCT.md의 기존 스키마 드리프트는 수정하지 않았다.
