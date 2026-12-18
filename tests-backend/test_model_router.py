"""R5: model routing and health — role preference, disable/enable, honest statuses."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('model_router', ROOT / 'backend' / 'model_router.py')
router = importlib.util.module_from_spec(spec)
spec.loader.exec_module(router)

ALL = ('nvidia/nemotron-3.5-lightning', 'nvidia/nemotron-3-super-120b')


@pytest.fixture(autouse=True)
def fresh_registry(monkeypatch):
    monkeypatch.setattr(router, 'HEALTH', router.HealthRegistry())


def test_role_routing_prefers_the_right_tier():
    order = router.HEALTH.order('architect', ALL)
    assert order[0] == 'nvidia/nemotron-3-super-120b'  # heavy role -> powerful
    order = router.HEALTH.order('reviewer', ALL)
    assert order[0] == 'nvidia/nemotron-3.5-lightning'  # light role -> fast
    order = router.HEALTH.order('developer', ALL)
    assert order[0] == 'nvidia/nemotron-3-super-120b'


def test_unhealthy_model_demotes_but_stays_available():
    router.HEALTH.mark_result('nvidia/nemotron-3-super-120b', False, error='HTTP 503')
    order = router.HEALTH.order('architect', ALL)
    assert order == ['nvidia/nemotron-3.5-lightning', 'nvidia/nemotron-3-super-120b']
    router.HEALTH.mark_result('nvidia/nemotron-3-super-120b', True, latency_ms=120)
    order = router.HEALTH.order('architect', ALL)
    assert order[0] == 'nvidia/nemotron-3-super-120b'  # recovery restores preference


def test_disabled_model_is_skipped_everywhere():
    router.HEALTH.set_disabled('nvidia/nemotron-3.5-lightning', True)
    for role in ('architect', 'developer', 'reviewer', 'chat'):
        assert router.HEALTH.order(role, ALL) == ['nvidia/nemotron-3-super-120b']
    router.HEALTH.set_disabled('nvidia/nemotron-3.5-lightning', False)
    assert len(router.HEALTH.order('chat', ALL)) == 2
    with pytest.raises(ValueError):
        router.HEALTH.set_disabled('paid/unknown', True)


def test_snapshot_is_honest():
    router.HEALTH.mark_result('nvidia/nemotron-3.5-lightning', False, error='HTTP 502')
    snap = router.HEALTH.snapshot()
    assert snap['nvidia/nemotron-3.5-lightning']['healthy'] is False
    assert '502' in snap['nvidia/nemotron-3.5-lightning']['last_error']
    assert snap['nvidia/nemotron-3-super-120b']['healthy'] is True
    assert snap['nvidia/nemotron-3.5-lightning']['tier'] == 'fast'
