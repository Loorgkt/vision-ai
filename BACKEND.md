# BACKEND INVENTORY (generated, read-only)

## 1. python files in backend/ and sandbox/ (lines)
```
 10974 total
  1399 backend/vision_backend.py
  1104 backend/planning.py
   972 backend/autonomous.py
   650 backend/creators.py
   589 backend/agent_workflow.py
   580 backend/quality.py
   419 backend/tools_registry.py
   415 backend/media.py
   354 backend/project_context.py
   333 backend/intelligence.py
   284 backend/contract.py
   283 backend/app_studio.py
   240 backend/background_jobs.py
   239 backend/creators_deep.py
   235 backend/projects.py
   230 backend/builders.py
   222 backend/engines.py
   213 sandbox/restricted_executor.py
   195 backend/improve.py
   192 backend/diagnostics.py
   191 backend/game_dev.py
   186 backend/web_control.py
   181 backend/project_map.py
   179 backend/requirement_splitter.py
   160 backend/project_memory.py
   149 backend/model_router.py
   142 backend/coordinator.py
   140 sandbox/probe_engine.py
   140 backend/model_intelligence.py
   133 backend/multi_agent.py
   103 backend/preflight.py
    97 backend/knowledge.py
    25 backend/security_preflight.py
```

## 2. ls backend, requirements
```
total 588
drwxr-xr-x  3 runner runner  4096 Dec 26 07:59 .
drwxr-xr-x 15 runner runner  4096 Dec 26 07:59 ..
-rw-r--r--  1 runner runner  9918 Dec 26 07:59 README.md
-rw-r--r--  1 runner runner 31858 Dec 26 07:59 agent_workflow.py
-rw-r--r--  1 runner runner 14610 Dec 26 07:59 app_studio.py
-rw-r--r--  1 runner runner 50626 Dec 26 07:59 autonomous.py
-rw-r--r--  1 runner runner 10564 Dec 26 07:59 background_jobs.py
-rw-r--r--  1 runner runner 10424 Dec 26 07:59 builders.py
-rw-r--r--  1 runner runner 12352 Dec 26 07:59 contract.py
-rw-r--r--  1 runner runner  5813 Dec 26 07:59 coordinator.py
-rw-r--r--  1 runner runner 36305 Dec 26 07:59 creators.py
-rw-r--r--  1 runner runner 10662 Dec 26 07:59 creators_deep.py
-rw-r--r--  1 runner runner  9030 Dec 26 07:59 diagnostics.py
-rw-r--r--  1 runner runner 10657 Dec 26 07:59 engines.py
-rw-r--r--  1 runner runner 10411 Dec 26 07:59 game_dev.py
-rw-r--r--  1 runner runner  9212 Dec 26 07:59 improve.py
-rw-r--r--  1 runner runner 15113 Dec 26 07:59 intelligence.py
drwxr-xr-x  2 runner runner  4096 Dec 26 07:59 knowledge
-rw-r--r--  1 runner runner  3461 Dec 26 07:59 knowledge.py
-rw-r--r--  1 runner runner 19005 Dec 26 07:59 media.py
-rw-r--r--  1 runner runner  5095 Dec 26 07:59 model_intelligence.py
-rw-r--r--  1 runner runner  5900 Dec 26 07:59 model_router.py
-rw-r--r--  1 runner runner  5955 Dec 26 07:59 multi_agent.py
-rw-r--r--  1 runner runner 59299 Dec 26 07:59 planning.py
-rw-r--r--  1 runner runner  4794 Dec 26 07:59 preflight.py
-rw-r--r--  1 runner runner 14450 Dec 26 07:59 project_context.py
-rw-r--r--  1 runner runner  7624 Dec 26 07:59 project_map.py
-rw-r--r--  1 runner runner  6684 Dec 26 07:59 project_memory.py
-rw-r--r--  1 runner runner 10893 Dec 26 07:59 projects.py
-rw-r--r--  1 runner runner 24711 Dec 26 07:59 quality.py
-rw-r--r--  1 runner runner  7975 Dec 26 07:59 requirement_splitter.py
-rw-r--r--  1 runner runner  1256 Dec 26 07:59 security_preflight.py
-rw-r--r--  1 runner runner 18328 Dec 26 07:59 tools_registry.py
-rw-r--r--  1 runner runner 77389 Dec 26 07:59 vision_backend.py
-rw-r--r--  1 runner runner  7217 Dec 26 07:59 web_control.py
```

## 3. server framework imports
```
backend/creators.py:24:from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
backend/vision_backend.py:28:from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
```

## 4. routes (string paths)
```
backend/model_router.py:108:    req = urllib.request.Request(api_base + '/chat/completions', data=body, method='POST',
backend/agent_workflow.py:138:        req=urllib.request.Request(BASE+'/models',headers={'Accept':'application/json'})
backend/agent_workflow.py:170:                req=urllib.request.Request(BASE+'/chat/completions',data=json.dumps(body,ensure_ascii=False).encode(),
backend/vision_backend.py:1051:                request = urllib.request.Request(base + '/chat/completions',
backend/vision_backend.py:1105:            if path == '/projects':
backend/vision_backend.py:1127:            if path == '/projects':
backend/vision_backend.py:1153:            if path == '/health': return self.reply(200, {'status': 'ok', 'executor': 'disabled',
backend/vision_backend.py:1156:            if path == '/models':
backend/vision_backend.py:1177:            if path == '/jobs':
backend/vision_backend.py:1181:            if path == '/push/vapid-public-key':
backend/vision_backend.py:1225:            if path not in ('/chat/completions', '/v1/chat/completions') \
backend/vision_backend.py:1228:            if path == '/push/subscribe':
backend/vision_backend.py:1251:            if projects is not None and (path == '/projects' or re.fullmatch(r'/projects/[0-9a-f]{32}/versions', path)):
backend/vision_backend.py:1265:            if path == '/models':
backend/vision_backend.py:1318:            if path in ('/chat/completions', '/v1/chat/completions'):
backend/vision_backend.py:1328:            if path != '/jobs': return self.reply(404, {'error': 'not found'})
```

## 5. env variable names
```
      5 VISION_HOST_PROBE_SECRET
      5 VISION_BACKEND_TOKEN
      4 VISION_RATE_LIMIT
      3 VISION_ALLOWED_ORIGINS
      2 VISION_HOST_PROBE_PATH
      1 VISION_VAPID_PUBLIC
      1 VISION_VAPID_PRIVATE
      1 VISION_MODEL_SCORES
      1 VISION_CHAT_UPSTREAM
--- other environ/getenv names
      2 environ['VISION_HOST_PROBE_SECRET'
      2 environ.get('RAILWAY_GIT_COMMIT_SHA'
      1 environ["VISION_HOST_PROBE_PATH"
      1 environ.pop('VISION_HOST_PROBE_SECRET'
      1 environ.get('VISION_VAPID_PUBLIC'
      1 environ.get('VISION_VAPID_PRIVATE'
      1 environ.get('VISION_RATE_LIMIT'
      1 environ.get('VISION_MODEL_SCORES'
      1 environ.get('VISION_HOST_PROBE_SECRET'
      1 environ.get('VISION_CHAT_UPSTREAM'
      1 environ.get('VISION_BACKEND_TOKEN'
      1 environ.get('VISION_ALLOWED_ORIGINS'
```

## 6. auth
```
backend/creators.py:132:               'key sent as Bearer). Tests must use tempfile for state and bind sockets to port 0.'),
backend/creators.py:231:    real model provider. Records the Authorization header it received.
backend/creators.py:249:                outer.requests.append({'auth': self.headers.get('Authorization', ''),
backend/creators.py:491:                bearer_ok = forwarded and mock.requests[0].get('auth', '').startswith('Bearer probe-key')
backend/preflight.py:21:                  worker_alive=None, token_env='VISION_BACKEND_TOKEN',
backend/vision_backend.py:15:import hmac
backend/vision_backend.py:1095:            self.send_header('Access-Control-Allow-Headers', 'Authorization, Content-Type, Idempotency-Key')
backend/vision_backend.py:1101:            header = self.headers.get('Authorization', '')
backend/vision_backend.py:1102:            return hmac.compare_digest(header.encode('utf-8'), ('Bearer ' + token).encode('utf-8'))
backend/vision_backend.py:1364:    token = os.environ.get('VISION_BACKEND_TOKEN', '')
backend/vision_backend.py:1366:        parser.error('VISION_BACKEND_TOKEN must be an ASCII token of at least 32 characters')
```

## 7. code execution
```
backend/creators.py:36:from restricted_executor import RestrictedExecutor  # noqa: E402
backend/quality.py:302:import os, socket, subprocess, sys, time
backend/quality.py:312:        subprocess.run(['ip', 'link', 'set', 'lo', 'up'], capture_output=True, timeout=3)
backend/quality.py:348:    child = subprocess.Popen([sys.executable, target, '--port', str(port)],
backend/quality.py:349:                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
backend/quality.py:369:    child = subprocess.Popen([sys.executable, target], stdout=subprocess.PIPE,
backend/quality.py:370:                             stderr=subprocess.PIPE)
backend/quality.py:374:    except subprocess.TimeoutExpired:
backend/quality.py:392:    run = subprocess.run([sys.executable, '-c', 'import %s' % target],
backend/quality.py:421:    run = subprocess.run([sys.executable, '-c', code],
backend/improve.py:25:from restricted_executor import RestrictedExecutor  # noqa: E402
backend/builders.py:12:  docker_context  -> .tar.gz valid `docker build` context (Dockerfile included)
backend/builders.py:33:KINDS = ('web_static', 'pwa', 'godot_pc', 'android_context', 'docker_context',
backend/builders.py:206:    elif kind == 'docker_context':
backend/builders.py:208:        entries.setdefault('.dockerignore', '.git\n*.pyc\n__pycache__\n')
backend/builders.py:210:        artifact = {'name': '%s-docker-context.tar.gz' % name, 'format': 'tar.gz',
backend/builders.py:212:        notes.append('docker build context packaged (Dockerfile included)')
backend/autonomous.py:434:    return 'docker_context'
backend/media.py:23:import subprocess
backend/media.py:261:    probe = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0',
backend/media.py:403:        proc = subprocess.run(
backend/app_studio.py:28:from restricted_executor import RestrictedExecutor  # noqa: E402
backend/security_preflight.py:7:import subprocess
backend/security_preflight.py:11:    executables={name: bool(shutil.which(name)) for name in ('docker','podman','bwrap','runsc','unshare')}
backend/security_preflight.py:19:            result=subprocess.run(['unshare','-Urnm','sh','-c','test -r /etc/passwd'],stdin=subprocess.DEVNULL,stdout
backend/security_preflight.py:22:        except (OSError,subprocess.TimeoutExpired): report['namespace_probe']='unavailable or restricted'
backend/planning.py:52:    import hashlib, subprocess, tempfile
backend/planning.py:59:        proc = subprocess.run(
backend/planning.py:65:    except subprocess.TimeoutExpired:
backend/vision_backend.py:181:                               'docker_context', 'unity_build', 'roblox_build'):
backend/vision_backend.py:231:                                                 'android_context', 'docker_context',
backend/vision_backend.py:680:                            from restricted_executor import RestrictedExecutor
backend/vision_backend.py:718:                            from restricted_executor import RestrictedExecutor
backend/vision_backend.py:733:                            from restricted_executor import RestrictedExecutor
backend/vision_backend.py:780:                            from restricted_executor import RestrictedExecutor
backend/engines.py:15:import subprocess
backend/tools_registry.py:268:                        add('shell-execution', 'high', node.lineno, 'subprocess with shell=True')
```

## 8. classes in backend
```
backend/agent_workflow.py:31:class WorkflowError(Exception): pass
backend/agent_workflow.py:34:class ModelOutputError(WorkflowError):
backend/agent_workflow.py:112:class NoRedirect(urllib.request.HTTPRedirectHandler):
backend/agent_workflow.py:117:class FreeModelGateway:
backend/agent_workflow.py:479:class AgentWorkflow:
backend/app_studio.py:34:class StudioError(aw.WorkflowError):
backend/app_studio.py:42:class AppStudio:
backend/autonomous.py:54:class _NoMemory:
backend/autonomous.py:76:class AutonomousError(Exception):
backend/autonomous.py:80:class Journal:
backend/builders.py:74:class BuildError(Exception):
backend/contract.py:29:class ContractError(ValueError):
backend/coordinator.py:33:class CoordinationError(ValueError):
backend/creators.py:150:class MockTelegram:
backend/creators.py:227:class MockLLM:
backend/creators.py:283:class CreatorStudio(AppStudio):
backend/game_dev.py:36:class GameDevError(aw.WorkflowError):
backend/improve.py:32:class ImproveError(aw.WorkflowError):
backend/improve.py:68:class ImproveRunner:
backend/intelligence.py:39:class IntelligenceError(aw.WorkflowError):
backend/intelligence.py:302:class DecisionLog:
backend/media.py:46:class MediaError(ValueError):
backend/model_router.py:25:class HealthRegistry:
backend/model_router.py:131:class HealthProbeThread(threading.Thread):
backend/multi_agent.py:96:class TeamContext:
backend/planning.py:33:class PlanningError(aw.WorkflowError):
backend/planning.py:549:class PlanExecutor:
backend/preflight.py:16:class PreflightError(RuntimeError):
backend/project_context.py:41:class ContextError(ValueError):
backend/project_map.py:28:class ProjectMapError(ValueError):
backend/project_memory.py:28:class MemoryError_(ValueError):
backend/project_memory.py:36:class ProjectMemory:
backend/projects.py:26:class ProjectError(ValueError):
backend/projects.py:46:class ProjectStore:
backend/quality.py:31:class QualityError(ValueError):
backend/tools_registry.py:25:class ToolError(ValueError):
backend/tools_registry.py:42:class _HTMLCheck(html.parser.HTMLParser):
backend/tools_registry.py:311:class ToolRegistry:
backend/vision_backend.py:400:class Store:
backend/vision_backend.py:616:class Worker:
backend/web_control.py:32:class ControlError(Exception):
backend/web_control.py:87:class PlaywrightDriver:
```

## 9. top-level defs of key files
```
--- backend/agent_workflow.py
31:class WorkflowError(Exception): pass
34:class ModelOutputError(WorkflowError):
48:def is_transient_error(error):
63:def _open_with_budget(opener, req, call_timeout, budget):
83:def _complete_with_budget(gateway, role, system, user, budget=None):
112:class NoRedirect(urllib.request.HTTPRedirectHandler):
117:class FreeModelGateway:
211:def _record_outcome(model, role, ok, latency_ms=None):
223:def _load_json(candidate):
227:def extract_files_pairs(text):
252:def parse_json(text):
291:def normalize_model_newlines(path,content):
315:def _safe_path(path):
322:def validate_manifest(paths):
337:def normalize_plan(data):
376:def validate_files(files):
399:def fill_files(call, goal, plan, manifest, existing, small_prompt, batch_prompt,
449:def static_checks(files):
467:def write_checkpoint(path,data):
479:class AgentWorkflow:
571:def main():
--- backend/vision_backend.py
49:def validate_project(payload):
83:def validate_agent_run(payload):
99:def validate_studio_run(payload):
117:def validate_improve_run(payload):
139:def validate_plan_run(payload):
161:def validate_understand_run(payload):
174:def validate_build_run(payload):
191:def validate_web_control_run(payload):
204:def validate_autonomous_run(payload):
239:def validate_design_run(payload):
253:def validate_debug_run(payload):
266:def validate_game_run(payload):
282:def validate_quality_run(payload):
298:def validate_image_job(payload):
318:def validate_video_job(payload):
338:def load_creators_module():
342:def load_media_module():
346:def load_improve_module():
350:def load_agent_module():
367:def validate_chat_body(obj, allowed):
400:class Store:
616:class Worker:
950:def _load_sibling(name, filename):
962:def load_projects_module():
966:def load_tools_module():
970:def validate_tool_run(payload):
980:def make_handler(store, token, origins=(), rate_limit=120, projects=None, projects_mod=None):
1350:def main():
--- backend/autonomous.py
54:class _NoMemory:
76:class AutonomousError(Exception):
80:class Journal:
116:def _is_transient_error(error):
132:def _load_cycle_ckpt(work_root, goal):
142:def _cleanup_cycle_ckpt(work_root):
152:def _save_cycle_ckpt(work_root, goal, stages, artifacts):
169:def materialize_files(work_root, files):
196:def checkpoint_snapshot(work_root):
231:def _failure_category(verdict, failed_phase=None):
253:def _final_verdict(board, verify, final_tests, integrity, quality_result, engine_result,
419:def _auto_build_kind(files):
437:def _engine_for(kind, files):
448:def run_autonomous(goal, options, gateway, work_root, executor_factory=None,
969:def aw_validate_files(raw):
--- backend/planning.py
33:class PlanningError(aw.WorkflowError):
37:def _is_transient_model_error(error):
48:def install_dependencies(requirements_text):
78:def _valid_path(p):
88:def normalize_board(data):
193:def _topo_order(tasks):
215:def ready_tasks(board):
222:def _is_test_path(path):
237:def _excerpt_failures(output, limit=2500):
254:def _failure_report(outcomes, limit=3000):
269:def _related_paths(ctx, seed_paths, depth=2):
290:def _db_schema_note(files, limit=1800):
301:def _repair_file_linked(path, content, kept_texts, known_paths):
321:def overlay_signature(files):
329:def _validate_files_strict(raw):
349:def run_verify(verify, files, executor_factory=None, scope=None):
477:def component_checks(task_files, all_files):
509:def _test_scope_for(task_files, all_files):
549:class PlanExecutor:
--- backend/project_memory.py
28:class MemoryError_(ValueError):
32:def _hash(content):
36:class ProjectMemory:
```

## 10. railway.toml, Dockerfile tail
```
[build]
builder = "DOCKERFILE"
dockerfilePath = "Dockerfile"

[deploy]
startCommand = "python3 /app/backend/vision_backend.py --data-dir /data --port ${PORT:-8766} --bind 0.0.0.0"
healthcheckPath = "/"
healthcheckTimeout = 30
restartPolicyType = "ON_FAILURE"
restartPolicyMaxRetries = 3
--- Dockerfile tail

# Non-root runtime user for file ownership; process runs as root (see below).
RUN useradd --create-home --uid 10001 vision
WORKDIR /app
COPY backend/ /app/backend/
COPY sandbox/ /app/sandbox/

# NOTE: the container runs as root on purpose — platform volume mounts
# (e.g. Railway /data) are root-owned and the process must be able to
# create the SQLite store there. Untrusted execution stays disabled.
RUN mkdir -p /data && chown -R vision:vision /data /app
ENV PYTHONUNBUFFERED=1

# Non-secret defaults (overridable by platform variables). The secret
# VISION_BACKEND_TOKEN is NEVER baked into the image — it is provided
# only as a protected platform variable.
ENV VISION_ALLOWED_ORIGINS=https://loorgkt.github.io \
    VISION_RATE_LIMIT=120
VOLUME ["/data"]
EXPOSE 8766

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s \
  CMD python3 -c "import urllib.request,os,sys;port=os.environ.get('PORT','8766');sys.exit(0 if urllib.request.urlopen(f'http://127.0.0.1:{port}/',timeout=4).status==200 else 1)"

CMD ["sh", "-c", "python3 /app/backend/vision_backend.py --data-dir /data --port ${PORT:-8766} --bind 0.0.0.0"]
```

## 11. workflows (first 25 lines each)
```
--- .github/workflows/auto-rerun.yml
# Самовосстановление CI: GitHub периодически не даёт macOS-раннер
# («The job was not acquired by Runner of type hosted», отмена ровно на 15-й минуте,
# 0 выполненных шагов — дефицит мощностей arm64-пула, ноябрь–декабрь 2026).
# Этот workflow ждёт паузу и перезапускает ТОЛЬКО такие «потерянные» джобы.
# Настоящие ошибки сборки/тестов НЕ перезапускаются — их разбираем вручную.
name: Auto-rerun lost runners

on:
  workflow_run:
    workflows: ["CI"]
    types: [completed]

permissions:
  actions: write

jobs:
  retry-lost-macos:
    if: ${{ github.event.workflow_run.conclusion == 'failure' && github.event.workflow_run.run_attempt < 3 }}
    runs-on: ubuntu-latest
    steps:
      - name: Перезапустить джобы, оставшиеся без раннера
        env:
          GH_TOKEN: ${{ github.token }}
          RUN_ID: ${{ github.event.workflow_run.id }}
          REPO: ${{ github.repository }}
--- .github/workflows/backend-image.yml
name: Backend image

on:
  push:
    branches: [main]
    paths:
      - 'backend/**'
      - 'sandbox/**'
      - 'tests-backend/**'
      - 'Dockerfile'
      - '.github/workflows/backend-image.yml'
  workflow_dispatch:

permissions:
  contents: read
  packages: write

env:
  IMAGE: ghcr.io/loorgkt/vision-ai-backend

jobs:
  build:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
--- .github/workflows/ci.yml
name: CI

on:
  push:
    branches: [ main ]
  pull_request:
    branches: [ main ]
  workflow_dispatch:
  schedule:
    # Ежедневная пересборка: держит свежую подпись (бесплатный Apple ID живёт 7 дней)
    - cron: "17 4 * * *"

permissions:
  contents: write   # публикация установочной страницы в gh-pages

# Блок concurrency УДАЛЁН (14.12.2026): группа ci-${{ github.ref }} вызывала
# вытеснение стоящих в очереди ранов — выражение в cancel-in-progress работало
# как true для push, а rerun-failed-jobs из auto-rerun отменял новый queued-ран
# (3 подтверждённых случая). Без группы раны независимы; одновременность
# macOS-джобов сдерживает guard в auto-rerun.yml.

jobs:
  # ─────────────────────────────────────────────────────────────
  # 0) Ядро (VisionCore): swift test + интеграционный SSE-smoke на Linux
  #    Быстрый фидбек: логика драйверов, БД, роутера без macOS-раннера.
--- .github/workflows/inventory-backend.yml
name: inventory-backend
on:
  workflow_dispatch:
  push:
    branches: [main]
    paths: ['.github/workflows/inventory-backend.yml']
permissions:
  contents: write
jobs:
  report:
    runs-on: ubuntu-latest
    timeout-minutes: 40
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.13"
      - name: Build report
        shell: bash
        run: |
          set +e
          OUT=/tmp/BACKEND.md
          sec() { { echo; echo "## $1"; echo '```'; } >> "$OUT"; }
          end() { echo '```' >> "$OUT"; }
          echo "# BACKEND INVENTORY (generated, read-only)" > "$OUT"
--- .github/workflows/inventory.yml
name: inventory
on:
  push:
    paths: [".github/workflows/inventory.yml"]
  workflow_dispatch:
permissions:
  contents: write
jobs:
  inventory:
    runs-on: ubuntu-latest
    timeout-minutes: 10
    steps:
      - uses: actions/checkout@v4
        with: {ref: main, fetch-depth: 50}
      - name: Build inventory (read-only)
        run: |
          mkdir -p /tmp/inv
          python3 - <<'PY'
          import os, re, json, subprocess
          BUDGET = 42000
          def sh(*a):
              return subprocess.run(a, capture_output=True, text=True).stdout
          files = [f for f in sh('git', 'ls-files').splitlines() if f and os.path.isfile(f)]
          APPLE = {'.swift', '.plist', '.storyboard', '.xib', '.entitlements', '.pbxproj', '.xcconfig',
                   '.xcscheme', '.xcworkspacedata', '.strings', '.xcstrings'}
--- .github/workflows/pwa-pages.yml
name: Deploy PWA
on:
  workflow_dispatch:
  push:
    branches: [main]
    paths: ['web/**', '.github/workflows/pwa-pages.yml']
permissions:
  contents: read
  pages: write
  id-token: write
concurrency:
  group: pwa-pages
  cancel-in-progress: false
jobs:
  deploy:
    runs-on: ubuntu-latest
    environment:
      name: github-pages
      url: ${{ steps.deployment.outputs.page_url }}
    steps:
      - uses: actions/checkout@v5
      - name: Проверка синтаксиса веб-кода
        run: |
          node --check web/app.js
          node --check web/backend-client.js
--- .github/workflows/sandbox-probes.yml
name: Sandbox trusted probes
on:
  workflow_dispatch:
permissions:
  contents: read
jobs:
  trusted-probes:
    runs-on: ubuntu-latest
    timeout-minutes: 8
    steps:
      - uses: actions/checkout@v5
        with:
          persist-credentials: false
      - name: Pull pinned probe runtime
        run: docker pull python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8
      - name: Run fixed trusted security probes (not user code)
        env:
          VISION_REQUIRE_DOCKER_TESTS: '1'
        run: python3 -m unittest discover -s tests-sandbox -p 'test_*.py' -v
--- .github/workflows/scheduled-retry.yml
# Безусловное самовосстановление CI при нехватке macOS-раннеров GitHub.
# auto-rerun.yml перезапускает потерянные джобы внутри рана (до 3 попыток).
# Этот workflow срабатывает каждые 30 минут и, если ВСЕ попытки исчерпаны
# и единственные отказы — «раннер не получен» (0 шагов), запускает СВЕЖИЙ ран CI.
# Настоящие ошибки сборки/тестов (REAL > 0) не перезапускаются — их чинит разработчик.
name: Scheduled retry (lost runners)

on:
  schedule:
    # Ограниченные окна (2/сутки), а не каждые 30 минут — по требованию
    # «не запускай бесконечные повторные CI».
    - cron: "23 3,11 * * *"
  workflow_dispatch:

permissions:
  actions: write
  contents: read

jobs:
  maybe-dispatch:
    runs-on: ubuntu-latest
    steps:
      - name: Перезапустить CI, если он упал только из-за отсутствия раннера
        env:
          GH_TOKEN: ${{ github.token }}
```

## 12. docs list
```
01-feasibility-architecture.md
02-build-and-install.md
03-upload-to-github-from-iphone.md
429-recovery-fix-report.md
agent-loop-report.md
agent-sample
analysis-six-engines.md
audit-m-r1-r5.md
audit-r6-r9.md
audit-status-2026-12-14.md
autonomous-recovery-system-report.md
backend-deployment.md
backend-stage1-report.md
background-job-engine.md
benchmark-l3-results.json
capability-benchmark-report.md
changes-journal.md
ci-run-log.md
defect-fixes-report.md
design-stage-recovery-fix-report.md
engine-upgrade-plan.md
final-report.md
final-validation-report.md
free-models-research.md
full-audit-report.md
full-technical-audit-preparation.md
github-copy-ci-workflow.txt
github-copy-gitignore.txt
input-system-20k.md
install-iphone-only.md
iphone-checklist.md
isolation-infrastructure-review.md
l3-audit.md
l3-final-report.md
l3-validation-results.json
l3-validation-results.run1.json
l3-validation-results.run2.json
manifest-verify-audit.md
modernization-audit-and-plan.md
pwa-audit.md
pwa-status.md
release-audit.md
release-plan.md
report-2026-12-14.md
roadmap-next.md
sandbox-and-hosting-research.md
smart-repair-engine-fix-report.md
stage3-architecture.md
stage3-progress.md
stage3-report.md
stage4-report.md
stage5-architecture.md
stage5-report.md
studio-e2e-report.md
testing-checklist.md
```

## 13. install test deps
```
```

## 14. pytest tests-backend (no API keys)
```
............................................................s........... [ 20%]
........................................................................ [ 40%]
.....................................s.................................. [ 60%]
........................................................................ [ 80%]
.....................................................................    [100%]
355 passed, 4 skipped in 63.70s (0:01:03)
```

## 15. pytest tests-sandbox
```
..sF....s...                                                             [100%]
=================================== FAILURES ===================================
E   AssertionError: False is not true : Some isolation probes failed
----------------------------- Captured stdout call -----------------------------
PROBE filesystem_secret: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
PROBE network: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
PROBE disk: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
PROBE cpu_pids: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
PROBE process_limit: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
PROBE memory: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
PROBE timeout: FAIL docker: Error response from daemon: No such image: python@sha256:94167f61bd1ac946d05c1693f3ac2bc0eacfd9258d37ed021766acb6fb7893b8

Run 'docker run --help' for more information
/opt/hostedtoolcache/Python/3.13.18/x64/lib/python3.13/unittest/case.py:744: AssertionError: False is not true : Some isolation probes failed
=========================== short test summary info ============================
FAILED tests-sandbox/test_probe_engine.py::DockerIntegrationTests::test_trusted_isolation_probes - AssertionError: False is not true : Some isolation probes failed
1 failed, 9 passed, 2 skipped in 2.84s
```
