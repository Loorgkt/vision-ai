import concurrent.futures
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / 'backend' / 'vision_backend.py'
spec = importlib.util.spec_from_file_location('vision_backend', FILE)
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


def test_real_validation_and_reject_unsafe_paths(tmp_path):
    marker = tmp_path / 'must-not-exist'
    result = backend.validate_project({'files': [
        {'path': 'app.py', 'content': f"open({str(marker)!r}, 'w').write('oops')"},
        {'path': 'good.json', 'content': '{"ok":true}'},
        {'path': 'bad.json', 'content': '{broken'},
    ]})
    assert result['json_checked'] == 2 and not result['passed']
    assert result['json_errors'][0]['path'] == 'bad.json' and not marker.exists()
    assert 'no code execution' in result['scope']
    for path in ('../etc/passwd', '/etc/passwd', 'a/../../b', 'a\\b', '.git/config', 'a//b'):
        with pytest.raises(ValueError): backend.validate_project({'files': [{'path': path, 'content': ''}]})
    with pytest.raises(ValueError): backend.validate_project({'files': [{'path':'x', 'content':''}, {'path':'x', 'content':''}]})


def test_queue_atomic_idempotency_cancellation_and_lock(tmp_path):
    store = backend.Store(tmp_path)
    payload = {'files': [{'path': 'ok.json', 'content': '{}'}]}
    with pytest.raises(RuntimeError): backend.Store(tmp_path)
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        values = list(pool.map(lambda _: store.submit(payload, 'same-request'), range(12)))
    assert len({v[0] for v in values}) == 1 and sum(v[1] for v in values) == 1
    with pytest.raises(ValueError): store.submit({'files': []}, 'same-request')
    jid = values[0][0]
    assert store.cancel(jid)['state'] == 'cancelled'
    assert store.claim() is None
    second, _ = store.submit(payload)
    assert store.claim()[0] == second
    assert store.cancel(second)['cancel_requested']
    store.finish(second, result={'ok': True})
    assert store.get(second)['state'] == 'cancelled' and store.get(second)['result'] is None
    store.close()


def test_process_death_requeues_and_processes(tmp_path):
    store = backend.Store(tmp_path)
    jid, _ = store.submit({'files': [{'path': 'settings.json', 'content': '{"valid":true}'}]})
    store.close()
    child = '''import os,sys,importlib.util
spec=importlib.util.spec_from_file_location('vb',sys.argv[1]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
s=m.Store(sys.argv[2]);assert s.claim()[0]==sys.argv[3];os._exit(0)
'''
    subprocess.run([sys.executable, '-c', child, str(FILE), str(tmp_path), jid], check=True)
    # A new process owner must recover the persisted 'running' job.
    store = backend.Store(tmp_path)
    assert store.get(jid)['state'] == 'queued'
    worker = backend.Worker(store); worker.start()
    end = time.monotonic() + 5
    while time.monotonic() < end and store.get(jid)['state'] not in backend.TERMINAL: time.sleep(.02)
    job = store.get(jid); worker.stop(); store.close()
    assert job['state'] == 'done' and job['attempts'] == 2
    assert job['result']['passed'] and job['result']['json_checked'] == 1



def test_recovery_limit_is_bounded(tmp_path):
    store = backend.Store(tmp_path)
    jid, _ = store.submit({'files': []})
    store.close()
    child = """import os,sys,importlib.util
spec=importlib.util.spec_from_file_location('vb',sys.argv[1]);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
s=m.Store(sys.argv[2]);assert s.claim()[0]==sys.argv[3];os._exit(0)
"""
    for _ in range(3):
        subprocess.run([sys.executable, '-c', child, str(FILE), str(tmp_path), jid], check=True)
    store=backend.Store(tmp_path)
    assert store.get(jid)['state']=='failed' and store.get(jid)['attempts']==3
    assert store.claim() is None
    store.close()

def test_real_http_api_auth_jobs_and_restart(tmp_path):
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
    token = 'testing-token-' + 'x' * 40
    env = {**os.environ, 'VISION_BACKEND_TOKEN': token}
    def start():
        proc = subprocess.Popen([sys.executable, str(FILE), '--data-dir', str(tmp_path), '--port', str(port)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        assert 'listening' in proc.stdout.readline()
        return proc
    def request(path, body=None, auth=True, idem=None, method=None):
        headers = {'Authorization': 'Bearer '+token} if auth else {}
        if idem: headers['Idempotency-Key'] = idem
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(f'http://127.0.0.1:{port}'+path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as r: return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e: return e.code, json.loads(e.read())
    proc=start()
    try:
        assert request('/health', auth=False)[0] == 401
        assert request('/health')[1]['executor']=='disabled'
        assert request('/jobs', {'kind':'execute','payload':{}})[0] == 400
        body={'kind':'validate_project','payload':{'files':[{'path':'data.json','content':'{bad'}]}}
        status, data = request('/jobs', body, idem='retry1');assert status==202;jid=data['id']
        assert request('/jobs', body, idem='retry1')[1]['id']==jid
        end=time.monotonic()+5
        while time.monotonic()<end:
            job=request('/jobs/'+jid)[1]
            if job['state'] in backend.TERMINAL:break
            time.sleep(.02)
        assert job['state']=='done' and job['result']['json_errors'][0]['path']=='data.json'
        assert 'payload' not in job
        proc.kill();proc.wait(timeout=5)
        proc=start();assert request('/jobs/'+jid)[1]['state']=='done'
        assert request('/jobs',auth=False)[0]==401
        listing=request('/jobs')[1]['jobs'];assert listing[0]['id']==jid and 'payload' not in listing[0]
        assert request('/jobs/'+jid,method='DELETE',auth=False)[0]==401
        assert request('/jobs/'+jid,method='DELETE')[1]['deleted']
        assert request('/jobs/'+jid)[0]==404
    finally:
        if proc.poll() is None: proc.terminate();proc.wait(timeout=5)
        proc.stdout.close();proc.stderr.close()


def test_list_and_delete_expose_no_payload_and_reject_active(tmp_path):
    store=backend.Store(tmp_path)
    jid,_=store.submit({'files':[{'path':'data.json','content':'{"private":"value"}'}]})
    listing=store.list_jobs()
    assert len(listing)==1 and listing[0]['id']==jid
    assert 'payload' not in listing[0] and 'result' not in listing[0]
    assert store.delete(jid)=='active'
    assert store.cancel(jid)['state']=='cancelled'
    assert store.delete(jid)=='deleted' and store.get(jid) is None
    assert store.delete(jid)=='not_found'
    store.close()


def test_unshare_network_does_not_make_filesystem_private(tmp_path):
    import shutil
    if not shutil.which('unshare'): pytest.skip('unshare unavailable')
    probe=subprocess.run(['unshare','-Urn','true'],capture_output=True,timeout=5)
    if probe.returncode: pytest.skip('user/network namespaces unavailable')
    marker=tmp_path/'host-marker';marker.write_text('visible')
    # This is a trusted, fixed probe. No project or generated code is run.
    host_read=subprocess.run(['unshare','-Urnm',sys.executable,'-c',
        'import sys; assert open(sys.argv[1]).read()=="visible"',str(marker)],capture_output=True,timeout=5)
    assert host_read.returncode==0,host_read.stderr
    with socket.socket() as listener:
        listener.bind(('127.0.0.1',0));listener.listen();port=listener.getsockname()[1]
        with socket.create_connection(('127.0.0.1',port),timeout=2): pass
        attempt=subprocess.run(['unshare','-Urn',sys.executable,'-c',
            'import socket,sys;s=socket.socket();s.settimeout(1);assert s.connect_ex(("127.0.0.1",int(sys.argv[1])))!=0',str(port)],capture_output=True,timeout=5)
        assert attempt.returncode==0,attempt.stderr
