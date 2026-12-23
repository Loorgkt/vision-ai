import importlib.util
import json
from pathlib import Path
import pytest

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('agent_workflow',ROOT/'backend'/'agent_workflow.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)

class FakeGateway:
    def __init__(self,fail_once=False):self.roles=[];self.contexts={};self.fail_once=fail_once
    def complete(self,role,system,user):
        self.roles.append(role);self.contexts.setdefault(role,[]).append(user)
        if self.fail_once and role=='developer':self.fail_once=False;raise m.WorkflowError('temporary failure')
        if role=='architect':return json.dumps({'summary':'small project','steps':['create','check']}),'test-model'
        if role=='developer':return json.dumps({'files':[{'path':'app.py','content':'def broken(:\n pass\n'}, {'path':'manifest.json','content':'{}'}]}),'test-model'
        if role=='debugger':return json.dumps({'files':[{'path':'app.py','content':'def fixed():\n return 3\n'}, {'path':'manifest.json','content':'{}'}]}),'test-model'
        return 'Review: runtime behaviour remains untested.','test-model'

def test_agent_communication_actual_syntax_repair_and_checkpoint(tmp_path):
    gateway=FakeGateway();file=tmp_path/'state.json';state=m.AgentWorkflow(gateway,file).start('A minimal example')
    assert gateway.roles==['architect','developer','debugger','reviewer']
    assert 'small project' in gateway.contexts['developer'][0]
    assert 'app.py' in gateway.contexts['debugger'][0] and 'invalid syntax' in gateway.contexts['debugger'][0]
    assert state['repairs']==1 and state['stage']=='complete' and all(c['ok'] for c in state['checks'])
    assert 'fixed' in gateway.contexts['reviewer'][0] and 'untested' in state['review']
    assert json.loads(file.read_text())['files']==state['files']
    assert file.stat().st_mode & 0o777==0o600
    with pytest.raises(m.WorkflowError):m.AgentWorkflow(gateway,file).start('Do not overwrite')

def test_recovery_after_failed_model_and_no_restarting_architect(tmp_path):
    gateway=FakeGateway(fail_once=True);file=tmp_path/'state.json';w=m.AgentWorkflow(gateway,file)
    with pytest.raises(m.WorkflowError):w.start('Example')
    assert json.loads(file.read_text())['stage']=='developer'
    result=w.resume();assert result['stage']=='complete';assert gateway.roles.count('architect')==1

def test_untrusted_content_is_never_run_and_paths_are_rejected(tmp_path):
    marker=tmp_path/'should_not_exist';files=m.validate_files([{'path':'main.py','content':f"open({str(marker)!r},'w').write('unsafe')"}])
    assert m.static_checks(files)[0]['ok'] and not marker.exists()
    for bad in ('../escape','/etc/passwd','x/../../y','x\\secret','.git/config'):
        with pytest.raises(m.WorkflowError):m.validate_files([{'path':bad,'content':'x'}])
    with pytest.raises(m.WorkflowError):m.FreeModelGateway(models=['paid/unknown'])
    with pytest.raises(m.WorkflowError):m.parse_json('{wrong')

def test_repair_partial_never_deletes_files(tmp_path):
    class Drop(FakeGateway):
        def complete(self,role,system,user):
            if role=='debugger':return json.dumps({'files':[{'path':'app.py','content':'def fixed():\n return 3\n'}]}),'test-model'
            return super().complete(role,system,user)
    path=tmp_path/'checkpoint.json'
    result=m.AgentWorkflow(Drop(),path).start('Example')
    names={f['path'] for f in result['files']}
    assert {'app.py','manifest.json'}<=names  # partial repair merges; nothing is ever deleted
    assert result['repairs']==1 and all(c['ok'] for c in result['checks'])

def test_repair_cannot_add_unknown_paths(tmp_path):
    class Add(FakeGateway):
        def complete(self,role,system,user):
            if role=='debugger':return json.dumps({'files':[{'path':'app.py','content':'pass'},{'path':'evil.py','content':'x'}]}),'test-model'
            return super().complete(role,system,user)
    path=tmp_path/'checkpoint.json'
    with pytest.raises(m.WorkflowError,match='delete'):m.AgentWorkflow(Add(),path).start('Example')
    assert json.loads(path.read_text())['stage']=='debugger'

def test_gateway_retries_transient_but_not_auth_errors(monkeypatch):
    import io,urllib.error
    class Response:
        def __init__(self,body):self.body=body
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return self.body
    class Opener:
        def __init__(self,code):self.code=code;self.calls=[]
        def open(self,req,timeout):
            self.calls.append(req)
            if req.full_url.endswith('/models'):
                return Response(json.dumps({'data':[{'id':'nvidia/nemotron-3.5-lightning','pricing':{'input':0,'output':0}},{'id':'nvidia/nemotron-3-super-120b','pricing':{'input':0,'output':0}}]}).encode())
            if len(self.calls)==2 or self.code==401:raise urllib.error.HTTPError(req.full_url,self.code,'failure',{},io.BytesIO())
            return Response(json.dumps({'choices':[{'message':{'content':'ok'}}]}).encode())
    monkeypatch.setattr(m.time,'sleep',lambda _:None)
    gateway=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));gateway.opener=Opener(429)
    assert gateway.complete('architect','system','test')[0]=='ok'
    assert len(gateway.opener.calls)==3
    assert all('authorization' not in dict(req.header_items()).keys() for req in gateway.opener.calls)
    gateway=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));gateway.opener=Opener(401)
    with pytest.raises(m.WorkflowError,match='401'):gateway.complete('architect','system','test')
    assert len(gateway.opener.calls)==2

def test_nonfree_catalog_fails_closed():
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return json.dumps({'data':[{'id':'nvidia/nemotron-3.5-lightning','pricing':{'input':1,'output':0}}]}).encode()
    class Opener:
        def open(self,*args,**kwargs):return Response()
    gateway=m.FreeModelGateway();gateway.opener=Opener()
    with pytest.raises(m.WorkflowError,match='free'):gateway.verify_free_prices()

def test_parse_json_recovers_from_markdown_and_prose():
    good='{"summary":"ok","steps":["one"]}'
    assert m.parse_json('```json\n'+good+'\n```')['summary']=='ok'
    assert m.parse_json('Here is the plan:\n'+good+'\nDone.')['summary']=='ok'
    assert m.parse_json(good)['steps']==['one']
    with pytest.raises(m.WorkflowError,match='invalid JSON'):m.parse_json('no json here')

def test_model_garbage_gets_one_corrective_retry_then_succeeds(tmp_path):
    class Wobbly(FakeGateway):
        def complete(self,role,system,user):
            if role=='architect' and self.roles.count('architect')==0:
                self.roles.append(role);self.contexts.setdefault(role,[]).append(user)
                return 'Sure! Here is a plan, not JSON.','test-model'
            return super().complete(role,system,user)
    gateway=Wobbly();file=tmp_path/'state.json'
    result=m.AgentWorkflow(gateway,file).start('Example')
    assert result['stage']=='complete'
    assert gateway.roles.count('architect')==2
    assert 'not valid for this step' in gateway.contexts['architect'][1]

def test_invalid_json_thrice_fails_with_role_context(tmp_path):
    calls=[]
    class Never(FakeGateway):
        def complete(self,role,system,user):
            if role=='developer':
                calls.append(role);return '```not json```','test-model'
            return super().complete(role,system,user)
    path=tmp_path/'state.json'
    with pytest.raises(m.WorkflowError,match='developer response'):m.AgentWorkflow(Never(),path).start('Example')
    assert json.loads(path.read_text())['stage']=='developer'
    assert len(calls)==3

def test_parse_json_accepts_python_dict_literal_and_notes_truncation():
    assert m.parse_json("{'summary':'ok','steps':['one']}")['summary']=='ok'
    with pytest.raises(m.WorkflowError,match='truncated'):m.parse_json('{"files":[{"path":"a","content":"x')

def test_model_newline_artifact_normalized_for_python_only():
    files=m.validate_files([{'path':'x.py','content':'a=1\\nb=2'},{'path':'y.json','content':'{"s":"a\\nb"}'}])
    assert files[0]['content']=='a=1\nb=2'
    assert files[1]['content']=='{"s":"a\\nb"}'
    multi=m.validate_files([{'path':'z.py','content':'a=1\nb="c\\nd"'}])
    assert multi[0]['content']=='a=1\nb="c\\nd"'  # real file: escapes untouched

def test_gateway_routes_by_role_and_falls_back(monkeypatch):
    # R5 contract: heavy roles prefer the powerful model, light roles the fast
    # one, and a failing first choice falls back to the other model (the old
    # blind rotation contract was replaced by role routing with health).
    import io,urllib.error
    seen=[]
    fail_first=set()
    class Response:
        def __init__(self,body):self.body=body
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return self.body
    class Opener:
        def open(self,req,timeout):
            if req.full_url.endswith('/models'):
                return Response(json.dumps({'data':[
                    {'id':'nvidia/nemotron-3.5-lightning','pricing':{'input':0,'output':0}},
                    {'id':'nvidia/nemotron-3-super-120b','pricing':{'input':0,'output':0}}]}).encode())
            body=json.load(__import__('io').BytesIO(req.data))
            seen.append(body['model'])
            if body['model'] in fail_first:
                raise urllib.error.HTTPError(req.full_url, 503, 'down', {}, None)
            return Response(json.dumps({'choices':[{'message':{'content':'ok'}}]}).encode())
    monkeypatch.setattr(m.time,'sleep',lambda _:None)
    monkeypatch.setattr(m.model_router,'HEALTH',m.model_router.HealthRegistry())
    g=m.FreeModelGateway()
    g.opener=Opener()
    for _ in range(3):g.complete('architect','s','u')
    assert seen==['nvidia/nemotron-3-super-120b']*3  # heavy role -> powerful first
    seen.clear()
    for _ in range(2):g.complete('reviewer','s','u')
    assert seen==['nvidia/nemotron-3.5-lightning']*2  # light role -> fast first
    seen.clear()
    fail_first.add('nvidia/nemotron-3-super-120b')
    text,_=g.complete('architect','s','u')
    assert text=='ok'  # task still completed by the second model
    assert seen==['nvidia/nemotron-3-super-120b','nvidia/nemotron-3.5-lightning']

def test_gateway_reports_the_served_model(monkeypatch):
    # Honesty: when the provider answers under a different model id than the
    # requested one, callers must receive the served id, not the requested one.
    import io
    class Response:
        def __init__(self,body):self.body=body
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return self.body
    class Opener:
        def open(self,req,timeout):
            if req.full_url.endswith('/models'):
                return Response(json.dumps({'data':[
                    {'id':'nvidia/nemotron-3.5-lightning','pricing':{'input':0,'output':0}},
                    {'id':'nvidia/nemotron-3-super-120b','pricing':{'input':0,'output':0}}]}).encode())
            return Response(json.dumps({'choices':[{'message':{'content':'ok'}}],
                                        'model':'provider/actually-served'}).encode())
    monkeypatch.setattr(m.time,'sleep',lambda _:None)
    monkeypatch.setattr(m.model_router,'HEALTH',m.model_router.HealthRegistry())
    g=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',))
    g.opener=Opener()
    text,served=g.complete('architect','s','u')
    assert text=='ok' and served=='provider/actually-served'


def test_truncated_response_is_content_error_and_corrected(monkeypatch):
    class Response:
        def __init__(self,body):self.body=body
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return self.body
    catalog=json.dumps({'data':[{'id':'nvidia/nemotron-3.5-lightning','pricing':{'input':0,'output':0}}]}).encode()
    truncated=json.dumps({'choices':[{'message':{'content':'{"files":[{"path":"a","content":"cut"}'},'finish_reason':'length'}]}).encode()
    good=json.dumps({'choices':[{'message':{'content':'{"summary":"ok","steps":["one"]}'},'finish_reason':'stop'}]}).encode()
    state={'n':0}
    class Opener:
        def open(self,req,timeout):
            if req.full_url.endswith('/models'):return Response(catalog)
            state['n']+=1
            return Response(truncated if state['n']==1 else good)
    monkeypatch.setattr(m.time,'sleep',lambda _:None)
    g=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));g.opener=Opener()
    wf=m.AgentWorkflow(g,__import__('pathlib').Path('/tmp/unused-cp.json'))
    plan,_=wf.call_validated('architect','s','u',lambda d:d)
    assert plan['summary']=='ok' and state['n']==2

def test_finish_reason_length_raises_model_output_error(monkeypatch):
    class Response:
        def __init__(self,body):self.body=body
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,n):return self.body
    catalog=json.dumps({'data':[{'id':'nvidia/nemotron-3.5-lightning','pricing':{'input':0,'output':0}}]}).encode()
    truncated=json.dumps({'choices':[{'message':{'content':'{"cut":'},'finish_reason':'length'}]}).encode()
    class Opener:
        def open(self,req,timeout):
            return Response(catalog if req.full_url.endswith('/models') else truncated)
    monkeypatch.setattr(m.time,'sleep',lambda _:None)
    g=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));g.opener=Opener()
    with pytest.raises(m.ModelOutputError,match='truncated'):g.complete('developer','s','u')


# ---- P4: model output hardening (Smart Repair Engine fix) ----

def test_validate_files_accepts_flat_map_and_files_shapes():
    flat = {'a.py': 'x = 1\n', 'b/c.js': 'let x = 1;'}
    got = m.validate_files(flat)
    assert [f['path'] for f in got] == ['a.py', 'b/c.js']
    wrapped = m.validate_files({'files': [{'path': 'a.py', 'content': 'x = 1\n'}]})
    assert wrapped[0]['content'] == 'x = 1\n'


def test_normalize_mixed_literal_newlines_recovers_syntax():
    import ast
    broken = 'def f():\n    return 1\\nprint(f())'  # mixed real + literal \n
    with pytest.raises(SyntaxError):
        ast.parse(broken)
    fixed = m.normalize_model_newlines('app.py', broken)
    assert '\\n' not in fixed
    ast.parse(fixed)  # recovered — the challenge app.py corruption class


def test_normalize_keeps_parseable_content_untouched():
    good = 'x = "a\\nb"\nprint(x)\n'  # legitimate escapes inside a string
    assert m.normalize_model_newlines('app.py', good) == good
    assert m.normalize_model_newlines('style.css', 'a{\\n}') == 'a{\\n}'


def test_model_call_wall_clock_budget_bounds_hangs():
    """P4: a slow-dribbling response that defeats the socket timeout is cut at
    the wall-clock budget with TimeoutError (transient — honest retry path)."""
    import time as _t

    class SlowOpener:
        def open(self, req, timeout=None):
            class R:
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    pass
                def read(self, n):
                    _t.sleep(1.5)
                    return b'{}'
            return R()

    with pytest.raises(TimeoutError):
        m._open_with_budget(SlowOpener(), None, 1, 0.2)

    class FastOpener:
        def open(self, req, timeout=None):
            class R:
                def __enter__(self):
                    return self
                def __exit__(self, *a):
                    pass
                def read(self, n):
                    return b'{"ok": 1}'
            return R()

    assert m._open_with_budget(FastOpener(), None, 1, 5) == b'{"ok": 1}'


def test_gateway_complete_wall_clock_budget_bounds_dribble_hangs(monkeypatch):
    """gateway.complete (the transport behind call_validated → planning's
    architect/generate/repair) must be wall-clock bounded: live free models
    dribbled bytes for 15-18 minutes while no socket timeout fired."""
    import time as time_mod
    import backend.agent_workflow as aw_mod

    class DribbleGateway:
        def complete(self, role, system, user):
            time_mod.sleep(9)
            raise AssertionError('must not be reached')

    monkeypatch.setattr(aw_mod, 'MODEL_CALL_BUDGET', 0.2)
    try:
        aw_mod._complete_with_budget(DribbleGateway(), 'developer', 's', 'u')
    except aw_mod.WorkflowError as error:
        assert 'wall-clock budget' in str(error)
    else:
        raise AssertionError('expected WorkflowError')

    class OkGateway:
        def complete(self, role, system, user):
            return '{"ok": true}', 'model-x'

    assert aw_mod._complete_with_budget(OkGateway(), 'developer', 's', 'u', budget=5) == ('{"ok": true}', 'model-x')
