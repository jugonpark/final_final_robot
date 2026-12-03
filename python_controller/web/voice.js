'use strict';

(() => {
  const el = id => document.getElementById(id);
  const field = el('prompt');
  if (!field || !el('voice-record')) return;
  const media = navigator.mediaDevices;
  const synthesis = window.speechSynthesis;
  const Audio = window.AudioContext || window.webkitAudioContext;
  const supported = Boolean(media?.getUserMedia && media?.enumerateDevices &&
    typeof MediaRecorder !== 'undefined' && Audio);
  const mime = supported ? ['audio/webm;codecs=opus', 'audio/webm', 'audio/ogg;codecs=opus']
    .find(type => MediaRecorder.isTypeSupported(type)) : null;
  const labels = {IDLE: '음성 입력 대기', REQUESTING_PERMISSION: '마이크 권한 요청 중',
    RECORDING: '녹음 중', TRANSCRIBING: '한국어 음성 인식 중', READY: '인식 완료 · 내용을 확인하고 전송하세요', ERROR: '음성 입력 오류'};
  let state = 'IDLE';
  let stateDetail = labels.IDLE;
  let generation = 0;
  let revision = 0;
  let session = null;
  let request = null;
  let requestTimer = null;
  let deviceCount = null;
  let deviceRevision = 0;
  let readiness = null;
  let speechHistory = null;
  let koreanVoices = [];
  let speechGeneration = 0;
  el('voice-model').value = 'small';
  el('voice-tts-volume').value = '0.8';
  el('voice-tts-rate').value = '1';
  el('voice-tts-enabled').checked = false;

  function active() { return ['REQUESTING_PERMISSION', 'RECORDING', 'TRANSCRIBING'].includes(state); }
  function render(next = state, detail = null) {
    stateDetail = detail ?? (next === state ? stateDetail : labels[next]);
    state = next;
    el('voice-state').dataset.state = state;
    el('voice-state').textContent = stateDetail;
    const unavailable = !mime || deviceCount === 0;
    const unready = readiness && !readiness.models?.[el('voice-model').value]?.ready;
    el('voice-record').disabled = unavailable || state === 'REQUESTING_PERMISSION' || state === 'TRANSCRIBING' || (unready && state !== 'RECORDING');
    el('voice-record').textContent = state === 'RECORDING' ? '녹음 종료' : '마이크 시작';
    el('voice-record').setAttribute('aria-pressed', String(state === 'RECORDING' && !session?.test));
    el('voice-cancel').hidden = !active();
    el('voice-test-cancel').hidden = !active();
    el('voice-device').disabled = active();
    el('voice-model').disabled = active();
    el('voice-mic-test').disabled = unavailable || state === 'REQUESTING_PERMISSION' || state === 'TRANSCRIBING';
    el('voice-mic-test').textContent = state === 'RECORDING' && session?.test ? '테스트 종료' : '마이크 테스트';
    el('voice-tts-stop').disabled = !synthesis;
    el('voice-settings-state').textContent = el('voice-state').textContent;
  }

  function cancelSpeech() {
    speechGeneration++;
    try { synthesis?.cancel(); } catch { /* Text remains available if speech is unavailable. */ }
  }

  function release(current) {
    if (!current || current.released) return;
    current.released = true;
    clearInterval(current.meter);
    clearTimeout(current.limit);
    current.stream?.getTracks().forEach(track => track.stop());
    try { current.source?.disconnect(); current.analyser?.disconnect(); } catch { /* Already disconnected. */ }
    if (current.audio) void current.audio.close().catch(() => {});
    el('voice-level').value = 0;
    el('voice-test-level').value = 0;
  }

  function cancel(reason = '') {
    generation++;
    const current = session;
    session = null;
    request?.abort(); request = null;
    clearTimeout(requestTimer); requestTimer = null;
    clearTimeout(current?.finalizer);
    if (current?.recorder) {
      current.recorder.onstop = null;
      current.recorder.ondataavailable = null;
      if (current.recorder.state !== 'inactive') {
        try { current.recorder.stop(); } catch { /* Track may have ended first. */ }
      }
    }
    release(current);
    el('voice-result-review').hidden = true;
    cancelSpeech();
    render('IDLE', reason || labels.IDLE);
  }

  function fail(error) {
    cancel();
    render('ERROR', error);
  }

  async function refreshDevices() {
    if (!supported) {
      render('ERROR', '이 브라우저에서는 마이크를 사용할 수 없습니다. 로컬 주소의 Chrome 또는 Edge를 사용하세요.');
      el('voice-device-status').textContent = '마이크 장치 목록을 사용할 수 없습니다.';
      return;
    }
    const version = ++deviceRevision;
    try {
      const devices = (await media.enumerateDevices()).filter(device => device.kind === 'audioinput');
      if (version !== deviceRevision) return;
      const selected = el('voice-device').value;
      const removed = selected && !devices.some(device => device.deviceId === selected);
      deviceCount = devices.length;
      const options = [Object.assign(document.createElement('option'), {value: '', textContent: '시스템 기본 마이크'})];
      for (const [index, device] of devices.entries()) {
        if (!device.deviceId || device.deviceId === 'default') continue;
        options.push(Object.assign(document.createElement('option'), {value: device.deviceId,
          textContent: device.label || `연결된 오디오 입력 ${index + 1} · 권한 허용 후 이름 표시`}));
      }
      el('voice-device').replaceChildren(...options);
      el('voice-device').value = removed ? '' : selected;
      el('voice-device-status').textContent = devices.length ?
        `${devices.length}개 오디오 입력 감지 · 장치 이름은 마이크 권한 허용 후 표시됩니다.` : '연결된 마이크를 찾지 못했습니다. 장치를 연결한 뒤 다시 확인하세요.';
      if ((removed || !devices.length) && active()) fail('녹음 마이크 연결이 해제되었습니다. 장치를 다시 선택하세요.');
      else render();
    } catch {
      el('voice-device-status').textContent = '장치 목록을 읽지 못했습니다. 브라우저의 마이크 권한을 확인하세요.';
    }
  }

  async function refreshStatus() {
    try {
      const response = await fetch('/api/voice/status', {cache: 'no-store', signal: AbortSignal.timeout(2500)});
      const data = await response.json();
      if (!response.ok) throw new Error(data.error || '음성 서비스 상태 확인 실패');
      readiness = data;
      const selected = data.models?.[el('voice-model').value];
      el('voice-model-status').textContent = selected?.ready ?
        '로컬 파일·의존성 준비됨 · CPU INT8 / 2스레드 · 첫 인식 시 모델 로딩' :
        `음성 인식 준비 필요 · ${selected?.reason || '선택 모델과 requirements-voice.txt를 설치한 뒤 상태를 다시 확인하세요.'}`;
      render();
    } catch (error) {
      el('voice-model-status').textContent = `${error.message} · 기존 텍스트 입력은 사용할 수 있습니다.`;
    }
  }

  function review(text, detail) {
    el('voice-result').value = text;
    el('voice-result-review').hidden = false;
    el('voice-apply').disabled = !text.trim() || text.length > 350;
    render('READY', detail);
  }

  function applyResult() {
    const text = el('voice-result').value.trim();
    if (!text || text.length > 350) return;
    field.value = text;
    field.dispatchEvent(new Event('input', {bubbles: true}));
    field.focus();
    el('voice-result-review').hidden = true;
    render('READY');
  }

  async function transcribe(current) {
    if (current.id !== generation) return;
    const audio = new Blob(current.chunks, {type: current.recorder.mimeType || mime});
    current.chunks = [];
    if (!audio.size) return fail('녹음된 오디오가 없습니다. 다시 녹음하세요.');
    if (audio.size > 5 * 1024 * 1024) return fail('오디오가 5MB를 넘었습니다. 더 짧게 녹음하세요.');
    const controller = new AbortController();
    request = controller;
    requestTimer = setTimeout(() => controller.abort(), 35000);
    render('TRANSCRIBING');
    try {
      const response = await fetch('/api/voice/transcribe', {method: 'POST',
        headers: {'Content-Type': audio.type, 'X-Voice-Model': current.model},
        body: audio, signal: controller.signal, cache: 'no-store'});
      const data = await response.json();
      if (current.id !== generation) return;
      if (controller.signal.aborted) throw Object.assign(new Error('음성 인식 제한 시간 초과'), {name: 'AbortError'});
      if (!response.ok || data.status !== 'ready') throw new Error(data.error || '음성을 인식하지 못했습니다. 다시 녹음하세요.');
      if (typeof data.text !== 'string' || !data.text.trim()) throw new Error('인식된 말이 없습니다. 마이크와 주변 소음을 확인하세요.');
      if (data.text.length > 350) review(data.text, '인식 결과가 350자를 넘었습니다. 결과를 수정하거나 짧게 다시 녹음하세요.');
      else if (revision !== current.revision || field.value !== current.input) review(data.text, '입력 중인 글을 보존했습니다. 인식 결과를 확인하고 적용하세요.');
      else {
        el('voice-result').value = data.text;
        applyResult();
      }
    } catch (error) {
      if (current.id !== generation) return;
      fail(error.name === 'AbortError' ? '음성 인식 대기 시간이 초과되었습니다. 잠시 후 다시 시도하세요.' : error.message);
    } finally {
      if (request === controller) {
        clearTimeout(requestTimer); requestTimer = null; request = null;
        session = null;
      }
    }
  }

  function finishRecording() {
    const current = session;
    if (state !== 'RECORDING' || !current) return;
    render(current.test ? 'READY' : 'TRANSCRIBING', current.test ? '마이크 테스트 완료 · 녹음은 전송하지 않았습니다.' : '한국어 음성 인식 중');
    current.finalizer = setTimeout(() => {
      if (current.id === generation) fail('녹음 종료 응답이 없습니다. 마이크를 해제했습니다. 다시 녹음하세요.');
    }, 3000);
    try { current.recorder.stop(); }
    catch { return fail('녹음을 종료할 수 없습니다. 마이크를 다시 선택하세요.'); }
    release(current);
  }

  async function start(test = false) {
    if (state === 'RECORDING') return finishRecording();
    if (active() || !mime || document.hidden || deviceCount === 0) return;
    cancel();
    const current = {id: generation, revision, input: field.value, test,
      model: el('voice-model').value, chunks: [], released: false};
    session = current;
    render('REQUESTING_PERMISSION');
    try {
      const deviceId = el('voice-device').value;
      const stream = await media.getUserMedia({audio: deviceId ? {deviceId: {exact: deviceId}} : true});
      if (current.id !== generation || document.hidden) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      current.stream = stream;
      for (const track of stream.getAudioTracks()) track.addEventListener('ended', () => {
        if (session === current && !current.released) fail('마이크 연결이 끊겼습니다. 장치를 다시 선택하세요.');
      });
      current.audio = new Audio();
      await current.audio.resume();
      if (current.id !== generation) return release(current);
      current.source = current.audio.createMediaStreamSource(stream);
      current.analyser = current.audio.createAnalyser();
      current.analyser.fftSize = 256;
      current.source.connect(current.analyser);
      current.recorder = new MediaRecorder(stream, {mimeType: mime});
      current.recorder.ondataavailable = event => {
        if (current.id === generation && event.data.size) current.chunks.push(event.data);
      };
      current.recorder.onerror = () => { if (current.id === generation) fail('녹음 오류가 발생했습니다. 다시 녹음하세요.'); };
      current.recorder.onstop = () => {
        clearTimeout(current.finalizer);
        if (current.id !== generation) return;
        release(current);
        if (current.test) { session = null; render('READY', '마이크 테스트 완료 · 녹음은 전송하지 않았습니다.'); }
        else void transcribe(current);
      };
      const samples = new Uint8Array(current.analyser.fftSize);
      const began = performance.now();
      const meter = () => {
        current.analyser.getByteTimeDomainData(samples);
        const power = samples.reduce((sum, sample) => sum + ((sample - 128) / 128) ** 2, 0) / samples.length;
        const level = Math.min(1, Math.sqrt(power) * 3);
        el('voice-level').value = level;
        el('voice-test-level').value = level;
        const elapsed = Math.min(15, (performance.now() - began) / 1000).toFixed(1);
        el('voice-time').textContent = `${elapsed} / 15초`;
        el('voice-test-time').textContent = `${elapsed} / 15초`;
      };
      current.recorder.start(250);
      render('RECORDING', test ? '마이크 테스트 중 · 음량을 확인하세요' : labels.RECORDING);
      meter();
      current.meter = setInterval(meter, 100);
      // Leave encoder/frame scheduling headroom below the server's decoded 15-second limit.
      current.limit = setTimeout(finishRecording, 14500);
      void refreshDevices();
    } catch (error) {
      if (current.id !== generation) return;
      const messages = {NotAllowedError: '마이크 권한이 거부되었습니다. 주소 표시줄의 사이트 권한을 허용하세요.',
        NotFoundError: '사용할 마이크가 없습니다. 장치를 연결하세요.',
        NotReadableError: '마이크를 열 수 없습니다. 다른 앱의 마이크 사용을 확인하세요.',
        OverconstrainedError: '선택한 마이크를 찾지 못했습니다. 장치를 다시 선택하세요.'};
      fail(messages[error.name] || '마이크 녹음을 시작하지 못했습니다. 장치와 브라우저 권한을 확인하세요.');
    }
  }

  function refreshVoices() {
    const selected = el('voice-tts-voice').value;
    koreanVoices = (synthesis?.getVoices() || []).filter(voice => /^ko(?:-|_)?/i.test(voice.lang));
    el('voice-tts-voice').replaceChildren(...koreanVoices.map(voice => Object.assign(document.createElement('option'),
      {value: voice.voiceURI, textContent: `${voice.name} · ${voice.lang}`})));
    el('voice-tts-voice').value = koreanVoices.some(voice => voice.voiceURI === selected) ? selected : (koreanVoices[0]?.voiceURI || '');
    el('voice-tts-enabled').disabled = !synthesis || typeof window.SpeechSynthesisUtterance === 'undefined';
    el('voice-tts-status').textContent = koreanVoices.length ? '새로 완료된 AI 답변만 읽습니다. 처음에는 꺼져 있습니다.' :
      '한국어 음성이 없습니다. Windows 언어 설정에서 한국어 음성을 설치하세요. 텍스트 대화는 계속 사용할 수 있습니다.';
    if (!koreanVoices.length) cancelSpeech();
  }

  function observeAgent(agent, stopped = false) {
    if (!agent) { speechHistory = null; cancelSpeech(); return; }
    const messages = (agent.messages || []).map(row => ({role: row.role, content: row.content}));
    const keys = messages.map(row => JSON.stringify(row));
    if (speechHistory === null) { speechHistory = keys; return; }
    let overlap = Math.min(speechHistory.length, keys.length);
    while (overlap && speechHistory.slice(-overlap).some((key, i) => key !== keys[i])) overlap--;
    // Without server message IDs, a replaced non-overlapping history is seeded conservatively.
    const additions = overlap || speechHistory.length === 0 ? messages.slice(overlap) : [];
    speechHistory = keys;
    if (!keys.length || stopped) cancelSpeech();
    if (stopped || !el('voice-tts-enabled').checked || active() || document.hidden || !synthesis || !koreanVoices.length) return;
    const voice = koreanVoices.find(item => item.voiceURI === el('voice-tts-voice').value) || koreanVoices[0];
    for (const message of additions) {
      if (message.role !== 'assistant' || typeof message.content !== 'string' || !message.content.trim()) continue;
      const utterance = new window.SpeechSynthesisUtterance(message.content);
      utterance.lang = 'ko-KR'; utterance.voice = voice;
      utterance.volume = Number(el('voice-tts-volume').value);
      utterance.rate = Number(el('voice-tts-rate').value);
      const version = speechGeneration;
      utterance.onerror = event => {
        if (version === speechGeneration && !['canceled', 'interrupted'].includes(event.error)) {
          el('voice-tts-status').textContent = '음성 재생에 실패했습니다. 텍스트 답변을 확인하세요.';
        }
      };
      try { synthesis.speak(utterance); }
      catch { el('voice-tts-status').textContent = '음성 재생을 시작하지 못했습니다. 텍스트 답변을 확인하세요.'; }
    }
  }

  field.addEventListener('input', () => { revision++; });
  el('voice-record').addEventListener('click', () => { void start(); });
  el('voice-mic-test').addEventListener('click', () => { void start(true); });
  el('voice-cancel').addEventListener('click', () => cancel('음성 입력을 취소했습니다.'));
  el('voice-test-cancel').addEventListener('click', () => cancel('음성 입력을 취소했습니다.'));
  el('voice-apply').addEventListener('click', applyResult);
  el('voice-result').addEventListener('input', () => {
    el('voice-apply').disabled = !el('voice-result').value.trim() || el('voice-result').value.length > 350;
  });
  el('voice-refresh').addEventListener('click', () => { void refreshDevices(); void refreshStatus(); refreshVoices(); });
  el('voice-model').addEventListener('change', () => { void refreshStatus(); });
  el('voice-tts-enabled').addEventListener('change', cancelSpeech);
  el('voice-tts-stop').addEventListener('click', cancelSpeech);
  media?.addEventListener?.('devicechange', () => { void refreshDevices(); });
  synthesis?.addEventListener?.('voiceschanged', refreshVoices);
  document.addEventListener('visibilitychange', () => { if (document.hidden) cancel('화면이 숨겨져 마이크를 해제했습니다.'); });
  window.addEventListener('pagehide', () => cancel());
  window.DIGVoice = {observeAgent, cancel, cancelSpeech, refreshDevices};
  render();
  refreshVoices();
  void refreshDevices();
  void refreshStatus();
})();
