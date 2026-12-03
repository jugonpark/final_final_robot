"""HTTP voice boundary checks use fake transcription, never robot transport."""
import io
import json
import socket
import time
from contextlib import contextmanager
from email.message import Message
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from python_controller.web_dashboard import WebDashboard, handler


RAW = b'\x1aE\xdf\xa3audio'


def test_shared_server_queues_browser_connections_before_http_loop_starts():
    from python_controller.web_dashboard import bind_shared_web
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1',0))
        port=reservation.getsockname()[1]
    web=SimpleNamespace(voice=SimpleNamespace(status=lambda:{'status':'ready'}))
    clients=[];errors=[];statuses=[]
    with bind_shared_web(port) as server:
        server.RequestHandlerClass=handler(web,port)
        try:
            # Qt initialization can precede serve_forever; a browser opens several sockets at once.
            for _ in range(8):
                connection=HTTPConnection('127.0.0.1',port,timeout=.4)
                clients.append(connection)
                try:connection.request('GET','/api/voice/status')
                except OSError as exc:errors.append(type(exc).__name__)
        finally:
            worker=Thread(target=server.serve_forever,daemon=True);worker.start()
            for connection in clients:
                if connection.sock:
                    try:
                        response=connection.getresponse();statuses.append(response.status);response.read()
                    except OSError:pass
                connection.close()
            server.shutdown();worker.join(2)
    assert errors==[]
    assert statuses==[200]*8


def request(method='POST', path='/api/voice/transcribe', raw=RAW, headers=None, voice=None):
    service = voice or Mock()
    service.transcribe.return_value = {'status': 'ready', 'text': '앞으로 10센티미터 이동해.'}
    service.status.return_value = {'status': 'not_ready', 'busy': False, 'default_model': 'small', 'models': {}}
    web = SimpleNamespace(voice=service, agent=None, command=Mock(return_value={'message': 'ok'}), state=Mock(return_value={'ok': True}))
    value = handler(web, 8765).__new__(handler(web, 8765))
    value.headers = Message()
    actual = {'Host': '127.0.0.1:8765', 'Origin': 'http://127.0.0.1:8765',
              'Content-Type': 'audio/webm;codecs=opus', 'Content-Length': str(len(raw))}
    actual.update(headers or {})
    for key, header_value in actual.items():
        if header_value is not None:
            for item in header_value if isinstance(header_value, list) else [header_value]:
                value.headers[key] = item
    value.path = path
    value.rfile = io.BytesIO(raw)
    value.connection = Mock()
    value.close_connection = False
    output = []
    value.send_json = lambda body, status=200: output.append((status, body))
    getattr(value, 'do_' + method)()
    return output[0], web, value


def test_valid_voice_request_transcribes_without_control_or_agent():
    (status, result), web, _ = request(headers={'X-Voice-Model': 'base'})
    assert status == 200
    assert set(result) == {'status', 'text'}
    assert web.voice.transcribe.call_args.args == (RAW, 'base')
    web.command.assert_not_called()
    web.state.assert_not_called()


@pytest.mark.parametrize('headers', [{'Host': 'evil.example:8765'}, {'Host': '127.0.0.1:9999'},
                                     {'Host': ['127.0.0.1:8765', 'evil']}, {'Origin': 'http://evil.example'},
                                     {'Origin': None}, {'Origin': ['http://127.0.0.1:8765', 'http://evil']},
                                     {'Sec-Fetch-Site': 'cross-site'}])
def test_wrong_host_origin_are_rejected(headers):
    (status, result), web, _ = request(headers=headers)
    assert (status, result['code']) == (403, 'FORBIDDEN')
    web.voice.transcribe.assert_not_called()


@pytest.mark.parametrize('kind', ['application/json', 'multipart/form-data', 'text/plain',
                                 'audio/webm;filename=x.webm', 'audio/webm;codecs=unknown'])
def test_mime_allowlist(kind):
    (status, result), web, _ = request(headers={'Content-Type': kind})
    assert (status, result['code']) == (415, 'UNSUPPORTED_MEDIA')
    web.voice.transcribe.assert_not_called()


@pytest.mark.parametrize('headers,expected', [({'Content-Length': str(5 * 1024 * 1024 + 1)}, 413),
                                             ({'Content-Length': None}, 400),
                                             ({'Content-Length': '1,2'}, 400),
                                             ({'Content-Length': ['5', '5']}, 400),
                                             ({'Content-Length': '-1'}, 400),
                                             ({'Transfer-Encoding': 'chunked'}, 400),
                                             ({'Content-Disposition': 'attachment; filename=x.webm'}, 400),
                                             ({'X-Voice-Model': '../model'}, 400)])
def test_size_framing_filenames_and_model_are_rejected(headers, expected):
    (status, result), web, value = request(headers=headers)
    assert status == expected
    assert result['status'] == 'error'
    web.voice.transcribe.assert_not_called()
    assert value.close_connection


def test_short_body_and_stt_errors_are_structured():
    from python_controller.voice.transcriber import VoiceError
    (status, result), web, _ = request(headers={'Content-Length': '100'})
    assert status == 400
    assert result['code'] == 'INVALID_AUDIO'
    broken = Mock()
    broken.transcribe.side_effect = VoiceError('MODEL_ERROR')
    (status, result), web, _ = request(voice=broken)
    assert (status, result['code']) == (503, 'MODEL_ERROR')
    web.command.assert_not_called()
    assert request(path='/api/control', raw=b'{"action":"estop"}', headers={'Content-Type': 'application/json'})[0][0] == 200
    assert request(path='/api/control', raw=b'x' * 4097, headers={'Content-Type': 'application/json'})[0][0] == 400


def test_unexpected_voice_failure_is_json_and_wrong_actual_container_is_rejected():
    broken = Mock()
    broken.transcribe.side_effect = RuntimeError('internal path must not leak')
    (status, result), _, _ = request(voice=broken)
    assert (status, result['code']) == (503, 'MODEL_ERROR')
    assert 'internal path' not in result['error']
    (status, result), web, _ = request(raw=b'RIFFabcdWAVEpayload')
    assert (status, result['code']) == (400, 'INVALID_AUDIO')
    web.voice.transcribe.assert_not_called()


def test_status_missing_optional_deps_and_cross_origin():
    assert request(method='GET', path='/api/voice/status', headers={'Origin': None})[0][0] == 200
    (status, result), _, _ = request(method='GET', path='/api/voice/status', headers={'Origin': 'http://evil'})
    assert (status, result['code']) == (403, 'FORBIDDEN')


def test_slow_upload_has_total_deadline_not_only_socket_idle_timeout():
    from unittest.mock import patch
    with patch('python_controller.web_dashboard.monotonic', side_effect=[0, 31]):
        (status, result), web, _ = request()
    assert (status, result['code']) == (504, 'TIMEOUT')
    web.voice.transcribe.assert_not_called()


def test_heartbeat_and_estop_serve_while_transcriber_blocked():
    entered, release = Event(), Event()
    calls = []
    def transcribe(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return {'status': 'ready', 'text': '긴급 정지.'}
    web = SimpleNamespace(voice=SimpleNamespace(transcribe=transcribe), agent=None,
                          command=lambda value: calls.append(value['action']) or {'message': 'ok'})
    with ThreadingHTTPServer(('127.0.0.1', 0), None) as server:
        server.RequestHandlerClass = handler(web, server.server_port)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        port = server.server_port
        headers = {'Origin': f'http://127.0.0.1:{port}', 'Content-Type': 'audio/webm'}
        result = []
        def upload():
            conn = HTTPConnection('127.0.0.1', port, timeout=5)
            conn.request('POST', '/api/voice/transcribe', RAW, headers)
            result.append(conn.getresponse().status)
            conn.close()
        job = Thread(target=upload)
        job.start()
        try:
            assert entered.wait(2)
            for action in ('operator_heartbeat', 'estop'):
                conn = HTTPConnection('127.0.0.1', port, timeout=1)
                conn.request('POST', '/api/control', json.dumps({'action': action}),
                             {'Origin': f'http://127.0.0.1:{port}', 'Content-Type': 'application/json'})
                assert conn.getresponse().status == 200
                conn.close()
            assert calls == ['operator_heartbeat', 'estop']
        finally:
            release.set()
            job.join(3)
            server.shutdown()
            thread.join(2)
        assert result == [200]


def test_server_close_closes_voice_service_for_shared_lifecycle():
    from python_controller.web_dashboard import VoiceHTTPServer
    voice = Mock()
    with VoiceHTTPServer(('127.0.0.1', 0), None) as server:
        server.voice = voice
    voice.close.assert_called_once()


@contextmanager
def shutdown_console(events):
    """Only lifecycle calls are faked; never construct a robot or real HTTP server."""
    engine = Mock()
    engine.request.side_effect = lambda action: events.append(action)
    engine.close.side_effect = lambda: events.append('engine.close')
    web = Mock()
    web.close_camera.side_effect = lambda: events.append('camera.close')
    web.agent.close.side_effect = lambda: events.append('agent.close')
    web.voice.close.side_effect = lambda: events.append('voice.close')
    server = Mock(server_port=8765)
    server.__enter__ = Mock(return_value=server)
    server.__exit__ = Mock(return_value=False)
    server.serve_forever.side_effect = KeyboardInterrupt
    with patch('python_controller.web_dashboard.DashboardEngine', return_value=engine), \
            patch('python_controller.web_dashboard.WebDashboard', return_value=web), \
            patch('python_controller.web_dashboard.ThreadingHTTPServer', return_value=server):
        yield engine, web


def test_shutdown_stops_engine_before_waiting_for_voice_cleanup():
    from python_controller.config import load_config
    from python_controller.web_dashboard import run_web_dashboard
    events, results = [], []
    entered, release = Event(), Event()
    def close_voice():
        events.append('voice.close')
        entered.set()
        assert release.wait(3)
    with shutdown_console(events) as (engine, web):
        web.voice.close.side_effect = close_voice
        job = Thread(target=lambda: results.append(run_web_dashboard(load_config())))
        job.start()
        try:
            assert entered.wait(2)
            assert events[:2] == ['ESTOP', 'engine.close']
            engine.request.assert_called_once_with('ESTOP')
            engine.close.assert_called_once()
            assert job.is_alive(), 'voice cleanup is intentionally still waiting'
        finally:
            release.set()
            job.join(3)
        assert results == [0]


@pytest.mark.parametrize('failure', ['ESTOP', 'engine.close', 'camera.close', 'agent.close', 'voice.close'])
def test_shutdown_cleanup_failure_never_skips_stop_engine_or_other_resources(failure):
    from python_controller.config import load_config
    from python_controller.web_dashboard import run_web_dashboard
    events = []
    with shutdown_console(events) as (engine, web):
        target = {'ESTOP': engine.request, 'engine.close': engine.close, 'camera.close': web.close_camera,
                  'agent.close': web.agent.close, 'voice.close': web.voice.close}[failure]
        def fail(*args):
            events.append(failure)
            raise RuntimeError(failure)
        target.side_effect = fail
        with pytest.raises(RuntimeError, match=failure):
            run_web_dashboard(load_config())
        assert events == ['ESTOP', 'engine.close', 'camera.close', 'agent.close', 'voice.close']
        engine.request.assert_called_once_with('ESTOP')
        engine.close.assert_called_once()
