# D.I.G. 음성 2차 실사용 검증 자료

최종 판정과 수치는 [VOICE_VALIDATION.md](../VOICE_VALIDATION.md#phase-2--실사용-검증)에 있다. **실제 모델+합성 음원**, **실제 마이크/카메라/OS 음성**, **모의 레이더/실물 미연결**을 구분한다. 실물 ESP32/모터와 원격 push는 사용하지 않았다. 사람의 원본 녹음/카메라 영상은 이 자료에 저장하지 않았다.

## 현재 준비 상태

기존 `.venv`에 음성 패키지를 설치했고 공식 Base/Small을 `.tmp/voice-models/`에 준비했다. Hub 2.5와 기존 fastembed의 충돌은 Hub 1.33.0 고정으로 수정했다. `.tmp`를 정리할 때 모델 경로를 보존한다.

- [환경·패키지·모델 해시](environment-models.json)
- [실제 모델의 56개 원문/전사/시간 CSV](recognition-results.csv), [요약](model-summary.json)
- [실제 마이크·TTS·권한 기록](browser-real-redacted.json), [실제 장치 설정 화면](actual-microphone-settings.png)
- [실제 카메라/제어/STT 성능](runtime-measurements.json), [실제 녹음 중 동시 동작](recording-concurrency.json)
- [생성 잡음 단독 거부](noise-only.json), [secrets.h 실패 분석](secrets-analysis.json)
- [전체 회귀 로그](regression.log), [JUnit](regression.xml), [집계](regression-summary.json)
- [변경 소스 범위](source-scope.json)

마이크 기록의 자동 주변음 전사 텍스트는 원문 정답이 없어 본문에서 제외했다. 추가 사용자 조작 녹음은 `앞으로 10cm 이동해`로 반환됐으나 원래 발화에 대한 별도 사용자 확인은 없다. TTS start/end와 실제 청취 확인도 구분한다.

## 재현

프로젝트 루트에서 아래 명령을 실행한다. 네트워크가 필요한 모델 다운로드는 설치 단계에서만 명시적으로 수행한다.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-voice.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe scripts/install_voice_models.py --model small --check
.\.venv\Scripts\python.exe scripts/install_voice_models.py --model base --check

powershell.exe -NoProfile -File docs/verification/voice_phase2/native_tts.ps1
$env:HF_HUB_OFFLINE='1'
$env:DIG_KNOWLEDGE_CLOUD='0'
.\.venv\Scripts\python.exe docs/verification/voice_phase2/model_benchmark.py
.\.venv\Scripts\python.exe docs/verification/voice_phase2/noise_only_probe.py
.\.venv\Scripts\python.exe docs/verification/voice_phase2/runtime_measure.py
.\.venv\Scripts\python.exe docs/verification/voice_phase2/runtime_measure.py --recording-check
```

`native_tts.ps1`은 한국어를 Windows PowerShell에서도 보존하도록 UTF-8 BOM을 포함한다. 생성 WAV는 `.tmp/voice-phase2/tts`에만 둔다. 모델 벤치마크는 그 합성 WAV를 사용하며 사람 발화 정확도 측정이 아니다. runtime 측정은 실제 카메라 모델과 제어 루프를 실행하므로 다른 고부하 검증을 동시에 실행하지 않는다.

## 사용자 발화·USB·청취 확인

```powershell
.\.venv\Scripts\python.exe docs/verification/voice_phase2/browser_devices.py --interactive-seconds 600
```

열린 전용 Chrome의 자동 점검이 끝나고 `USER_TEST_READY`가 출력되면 AI 탭에서 **마이크 시작 → “앞으로 10센티미터 이동해.” 발화 → 녹음 종료**를 수행한다. 정답 발화와 표시된 문장을 기록한다. “정지하지 마”, “멈춰라는 명령을 설명해 줘”도 별도 녹음으로 확인한다. 전송/승인을 누를 필요가 없다. 이 검증 서버는 실제 STT만 제공하고 로봇 제어와 입력 전송은 차단한다.

USB 마이크가 있다면 연결 후 설정에서 장치 목록을 갱신하고 명시적인 USB 항목을 선택한다. 마이크 테스트 중 실제 USB를 분리해 오류 안내/음량 초기화/트랙 해제를 확인하고, 재연결 후 직접 다시 선택한다. 이번 검증 당시 USB 입력이 없어 해당 실물 절차는 수행하지 않았다.

한국어 Heami 선택 후 재생 음성이 실제로 들리는지도 확인한다. 자동 기록의 start/end 이벤트만으로 물리 스피커 청취까지 PASS로 처리하지 않는다. 원본 마이크 오디오를 영구 보존하려면 별도의 수집/보존 범위를 정해 진행한다.

## 초기 로딩 문제와 제한

실제 카메라/제어가 이미 켜진 복합 부하에서 Chrome을 반복 로딩할 때 `app.js` 연결 거부가 재현됐다. 대기열만 늘린 비교에서는 해결되지 않아 제품 서버를 추측으로 변경하지 않았다. 초기화된 최종 녹음 실행에서 ESTOP 기능은 성공했지만 일부 아이콘 로딩 오류가 남았다. 정식 실물 운용 승인으로 간주하지 않는다.

```powershell
.\.venv\Scripts\python.exe docs/verification/voice_phase2/runtime_measure.py --startup-check --backlog 5
.\.venv\Scripts\python.exe docs/verification/voice_phase2/runtime_measure.py --startup-check --backlog 64
.\.venv\Scripts\python.exe docs/verification/voice_phase2/startup_isolation.py
```

위 `--backlog`는 비교용 검증 서버에만 적용한다. 정적 대조군은 카메라/엔진/socket guard 없이 6회 모두 초기화됐지만 복합 부하에서의 실패 원인을 완전히 분리하지는 못했다. 실패했던 초기 시험을 PASS로 합산하지 않았다. 재현 스크립트는 Python 소켓 계층에서 UDP 생성과 비-loopback TCP 연결을 차단하며, 차단된 외부 HTTPS 연결 시도는 결과 JSON에 보존했다. OS 방화벽이나 네이티브 라이브러리 전체 통신을 검사한 것은 아니며 실제 Pi/ESP32 네트워크 상태에 대한 증거가 아니다.

다양한 실제 화자, 실제 대화/모터 소음, USB 분리, 장시간 발열/메모리/지연, 최장 길이의 다양한 발화, NVIDIA 클라우드 응답과 실물 정지 지연은 후속 검증 대상으로 남긴다.
