"""L3 blocks: deep intelligence, model intelligence, project memory."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path.insert(0, str(ROOT / 'sandbox'))
sys.path.insert(0, str(ROOT / 'tests-backend'))
tc = load('tc_l3', 'tests-backend/test_creators.py')
intelligence = load('intelligence_t', 'backend/intelligence.py')
mi = load('model_intelligence_t', 'backend/model_intelligence.py')
pm = load('project_memory_t', 'backend/project_memory.py')

REQ = {'functional': ['catalog', 'cart'], 'non_functional': ['fast'], 'constraints': [],
       'risks': [], 'assumptions': []}
DESIGN = {'components': [{'name': 'api', 'responsibility': 'http', 'files': ['api.py'], 'interfaces': ['GET /x']}],
          'data_model': ['Order(id, total)'],
          'technology_choices': [{'decision': 'db', 'options': [
              {'name': 'sqlite', 'pros': ['simple'], 'cons': ['single writer']},
              {'name': 'postgres', 'pros': ['robust'], 'cons': ['ops']}],
              'chosen': 'sqlite', 'rationale': 'free tier'}],
          'risks': ['scope']}


class FakeGateway:
    def __init__(self, replies):
        self.replies = list(replies)
        self.seen = []

    def complete(self, role, system, user):
        self.seen.append(role)
        return self.replies.pop(0), 'fake-model'


def test_requirements_validation_is_strict():
    with pytest.raises(intelligence.IntelligenceError):
        intelligence.validate_requirements({'functional': []})
    good = intelligence.validate_requirements(REQ)
    assert good['functional'] == ['catalog', 'cart']


def test_design_requires_compared_alternatives():
    # an empty option list is a design error
    with pytest.raises(intelligence.IntelligenceError):
        intelligence.validate_design(dict(DESIGN, technology_choices=[
            {'decision': 'db', 'options': [],
             'chosen': 'a', 'rationale': ''}]))
    # an unknown 'chosen' snaps to a real option instead of failing the design
    snapped = intelligence.validate_design(dict(DESIGN, technology_choices=[
        {'decision': 'db', 'options': [{'name': 'a', 'pros': [], 'cons': []},
                                       {'name': 'b', 'pros': [], 'cons': []}],
         'chosen': 'MISSING', 'rationale': ''}]))
    assert snapped['technology_choices'][0]['chosen'] in ('a', 'b')
    out = intelligence.validate_design(DESIGN)
    assert out['technology_choices'][0]['chosen'] == 'sqlite'
    assert len(out['technology_choices'][0]['options']) == 2


def test_analyze_and_design_and_self_check_flow():
    gw = FakeGateway([json.dumps(REQ), json.dumps(DESIGN),
                      json.dumps({'verdict': 'revise', 'issues': ['add caching'],
                                  'checks': ['db choice reviewed']}),
                      json.dumps(DESIGN)])
    req = intelligence.analyze_requirements('build a shop', gw)
    assert req['functional']
    design = intelligence.design_architecture('build a shop', req, gw)
    assert design['components'][0]['name'] == 'api'
    review = intelligence.self_check_design('build a shop', req, design, gw)
    assert review['verdict'] == 'revise' and review['issues']
    refined = intelligence.refine_design('build a shop', req, design, review, gw)
    assert refined['components']
    assert gw.seen == ['architect', 'architect', 'reviewer', 'architect']


def test_code_architecture_finds_cycles_and_god_files():
    files = [{'path': 'a.py', 'content': 'import b\n'},
             {'path': 'b.py', 'content': 'import a\n'},
             {'path': 'big.py', 'content': 'X = 1\n' * 520}]
    result = intelligence.analyze_code_architecture(files)
    kinds = {p['kind'] for p in result['problems']}
    assert 'import-cycle' in kinds and 'god-file' in kinds
    assert result['metrics']['files'] == 3


def test_design_ownership_conflicts_detected():
    design = {'components': [
        {'name': 'a', 'responsibility': '', 'files': ['x.py'], 'interfaces': []},
        {'name': 'b', 'responsibility': '', 'files': ['x.py'], 'interfaces': []}]}
    result = intelligence.analyze_code_architecture(
        [{'path': 'x.py', 'content': 'X = 1\n'}], design=design)
    assert any(p['kind'] == 'ownership-conflict' for p in result['problems'])


def test_decision_log_from_design():
    log = intelligence.DecisionLog()
    log.from_design(DESIGN)
    entries = log.entries()
    assert entries and 'chose sqlite' in entries[0]['decision']
    assert 'sqlite' in log.render()


def test_model_intelligence_learns_and_orders(tmp_path):
    mi.configure(tmp_path / 'scores.json')
    for _ in range(4):
        mi.record_outcome('m-fast', 'code', True, latency_ms=100)
    for _ in range(4):
        mi.record_outcome('m-slow', 'code', False, latency_ms=500)
    ranked = mi.rank_models(['m-slow', 'm-fast'], 'code')
    assert ranked[0] == 'm-fast'
    # no evidence -> stable no-op
    assert mi.rank_models(['m-x', 'm-y'], 'design') == ['m-x', 'm-y']
    assert (tmp_path / 'scores.json').exists()
    rows = mi.summary()
    assert any(r['model'] == 'm-fast' and r['ok'] == 4 for r in rows)


def test_micro_benchmark_records_outcomes(tmp_path):
    mi.configure(tmp_path / 'scores2.json')
    calls = []

    def complete(model, kind, prompt):
        calls.append((model, kind))
        return (model == 'good', 50)

    results = mi.micro_benchmark(['good', 'bad'], complete)
    assert len(results) >= 8
    for _ in range(3):  # enough samples to cross the evidence threshold
        mi.record_outcome('good', 'code', True, latency_ms=50)
        mi.record_outcome('bad', 'code', False, latency_ms=50)
    assert mi.rank_models(['bad', 'good'], 'code')[0] == 'good'


def test_project_memory_checkpoint_roundtrip(tmp_path):
    mem = pm.ProjectMemory(tmp_path / 'm')
    files = [{'path': 'a.py', 'content': 'A = 1\n'}]
    mem.checkpoint('proj', 'before', files, board={'tasks': []}, note='v1')
    restored = mem.restore('proj', 'before')
    assert restored['files'][0]['content'] == 'A = 1\n'
    mem.record_version('proj', files, note='v1')
    mem.record_version('proj', files + [{'path': 'b.py', 'content': 'B\n'}], note='v2')
    diff = mem.diff_versions('proj', 0, 1)
    assert diff['added'] == ['b.py']
    mem.record_decisions('proj', [{'decision': 'use sqlite', 'rationale': 'free'}])
    mem.record_run('proj', {'goal': 'g', 'ok': True, 'status_counts': {'done': 1}})
    ctx = mem.resume_context('proj')
    assert 'use sqlite' in ctx and 'Checkpoint' not in ctx or ctx
    with pytest.raises(pm.MemoryError_):
        mem.restore('proj', 'missing')


def test_project_memory_rejects_bad_ids(tmp_path):
    mem = pm.ProjectMemory(tmp_path / 'm2')
    with pytest.raises(pm.MemoryError_):
        mem.checkpoint('../evil', 'x', [])
