"""Real PWA → test-only HTTPS/CORS gateway → real loopback backend.

Gateway is intentionally minimal and must never be used in production.
"""
import pytest

pytest.importorskip('playwright.sync_api', reason='playwright not installed — PWA transport tests need a browser')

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

ROOT=Path(__file__).resolve().parents[1]
TOKEN='local-test-token-'+'x'*40


def test_real_https_transport_to_loopback_backend(tmp_path):
    subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
                    '-subj','/CN=localhost','-keyout',str(tmp_path/'key.pem'),
                    '-out',str(tmp_path/'cert.pem')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,check=True)
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));backend_port=s.getsockname()[1]
    proc=subprocess.Popen([sys.executable,str(ROOT/'backend'/'vision_backend.py'),'--data-dir',str(tmp_path/'state'),'--port',str(backend_port)],
        env={**os.environ,'VISION_BACKEND_TOKEN':TOKEN},stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    assert 'listening' in proc.stdout.readline()
    class PWA(SimpleHTTPRequestHandler):
        def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(ROOT/'web'),**kwargs)
        def log_message(self,*args):pass
    pwa=ThreadingHTTPServer(('127.0.0.1',0),PWA)
    origin=f'http://127.0.0.1:{pwa.server_port}'
    class Gateway(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def cors(self):
            self.send_header('Access-Control-Allow-Origin',origin)
            self.send_header('Access-Control-Allow-Headers','authorization,content-type,idempotency-key')
            self.send_header('Access-Control-Allow-Methods','GET,POST,DELETE,OPTIONS')
        def do_OPTIONS(self):self.send_response(204);self.cors();self.end_headers()
        def forward(self):
            if self.headers.get('Origin') != origin:self.send_error(403);return
            length=int(self.headers.get('Content-Length','0'));body=self.rfile.read(length) if length else None
            headers={k:v for k,v in self.headers.items() if k.lower() in ('authorization','content-type','idempotency-key')}
            req=urllib.request.Request(f'http://127.0.0.1:{backend_port}'+self.path,data=body,headers=headers,method=self.command)
            try:
                with urllib.request.urlopen(req,timeout=5) as resp:status,content=resp.status,resp.read()
            except urllib.error.HTTPError as e:status,content=e.code,e.read()
            self.send_response(status);self.cors();self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(content)));self.end_headers();self.wfile.write(content)
        do_GET=forward;do_POST=forward;do_DELETE=forward
    gateway=ThreadingHTTPServer(('127.0.0.1',0),Gateway)
    ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(str(tmp_path/'cert.pem'),str(tmp_path/'key.pem'));gateway.socket=ctx.wrap_socket(gateway.socket,server_side=True)
    threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (pwa,gateway)]
    for t in threads:t.start()
    try:
        with sync_playwright() as playwright:
            browser=playwright.chromium.launch(executable_path='/opt/playwright/browsers/chromium-1247/chrome-linux64/chrome',args=['--no-sandbox'])
            context=browser.new_context(ignore_https_errors=True,viewport={'width':390,'height':844},is_mobile=True,has_touch=True)
            page=context.new_page();page.goto(origin+'/',wait_until='networkidle')
            endpoint=f'https://127.0.0.1:{gateway.server_port}'
            data=page.evaluate('''async ({base,token})=>{
                const c=VisionBackendClient.create(base,token);
                const health=await c.health();
                const added=await c.submitValidation([{path:'hello.json',content:'{"hello":"world"}'}],'test-https');
                let job;for(let i=0;i<30;i++){job=await c.get(added.id);if(['done','failed','cancelled'].includes(job.state))break;await new Promise(r=>setTimeout(r,50));}
                const listed=await c.list();const removed=await c.remove(added.id);
                return {health,job,listed,removed,stored:JSON.stringify(localStorage)};
            }''',{'base':endpoint,'token':TOKEN})
            assert data['health']['executor']=='disabled'
            assert data['job']['state']=='done' and data['job']['result']['passed']
            assert data['job']['result']['json_checked']==1
            assert any(job['id']==data['job']['id'] for job in data['listed']['jobs'])
            assert data['removed']['deleted'] and TOKEN not in data['stored']
            browser.close()
    finally:
        for server in (pwa,gateway):server.shutdown();server.server_close()
        proc.terminate();proc.wait(timeout=5);proc.stdout.close();proc.stderr.close()
