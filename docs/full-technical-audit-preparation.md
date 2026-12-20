# VISION AI — Полная техническая инвентаризация перед независимым аудитом

Дата: 2026-12-20. Статус: сбор информации ЗАВЕРШЁН.
Git-коммит на момент сбора: `b5e88ed` (рабочее дерево чистое).
Режим: **только чтение** — код, архитектура, настройки и данные не изменялись.
Единственный созданный файл — этот отчёт.

Каждый факт помечен уровнем достоверности:
**[П]** — подтверждено проверкой (живой прогон / прогон тестов / API-запрос в этой инвентаризации),
**[К]** — подтверждено только чтением исходного кода,
**[О]** — сообщено предыдущими отчётами (docs/*), не перепроверялось,
**[Н]** — не проверено.

---

## Краткая сводка

| Показатель | Значение |
|---|---|
| Изучено компонентов | 29 модулей backend, 17 файлов PWA, 6 CI-workflow, Dockerfile/деплой, 31 тестовый файл, 40+ документов |
| Тестов собрано / пройдено | 257 / 256 passed, 1 skipped |
| Проблем обнаружено | 8 (P1–P8) |
| Конкретных проверок выполнено | 12 (из них 5 — против production при инвентаризации) |

---

## 1. Текущая архитектура

### 1.1 Общая схема

```
PWA (GitHub Pages, https://loorgkt.github.io/vision-ai/)
   │  HTTPS + CORS (Origin разрешён на backend)
   ▼
Backend: vision_backend.py — один процесс (python:3.13-slim)
   ├─ HTTP-слой (make_handler): авторизация, rate-limit, CORS, роуты
   ├─ Store: /data/jobs.sqlite3 (задачи + события)
   ├─ Worker: один поток цикла claim→execute→finish/pause
   ├─ HealthProbeThread: здоровье моделей (model_router)
   ├─ /data/projects.db (архив проектов, R4)
   ├─ /data/memory/ (Project Memory), /data/autonomous/<job>/ (рабочие каталоги)
   └─ /data/logs/<job>.log (traceback'и сбоев)
```
[П] — схема подтверждена чтением main() (vision_backend.py), Dockerfile и живыми API-ответами.

### 1.2 Frontend (PWA)

Классическое SPA без фреймворков и сборки, в 17 файлах `web/` [К]:
- `index.html` — разделы: Главная, Чат, Разработка, Креаторы, Инженер, Журнал, Платформа, Настройки (все восемь сохранены);
- `app.js` — чат, настройки (URL API/модель/ключ, URL backend/токен), мост `window.Backend` (lazy-Proxy к клиенту задач);
- `backend-client.js` — транспорт задач: `Authorization: Bearer`, тайм-аут 30 с, текст ошибки сервера в сообщении, Idempotency-Key; все submit-методы по видам задач;
- `engineer.js` — панель Autonomous Engineer Level 3: запуск цикла (кнопка «Запустить цикл»), опрос статуса 5 с, фоновые задачи, push;
- `journal.js` — «Журнал проекта»: 14 этапов, живая лента `job_events`, итоговый отчёт, файлы, восстановление из localStorage;
- `planner.js`, `review.js`, `developer.js`, `creators.js`, `tools.js`, `image-tools.js`, `zip.js` — соответствующие панели;
- `sw.js` (кеш `vision-shell-v16`, precache всех ассетов), `manifest.json`, `icons/`.
[П] — состав подтверждён; [П] — проводка запуска подтверждена тестами test_pwa_launch_wiring и живым прогоном.

Взаимодействие с backend: все запросы — HTTPS JSON к `https://vision-ai-backend-production.up.railway.app`; чат — `POST /chat/completions` (без ключа), задачи — `POST /jobs` и `GET /jobs/{id}` (Bearer-токен). [П]

### 1.3 Backend: HTTP-слой

`backend/vision_backend.py` (1348 строк) — `make_handler(store, token, origins, rate_limit, projects_store, projects_mod)`:
- авторизация: заголовок `Authorization: Bearer <токен>` (env `VISION_BACKEND_TOKEN`, ASCII ≥32) [К];
- **keyless-маршруты**: `POST /chat/completions`, `POST /v1/chat/completions` — без токена, с rate-limit и allowlist моделей, без форварда ключей [П];
- CORS: env `VISION_ALLOWED_ORIGINS` (в образе задан `https://loorgkt.github.io`) [К];
- rate-limit: env `VISION_RATE_LIMIT` (в образе 120) [К];
- лимит тела запроса 2 МБ, `MAX_FILES=200`, `MAX_CONTENT=1МБ` [К];
- публичен только лендинг `GET /`; `/health`, `/version`, `/models`, `/jobs*`, `/projects*`, `/tools*`, `/notifications`, `/push/*` — за токеном [П] (на `/version` без токена получен 401);
- идемпотентность: `Idempotency-Key` (`created:false` при повторе) [П];
- `GET /version` отдаёт `RAILWAY_GIT_COMMIT_SHA` (см. проблему P2).

### 1.4 Очередь задач и Worker

- Файл очереди: `/data/jobs.sqlite3` (режим 0700); таблицы `jobs` (id, kind, payload, state, result, error, attempts, resume_after, cancel_requested, created, updated) и `job_events` (лента событий) [К].
- Жизненный цикл (`Store` + `background_jobs.py`): `queued → running → done | failed | cancelled`, пауза `paused` (с `resume_after`) → авто-возобновление; `attempts` ограничивает паузы (≤3 запусков) [П/К].
- `Worker` — **один поток** в том же процессе: `claim()` (BEGIN IMMEDIATE, без двойного захвата) → диспетчер по `kind` → `finish(result, error)` или `pause` [К]. Защита от второго воркера — `worker.lock` (fcntl) [К].
- Обслуживание: пауза при `is_rate_limit_error` (маркеты `429/524/Model unavailable/Rate limited/rate limit`), backoff паузы `60·2^attempts` с (30…1800 с) [К/П]; уведомления + Web Push (env `VISION_VAPID_PUBLIC/PRIVATE`, секретов во frontend нет) [К].
- Очистка: старые завершённые задачи вытесняются (лимит хранения), активные не удаляются [О, подтверждено тестом test_l3_validation_regressions «job-storage cap»].

Виды задач (16): `validate_project, agent_run, studio_run, improve_run, understand_run, plan_run, build_run, web_control_run, autonomous_run, design_run, debug_run, game_run, quality_run, image_job, video_job, tool_run` [К].

### 1.5 Autonomous Engineer и Planning Engine

- `backend/autonomous.py`, `run_autonomous(goal, options, gateway, work_root, executor_factory, browser_factory, event_sink)` — полный цикл (см. раздел 2) [П/К].
- `backend/planning.py`, `PlanExecutor.run(context, replan=True, files=..., event_sink=...)` — план-доска задач → генерация файлов → проверки → повторные попытки/repair [К].
- Запуск из UI: кнопка «Запустить цикл» → `Backend.submitAutonomous` → `POST /jobs {kind:'autonomous_run'}` → `Worker` → `preflight.run_preflight` → `run_autonomous` [П].
- Живой журнал: каждое действие пишется в `job_events` (тип `phase`) по мере совершения (`event_sink`); старт-маркеры этапов — в поток, не в итоговый журнал [П].

### 1.6 Подключение моделей ИИ

- `FreeModelGateway` (`backend/agent_workflow.py`): бесплатный провайдер BlockRun (константа `BASE`, переопределяется env `VISION_CHAT_UPSTREAM`), **без API-ключей и платных заголовков** [К].
- Allowlist: `nvidia/nemotron-3.5-lightning`, `nvidia/nemotron-3-super-120b` (`ALLOWED_MODELS`) [К].
- Перед первым вызовом — `verify_free_prices()`: каталог провайдера подтверждает нулевую цену; иначе отказ [К].
- Роли: architect, developer, debugger, reviewer (+ game_* для гейм-разработки); `model_router.HEALTH` упорядочивает модели по здоровью, `HealthProbeThread` обновляет его [К].
- Лимиты вызова: `max_tokens` 12000 (architect/reviewer) / 16000 (developer/debugger), `reasoning_effort=low`, тайм-аут 120 с / 240 с [К].

### 1.7 Сохранение проектов, файлов, истории и checkpoints

| Что | Где | Механизм |
|---|---|---|
| Задачи и события | `/data/jobs.sqlite3` | SQLite, переживает рестарт [П] |
| Архив проектов (версии, отчёты, FTS5-поиск) | `/data/projects.db` | `projects.py` ProjectStore [К] |
| Долговременная память: решения, запуски, версии, checkpoints | `/data/memory/<project_id>.json` | `project_memory.py`; id — slug `[a-z0-9._-]` [П/К] |
| Рабочие файлы цикла | `/data/autonomous/<job_id>/` (plan/, файлы задач) | создание через Planning Engine [К] |
| Checkpoint планировщика | `plan-checkpoint.json` | атомарная запись (tmp+rename), `AgentWorkflow.save/load` [К] |
| Traceback'и сбоев | `/data/logs/<job_id>.log` | `Worker._save_traceback` [П/К] |
| Оценки моделей | `/data/model_scores.json` | `model_intelligence.configure` [К] |

---

## 2. Полный список этапов автономной разработки

Цепочка «кнопка → готовый проект». Для каждого этапа: реализация, вход/выход, модели и инструменты, ошибки, повторные попытки, checkpoint, восстановление.

| # | Этап | Где реализован | Вход → Выход | Модели/инструменты | Ошибки, которые останавливают | Повтор | Checkpoint / восстановление |
|---|---|---|---|---|---|---|---|
| 0 | Нажатие «Запустить цикл» | `web/engineer.js` `engStart` | цель (≤20 000), согласия, опции → запрос `POST /jobs` с Idempotency-Key | — | Нет цели/согласия; тайм-аут 30 с; 4xx/5xx с текстом сервера | Кнопка блокируется на время отправки; повтор с тем же ключом не создаёт дубликат | Сохранённая задача в localStorage; восстановление статуса при переоткрытии |
| 1 | Приём задачи | `vision_backend.py` do_POST → `Store.submit` | payload → id задачи (`202`) | — | 400 (валидация `validate_autonomous_run`, в т.ч. project_id-контракт); 401; 429 (rate-limit) | Идемпотентность | Задача в SQLite |
| 2 | Захват Worker | `Store.claim` + `Worker.loop` | queued/paused → running, `started`-событие | — | Повреждение БД (задача остаётся queued) | `resume_after` для paused | `worker.lock`; рестарт подхватывает очередь [П] |
| 3 | **Preflight** | `preflight.py` `run_preflight` (вызов из Worker) | — → 6 проверок: БД/сохранение, очередь+Worker, авторизация, Autonomous Engineer+Planning Engine, инструменты, доступность модели | `verify_free_prices` (HTTP-каталог) | Не пройдена любая проверка → проект **не стартует**, `PreflightError` с точной причиной | Недоступность модели → статус паузы (повтор ≤3) | Запись «preflight: N/N» в ленту [П] |
| 4 | Валидация и инициализация | `autonomous.py` `run_autonomous` (1–150 строки) | goal/options → Journal, memory, log | — | `AutonomousError` (goal 3..20000, project_id-slug, build_kind и пр.) | — | — |
| 5 | Разбиение длинного ТЗ | `requirement_splitter.py` `split_goal/digest/parts_context` | цель ≤20 000 → части по бюджету 6 000 | — (без модели) | — (безопасно; потеря символов исключена тестами) | — | Части складываются в result.goal_parts |
| 6 | Анализ существующего кода | `project_map.py` `build_map` | files → карта проекта | — | Ошибка анализа журналируется, цикл продолжает | — | Журнал |
| 7 | Восстановление контекста | `project_memory.py` `resume_context` | project_id → контекст прошлых запусков | — | Ошибка чтения памяти → журналируется, продолжает (фикс 783f5fe3) | — | Само восстановление — и есть checkpoint-механизм |
| 8 | Анализ требований | `intelligence.py` `analyze_requirements` | цель(+части) → functional/risks/constraints | `gateway.complete('architect'...)` | 429/тишина модели → структурированный сбой (`failed_phase=requirements`) | Шлюз: ≤2 попытки × 2 модели; planning: 4 попытки backoff `8·2^n` | Журнал; result.error/error_type |
| 9 | Проектирование архитектуры | `intelligence.py` `design_architecture` | требования → компоненты, data_model, technology_choices | architect | То же (`failed_phase=architecture`) | То же | Журнал |
| 10 | Ревью дизайна | `intelligence.py` `self_check_design` (+ `refine_design` при verdict=revise) | дизайн → verdict/issues; уточнённый дизайн | reviewer/architect | То же (`failed_phase=design-review` / `design`) — **пример: 5323420c** | То же | Журнал |
| 11 | Координация и план | `coordinator.py` `split_components`; `planning.py` `plan_board` → доска задач | дизайн → board с задачами/файлами | developer (JSON-план) | Невалидный JSON → corrective-ретраи ×3 (`call_validated`) | Да | `plan-checkpoint.json` |
| 12 | Создание файлов, код и тесты | `planning.py` `PlanExecutor.run` (generate → verify → replan/repair) | контекст+дизайн → файлы, результаты проверок | developer/debugger; `run_verify` (тесты) | Ошибка части цикла → журнал `generate-error` → repair; полный сбой → `failed_phase=plan-engine` | Backoff `8·2^n` ≤4; repair-волны | Файлы в work_root; checkpoint после plan-engine; события в live-ленту |
| 13 | Диагностика второго эшелона | `diagnostics.py` `root_cause_analysis`, `fix_and_verify` | failed-задачи доски → исправления | debugger | Ошибка не фиксируется → задача остаётся failed (честно) | ≤4 задачи, попытки внутри fix_and_verify | Журнал; регрессии фиксируются |
| 14 | Проверки целостности | `coordinator.py` `verify_interfaces`, `detect_conflicts`, `integrity_report` | файлы+дизайн → вердикт | — | — (отчёт всегда формируется) | — | result.integrity |
| 15 | Качество | `quality.py` `run_quality` (линт, env-ключи, perf-проба при trusted) | файлы → findings | — | Ошибка запуска проверок журналируется (не фатально) | — | Журнал |
| 16 | Движок/платформа | `game_dev.py` `engine_checks`, `engines.py` (R8) | файлы → ran/ok/refusal | — | Отказ без движка — честный refusal | — | result.engine_checks |
| 17 | Сборка | `builders.py` `build_bundle` (web_static/pwa/godot/docker/…) | файлы → артефакт/отказ | — | `BuildError` → журнал, цикл завершается | — | result.build.artifact |
| 18 | Опциональная проверка сайта | `web_control.py` `run_session` (SAFE-браузер, ≤25 действий, только http/https) | webcheck_url → отчёт | playwright chromium-headless-shell | `ControlError` → журнал | — | result.webcheck |
| 19 | Сохранение памяти | `project_memory.py` `record_run`, `record_version`, `checkpoint` | итоги → memory/*.json | — | Ошибка сохранения журналируется, «сохранено» не врёт | — | Сам checkpoint; resume_context на следующем запуске |
| 20 | Завершение задачи | `Store.finish` → события → `GET /jobs/{id}` → journal.js отчёт | result → статус, отчёт, файлы | — | Сбой Worker уровня → traceback в logs/, diagnostic result | Пауза/повтор при rate-limit ≤3 | Всё в SQLite; отчёт восстанавливается после закрытия страницы |

Уровни повторных попыток (бесконечных циклов нет): corrective-ретраи контента ×3 (`call_validated`) → ретраи шлюза ≤2 на модель ×2 модели (Retry-After уважается, ≤45 с) → ретраи `_validated` ×4 с экспоненциальным backoff `8·2^n` → паузы задачи ≤3 запусков с backoff `60·2^n`. [П/К]

---

## 3. Все системы и модули (реестр)

Состояние: **активен** — модуль загружается рабочим кодом и покрыт тестами; пометки — по факту.

### 3.1 R1–R9 (по docs/audit-m-r1-r5.md и docs/audit-r6-r9.md [О], соответствие коду [К])

| Требование | Модуль | Файл | Состояние |
|---|---|---|---|
| R1 «большие проекты» | Мультифайловое заполнение цикла модели | `agent_workflow.py` | активен; аудит 3/3 [О] |
| R2 «самоулучшение» | Improve-цикл (анализ→правки→перепроверка) | `improve.py` | активен; аудит 5/5 [О] |
| R3 «изображения и видео» | Локальная генерация медиа (Pillow/ffmpeg) | `media.py` | активен; аудит 7/7 [О]; ffmpeg-путь не тестируется в CI (P8) |
| R4 «память проектов» | Архив версий + FTS5 | `projects.py` | активен; аудит 7/7 [О] |
| R5 «роутинг моделей» | Allowlist, здоровье, fallback по ролям | `model_router.py` | активен |
| R6 «реестр инструментов» | json_validate, html_check, py_lint, py_format, docs_search | `tools_registry.py` | активен; 5 инструментов с лимитами и журналом |
| R7 «глубокие проверки создателей» | Чек-листы по видам креаторов | `creators_deep.py` | активен; аудит 9/9 [О] |
| R8 «движки платформ» | check_godot/check_unity/check_unreal, матрица платформ | `engines.py` | активен |
| R9 «AI-системы» | Шаблоны rag/ai_app/agent_system (AppStudio) | `app_studio.py` | активен; аудит 3/3 + 121 юнит [О] |

### 3.2 Level 3, «шестидвижковая программа», M-батарея

| Система | Файл | Блок | Состояние |
|---|---|---|---|
| Autonomous Engineer Level 3 (сам цикл) | `autonomous.py` | — | активен, живые прогоны [П] |
| Deep Programming Intelligence | `intelligence.py` | L3 block 1 | активен |
| Project Understanding Engine | `project_map.py` | шести-движки, module 2 | активен |
| Planning Engine | `planning.py` | шести-движки, module 3 | активен |
| Knowledge Engine (офлайн-бандл 13 доков) | `knowledge.py` + `backend/knowledge/*.md` | шести-движки, module 4 | активен |
| Quality Engine | `quality.py` | шести-движки, module 1 | активен |
| Build & Deploy Engine | `builders.py` | шести-движки, module 5 | активен |
| Computer Control (SAFE web_control) | `web_control.py` | шести-движки, module 6 | активен; playwright лениво, отказ честный |
| Advanced Game Development | `game_dev.py` | L3 block 3 | активен |
| Advanced Autonomous Debugging | `diagnostics.py` | L3 block 4 | активен |
| Multi-Agent Engine 2.0 (Coordinator) | `coordinator.py` | L3 block 5 | активен |
| Advanced Model Intelligence | `model_intelligence.py` | L3 block 6 | активен (best-effort оценки) |
| Long-Term Project Engine (Project Memory) | `project_memory.py` | L3 block 8 | активен; чекпоинты/резюме [П] |
| Background Job Engine | `background_jobs.py` + Worker в `vision_backend.py` | — | активен, живые проверки [П] |
| Diagnostics сбоев Worker | `vision_backend.py` `_save_traceback`, `_last_started_phase` | — | активен [П] |
| Preflight (качество запуска) | `preflight.py` | — | активен [П] (6/6 живьём) |
| Creators (CreatorStudio) | `creators.py` | — | активен |
| AppStudio (реальная сборка с тестами) | `app_studio.py` | — | активен |
| Tool Registry | `tools_registry.py` | R6 | активен |
| Security preflight (аудит изоляции, без запуска кода) | `security_preflight.py` | — | активен |
| Requirement Splitter (ввод 20 000) | `requirement_splitter.py` | — | активен [П] |
| M-батарея (15 приёмочных проверок модулей) | Scripts/audit_all.sh и др. | M1–M8 в указах владельца | принято аудитом 14.12 [О] |
| Level 3 blocks 2 и 7 | — | — | **[Н]** обозначения из прежних отчётов; в коде модули помечены блоками 1,3,4,5,6,8 |

---

## 4. Модели ИИ и HTTP 429

### 4.1 Провайдер и модели
- BlockRun (`BASE` в `agent_workflow.py`, переопределяется `VISION_CHAT_UPSTREAM`) — единственный апстрим; модели `nvidia/nemotron-3.5-lightning`, `nvidia/nemotron-3-super-120b` (allowlist, бесплатность подтверждается каталогом при каждом запуске) [К/П].
- В PWA-чате: `POST /chat/completions` нашего backend проксирует тот же апстрим (keyless) [П].

### 4.2 Реальные механизмы восстановления (не «бесконечные повторы»)

| Уровень | Механизм | Граница | Где |
|---|---|---|---|
| HTTP-вызов | Чтение `Retry-After` из ответа (bounded 45 с), backoff `3·attempt`, пауза 2 с и переход на другую модель при 5xx | ≤2 попытки на модель ×2 модели | `agent_workflow.py:81–126` [К] |
| Контент ответа | Corrective-ретраи невалидного JSON/формы | ≤3 | `AgentWorkflow.call_validated` [К] |
| Шаг планировщика | Экспоненциальный backoff `8·2^attempt` для 429/Model unavailable | ≤4 | `planning.PlanExecutor._validated` [К] |
| Задача целиком | Пауза `paused` с сохранением прогресса, авто-возобновление, backoff `60·2^attempts` | ≤3 запусков задачи | `Worker.loop` + `Store.pause` [П] |
| Пользователь | Новый запуск после сбоя + `resume_context` памяти проекта | — | [П] |

- **Сохранение прогресса при недоступности модели**: события пишутся в `job_events` по мере выполнения [П]; paused-задача сохраняется целиком [П]; `plan-checkpoint.json` — атомарный чекпоинт планировщика [К].
- **Продолжение после восстановления**: paused-задачи подхватываются `claim()` автоматически (проверено живьём ранее: paused(429)→resumed→completed [О/П]); для задач, закрывшихся структурированным сбоем — новый запуск с памятью проекта.
- **«Задача completed, хотя проект не создан» — ПОДТВЕРЖДЕНО (проблема P1).** Пример: `5323420c` (раздел 7). Причина: `run_autonomous` при ошибке фазы **возвращает** структурированный результат `ok:false` (без исключения) → `Store.finish(result=...)` без `error` → state=`done` → отображение `completed`. Внутри result — честный `ok:false` и `failed_phase`, и вкладка «Журнал» показывает «не завершён», но список задач показывает «✓ completed». Не устранено (обнаружено при инвентаризации).

---

## 5. Проверка тестов

- **Файлы**: 31 тестовый файл в `tests-backend/` (перечень: test_agent_backend, test_agent_multifile, test_agent_workflow, test_ai_systems, test_app_studio, test_autonomous, test_backend, test_backend_chat, test_backend_hardening, test_background_jobs, test_builders, test_creators, test_creators_deep, test_engines, test_improve, test_knowledge, test_l3_engines, test_l3_intelligence, test_l3_validation_regressions, test_media, test_model_router, test_planning, test_playable_smoke, test_project_map, test_projects, test_pwa_launch_wiring, test_pwa_transport, test_quality, test_quality_guard, test_requirement_splitter, test_tools, test_web_control) [П].
- **Последний запуск (выполнен при подготовке этого отчёта, HEAD `b5e88ed`)**: собрано **257**, **256 passed, 1 skipped, 0 failed** (28.5 с) [П].
- **Пропуск**: `test_media.py:80 — ffmpeg/ffprobe not present on this host` (единственный skip; в CI ставятся только pytest+pillow, т.е. media-путь не выполняется и там) [П/К].
- **Что реально запускается в CI**: workflow «Backend image» (`.github/workflows/backend-image.yml`) перед сборкой Docker-образа выполняет `python3 -m pytest tests-backend -q` — это тот самый «CI green» в deploy_safe [К]. Workflow «CI» (`ci.yml`) — legacy-тесты Swift-ядра (macOS-истоки проекта) + «Сборка и тесты»; в этой инвентаризации **не запускался и не подтверждался** [Н].
- **Известные ошибки**: текущих падений нет [П].
- **Слабое покрытие (честно)**:
  - браузерный поток «кнопка → ответ → журнал» не имеет настоящего e2e (Playwright не подключён к PWA-флоу); существующие `test_pwa_launch_wiring` — **контракты проводки по исходникам** (grep-проверки), они защищают от регрессий вида «пропал script/мост», но не заменяют клик в браузере (P6) [П/К];
  - вызовы реальной модели в тестах заменены Fake/Storm-шлюзами (намеренно: CI без сети) [К];
  - video_job/ffmpeg-путь не выполняется ни локально, ни в CI (P8) [П];
  - физическая проверка на iPhone — ручная, вне CI (по регламенту проекта) [О];
  - полный цикл на реальной модели проверяется только живыми прогонами (docs/changes-journal.md) [П/О].
- **«Только формальные» проверки**: test_pwa_launch_wiring (4 теста — статические контракты); остальные 253 — выполнение кода (unit/интеграционные с фейковой моделью) [П].

---

## 6. Production и Railway

- **Адрес backend**: `https://vision-ai-backend-production.up.railway.app` (публичный API; PWA — `https://loorgkt.github.io/vision-ai/`) [П].
- **Запуск/остановка Worker**: in-process — `worker.start()` в `main()`; корректная остановка по SIGTERM (graceful shutdown сервера, `worker.stop()`, `store.close()`); двойной запуск исключён `worker.lock` [К].
- **Переменные окружения** (только имена, значений нет в отчёте): `VISION_BACKEND_TOKEN` (авторизация API), `VISION_ALLOWED_ORIGINS` (CORS), `VISION_RATE_LIMIT`, `VISION_CHAT_UPSTREAM` (переопределение апстрима моделей), `VISION_VAPID_PUBLIC`, `VISION_VAPID_PRIVATE` (web-push), `VISION_MODEL_SCORES` (путь оценок моделей), `RAILWAY_GIT_COMMIT_SHA` (SHA сборки), `PORT` [К].
- **Данные**: `VOLUME /data`; сервис стартует с `--data-dir /data --bind 0.0.0.0`; там живут jobs.sqlite3, projects.db, memory/, autonomous/, improve/, creator/, logs/, model_scores.json [К].
- **Восстановление после перезапуска**: SQLite переживает рестарт; queued/paused подхватываются; события и результаты задач сохраняются — подтверждено живьём (события job'а остались после деплоя-рестарта) [П].
- **Состояние очереди на момент аудита**: 12 последних задач — все терминальные (11 completed, 1 failed), активных/в очереди нет [П].
- **Ограничения**: RestrictedExecutor — trusted-исполнение с лимитами (CPU 20–30 с, wall 40–60 с, память 128–192 МБ, сеть none/host) [К]; лимиты запросов (2 МБ тело, 200 файлов); тайм-ауты модели 120/240 с; Railway Free — см. предупреждение ниже.
- **Railway Free** [О/Н]: по прежним отчётам и регламенту проекта — фоновые ограничения платформы возможны, поэтому «непрерывная работа на Railway Free» **не обещается**; конкретные квоты тарифа в этой инвентаризации не измерялись.
- **Реальные production-проверки** (из этой сессии и docs/changes-journal.md): keyless-чат SSE [П]; жизненный цикл задач, идемпотентность, отмена [П]; пауза/возобновление на 429 [П/О]; восстановление после рестарта [П]; живой журнал проекта [П]; preflight 6/6 и регрессия 783f5fe3 [П]; создание задач из PWA [П].

---

## 7. Последние ошибки: 783f5fe3 и 5323420c

### 7.1 `783f5fe341dd4eb69fb95f5d4a602cb4` — failed за 28 мс
- Симптом: `failed`, `error="invalid project id"`, события только `start` («goal accepted»), анализ требований не начинался, result=None [П].
- Причина: `validate_autonomous_run` принимал project_id `[A-Za-z0-9._-]` (с заглавными), а `ProjectMemory._path` — только строчные `[a-z0-9._-]`. КАПС-ид прошёл отправку и упал в `memory.resume_context(project_id)` (`autonomous.py`) как необработанное исключение [П/К].
- **Исправлено в `3cc3515`** (текущий код): нормализация project_id в slug при отправке и в run_autonomous, понятная ошибка 400, безопасный resume/память, preflight, диагностика сбоев [К].
- Подтверждение фикса живьём: повторный запуск того же сценария (`7ef7a9d5`, капс-ид) — preflight 6/6, «Анализ требований» выполняется, requirements analyzed → architecture [П]; регрессионный тест `test_bug_783f5fe3_regression_uppercase_project_no_crash` [П].

### 7.2 `5323420c3bd5469bad5c7aad12ab25d9` — «completed» после сбоя на design с HTTP 429
- Ход: preflight 6/6 → requirements analyzed → design produced → `review verdict: revise` → уточнение дизайна (`refine_design`) не удалось: `Model unavailable: HTTP 429` (окно бесплатной модели закрылось) → цикл вернул структурированный результат `ok:false, failed_phase=design, error_type=WorkflowError, files=0` [П].
- Почему «completed»: см. P1 — возврат структурированного сбоя завершает задачу как `done` без записи `error` на уровне job [П/К]. Само содержимое результата честное (ok:false, причина, фаза), вкладка «Журнал» показывает «не завершён» + «Сбой цикла».
- Исправлены ли причины: причина 429 — **внешняя** (лимит бесплатной модели), механизм работы с ней корректен (структурированный сбой без ложного успеха на уровне результата); причина «ложный completed» — **НЕ устранена** (P1, обнаружена сейчас).

---

## 8. Состояние проекта

- **Git-коммит**: `b5e88ed` (рабочее дерево чистое) [П].
- **Production**: последний успешный деплой `2042bf02` (образ собран из кода `3cc3515`; деплой — только `deploy_safe.sh` после зелёного CI «Backend image») [П/О].
- **Расхождение GitHub↔Railway**: `git diff 3cc3515..b5e88ed` — только `docs/changes-journal.md` (+34 строки), код идентичен [П]. Автоматическая сверка невозможна: `GET /version` возвращает `commit: unknown`, т.к. `RAILWAY_GIT_COMMIT_SHA` в окружении не задан (P2) [П].
- **Незавершённые функции**: ANIMATION AI STUDIO не начат (владелец распорядился сначала стабилизировать запуск задач — сделано); push-уведомления iPhone — только PWA iOS 16.4+, физический чек устройства — ручной [О].
- **Известный технический долг**: см. проблемы P1–P8.
- **Реальные ограничения**: окна доступности бесплатной модели (429-штормы) определяют, «достройка» проекта за один заход не гарантирована; один Worker — задачи выполняются последовательно; untrusted-исполнение отключено принципиально; trusted-исполнение — с жёсткими лимитами; Railway Free может давать фоновые ограничения; контекст модели ограничен бюджетом токенов (12–16 тыс. на вызов), длинные ТЗ разбиваются сплиттером.

---

## 9. Итоговый отчёт (обязательные разделы)

### 9.1 Подтверждено проверкой [П]
1. Полный прогон тестов при инвентаризации: 257 собрано, 256 passed, 1 skipped.
2. `GET /version` → `commit: unknown` (env SHA отсутствует).
3. `GET /jobs` → 12 последних задач, все терминальные.
4. Полный разбор `5323420c` (события, result, error_type).
5. Полный разбор `783f5fe3` (события, error, отсутствие result).
6. `git status/log/diff`: чистое дерево, расхождение с Railway = 1 docs-коммит.
7. Живой прогон `7ef7a9d5` (регрессия 783f5fe3): preflight 6/6, фаза требований выполняется.
8. Контракт отправки: 400 с внятным текстом на невалидный project_id; идемпотентность `created:false`; Worker стартует (событие `started`) — проверено ранее в сессии по этой же ветке кода.
9. Keyless-чат и CORS Origin PWA — проверены живьём (preflight OPTIONS, POST с Origin).
10. Сверка Retry-After/backoff в коде (фактические строки 81–126 agent_workflow.py, 240 planning.py).
11. Состав CI-workflow и содержимое Dockerfile прочитаны и сверены.
12. Докстринги и назначения всех 29 backend-модулей сверены с файлами.

### 9.2 Подтверждено только исходным кодом [К]
Схемы роутов и авторизации; внутренности 16 видов задач; лимиты RestrictedExecutor; механизм evictions задач; write_checkpoint атомарность; HealthProbeThread; tool-лимиты; контракт project_id (после фикса); обработчики ошибок фаз и диагностика Worker; ENV-контракт образа; keyless-маршруты (частично подтверждены и живьём).

### 9.3 Сообщено предыдущими отчётами [О]
Аудиторские результаты R1–R9 и M-батареи (3/3…9/9, даты 2026-12-14…19, docs/audit-*.md); бенчмарк FINAL ENGINEERING VALIDATION (23/72); пауза/возобновление 429 живьём; ограничения Railway Free; регламент «физический чек iPhone обязателен»; статусы задач и деградации — docs/changes-journal.md.

### 9.4 Не проверено [Н]
- Workflow `ci.yml` (Swift-ядро) и его судьба (lost runners, auto-rerun/scheduled-retry);
- точные квоты Railway Free на сегодняшний день;
- Level 3 blocks 2 и 7 (обозначения прежних отчётов не локализованы в коде);
- поведение на физическом iPhone текущей версии PWA (v16);
- долгосрочная деградация производительности /data при росте числа задач (eviction есть, но замеров нет).

### 9.5 Обнаруженные проблемы

| ID | Файл / функция | Причина | Последствия |
|---|---|---|---|
| **P1** | `vision_backend.py` `Store.finish` + `autonomous.py` (возврат структурированного `ok:false`) + `background_jobs.display_state` | Сбой фазы возвращается как «результат» без `error` → state `done` → `completed` | Список задач показывает «✓ completed» для незавершённого проекта (реальный случай `5323420c`); риск ложного вывода об успехе |
| **P2** | Railway-окружение / `vision_backend.py` `/version` | `RAILWAY_GIT_COMMIT_SHA` не задан | Невозможно автоматически сверить задеплоенный коммит с GitHub (`commit: unknown`) |
| **P3** | `background_jobs.py` (`state` raw vs `status` display), `engineer.js` `poll()` (`rec.state`), `journal.js` (`rec.status`) | Два параллельных контракта статуса в одном API | Хрупкость UI при изменении формата; риск рассинхронизации отображения |
| **P4** | `vision_backend.py` do_GET (`/health` за авторизацией) | Публичен только лендинг `/` | Внешние аптайм-мониторы не могут проверять health без секрета |
| **P5** | `vision_backend.py` Worker (preflight только для `autonomous_run`) | Гейт не подключён к `improve_run`, `agent_run`, `studio_run` | Прочие «проектные» запуски стартуют без проверки цепочки |
| **P6** | `.github/workflows/*`, `tests-backend/test_pwa_launch_wiring.py` | Нет настоящего браузерного e2e «кнопка→журнал»; проводка проверяется grep-контрактами | Регрессии UI-потока (как недавние два) обнаруживаются пользователем, а не CI |
| **P7** | `.github/workflows/ci.yml`, `auto-rerun.yml`, `scheduled-retry.yml` | Legacy Swift-ядро и «lost runners» не выяснены | Мёртвый/шумящий CI портит доверие к зелёным галочкам |
| **P8** | `.github/workflows/backend-image.yml` (pip install pytest+pillow), `test_media.py:80` | В CI нет ffmpeg/ffprobe | Медиа/видео-путь (R3) фактически не выполняется ни локально, ни в CI |

### 9.6 Рекомендации по точечному исправлению (НЕ выполнены — только предложения)

1. **P1**: в `Worker.loop`/`Store.finish` различать исход: если `result.get('ok') is False` — сохранять state как новый display-статус `completed_with_errors` (в `background_jobs.DISPLAY_STATES` + `display_state`) либо добавить `ok` в выдачу `list_jobs`; в `engineer.js`/`journal.js` читать единое поле. Минимальный дифф: ~10 строк backend + 2 строки UI.
2. **P2**: задать `RAILWAY_GIT_COMMIT_SHA` в переменных сервиса (или печатать SHA в `build` на этапе сборки образа в `backend-image.yml`) — одно изменение конфигурации/одна строка workflow.
3. **P3**: документировать контракт «`state` — внутренний, `status` — для UI» в одном месте (docstring API), перевести `engineer.js` на `status` с фолбэком.
4. **P4**: добавить публичный `GET /healthz` (без деталей: только `{"status":"ok"}`) для аптайм-мониторинга.
5. **P5**: вызывать `preflight.run_preflight` для `improve_run`/`agent_run`/`studio_run` в том же месте Worker (одна строка-вызов на вид).
6. **P6**: добавить минимальный Playwright-smoke в CI: открыть PWA-страницу, подставить URL/токен, нажать «Запустить цикл» с фикстурным backend, дождаться «принята» и открытия журнала.
7. **P7**: выяснить принадлежность `ci.yml` (Swift-ядро) — либо вернуть ему рабочих, либо удалить вместе с auto-rerun/scheduled-retry.
8. **P8**: поставить `ffmpeg` в шаг CI (apt-get install ffmpeg) — снимет skip media-тестов.

### Итоговая сводка
- **Изучено компонентов**: 29 backend-модулей, 17 файлов PWA, 6 CI-workflow, Dockerfile + скрипт деплоя, 31 тестовый файл (257 тестов), 40+ документов, 2 production-задачи разобраны покадрово.
- **Проблем найдено**: 8 (P1–P8); из них критических по влиянию — 1 (P1 «ложный completed»).
- **Проверок реально выполнено**: 12 (1 полный прогон тестов, 5 API-запросов к production, 1 живой регрессионный прогон, 5 кодовых/конфигурационных сверок).

Все изменения проекта на данном этапе ЗАПРЕЩЕНЫ и не производились. Следующий шаг — решение владельца по п. 9.6.
