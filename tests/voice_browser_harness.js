'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync('python_controller/web/index.html', 'utf8');
const source = fs.readFileSync('python_controller/web/voice.js', 'utf8');

class Node {
  constructor() { this.events = {}; this.value = ''; this.textContent = ''; this.dataset = {}; this.children = []; this.hidden = false; this.checked = false; }
  addEventListener(type, fn) { (this.events[type] ??= []).push(fn); }
  dispatchEvent(event) { for (const fn of this.events[event.type] ?? []) fn(event); return true; }
  fire(type) { this.dispatchEvent({type, target: this}); }
  setAttribute(key, value) { this[key] = value; }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  focus() {}
}
const flush = async () => { for (let i = 0; i < 12; i++) await Promise.resolve(); };
function browser(options = {}) {
  const nodes = new Map();
  const node = id => { if (!nodes.has(id)) nodes.set(id, new Node()); return nodes.get(id); };
  const document = new Node();
  document.getElementById = node; document.createElement = () => new Node(); document.hidden = false;
  const window = new Node();
  const media = new Node();
  let devices = [{kind: 'audioinput', deviceId: 'mic1', label: '연결된 마이크'}];
  media.enumerateDevices = async () => devices;
  const tracks = [];
  const stream = () => {
    const track = new Node(); track.stops = 0; track.stop = () => track.stops++; tracks.push(track);
    return {getTracks: () => [track], getAudioTracks: () => [track]};
  };
  media.getUserMedia = options.permission ?? (async () => stream());
  const recorders = [];
  class Recorder extends Node {
    static isTypeSupported(type) { return type.startsWith('audio/webm'); }
    constructor(input, opts) { super(); this.mimeType = opts.mimeType; this.state = 'inactive'; recorders.push(this); }
    start() { this.state = 'recording'; }
    stop() {
      this.state = 'inactive';
      if (options.missingStop) return;
      queueMicrotask(() => {
        const event = {data: new Blob(['audio'], {type: this.mimeType})};
        this.ondataavailable?.(event); this.dispatchEvent({...event, type: 'dataavailable'});
        this.onstop?.(); this.fire('stop');
      });
    }
  }
  const contexts = [];
  class Audio {
    constructor() { this.state = 'running'; contexts.push(this); }
    createMediaStreamSource() { return {connect() {}, disconnect() {}}; }
    createAnalyser() { return {fftSize: 256, getByteTimeDomainData(data) { data.fill(160); }, disconnect() {}}; }
    close() { this.state = 'closed'; return Promise.resolve(); }
    resume() { return Promise.resolve(); }
  }
  const spoken = [];
  const speech = new Node();
  speech.cancels = 0; speech.cancel = () => speech.cancels++;
  let voices = [{lang: 'ko-KR', name: '한국어', voiceURI: 'ko-test'}];
  speech.getVoices = () => voices; speech.speak = utterance => spoken.push(utterance);
  const pending = [], requests = [], timers = new Map(); let timerId = 0;
  const context = vm.createContext({window, document, navigator: {mediaDevices: media},
    MediaRecorder: options.unsupported ? undefined : Recorder, AudioContext: Audio,
    speechSynthesis: speech, SpeechSynthesisUtterance: class { constructor(text) { this.text = text; } },
    Blob, AbortController, AbortSignal, Uint8Array, Event: class { constructor(type) { this.type = type; } },
    performance: {now: () => 500}, console,
    setTimeout(fn, delay) { const id = ++timerId; timers.set(id, {fn, delay}); return id; },
    clearTimeout(id) { timers.delete(id); },
    setInterval(fn, delay) { const id = ++timerId; timers.set(id, {fn, delay}); return id; },
    clearInterval(id) { timers.delete(id); },
    fetch(url, opts) {
      requests.push({url, opts});
      if (url === '/api/voice/status') return Promise.resolve({ok: true, json: async () => ({status: 'ready', models: {small: {ready: true, installed: true}, base: {ready: false, installed: false}}})});
      return new Promise((resolve, reject) => pending.push({resolve: text => resolve({ok: true, json: async () => ({status: 'ready', text})}), reject}));
    },
  });
  window.AudioContext = Audio; window.speechSynthesis = speech; window.SpeechSynthesisUtterance = context.SpeechSynthesisUtterance;
  vm.runInContext(source, context);
  return {node, window, document, media, tracks, contexts, recorders, pending, requests, spoken, speech, timers,
    voice: window.DIGVoice, stream, devices(value) { devices = value; }, voices(value) { voices = value; }};
}

async function check() {
  assert.match(html, /id="voice-record"[^>]*type="button"|type="button"[^>]*id="voice-record"/);
  assert.match(html, /id="plan-submit"/);
  const b = browser(); await flush();
  assert.equal(b.node('voice-state').dataset.state, 'IDLE');
  b.node('voice-record').fire('click'); await flush();
  assert.equal(b.node('voice-state').dataset.state, 'RECORDING');
  assert.ok(b.node('voice-level').value > 0, 'meter must measure captured input');
  b.node('voice-record').fire('click'); await flush();
  assert.equal(b.node('voice-state').dataset.state, 'TRANSCRIBING');
  assert.equal(b.tracks[0].stops, 1, 'microphone released before STT wait');
  assert.equal(b.contexts[0].state, 'closed');
  b.pending.shift().resolve('앞으로 10센티미터 이동해.'); await flush();
  assert.equal(b.node('prompt').value, '앞으로 10센티미터 이동해.');
  assert.equal(b.node('voice-state').dataset.state, 'READY');
  assert.ok(b.requests.every(req => req.url.startsWith('/api/voice/')), 'voice cannot send controls or approval');
  assert.equal(b.requests.at(-1).opts.headers['X-Voice-Model'], 'small');
  const timed = browser(); await flush(); timed.node('voice-record').fire('click'); await flush();
  assert.ok([...timed.timers.values()].some(timer => timer.delay === 14500), 'capture stops below decoded audio limit');
  timed.node('voice-record').fire('click'); await flush();
  [...timed.timers.values()].find(timer => timer.delay === 35000).fn();
  timed.pending.shift().resolve('기한 뒤 결과'); await flush();
  assert.equal(timed.node('prompt').value, '', 'result after client deadline cannot update input');
  assert.equal(timed.node('voice-state').dataset.state, 'ERROR');
  const noStop = browser({missingStop: true}); await flush(); noStop.node('voice-record').fire('click'); await flush();
  noStop.node('voice-record').fire('click'); await flush();
  const finalizer = [...noStop.timers.values()].find(timer => timer.delay === 3000);
  assert.ok(finalizer, 'missing recorder stop event must have bounded recovery');
  finalizer.fn(); await flush();
  assert.equal(noStop.node('voice-state').dataset.state, 'ERROR'); assert.equal(noStop.tracks[0].stops, 1);

  b.node('voice-record').fire('click'); await flush();
  b.node('voice-record').fire('click'); await flush();
  const old = b.pending.shift();
  b.node('prompt').value = '수동 입력'; b.node('prompt').fire('input');
  b.node('prompt').value = '앞으로 10센티미터 이동해.'; b.node('prompt').fire('input');
  old.resolve('뒤로 15센티미터 이동해.'); await flush();
  assert.equal(b.node('prompt').value, '앞으로 10센티미터 이동해.', 'editing back to same string still protects input');
  assert.equal(b.node('voice-result').value, '뒤로 15센티미터 이동해.');
  assert.equal(b.node('voice-result-review').hidden, false);
  b.node('voice-apply').fire('click');
  assert.equal(b.node('prompt').value, '뒤로 15센티미터 이동해.');

  b.node('voice-record').fire('click'); await flush(); b.node('voice-record').fire('click'); await flush();
  const late = b.pending.shift(); b.node('voice-cancel').fire('click');
  late.resolve('늦은 인식'); await flush();
  assert.equal(b.node('prompt').value, '뒤로 15센티미터 이동해.');
  assert.equal(b.node('voice-state').dataset.state, 'IDLE');
  b.node('voice-record').fire('click'); await flush(); b.document.hidden = true; b.document.fire('visibilitychange'); await flush();
  assert.equal(b.tracks.at(-1).stops, 1);
  assert.equal(b.node('voice-state').dataset.state, 'IDLE'); b.document.hidden = false;

  let permissionResolve;
  const delayed = browser({permission: () => new Promise(resolve => { permissionResolve = resolve; })}); await flush();
  delayed.node('voice-record').fire('click'); await flush(); delayed.node('voice-cancel').fire('click');
  permissionResolve(delayed.stream()); await flush();
  assert.equal(delayed.tracks[0].stops, 1, 'late permission stream must close');
  const denied = browser({permission: async () => { const error = new Error(); error.name = 'NotAllowedError'; throw error; }}); await flush();
  denied.node('voice-record').fire('click'); await flush();
  assert.equal(denied.node('voice-state').dataset.state, 'ERROR');
  assert.match(denied.node('voice-state').textContent, /권한/);
  const missing = browser(); missing.devices([]); await flush(); await missing.voice.refreshDevices();
  assert.match(missing.node('voice-device-status').textContent, /없|찾/);
  assert.equal(missing.node('voice-record').disabled, true);
  const unsupported = browser({unsupported: true}); await flush();
  assert.equal(unsupported.node('voice-record').disabled, true);

  const unplug = browser(); await flush(); unplug.node('voice-device').value = 'mic1';
  unplug.node('voice-record').fire('click'); await flush(); unplug.devices([]); unplug.media.fire('devicechange'); await flush();
  assert.equal(unplug.tracks[0].stops, 1); assert.equal(unplug.node('voice-state').dataset.state, 'ERROR');
  const ended = browser(); await flush(); ended.node('voice-record').fire('click'); await flush(); ended.tracks[0].fire('ended'); await flush();
  assert.equal(ended.node('voice-state').dataset.state, 'ERROR'); assert.equal(ended.tracks[0].stops, 1);

  const t = browser(); await flush();
  const history = [{role: 'user', content: '이전 질문'}, {role: 'assistant', content: '이전 답변'}];
  t.voice.observeAgent({messages: history});
  t.node('voice-tts-enabled').checked = true; t.node('voice-tts-enabled').fire('change');
  t.voice.observeAgent({messages: history, partial_reply: '일부'}); assert.equal(t.spoken.length, 0);
  const next = [...history, {role: 'user', content: '새 질문'}, {role: 'assistant', content: '완성된 답변'}];
  t.voice.observeAgent({messages: next}); t.voice.observeAgent({messages: next}); assert.equal(t.spoken.length, 1);
  t.voice.observeAgent({messages: [...next, {role: 'user', content: '재질문'}, {role: 'assistant', content: '완성된 답변'}]});
  assert.equal(t.spoken.length, 2, 'a distinct completed answer with same text is new');
  t.node('voice-record').fire('click'); await flush();
  assert.ok(t.speech.cancels > 0);
  const muted = [...next, {role: 'user', content: '녹음 중'}, {role: 'assistant', content: '읽지 않을 답변'}];
  t.voice.observeAgent({messages: muted}); assert.equal(t.spoken.length, 2);
  t.node('voice-cancel').fire('click'); await flush(); t.voice.observeAgent({messages: muted}); assert.equal(t.spoken.length, 2);
  t.voice.observeAgent({messages: []}); t.voice.observeAgent({messages: history}); assert.equal(t.spoken.length, 3, 'new post-clear completed answer allowed');
  t.voice.cancelSpeech(); assert.ok(t.speech.cancels > 1);
  t.voice.observeAgent({messages: next}, true); assert.equal(t.spoken.length, 3, 'server estop suppresses completed speech too');
  t.voices([]); t.speech.fire('voiceschanged'); t.voice.observeAgent({messages: next});
  assert.equal(t.spoken.length, 3); assert.match(t.node('voice-tts-status').textContent, /한국어/);

  const rolling = browser(); await flush();
  rolling.node('voice-tts-enabled').checked = true; rolling.node('voice-tts-enabled').fire('change');
  const forty = Array.from({length: 20}, (_, index) => [
    {role: 'user', content: `이전 질문 ${index + 1}`},
    {role: 'assistant', content: `이전 답변 ${index + 1}`},
  ]).flat();
  assert.equal(forty.length, 40);
  rolling.voice.observeAgent({messages: forty});
  assert.equal(rolling.spoken.length, 0, 'initial full 40-message history cannot replay when TTS is enabled');
  const asking = [...forty.slice(1), {role: 'user', content: '최근 창 이후의 새 질문'}];
  rolling.voice.observeAgent({messages: asking, busy: true, partial_reply: '작성 중인 조각'});
  assert.equal(rolling.spoken.length, 0, 'rolling user message and partial reply cannot speak');
  const completed = [...asking.slice(1), {role: 'assistant', content: '최근 40개 창에서 새로 완료된 답변'}];
  rolling.voice.observeAgent({messages: completed});
  assert.equal(rolling.spoken.length, 1, 'shifted 40-message window speaks the newly completed reply once');
  assert.equal(rolling.spoken[0].text, '최근 40개 창에서 새로 완료된 답변');
  rolling.voice.observeAgent({messages: completed.map(message => ({...message}))});
  assert.equal(rolling.spoken.length, 1, 'same 40-message snapshot from another poll cannot repeat speech');

  const ambiguous = browser(); await flush();
  ambiguous.node('voice-tts-enabled').checked = true; ambiguous.node('voice-tts-enabled').fire('change');
  const repeated = Array.from({length: 20}, () => [
    {role: 'user', content: '동일한 질문'}, {role: 'assistant', content: '동일한 답변'},
  ]).flat();
  ambiguous.voice.observeAgent({messages: repeated});
  const indistinguishable = [...repeated.slice(2),
    {role: 'user', content: '동일한 질문'}, {role: 'assistant', content: '동일한 답변'}];
  ambiguous.voice.observeAgent({messages: indistinguishable});
  ambiguous.voice.observeAgent({messages: indistinguishable.map(message => ({...message}))});
  assert.equal(ambiguous.spoken.length, 0,
    'without message IDs, indistinguishable repeated 40-message histories must not replay old answers');

  const long = browser(); await flush(); long.node('voice-record').fire('click'); await flush(); long.node('voice-record').fire('click'); await flush();
  long.pending.shift().resolve('가'.repeat(351)); await flush();
  assert.equal(long.node('prompt').value, ''); assert.equal(long.node('voice-result').value.length, 351);
  long.node('voice-result').value = '수정한 문장'; long.node('voice-result').fire('input'); long.node('voice-apply').fire('click');
  assert.equal(long.node('prompt').value, '수정한 문장');
  const test = browser(); await flush(); test.node('voice-mic-test').fire('click'); await flush(); test.node('voice-mic-test').fire('click'); await flush();
  assert.equal(test.tracks[0].stops, 1); assert.equal(test.requests.filter(req => req.url.includes('transcribe')).length, 0);
  const pagehide = browser(); await flush(); pagehide.node('voice-record').fire('click'); await flush(); pagehide.window.fire('pagehide'); await flush();
  assert.equal(pagehide.tracks[0].stops, 1);
  console.log('PASS voice capture, permissions, devices, lifecycle, stale/edit protection, no controls, TTS completion/dedup/conflicts/40-message rollover');
}
check().catch(error => { console.error(error); process.exitCode = 1; });
