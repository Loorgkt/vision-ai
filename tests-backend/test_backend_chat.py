"""Tests for the allowlisted OpenAI-compatible chat proxy (POST /chat/completions).

The upstream is a local mock SSE server: no network and no real model are used here.
"""
import importlib.util
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
BACKEND_FILE = ROOT / 'backend' / 'vision_backend.py'

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

backend = load('vision_backend_chat', BACKEND_FILE)

MODEL = 'nvidia/nemotron-3.5-lightning'


class MockUpstream:
    """Records requests; serves SSE for stream=true, JSON otherwise."""

    def __init__(self):
        self.requests = []
        state = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get('Content-Length', 0))
                body = json.loads(self.rfile.read(length) or b'{}')
                state.requests.append({'path': self.path, 'body': body})
                messages = body.get('messages') or [{}]
                trigger = messages[-1].get('content', '')
                if trigger == 'TRIGGER_429':
                    payload = json.dumps({'error': {'message': 'rate limited'}}).encode()
                    self.send_response(429)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                    return
                if body.get('stream'):
                    self.send_response(200)
                    self.send_header('Content-Type', 'text/event-stream')
                    self.end_headers()
                    for piece in ('Привет ', 'из ', 'мока'):
                        chunk = {'choices': [{'delta': {'content': piece}}]}
                        self.wfile.write(f'data: {json.dumps(chunk, ensure_ascii=False)}\n\n'.encode())
                        self.wfile.flush()
                    self.wfile.write(b'data: [DONE]\n\n')
                    self.wfile.flush()
                    return
                payload = json.dumps({'choices': [{'message': {'role': 'assistant', 'content': 'Привет из мока'}}]}).encode()
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        return f'http://127.0.0.1:{self.port}/v1'

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


def start_server(tmp_path, mock, origins='*'):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    token = 'chat-proxy-token-' + 'x' * 32
    env = {**os.environ, 'VISION_BACKEND_TOKEN': token,
           'VISION_ALLOWED_ORIGINS': origins, 'VISION_RATE_LIMIT': '120',
           'VISION_CHAT_UPSTREAM': mock.base}
    proc = subprocess.Popen([sys.executable, str(BACKEND_FILE), '--data-dir', str(tmp_path), '--port', str(port)],
                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert 'listening' in proc.stdout.readline()
    return proc, port, token


def request_raw(port, token, path, body, headers=None):
    hdrs = {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(f'http://127.0.0.1:{port}' + path,
                                 data=json.dumps(body).encode(), headers=hdrs, method='POST')
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def chat_body(**over):
    body = {'model': MODEL, 'messages': [{'role': 'user', 'content': 'привет'}], 'stream': True}
    body.update(over)
    return body


def test_validate_chat_body_whitelists_and_normalizes():
    body = backend.validate_chat_body(
        {'model': MODEL, 'messages': [{'role': 'user', 'content': 'hi'}], 'stream': True,
         'max_tokens': 500, 'user': 'smuggled', 'n': 5}, {MODEL})
    assert set(body) == {'model', 'messages', 'stream', 'max_tokens'}
    assert body['messages'] == [{'role': 'user', 'content': 'hi'}]
    assert body['stream'] is True


def test_validate_chat_body_rejects_bad_input():
    with pytest.raises(ValueError):
        backend.validate_chat_body({'model': 'gpt-9000', 'messages': [{'role': 'user', 'content': 'x'}]}, {MODEL})
    with pytest.raises(ValueError):
        backend.validate_chat_body({'model': MODEL, 'messages': 'nope'}, {MODEL})
    with pytest.raises(ValueError):
        backend.validate_chat_body({'model': MODEL, 'messages': [{'role': 'tool', 'content': 'x'}]}, {MODEL})
    with pytest.raises(ValueError):
        backend.validate_chat_body({'model': MODEL, 'messages': [{'role': 'user', 'content': 'x', 'name': 'y'}]}, {MODEL})
    with pytest.raises(ValueError):
        backend.validate_chat_body({'model': MODEL, 'messages': [{'role': 'user', 'content': 'x'}], 'max_tokens': 99999}, {MODEL})
    with pytest.raises(ValueError):
        backend.validate_chat_body({'model': MODEL, 'messages': [{'role': 'user', 'content': 'x'}], 'temperature': True}, {MODEL})


def test_streaming_passthrough(tmp_path):
    mock = MockUpstream()
    proc, port, token = start_server(tmp_path, mock)
    try:
        status, raw, headers = request_raw(port, token, '/chat/completions', chat_body())
        assert status == 200
        assert headers.get('Content-Type', '').startswith('text/event-stream')
        text = raw.decode('utf-8')
        assert 'data: ' in text and 'data: [DONE]' in text and 'Привет ' in text
    finally:
        proc.terminate(); proc.wait(timeout=10); mock.stop()


def test_v1_alias_and_json_response(tmp_path):
    mock = MockUpstream()
    proc, port, token = start_server(tmp_path, mock)
    try:
        status, raw, headers = request_raw(port, token, '/v1/chat/completions',
                                           chat_body(stream=False))
        assert status == 200
        assert headers.get('Content-Type', '').startswith('application/json')
        assert json.loads(raw)['choices'][0]['message']['content'] == 'Привет из мока'
    finally:
        proc.terminate(); proc.wait(timeout=10); mock.stop()


def test_chat_is_keyless_and_allowlisted(tmp_path):
    mock = MockUpstream()
    proc, port, token = start_server(tmp_path, mock)
    try:
        # chat needs NO API key (free model; rate-limited proxy)
        req = urllib.request.Request(f'http://127.0.0.1:{port}/chat/completions',
                                     data=json.dumps(chat_body()).encode(), method='POST')
        with urllib.request.urlopen(req, timeout=30) as response:
            assert response.status == 200
        # ...but the model allowlist still applies
        status, raw, _ = request_raw(port, token, '/chat/completions', chat_body(model='gpt-9000'))
        assert status == 400 and b'allowlist' in raw
        # and job routes remain protected by the backend token
        req = urllib.request.Request(f'http://127.0.0.1:{port}/jobs',
                                     data=json.dumps({'kind': 'validate_project',
                                                      'payload': {'files': []}}).encode(),
                                     method='POST')
        try:
            with urllib.request.urlopen(req, timeout=30) as response:
                assert response.status != 200
        except urllib.error.HTTPError as error:
            assert error.code == 401
    finally:
        proc.terminate(); proc.wait(timeout=10); mock.stop()


def test_upstream_429_forwarded(tmp_path):
    mock = MockUpstream()
    proc, port, token = start_server(tmp_path, mock)
    try:
        status, raw, _ = request_raw(port, token, '/chat/completions',
                                     chat_body(messages=[{'role': 'user', 'content': 'TRIGGER_429'}], stream=False))
        assert status == 429
        assert 'rate limited' in raw.decode('utf-8')
    finally:
        proc.terminate(); proc.wait(timeout=10); mock.stop()


def test_upstream_sees_only_whitelisted_body(tmp_path):
    mock = MockUpstream()
    proc, port, token = start_server(tmp_path, mock)
    try:
        status, _, _ = request_raw(port, token, '/chat/completions',
                                   chat_body(stream=False, user='smuggled', n=3))
        assert status == 200
        forwarded = mock.requests[-1]['body']
        assert set(forwarded) == {'model', 'messages', 'stream'}
        assert mock.requests[-1]['path'].endswith('/chat/completions')
    finally:
        proc.terminate(); proc.wait(timeout=10); mock.stop()


def test_cors_headers_on_chat(tmp_path):
    mock = MockUpstream()
    proc, port, token = start_server(tmp_path, mock, origins='*')
    try:
        status, _, headers = request_raw(port, token, '/chat/completions', chat_body(stream=False),
                                         headers={'Origin': 'https://loorgkt.github.io'})
        assert status == 200
        assert headers.get('Access-Control-Allow-Origin') == '*'
    finally:
        proc.terminate(); proc.wait(timeout=10); mock.stop()
