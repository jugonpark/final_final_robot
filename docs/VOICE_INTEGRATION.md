# D.I.G. 한국어 음성 입력과 응답

Windows 관제 PC의 노트북 내장/USB 마이크를 브라우저에서 선택한다. 마이크 버튼을 한 번 누르면 녹음을 시작하고 다시 누르면 종료한다. 버튼을 계속 누르고 있을 필요는 없다. 브라우저는 오디오 인코딩 여유를 위해 14.5초에 자동 종료하며 서버는 실제 디코딩 길이 15초를 상한으로 검사한다. 상시 청취하지 않는다. 음성을 확인한 뒤 **기존 전송 버튼**을 눌러야 Agent가 입력을 받는다. 이동 계획과 운영자 실행 승인, ESP32 연결·제어권·레이더·STOP·watchdog 조건은 기존과 같다.

## 선택 설치

프로젝트 루트에서 실행한다. 음성 패키지와 모델이 없어도 기존 관제·텍스트 입력·비상 정지는 실행된다. 모델 설치 시에는 관제를 종료하고 진행한다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
.\.venv\Scripts\python.exe scripts/install_voice_models.py --model small --download
.\.venv\Scripts\python.exe scripts/install_voice_models.py --model small --check
```

경량 모델을 별도로 준비하려면 `--model base --download`를 실행한다. 모델은 프로젝트의 Git 무시 경로 `.tmp/voice-models/small` 또는 `base`에 저장된다. `.tmp` 정리 시 이 디렉터리를 보존한다. 설치 스크립트의 `--model-root`는 별도 설치 검사용이며 웹 서버 기본 경로는 바꾸지 않는다. 다른 경로로 받은 모델은 기본 경로로 배치해야 한다.

`--check`와 인자 없는 실행은 **오프라인 상태 확인만** 한다. 정상 관제 중 파일/모델을 다운로드하지 않는다. 준비 상태는 의존성 존재와 필수 로컬 파일 검사이며 실제 모델 추론 성공을 뜻하지 않는다. 미완성·손상 파일은 전사 때 정형 오류가 될 수 있으므로 설치를 다시 확인한다. small/base는 다국어 모델이다.

Windows x64 Python 3.13.14의 기존 `.venv`에 실제 설치하고 Small/Base 모델의 로컬 추론을 확인했다. 2차 검증에서 기존 RAG의 fastembed와 Hub 2.5 고정값의 충돌을 발견해 `huggingface-hub==1.33.0`으로 수정했으며 `pip check`가 통과했다. 설치기는 `snapshot_download`를 직접 사용한다. 실제 내장 마이크·한국어 TTS·카메라 동시 부하와 합성 한국어 음원의 모델 비교 결과는 [2차 검증 기록](verification/VOICE_VALIDATION.md#phase-2--실사용-검증)에 구분해 기록한다. 다양한 사람의 발화 정확도와 USB 실물 연결·분리는 별도 검증이 필요하다. 공식 근거: [Faster-Whisper](https://github.com/SYSTRAN/faster-whisper), [패키지 1.2.1](https://pypi.org/project/faster-whisper/1.2.1/), [Small 파일](https://huggingface.co/Systran/faster-whisper-small/tree/main), [Base 파일](https://huggingface.co/Systran/faster-whisper-base/tree/main).

## 실행과 사용

기존 `run_web_control.bat` 실행 경로를 유지한다. Chrome/Edge에서 실행 중인 `http://127.0.0.1:<포트>/` 관제를 사용한다. 브라우저의 마이크 권한과 Windows 개인정보 설정에서 입력 권한이 필요하다. 합성 검증은 기존 `run_web.bat` 경로를 사용하고 실제 로봇에 연결하지 않는다.

1. 설정의 음성 항목에서 시스템 기본 마이크 또는 현재 조회된 audioinput을 선택한다. 권한 허용 전 장치 이름이 제한될 수 있다. 마이크 테스트로 실제 입력 레벨을 확인한다.
2. 준비된 Small/Base 모델을 선택한다. 준비되지 않았다면 설치 안내를 따른다.
3. AI 입력 영역에서 마이크를 시작하고 종료한다. 진행 상태와 실제 입력 음량, 녹음 시간을 확인한다. 취소하면 입력을 전송하지 않고 마이크를 해제한다.
4. 전사 결과를 읽고 방향·수치·단위·부정 표현을 직접 확인하고 수정한다. 직접 입력한 글은 늦은 전사 결과로 덮어쓰지 않으며 보호된 결과는 별도로 확인해 적용한다. 350자 초과 결과는 잘라서 보내지 않고 재녹음을 요청한다.
5. 기존 전송 버튼을 누른다. 실제 이동은 기존 검토와 운영자 승인을 별도로 거친다. “긴급 정지”를 녹음한 것만으로 정지/승인 API를 자동 호출하지 않는다. 기존 비상 정지 버튼을 사용한다.
6. TTS는 사용자가 직접 켠 뒤 한국어 음성을 선택하고 음량/속도를 조절한다. 완료된 새 assistant 응답만 재생한다. 한국어 음성이 없거나 오류가 나면 텍스트 대화는 유지된다.

현재 Agent 기록은 고유 메시지 ID 없이 최근 40개의 role/content만 제공한다. 반복해서 완전히 같은 대화를 주고받아 40개 기록 전체가 이전 조회와 구분되지 않으면 새 응답인지 판별할 수 없다. 과거 기록을 다시 읽지 않도록 이 경우에는 자동 재생을 보수적으로 생략한다. 새 동일 응답의 TTS가 생략될 수 있지만 화면의 텍스트 대화는 유지된다. 메시지 ID 추가는 이번 음성 기능 범위에서 Agent를 변경하지 않고 후속 과제로 남긴다.

탭 숨김·페이지 종료·취소·장치 제거 시 마이크를 해제한다. 녹음/STT 중에는 TTS를 중지/억제하고, 비상 정지·대화 초기화·재생 취소도 처리한다. 늦은 결과는 폐기한다. 권한 거부/장치 없음/미지원 브라우저는 오류 안내 후 텍스트 입력을 계속 사용할 수 있다.

## 서버 구조와 제한

```text
Windows mic → MediaRecorder → POST /api/voice/transcribe
    → 1 isolated spawn process → bounded PyAV decode → local Faster-Whisper
    → reviewable prompt → existing agent_message → existing plan/review/approval
completed assistant messages → optional browser Korean SpeechSynthesis
```

기존 ThreadingHTTPServer에 `GET /api/voice/status`와 `POST /api/voice/transcribe`를 추가한다. 음성은 raw bytes만 받으며 JSON/multipart/파일명/경로를 받지 않는다. 정확한 loopback Host와 same-origin Origin, MIME와 실제 컨테이너 헤더를 확인한다. 지원 입력은 WebM/Opus(Chrome·Edge 우선), Ogg/Opus, WAV다. PyAV는 선택된 demuxer만 사용하므로 업로드 내용이 외부 파일/URL 플레이리스트로 처리되지 않는다.

최대 5 MiB, 실제 디코딩 15초, 업로드부터 처리까지 기본 30초다. 본문 read에도 남은 총 기한과 3초 idle timeout을 적용한다. 다른 STT가 진행 중이면 BUSY다. 작업은 제어 lock 밖 별도 프로세스에서 수행하고 IPC에는 작은 작업 설명자만 보내며 오디오는 고정 5 MiB 공유 메모리에 둔다. 디코딩 샘플 상한을 프레임마다 확인한다. 원본 녹음과 전사는 별도 영구 로그에 저장하지 않는다. 사용자가 전송한 텍스트는 기존 대화 기록 정책을 따른다.

선택한 모델은 최초 사용 때 로딩하고 동일 프로세스에서 재사용한다. CPU INT8, 2 threads, `ko`, `transcribe`, beam 3, Silero VAD, 이전 텍스트 조건부 생성 해제가 기본이다. 모델을 바꾸면 기존 모델을 해제해 하나만 보관한다. 시간 초과·프로세스 오류·종료에는 실제 프로세스를 terminate/join하고 필요 시 kill/join한다. **종료가 확인되지 않으면 슬롯을 유지**하고 새 작업을 만들지 않는다. 시간 초과 후 다음 요청은 모델을 다시 로딩한다. 공유 메모리는 완료 시 내용을 지우고 프로세스 종료 시 close/unlink한다. 서버 종료에는 공유 Qt의 server_close와 독립 웹의 finally 경로를 사용한다.

독립 웹 종료 시에는 ESTOP 요청과 엔진 종료를 음성 정리보다 먼저 수행한다. 정리 콜백은 엔진→카메라→Agent→음성 순서로 실행되며 앞 단계에 예외가 나도 나머지 자원을 정리한다. 음성 프로세스 join이 늦거나 예외를 내도 안전 정지를 뒤로 미루지 않는다.

오류 JSON은 `status`, `code`, 한국어 `error`; 성공은 `status`, `text`만 반환한다. 음성 API는 엔진이나 Agent를 호출하지 않는다. 기존 `/api/control`·`/api/draft`의 JSON 검증과 4096바이트 제한, heartbeat 제한 시간은 변경하지 않는다. STT 신뢰도 점수는 정확도 확률로 표시하지 않는다.

## 검증과 미검증

[검증 기록](verification/VOICE_VALIDATION.md), [2차 실측 재현 방법](verification/voice_phase2/README.md), [한국어 평가 케이스](verification/voice/evaluation_cases.csv)를 참고한다. 1차 fake 검증에 이어 2차에서는 실제 내장 마이크·Heami TTS·Small/Base 모델과 실제 카메라/제어 루프 부하를 측정했다. 모델 비교 음원은 합성 한국어이며 다양한 사람의 정확도가 아니다. USB 실물 분리, 실제 주변 대화·모터 소음, 장시간/실물 ESP32·모터 시험은 미검증이다. 복합 부하 초기 브라우저 로딩 실패도 남아 있어 정식 실물 연동 승인은 보류한다.

후속 작업은 운영자 녹음으로 base/small 비교와 제어·카메라 부하를 측정하는 것이다. 호출어·상시 청취·음성 자동 전송·음성 긴급 정지는 이번 범위에 포함하지 않는다.
