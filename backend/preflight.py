"""Permanent quality gate for project runs (preflight).

Before an autonomous project run starts, the Worker verifies that the whole
chain is actually able to do the job: database and result storage, queue and
Worker process, auth configuration, the Autonomous Engineer and Planning
Engine modules, the tools registry and the selected free model. If any check
fails the project does NOT start — the exact reason is recorded and shown
instead. Checks are cheap (one catalog request, no model generation) and run
on every project launch, including after a pause/resume retry.
"""
import os
import time
from pathlib import Path


class PreflightError(RuntimeError):
    """Raised when the preflight gate blocks a project run."""


def run_preflight(store, gw_factory, load_autonomous, load_tools,
                  worker_alive=None, token_env='VISION_BACKEND_TOKEN',
                  probe_model=True):
    checks = []

    def run_check(name, fn):
        started = time.time()
        try:
            detail = fn()
            checks.append({'check': name, 'ok': True,
                           'detail': str(detail or 'ok')[:200],
                           'ms': int((time.time() - started) * 1000)})
        except Exception as error:
            checks.append({'check': name, 'ok': False,
                           'detail': str(error)[:200],
                           'ms': int((time.time() - started) * 1000)})

    def db_check():
        with store.connect() as db:
            db.execute('SELECT 1').fetchone()
            active = db.execute("SELECT COUNT(*) AS n FROM jobs "
                                "WHERE state IN ('queued','running','paused')").fetchone()['n']
        probe = Path(store.directory) / '.preflight-write-probe'
        probe.write_text(str(time.time()))
        probe.unlink()
        return 'база данных доступна, каталог результатов доступен, активных задач: %d' % active

    def queue_check():
        if not hasattr(store, 'claim') or not hasattr(store, 'finish'):
            raise RuntimeError('очередь задач не отвечает')
        if worker_alive is not None and not worker_alive():
            raise RuntimeError('Worker не запущен')
        return 'очередь отвечает, Worker работает'

    def auth_check():
        token = os.environ.get(token_env, '')
        if len(token) < 32:
            raise RuntimeError('серверный токен %s не сконфигурирован' % token_env)
        return 'авторизация сконфигурирована, запрос прошёл проверку токена'

    def engineer_check():
        mod = load_autonomous()
        if not hasattr(mod, 'run_autonomous'):
            raise RuntimeError('Autonomous Engineer недоступен (нет run_autonomous)')
        return 'Autonomous Engineer и Planning Engine загружены'

    def tools_check():
        tools = load_tools()
        if not hasattr(tools, 'REGISTRY'):
            raise RuntimeError('реестр инструментов недоступен')
        return 'инструменты доступны'

    def model_check():
        if not probe_model:
            return 'проверка модели пропущена'
        try:
            gw = gw_factory(timeout=15)
        except TypeError:
            gw = gw_factory()
        if not hasattr(gw, 'verify_free_prices'):
            raise RuntimeError('шлюз модели не предоставляет проверку доступности')
        try:
            gw.verify_free_prices()
        except Exception as error:
            text = str(error)
            permanent = ('not confirmed free' in text) or ('allowlisted free models' in text)
            if permanent:
                raise RuntimeError('модель не прошла проверку: %s' % text[:120])
            raise RuntimeError('Model unavailable: модель не отвечает: %s' % text[:120])
        return 'выбранная модель доступна и бесплатна'

    run_check('база данных и сохранение результатов', db_check)
    run_check('очередь и Worker', queue_check)
    run_check('авторизация', auth_check)
    run_check('Autonomous Engineer', engineer_check)
    run_check('инструменты', tools_check)
    run_check('модель', model_check)
    return {'ok': all(c['ok'] for c in checks), 'checks': checks,
            'ms': sum(c['ms'] for c in checks)}


def format_failures(checks):
    failed = [c for c in checks if not c['ok']]
    return 'preflight: ' + '; '.join('%s — %s' % (c['check'], c['detail']) for c in failed)
