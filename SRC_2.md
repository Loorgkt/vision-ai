# SOURCES 2 (executor, server, docs)

### sandbox/restricted_executor.py [1,$p]
```
#!/usr/bin/env python3
"""Executor for explicitly trusted project code, with hard resource limits.

This is NOT a sandbox for untrusted code. It provides real limits — CPU time,
address space, process count, file size, output size, wall clock, minimal
environment — and disables networking inside a private network namespace when
`unshare` is available. It does NOT provide filesystem containment: code can
still read/write host paths visible to the user running it. Untrusted execution
stays disabled until a verified container/VM host exists (see
docs/sandbox-and-hosting-research.md). Never run code you have not approved.
"""
from __future__ import annotations

import os
import re
from pathlib import Path
import resource
import shutil
import signal
import subprocess
import tempfile
import time

MAX_ARGV = 64
MAX_ARG_LEN = 4096
_UNSHARE = shutil.which('unshare')
_NETNS_PROBED = False
_NETNS_OK = False


def _probe_netns():
    global _NETNS_PROBED, _NETNS_OK
    if not _UNSHARE:
        _NETNS_PROBED = True
        return False
    if not _NETNS_PROBED:
        try:
            run = subprocess.run([_UNSHARE, '-Urn', '--', 'true'], capture_output=True, timeout=5)
            _NETNS_OK = run.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            _NETNS_OK = False
        _NETNS_PROBED = True
    return _NETNS_OK


class ExecResult:
    def __init__(self, argv, exit_code, stdout, stderr, timed_out, truncated, duration, isolated):
        self.argv, self.exit_code = argv, exit_code
        self.stdout, self.stderr = stdout, stderr
        self.timed_out, self.truncated = timed_out, truncated
        self.duration, self.isolated = duration, isolated  # isolated: network namespace active

    def as_dict(self):
        return {'argv': self.argv, 'exit_code': self.exit_code, 'stdout': self.stdout,
                'stderr': self.stderr, 'timed_out': self.timed_out, 'truncated': self.truncated,
                'duration': round(self.duration, 3), 'network_isolated': self.isolated}


class LaunchedProcess:
    """Background process started by RestrictedExecutor.spawn with the same limits."""

    def __init__(self, proc, out_path, err_path):
        self.proc, self.out_path, self.err_path = proc, out_path, err_path

    def exited(self):
        return self.proc.poll() is not None

    def read_output(self):
        def read_capped(path):
            if not path.exists():
                return ''
            data = path.read_bytes()[:200_000]
            return data.decode('utf-8', errors='replace')
        return read_capped(self.out_path), read_capped(self.err_path)

    def terminate(self):
        if self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                self.proc.kill()
            try:
                self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                pass
        self.out_path.unlink(missing_ok=True)
        self.err_path.unlink(missing_ok=True)


def netns_supported():
    """True when unprivileged network namespaces work on this host (public probe)."""
    return _probe_netns()


class RestrictedExecutor:
    def __init__(self, work_dir, *, cpu_seconds=5, wall_seconds=30, memory_mb=256,
                 max_processes=24, max_output=200_000, file_size_mb=10, network='none',
                 extra_env=None):
        self.work_dir = Path(work_dir)
        self.work_dir.mkdir(parents=True, exist_ok=True)
        (self.work_dir / 'tmp').mkdir(exist_ok=True)
        self.cpu_seconds = int(cpu_seconds)
        self.wall_seconds = float(wall_seconds)
        self.memory_bytes = int(memory_mb) * 1024 * 1024
        self.max_processes = max(4, int(max_processes))
        self.max_output = int(max_output)
        self.file_bytes = int(file_size_mb) * 1024 * 1024
        if network not in ('none', 'host'):
            raise ValueError("network must be 'none' or 'host'")
        self.network = network
        # Explicit probe configuration only: the caller's environment is never
        # passed through. Keys must look like config, never like secrets of ours.
        self.extra_env = {}
        for key, value in (extra_env or {}).items():
            if not isinstance(key, str) or not re.fullmatch(r'[A-Z_][A-Z0-9_]*', key):
                raise ValueError('invalid extra_env key')
            if key.startswith('VISION_'):
                raise ValueError('VISION_ variables must never reach project code')
            if not isinstance(value, str) or len(value) > 500:
                raise ValueError('invalid extra_env value')
            self.extra_env[key] = value

    def _limits(self):
        def setlimits():
            resource.setrlimit(resource.RLIMIT_CPU, (self.cpu_seconds, self.cpu_seconds + 1))
            resource.setrlimit(resource.RLIMIT_AS, (self.memory_bytes, self.memory_bytes))
            # Threads count against RLIMIT_NPROC per uid: on busy hosts (CI
            # runners) the user already owns hundreds of tasks, so a tight cap
            # makes threaded servers unable to spawn a request thread at all.
            # The floor keeps real fork-bomb protection while allowing threads.
            nproc = max(self.max_processes * 8, 512)
            resource.setrlimit(resource.RLIMIT_NPROC, (nproc, nproc))
            resource.setrlimit(resource.RLIMIT_FSIZE, (self.file_bytes, self.file_bytes))
            resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            os.setsid()
        return setlimits

    def spawn(self, argv):
        """Start a long-running process (e.g. a server) with the same limits/env.

        Caller must terminate() it. Wall timeout does not apply; RLIMITs do.
        """
        clean = self._validated_argv(argv)
        env = self._clean_env()
        isolated = self.network == 'none' and _probe_netns()
        cmd = ([_UNSHARE, '-Urn', '--'] if isolated else []) + clean
        stamp = str(os.getpid()) + '-' + str(time.monotonic_ns())
        out_path = self.work_dir / 'tmp' / f'launch-{stamp}-out.bin'
        err_path = self.work_dir / 'tmp' / f'launch-{stamp}-err.bin'
        out = open(out_path, 'wb+')
        err = open(err_path, 'wb+')
        proc = subprocess.Popen(cmd, cwd=str(self.work_dir), env=env, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=err, preexec_fn=self._limits())
        out.close()
        err.close()
        return LaunchedProcess(proc, out_path, err_path)

    def _validated_argv(self, argv):
        if not isinstance(argv, (list, tuple)) or not 1 <= len(argv) <= MAX_ARGV:
            raise ValueError('argv must be a list of 1..' + str(MAX_ARGV))
        clean = []
        for part in argv:
            if not isinstance(part, str) or not part or len(part) > MAX_ARG_LEN or '\x00' in part:
                raise ValueError('invalid argv entry')
            clean.append(part)
        return clean

    def _clean_env(self):
        # Never pass a parent secret or the caller's environment to project code.
        env = {'PATH': '/usr/bin:/bin', 'HOME': str(self.work_dir), 'TMPDIR': str(self.work_dir / 'tmp'),
               'LANG': 'C.UTF-8', 'PYTHONDONTWRITEBYTECODE': '1', 'LC_ALL': 'C.UTF-8'}
        env.update(getattr(self, 'extra_env', {}))
        assert not any(k.startswith('VISION_') for k in env)
        return env

    def run(self, argv, timeout=None):
        clean = self._validated_argv(argv)
        env = self._clean_env()
        isolated = self.network == 'none' and _probe_netns()
        cmd = ([_UNSHARE, '-Urn', '--'] if isolated else []) + clean
        out_path = self.work_dir / 'tmp' / 'exec-stdout.bin'
        err_path = self.work_dir / 'tmp' / 'exec-stderr.bin'
        started = time.monotonic()
        timed_out = False
        with open(out_path, 'wb+') as out, open(err_path, 'wb+') as err:
            proc = subprocess.Popen(cmd, cwd=str(self.work_dir), env=env, stdin=subprocess.DEVNULL,
                                    stdout=out, stderr=err, preexec_fn=self._limits())
            try:
                proc.wait(timeout=timeout or self.wall_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    proc.kill()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    pass
        duration = time.monotonic() - started

        def read_capped(path):
            data = path.read_bytes()[: self.max_output]
            try:
                return data.decode('utf-8', errors='replace')
            finally:
                path.unlink(missing_ok=True)

        truncated = out_path.stat().st_size > self.max_output or err_path.stat().st_size > self.max_output
        stdout, stderr = read_capped(out_path), read_capped(err_path)
        return ExecResult(list(clean), proc.returncode, stdout, stderr, timed_out,
                          truncated, duration, isolated)
```

### backend/vision_backend.py [616,720p]
```
class Worker:
    def __init__(self, store, gateway_factory=None):
        self.store, self.halt = store, threading.Event()
        self.gateway_factory = gateway_factory  # tests inject a fake; production uses FreeModelGateway
        self.thread = threading.Thread(target=self.loop, daemon=True)
    def start(self): self.thread.start()
    def stop(self):
        self.halt.set()
        if self.thread.ident is not None: self.thread.join(timeout=3)
    def _last_started_phase(self, jobid):
        """The phase that was actually running when the job crashed."""
        try:
            with self.store.connect() as db:
                rows = db.execute("SELECT data FROM job_events WHERE job_id=? AND kind='phase' "
                                  "ORDER BY id DESC LIMIT 60", (jobid,)).fetchall()
        except Exception:
            return None
        for row in rows:
            try:
                data = json.loads(row['data'] or '{}')
            except Exception:
                continue
            if data.get('started') and data.get('phase'):
                return data['phase']
        return None

    def _save_traceback(self, jobid, text):
        """Full traceback on the server (never shown raw to the user)."""
        try:
            log_dir = Path(self.store.directory) / 'logs'
            log_dir.mkdir(parents=True, exist_ok=True)
            path = log_dir / ('%s.log' % jobid)
            with open(path, 'a') as fh:
                fh.write('--- %s ---\n%s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), text))
            return str(path)
        except Exception:
            return None

    def loop(self):
        while not self.halt.is_set():
            item = self.store.claim()
            if item is None:
                self.halt.wait(0.1)
                continue
            jobid, kind, payload = item
            try:
                if kind == 'validate_project':
                    result = validate_project(payload)
                elif kind == 'agent_run':
                    result = self.run_agent(jobid, payload)
                elif kind == 'studio_run':
                    result = self.run_studio(jobid, payload)
                elif kind == 'improve_run':
                    result = self.run_improve(jobid, payload)
                elif kind == 'understand_run':
                    pmap = _load_sibling('vision_project_map', 'project_map.py')
                    result = pmap.build_map(payload['files'])
                elif kind == 'plan_run':
                    planning = _load_sibling('vision_planning', 'planning.py')
                    agent = load_agent_module()
                    factory = self.gateway_factory or agent.FreeModelGateway
                    executor_factory = None
                    if payload['allow_trusted_execution']:
                        def executor_factory(project_dir):
                            from restricted_executor import RestrictedExecutor
                            return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                                                      memory_mb=192, network='none')
                    work_root = Path(self.store.directory) / 'plan' / jobid
                    runner = planning.PlanExecutor(factory(), work_root, executor_factory=executor_factory)
                    result = runner.run(payload['goal'], board=payload.get('board'),
                                        files=payload.get('files'))
                elif kind == 'design_run':
                    intel = _load_sibling('vision_intelligence', 'intelligence.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
                    requirements = intel.analyze_requirements(payload['goal'], gw_factory())
                    design = intel.design_architecture(payload['goal'], requirements,
                                                       gw_factory(), existing=payload.get('files'))
                    review = intel.self_check_design(payload['goal'], requirements, design, gw_factory())
                    log = intel.DecisionLog()
                    log.from_design(design)
                    analysis = None
                    if payload.get('files'):
                        analysis = intel.analyze_code_architecture(payload['files'], design)
                    result = {'requirements': requirements, 'design': design, 'review': review,
                              'decision_log': log.entries(), 'code_analysis': analysis}
                elif kind == 'debug_run':
                    diag = _load_sibling('vision_diagnostics', 'diagnostics.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
                    evidence = diag.root_cause_analysis(payload['error_output'], payload['files'],
                                                        gateway=gw_factory())
                    result = {'root_cause': evidence,
                              'classified': evidence['classified'],
                              'related_files': evidence['related_files']}
                elif kind == 'game_run':
                    gdev = _load_sibling('vision_game_dev', 'game_dev.py')
                    agent_mod = load_agent_module()
                    gw_factory = self.gateway_factory or agent_mod.FreeModelGateway
                    executor_factory = None
                    if payload.get('allow_trusted_execution'):
                        def executor_factory(project_dir):
                            from restricted_executor import RestrictedExecutor
                            return RestrictedExecutor(project_dir, cpu_seconds=30, wall_seconds=60,
                                                      memory_mb=192, network='none')
```

### backend/vision_backend.py [1350,1399p]
```
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', required=True)
    parser.add_argument('--port', type=int, default=8766)
    parser.add_argument('--bind', default='127.0.0.1',
                        help='default loopback only; use 0.0.0.0 solely behind a TLS proxy with auth')
    args = parser.parse_args()
    origins = tuple(o.strip() for o in os.environ.get('VISION_ALLOWED_ORIGINS', '').split(',') if o.strip())
    try:
        rate_limit = int(os.environ.get('VISION_RATE_LIMIT', '120'))
    except ValueError:
        parser.error('VISION_RATE_LIMIT must be an integer')
    if not 1 <= rate_limit <= 100_000:
        parser.error('VISION_RATE_LIMIT out of range')
    token = os.environ.get('VISION_BACKEND_TOKEN', '')
    if len(token) < 32 or not token.isascii() or not token.isprintable() or any(ch.isspace() for ch in token):
        parser.error('VISION_BACKEND_TOKEN must be an ASCII token of at least 32 characters')
    store = Store(args.data_dir)
    try:
        import model_intelligence as _mi
        _mi.configure(Path(args.data_dir) / 'model_scores.json')
    except Exception:
        pass  # model scores are a best-effort enhancement
    worker = Worker(store)
    projects_mod = load_projects_module()
    projects_store = projects_mod.ProjectStore(Path(args.data_dir) / 'projects.db')
    try:
        if args.bind not in ('127.0.0.1', '0.0.0.0'):
            parser.error('--bind must be 127.0.0.1 or 0.0.0.0')
        if args.bind != '127.0.0.1' and not origins:
            print('WARNING: listening on all interfaces without VISION_ALLOWED_ORIGINS; '
                  'put a TLS proxy in front and configure allowed origins', flush=True)
        server = ThreadingHTTPServer((args.bind, args.port), make_handler(store, token, origins, rate_limit,
                                                                          projects_store, projects_mod))
        server.daemon_threads = True
        worker.start()
        prober = load_agent_module().model_router.HealthProbeThread()
        prober.start()
        def shutdown(*_): threading.Thread(target=server.shutdown, daemon=True).start()
        signal.signal(signal.SIGTERM, shutdown); signal.signal(signal.SIGINT, shutdown)
        print(f'VISION backend listening on {args.bind}:{server.server_port}; '
              f'untrusted execution disabled; trusted mode limited', flush=True)
        server.serve_forever(poll_interval=0.1)
    finally:
        worker.stop()
        if 'prober' in locals(): prober.stop()
        if 'server' in locals(): server.server_close()
        store.close()

if __name__ == '__main__': main()
```

### docs/sandbox-and-hosting-research.md [1,70p]
```
# Варианты хостинга и модульные проверки Sandbox Engine

Обзор ограничен перечисленными вариантами, а не всеми существующими провайдерами. Проверена опубликованная документация, а не реальные аккаунты; тарифы, регионы и требования могут меняться. Никакие платёжные методы и сервисы не подключались.

## Сравнение бесплатных вариантов

| Вариант | API и постоянная работа | Данные | Docker/исполнение | Ограничения и вывод |
|---|---|---|---|---|
| [Oracle OCI Always Free](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm) | Виртуальная машина с возможным публичным IP; постоянная работа не гарантирована из-за отзыва неиспользуемых VM и доступности ёмкости | В пределах Always Free есть блочные тома; резервные копии и восстановление надо проверять | Linux VM потенциально позволяет устанавливать Docker и изоляцию; фактически не проверено | Большинству пользователей нужен телефон и карта при регистр
| [Railway Free](https://docs.railway.com/pricing/free-plan) | HTTPS-домен для сервиса; спит при отсутствии исходящей активности и может остановиться при исчерпании квоты | По документации один том 0,5 ГБ и базы сохраняют данные; не проверено практически | Деплой контейнера возможен; запуск вложенного Docker/защищённых сред под управлением backend не подтверждён | По документации $5 включённого использования в месяц без карты, 0,5 ГБ RAM и до 1 vCPU; квоту разделяют ресурсы, она может закончитьс
| [Render Free](https://render.com/docs/free) | HTTPS web service, засыпает после 15 минут без входящих запросов | Локальная SQLite теряется при остановке/перезапуске; free Postgres истекает через 30 дней; постоянные диски платные | Запуск контейнера как web service; вложенный Docker/изолированные задания не подтверждены | Фоновый worker и долговечная локальная SQLite на free не доступны. Не подходит как постоянный backend в текущем виде. |
| [Northflank Sandbox](https://northflank.com/pricing) | Описан always-on free Sandbox в пределах квоты; реальные доступность и условия не проверены | Базы/тома зависят от конкретного плана и проверяемых квот | Платформа работает с контейнерами; доступность изоляции отдельных недоверенных заданий на free не подтверждена | [Документация](https://northflank.com/docs/v1/application/billing/pricing-on-northflank) требует платёжный метод для создания ресурсов даже на free. |
| [Cloudflare Workers + D1 Free](https://developers.cloudflare.com/workers/platform/limits/) | HTTP API обрабатывается по запросам, а не постоянно работающим процессом; бесплатный Worker ограничен CPU | [D1](https://developers.cloudflare.com/d1/platform/limits/) — SQLite-совместимая управляемая БД, не локальный файл backend | Обычный Workers runtime не является общим Docker-хостом; этот backend пришлось бы переписать под платформу | Возможный API/storage компонент, но не замена долговечному work
| [GitHub Actions](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) | Стандартные раннеры в публичном репозитории бесплатны; VM создаётся для работы и удаляется после | Файлы runner не являются постоянной БД; артефакты имеют свои правила | Стандартный Ubuntu runner действительно запустил Docker-пробы этого проекта | Только временный CI, **не постоянный сервер**. Не используйте как бесконечную очередь, не размещайте секреты в логах или пользовательский код в привилегиро

## Реализовано

- `sandbox/probe_engine.py`: узкий интерфейс `ProbeBackend` и `DockerProbeBackend`, принимающий только семь фиксированных доверенных проб, а не произвольные команды или проекты. Это инфраструктура испытаний, не публичный исполнитель. API backend по-прежнему отклоняет `execute`.
- `.github/workflows/sandbox-probes.yml`: только ручной запуск на стандартном Linux-раннере, `persist-credentials: false`, без пользовательских секретов и без автоматических повторов. Используется Docker image по закреплённому digest. Проверяются не-root, read-only root, отсутствие host-маркера и специально заданной host-переменной, отсутствие внешней сети, лимиты tmpfs, CPU/PID cgroups, память, ограничение времени и удаление контейнеров. Эти пробы не охватывают все возможные способы побега.
- `web/backend-client.js`: подготовительный транспорт, не включающий автоматическое подключение. Только HTTPS, ограниченные маршруты, bearer в заголовке, запрет redirect, без cookies, без записи ключа в localStorage. Нет UI и нет опубликованного backend; текущий loopback backend нельзя безопасно подключить к iPhone через интернет.
- Чат показывает фактически выбранную модель последнего успешного HTTP-запроса, в том числе явно настроенную резервную модель. Это не измеряет качество модели и не включает резерв без выбора пользователя.

## Проверено

- Локально: интерфейс probe backend и запрет произвольного probe; Docker отсутствует, интеграционный Docker-тест локально пропущен.
- GitHub Actions run `49777235501` на commit `6b31df5`: Linux CI действительно выполнил шесть доверенных Docker-проб; filesystem/secret, network, tmpfs, CPU/PID-конфигурация, memory и timeout показали PASS. Тест отсутствующего Docker там закономерно пропущен. Эти результаты относятся только к конкретному одноразовому раннеру и не подтверждают production-безопасность, gVisor, изоляцию другого сервера или возможность запускать пользовательский код.
- Подготовительный клиент протестирован с mock HTTPS и реально взаимодействовал с локальным backend через **только тестовый** HTTPS/CORS-шлюз с самоподписанным сертификатом и искусственным токеном. Проверены health, постановка JSON-задачи, статус, список, удаление. Тестовый шлюз — не production, настоящий iPhone и внешний хостинг не проверены.
- Проверен выбор резервной модели чата с тестовым API, её отображение и восстановление после перезагрузки. Весь прежний набор веб-тестов, 8 backend-тестов и 223 Swift-теста прошли локально; проверка реального провайдера и iPhone не выполнялась.

## Не проверено и осталось сделать

- gVisor/microVM, защита ядра, достоверный per-project storage, создание и очистка окружений при падении хоста, многопользовательская изоляция, атаки на daemon и supply-chain, системный аудит и долговечный внешний backend. Второй CI run `49778168772` на commit `ea6431a` дополнительно подтвердил ограничение числа процессов: семь доверенных проб прошли.
- Нельзя выводить из успеха ограниченных проб право выполнять произвольный код. Необходимо независимое изолированное окружение с защищёнными управляющими процессами/секретами, жёсткими лимитами и тестами на целевом хостинге.
- Сервер всё ещё local-only, без HTTPS, управления пользователями, надёжного хранения секретов и PWA UI. До внешнего доступа нужны аутентификация с ограничением прав, TLS, проверка Origin/CORS, rate limiting, безопасное хранение и восстановление, проверка хостинга на стоимость. Добавленный клиент не является развёртыванием backend и не включает фоновую работу.
- Нет серверной модели, настоящих автономных агентов и интегрированного исполнения проектов. Никакие реальные API-ключи и данные пользователя не использованы в тестовых gateway/CI.
```

### docs/backend-deployment.md [1,50p]
```
# Размещение backend VISION AI (этап M5) — бесплатный путь и ограничения

Дата: 2026-12-16. Платные сервисы не используются. Для постоянного размещения нужен **ваш** аккаунт на выбранном сервисе — я не могу создавать аккаунты и не запрашиваю пароли/платёжные данные.

## Что уже подготовлено (проверено локально)

- `Dockerfile` — образ python:3.13-slim, непривилегированный пользователь, healthcheck, данные в томе `/data`.
- `railway.toml` — конфигурация сборки/деплоя/healthcheck/рестартов.
- Backend готов к наружному размещению за TLS-прокси: `--bind 0.0.0.0` (по умолчанию loopback), CORS-allowlist `VISION_ALLOWED_ORIGINS`, лимит запросов `VISION_RATE_LIMIT` (по умолчанию 120/мин на IP), заголовки nosniff/no-referrer, публичная страница `/`, `/health` для мониторинга. Проверено тестами: preflight CORS, отказ чужому origin, реальное ограничение частоты (429), совместимость прежних функций.
- Типы задач: `validate_project`, `agent_run`, `studio_run` (создание проектов с реальными проверками в ограниченной trusted-среде). Недоверенное исполнение отключено.
- **Чат PWA через backend**: `POST /chat/completions` (алиас `/v1/chat/completions`) — совместимый с OpenAI прокси к бесплатному keyless-провайдеру моделей с потоковой передачей (SSE). Зачем: провайдер моделей не отдаёт `Access-Control-Allow-Origin`, и браузер (iPhone/Safari) физически не может вызывать его напрямую — обнаружено при физической проверке 2026-12-16. Допустимы только allowlisted бесплатные модели (`nvidia/nemotron-3.5-lightning`, `nvidia/nemotron-3-super-120b`); API-ключи и платёжн

## Вариант 1 (рекомендуемый): Railway Free ($0)

Официально (декабрь 2026, docs.railway.com/pricing/free-plan): тариф **Free — $0/мес**, без абонентской платы, **без кредитной карты** (автоплатежи невозможны), включает $5 ресурсов ежемесячно; при исчерпании — сервис останавливается до следующего цикла, списаний нет. Новые аккаунты стартуют с 30-дневного Trial (тоже $0, без карты); после его окончания нужно один раз выбрать план Free на странице Plans и перезадеплоить. Тариф Hobby ($5/мес) и выше — платные, НЕ использовать. Лимиты Free: 1 vCPU 

1. Вы создаёте аккаунт на railway.com (Sign up, удобно через GitHub; **карта не запрашивается вообще**) — **ваше действие**.
2. Создаёте сервис в веб-кабинете (без CLI и токенов): **New Project → Empty project → Add a Service → Docker Image →** `ghcr.io/loorgkt/vision-ai-backend:latest` **→ Deploy**.
3. Конфигурация: несекретные дефолты вшиты в образ (`VISION_ALLOWED_ORIGINS`, `VISION_RATE_LIMIT`); **секрет `VISION_BACKEND_TOKEN` в образ НИКОГДА не вшит** — он передаётся только как защищённая переменная сервиса (Railway Variables, шифруется платформой). Значение токена генерировать локально (`openssl rand -hex 48`) и не публиковать в отчётах/чатах. Ранее вшитый токен считать скомпрометированным и отозванным.
4. Volume (диск) 0.5 GB, монтировать в `/data` — SQLite переживает деплой/рестарт.
5. Проверка: `curl -H "Authorization: Bearer <токен>" https://<ваш-проект>.up.railway.app/health` → `{"status":"ok",...}` (сам `/health` защищён токеном; для проверки живости без токена служит публичная страница `/`, её же использовать для внешнего keep-alive пинга). Затем PWA → Настройки → URL backend + токен.

Ограничения честно: бесплатный кредит ~$5/мес; сервис засыпает без исходящего трафика на 5–10 минут (пробуждается по запросу); исчерпание кредита останавливает сервис до следующего цикла; для круглосуточной работы нужен периодический внешний ping (публичной страницы `/`) — например, бесплатный cron-монитор. Это не «вечный» сервер, но постоянный в пределах бесплатного тарифа.

## Вариант 2: Oracle Cloud Always Free VM

VM (ARM/AMD) всегда бесплатно, но регистрация требует телефон и банковскую карту (списаний нет). Docker/системd ставятся вручную; полный контроль, но администрирование — на вас. Детали — `docs/sandbox-and-hosting-research.md`.

## Вариант 3: временный preview (уже доступен без аккаунта)

Backend запущен в рабочей среде и выдаётся наружу временным бесплатным туннелем (SSH-туннель вроде serveo/localhost.run). Это работает, пока открыта рабочая сессия, и подходит для функциональной проверки PWA/iPhone прямо сейчас; это НЕ постоянное размещение: адрес туннеля может смениться при переподключении, у бесплатных туннелей бывает замедление и служебные страницы, TLS завершает третья сторона — секреты через такой туннель не отправлять. Кнопка live-preview платформы для PWA не годится (плат

## Подключение чата PWA к backend

PWA ходит в модель через backend как в обычный OpenAI-совместимый API:

| Поле в «Подключении модели» | Значение |
|---|---|
| Базовый URL API | URL backend (например, `https://<проект>.up.railway.app`) |
| Основная модель | `nvidia/nemotron-3.5-lightning` |
| Резервные модели (по желанию) | `nvidia/nemotron-3-super-120b` |
| API-ключ | токен backend (`VISION_BACKEND_TOKEN`) |

Приложение само добавляет `/chat/completions` к базовому URL; запрос проходит авторизацию и лимиты backend, модель вызывается allowlisted бесплатным провайдером, ответ потоком (SSE) возвращается в чат. Другой провайдер моделей можно указать прямо в PWA только если он отдаёт CORS-заголовки (иначе браузер заблокирует запрос).

## Безопасность при наружном размещении

- Всегда ставить TLS-прокси (Railway делает автоматически) и bearer-токен; без токена все запросы получают 401.
- CORS: только точные origin PWA; `*` допустим лишь для временных preview-URL (браузер разрешает Authorization без credentials).
- `studio_run` выполняет **сгенерированный** код в ограниченной trusted-среде (rlimits, сеть для проверок, kill по таймауту) — но БЕЗ файловой изоляции: включайте `allow_trusted_execution` только на своём сервере, где это приемлемо. Недоверенный код чужих пользователей — нельзя.
```

### tests-backend seams
```
test_agent_backend.py
test_agent_multifile.py
test_agent_workflow.py
test_ai_systems.py
test_app_studio.py
test_autonomous.py
test_backend.py
test_backend_chat.py
test_backend_hardening.py
test_background_jobs.py
test_builders.py
test_contract.py
test_creators.py
test_creators_deep.py
test_engines.py
test_improve.py
test_knowledge.py
test_l3_engines.py
test_l3_intelligence.py
test_l3_validation_regressions.py
test_media.py
test_model_router.py
test_multi_agent.py
test_planning.py
test_playable_smoke.py
test_project_context.py
test_project_map.py
test_projects.py
test_pwa_launch_wiring.py
test_pwa_transport.py
test_quality.py
test_quality_guard.py
test_real_project_validation.py
test_requirement_splitter.py
test_smart_repair.py
test_tools.py
test_web_control.py
test_worker_integration.py
tests-backend/test_autonomous.py:144:    class FakeBrowser:
tests-backend/test_backend_hardening.py:26:class FakeGateway:
tests-backend/test_agent_backend.py:26:class FakeGateway:
tests-backend/test_quality_guard.py:36:class FakeGw:
tests-backend/test_quality_guard.py:50:def fake_load_auton():
tests-backend/test_quality_guard.py:58:class FakeTools:
tests-backend/test_quality_guard.py:62:def fake_load_tools():
tests-backend/test_ai_systems.py:74:class MockUpstream(BaseHTTPRequestHandler):
tests-backend/test_backend_chat.py:33:class MockUpstream:
tests-backend/test_creators.py:76:class Fake:
tests-backend/test_improve.py:30:class FakeExecutor:
tests-backend/test_improve.py:43:class FakeGateway:
tests-backend/test_web_control.py:21:class FakeDriver:
tests-backend/test_worker_integration.py:46:class MockLLM:
tests-backend/test_worker_integration.py:1077:    gw = aw.FreeModelGateway()
tests-backend/test_worker_integration.py:1340:    class FakeExec:
tests-backend/test_app_studio.py:79:class Fake:
tests-backend/test_agent_workflow.py:10:class FakeGateway:
tests-backend/test_agent_workflow.py:42:    with pytest.raises(m.WorkflowError):m.FreeModelGateway(models=['paid/unknown'])
tests-backend/test_agent_workflow.py:81:    gateway=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));gateway.opener=Opener(429)
tests-backend/test_agent_workflow.py:85:    gateway=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));gateway.opener=Opener(401)
tests-backend/test_agent_workflow.py:96:    gateway=m.FreeModelGateway();gateway.opener=Opener()
tests-backend/test_agent_workflow.py:167:    g=m.FreeModelGateway()
tests-backend/test_agent_workflow.py:199:    g=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',))
tests-backend/test_agent_workflow.py:221:    g=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));g.opener=Opener()
tests-backend/test_agent_workflow.py:238:    g=m.FreeModelGateway(models=('nvidia/nemotron-3.5-lightning',));g.opener=Opener()
tests-backend/test_l3_intelligence.py:37:class FakeGateway:
```
