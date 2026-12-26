import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from vision import serve  # noqa: E402
from vision.hub import HubGateway  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(serve.vb, 'Worker', serve.vb.Worker)  # вернётся после теста
    hub = serve.install(str(tmp_path))
    store = serve.vb.Store(str(tmp_path))
    yield hub, store
    store.close()


def test_default_factory_is_hub(env):
    hub, store = env
    worker = serve.vb.Worker(store)
    gateway = worker.gateway_factory()
    assert isinstance(gateway, HubGateway)
    assert gateway.verified is True
    assert callable(gateway.verify_free_prices)


def test_explicit_factory_wins(env):
    hub, store = env
    marker = lambda: 'fake'
    worker = serve.vb.Worker(store, marker)
    assert worker.gateway_factory is marker


def test_gateway_matches_engine_module(env):
    hub, store = env
    aw = serve.vb.load_agent_module()
    for name in ('WorkflowError', 'ModelOutputError', 'NoRedirect',
                 'MODEL_CALL_BUDGET', '_open_with_budget', 'is_transient_error'):
        assert hasattr(aw, name), name


def test_unknown_role_is_workflow_error(env):
    hub, store = env
    aw = serve.vb.load_agent_module()
    gateway = serve.vb.Worker(store).gateway_factory()
    with pytest.raises(aw.WorkflowError):
        gateway.complete('no_such_role', 'system', 'user')
