// Measurement only. Each clock stays in its own domain; request IDs connect events.
(() => {
  const events = window.__phase5 = [];
  const pageId = crypto.randomUUID(); let sequence = 0;
  const emit = (stage, data = {}) => events.push({stage, browser_ms: performance.now(), ...data});
  const interval = window.setInterval;
  window.setInterval = (fn, delay, ...args) => {
    if (fn.name !== 'operatorHeartbeat' || delay !== 100) return interval(fn, delay, ...args);
    const anchor = performance.now(); let index = 1;
    return interval(() => {
      const actual = performance.now(), planned = anchor + index * delay;
      const skipped = Math.max(0, Math.floor((actual - planned) / delay));
      emit('timer', {planned_ms: planned, actual_ms: actual, lag_ms: actual - planned, skipped, hidden: document.hidden});
      index += 1 + skipped; return fn(...args);
    }, delay);
  };
  const fetch = window.fetch;
  window.fetch = async (url, options = {}) => {
    if (String(url) !== '/api/control' || !String(options.body).includes('operator_heartbeat')) return fetch(url, options);
    const rid = `${pageId}-${++sequence}`, headers = new Headers(options.headers);
    headers.set('X-DIG-Trace-ID', rid);
    emit('fetch_call', {rid});
    options.signal?.addEventListener('abort', () => emit('abort', {rid, reason: String(options.signal.reason)}), {once: true});
    try {
      const response = await fetch(url, {...options, headers});
      emit('response_headers', {rid, status: response.status, echoed_id: response.headers.get('X-DIG-Trace-ID')});
      const json = response.json.bind(response);
      response.json = async () => {
        emit('body_start', {rid});
        try { const value = await json(); emit('body_end', {rid, ready: value.operator_ready}); return value; }
        catch (error) { emit('body_error', {rid, error: String(error)}); throw error; }
      };
      return response;
    } catch (error) { emit('fetch_error', {rid, error: String(error)}); throw error; }
  };
  try { new PerformanceObserver(list => list.getEntries().forEach(e => emit('longtask', {start_ms:e.startTime,duration_ms:e.duration}))).observe({type:'longtask',buffered:true}); } catch {}
})();
