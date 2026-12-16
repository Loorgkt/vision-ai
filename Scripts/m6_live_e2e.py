#!/usr/bin/env python3
"""M6 live end-to-end: real PWA UI -> test HTTPS gateway -> real loopback backend
-> real free model -> creator build with REAL checks -> result rendered in UI.

Manual verification script (needs network for the model). Not a production gateway.
"""
from http.server import BaseHTTPRequestHandler, SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import json
import os
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
TOKEN = 'm6-live-token-' + 'x' * 40


def main():
    subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
                    '-subj', '/CN=localhost', '-keyout', '/tmp/m6key.pem', '-out', '/tmp/m6cert.pem'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        backend_port = s.getsockname()[1]
    proc = subprocess.Popen([sys.executable, str(ROOT / 'backend' / 'vision_backend.py'),
                             '--data-dir', '/tmp/m6-backend-state', '--port', str(backend_port)],
                            env={**os.environ, 'VISION_BACKEND_TOKEN': TOKEN},
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert 'listening' in proc.stdout.readline()

    class PWA(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(ROOT / 'web'), **kwargs)
        def log_message(self, *args):
            pass

    pwa = ThreadingHTTPServer(('127.0.0.1', 0), PWA)
    origin = f'http://127.0.0.1:{pwa.server_port}'

    class Gateway(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def cors(self):
            self.send_header('Access-Control-Allow-Origin', origin)
            self.send_header('Access-Control-Allow-Headers', 'authorization,content-type,idempotency-key')
            self.send_header('Access-Control-Allow-Methods', 'GET,POST,DELETE,OPTIONS')
        def do_OPTIONS(self):
            self.send_response(204); self.cors(); self.end_headers()
        def forward(self):
            if self.headers.get('Origin') != origin:
                self.send_error(403); return
            length = int(self.headers.get('Content-Length', '0'))
            body = self.rfile.read(length) if length else None
            headers = {k: v for k, v in self.headers.items()
                       if k.lower() in ('authorization', 'content-type', 'idempotency-key')}
            req = urllib.request.Request(f'http://127.0.0.1:{backend_port}' + self.path,
                                         data=body, headers=headers, method=self.command)
            try:
                with urllib.request.urlopen(req, timeout=15) as resp:
                    status, content = resp.status, resp.read()
            except urllib.error.HTTPError as e:
                status, content = e.code, e.read()
            self.send_response(status); self.cors()
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers(); self.wfile.write(content)
        do_GET = forward; do_POST = forward; do_DELETE = forward

    gateway = ThreadingHTTPServer(('127.0.0.1', 0), Gateway)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain('/tmp/m6cert.pem', '/tmp/m6key.pem')
    gateway.socket = ctx.wrap_socket(gateway.socket, server_side=True)
    for srv in (pwa, gateway):
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    endpoint = f'https://127.0.0.1:{gateway.server_port}'
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(
                executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',
                args=['--no-sandbox'])
            context = browser.new_context(ignore_https_errors=True, viewport={'width': 390, 'height': 844},
                                          is_mobile=True, has_touch=True)
            page = context.new_page()
            errors = []
            page.on('pageerror', lambda e: errors.append(str(e)))
            page.goto(origin + '/', wait_until='networkidle')
            page.evaluate('''(base) => {
                localStorage.setItem('vision.web.v1', JSON.stringify({conversations:[],memory:[],current:null,settings:{backendUrl:base}}));
                localStorage.setItem('vision.web.backendToken.v1', JSON.stringify({url:base,token:'%s'}));
            }''' % TOKEN, endpoint)
            page.reload(wait_until='networkidle')
            page.click('button[data-view="creators"]')
            page.click('#creatorKinds .kind[data-kind="program"]')
            page.fill('#creatorGoal', 'Tiny calculator: function add/sub/mul/div with unit tests.')
            page.check('#creatorConsentModel')
            page.check('#creatorConsentExec')
            page.click('#creatorStart')
            deadline = time.monotonic() + 900
            status_text = ''
            while time.monotonic() < deadline:
                status_text = page.text_content('#creatorStatus') or ''
                if 'Готово' in status_text or 'ошибк' in status_text.lower() or 'Отменена' in status_text:
                    break
                time.sleep(3)
            print('final status:', status_text)
            checks = page.text_content('#creatorChecks') or ''
            files = page.text_content('#creatorFiles') or ''
            print('checks:', checks.strip()[:400])
            print('files:', files.strip()[:300])
            assert 'Готово' in status_text, status_text
            assert '✓' in checks and '✗' not in checks, checks
            assert '.py' in files, files
            assert not errors, errors
            print('PASS: M6 live E2E — creators UI -> HTTPS -> real backend -> real model -> real checks green')
            browser.close()
    finally:
        for server in (pwa, gateway):
            server.shutdown(); server.server_close()
        proc.terminate(); proc.wait(timeout=5)
        proc.stdout.close(); proc.stderr.close()


if __name__ == '__main__':
    main()
