# D.I.G. Voice Integration Implementation Plan

> For agentic workers: implement the assigned isolated backend/frontend slices, then run independent tests and review. Checkboxes record actual work, not intended results.

**Goal:** Windows PC 마이크의 한국어 STT와 사용자가 켠 한국어 TTS를 기존 웹 중앙관제에 추가한다.

**Architecture:** 브라우저가 최대 15초를 녹음하고 raw audio를 기존 ThreadingHTTPServer로 업로드한다. 단일 별도 프로세스가 로컬 Faster-Whisper로 전사한다. 텍스트는 확인 가능한 prompt에만 들어가며 전송·계획·승인은 기존 Agent 경로를 따른다.

**Tech stack:** getUserMedia, MediaRecorder, AudioContext analyser, Faster-Whisper 1.2.1, CPU INT8/2 threads, Silero VAD, SpeechSynthesis, 기존 Python HTTP/Agent/UDP.

**Spec:** 사용자가 제공한 “D.I.G. 로봇 중앙관제 음성인식 시스템 구현” 1–15절 전체.

## Baseline and source analysis (2026-12-02)

- Branch `codex/grounded-rag-v3`, HEAD `59ae567`, initial worktree clean. Delivery remote is `jugonpark/final_final_robot`; no push is authorized.
- Windows `.venv`: Python 3.13.14, pytest 9.1.1; optional `faster_whisper` and `av` absent before work.
- Full baseline: **407 passed, 2 failed, 2 skipped, 505 subtests passed**, 148.10s, exit 1. Evidence: original checkout `.tmp/voice-baseline/pytest.log` and `pytest.xml`.
- Existing `test_reference_provenance_and_no_copied_credentials` fails because ignored local `secrets.h` exists. Its contents were not read and it is not deleted by this work.
- Existing calibration provenance test failed due to inherited malformed Git environment (`GIT_CONFIG_VALUE_0` missing). Scoped `GIT_CONFIG_COUNT=0` rerun: **1 passed**, 5.12s. No user Git settings changed.
- Read requested README/PRODUCT/DESIGN, web assets, web_dashboard/dashboard_runtime, Agent/intent, safety_supervisor/ControlLease, schema and existing web/Agent tests. HTTP handlers already have a static allowlist, same-origin Host checks and JSON limits. Voice receives its own upload route; the 4096-byte control/draft limit remains.
- PRODUCT/DESIGN describe a Qt-oriented earlier UI; current web already has shared/browser_control approvals. The schema doc's Qt-only approval wording is stale. Actual safety checks take precedence, with no new approval path.
- Agent completion is `messages` containing role/content with a rolling 40-message limit; SSE partial_reply is separate. TTS must seed history and handle overlap rather than read stream chunks.
- Shared Qt `ExitStack` shuts down its HTTP server. Voice cleanup must run for standalone and shared servers.
- Integration regression check found that eight existing `PROGRAM_KNOWLEDGE` evidence entries bind the entire README hash. An optional voice-guide link changed that hash even though cited excerpts were unchanged, causing structured program answers to become partial. The README addition was removed and its bytes restored exactly from `59ae567`; catalog hashes/approvals and RAG verification remain unchanged. Voice installation instructions live in `docs/VOICE_INTEGRATION.md`.
- Review found standalone shutdown called optional voice cleanup before ESTOP/engine close. A failing regression pinned this order and cleanup exceptions. The fix uses stdlib ExitStack to request ESTOP first, then always attempt engine, camera, Agent and voice cleanup in that order. Python 3.13.14 ThreadingHTTPServer has daemon_threads=True; the existing factory remains intact.
- TTS cannot distinguish a new identical exchange from unchanged history when the entire 40-entry role/content window is identical and there are no message IDs. Conservatively skip ambiguous playback; document this limitation without changing Agent IDs in this slice.

## Global constraints

- No firmware, PID/GPIO, radar policy, UDP, ControlLease, Agent/LLM settings changes. No hardware connection or motor tests.
- No auto-send, auto-approval, wake-word or always-listening; voice emergency stop is a later feature.
- 5 MiB upload, actual decoded audio <=15 seconds, 30-second processing deadline, one STT worker.
- No runtime model download or persistent audio. No fabricated recording/performance results.
- No engine control_lock during model/decode/STT/status. Timeout releases capacity only after the real worker has stopped.

## Review focus

1. Late permission/STT results after cancel/hidden/device removal must not revive capture or overwrite edits.
2. Timeout or shutdown must not leave unlimited workers; upload expansion and slow body reads are bounded.
3. Host/Origin, MIME and body framing are validated independently of existing JSON APIs.
4. Completed replies only, no history replay; recording/transcribing/estop/reset cancels speech.
5. Optional missing dependencies/model errors and delayed/raising voice shutdown must leave heartbeat, text, estop and existing approvals available; stop/engine close precede optional cleanup.

## Ownership and implementation sequence

### Backend (`.tmp/voice-backend`)

- [x] Preserve status and obtain baseline before implementing.
- [x] Write this plan before product code.
- [x] Add failing fake-model/decoder/worker tests, then STT adapter and single process service.
- [x] Add failing API tests, then isolated voice routes, allowlist and server lifecycle cleanup.
- [x] Validate pinned Windows cp313 wheels and isolated dependency imports/real decode; no speech models downloaded.
- [x] Write install/run guide, evaluation matrix and honest validation report.

Owns `voice/**`, `web_dashboard.py`, optional minimal Qt server cleanup, requirements/script, `test_voice.py`, `test_voice_api.py` and voice docs/evaluation data. README is preserved byte-for-byte at the original revision because its approved source hash is used by existing RAG.

### Frontend (`.tmp/voice-frontend`)

- [x] Add failing executable JS lifecycle/TTS tests, including 40-message history rollover.
- [x] Keep Blue UI; add mic controls/settings, device selection, level/time and protected transcript review.
- [x] Use existing agent submit and explicit send button; add user-enabled Korean TTS hooks.
- [x] Run browser fake-device checks and save AI/settings screenshots at required sizes.

Owns web HTML/CSS/app.js/voice.js, voice asset/browser tests and `docs/verification/voice_ui/**` only.

## Shared API contract

`GET /api/voice/status` returns `{status,busy,default_model:"small",models:{small:{installed,ready,reason},base:{...}}}`. Ready means dependency/local-file preflight, not measured inference success.

`POST /api/voice/transcribe` accepts raw audio bytes and optional `X-Voice-Model: small|base`. It accepts no file name/path, multipart or JSON. Default is small. Successful result: `{status:"ready",text:"..."}`. Errors: `{status:"error",code:"...",error:"한국어 안내"}` with INVALID_AUDIO 400, FORBIDDEN 403, TOO_LARGE 413, UNSUPPORTED_MEDIA 415, TOO_LONG/EMPTY_TRANSCRIPT/TEXT_TOO_LONG 422, BUSY 429, NOT_READY 503, TIMEOUT 504, CLOSED 503.

`window.DIGVoice` exposes `observeAgent(agent)`, `cancel(reason)` and `cancelSpeech()`; app hooks are optional to preserve existing standalone asset mocks.

## Verification

Use original checkout `.venv/Scripts/python.exe` with `QT_QPA_PLATFORM=offscreen`, `DIG_KNOWLEDGE_CLOUD=0`, `GIT_CONFIG_COUNT=0`.

```powershell
python -m pytest -q tests/test_voice.py tests/test_voice_api.py tests/test_voice_assets.py
python -m pytest -q tests/test_web_dashboard.py tests/test_web_control_assets.py tests/test_web_control_runtime.py tests/test_unified_agent.py
python -m pytest -q
node --check python_controller/web/voice.js
node --check python_controller/web/app.js
```

Final integrated verification completed on 2026-12-02: **462 passed, 1 failed, 1 skipped, 505 subtests passed**, 172.85s. All **53 new voice tests** and the **81 tests in the four requested existing regression files** passed in that full run. The remaining failure is the baseline firmware provenance check for the existing ignored `secrets.h`; it was not read or deleted. The final run used scoped loopback permission and `QT_QPA_PLATFORM=offscreen`, `DIG_KNOWLEDGE_CLOUD=0`, `GIT_CONFIG_COUNT=0`.

The initial README/RAG source-hash regression was resolved by restoring README exactly, without changing the RAG validator or catalog. Review also found and resolved shutdown cleanup ordering; ESTOP and engine shutdown now precede voice cleanup, with six new exception/order tests. The integrated synthetic Chrome scenario, actual PyAV synthetic decoding, and optional-dependency-missing probe passed. See [the final validation record](verification/VOICE_VALIDATION.md) and [changed files](verification/voice/CHANGED_FILES.md).

No actual Korean audio exists: base/small accuracy, real microphone/OS speech, CPU/RAM, camera FPS, control-cycle impact and physical hardware remain unverified. Implementation and automated checks are complete; actual recording/performance acceptance remains a separate measurement task.
