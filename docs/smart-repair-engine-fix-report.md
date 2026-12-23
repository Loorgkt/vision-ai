# SMART REPAIR ENGINE FIX — ИТОГОВЫЙ ОТЧЁТ

Дата: 2026-12-14. Проверяющий: внешний контур (AUTONOMY CHALLENGE).
Код: `Loorgkt/vision-ai` @ `cfd4d8b` (цепочка `27d4ed1` → `75d9dfb` → `a7e6f2b` → `ce618bb` → `43aec1c` → `cfd4d8b`).
Все прогоны — бесплатные модели через keyless-шлюз (blockrun.ai), честно, без ручных правок приложения.

---

## 1. Устранённые причины провала (по §6/§10 отчёта челленджа)

| # | Причина из отчёта | Что сделано | Доказательство |
|---|---|---|---|
| 1 | `repair-oversized`: guard отбрасывал новые helper-файлы (`_body.py`, `db.py`), движок не создавал вспомогательные модули | `_admit_repair_file`: новые файлы допускаются (`.py/.js/.mjs/.html/.css`, ≤ `MAX_NEW_FILES_PER_REPAIR=3`), обязаны быть в манифесте задачи, проходят проверку назначения (`_repair_file_linked`), сверяются по манифесту зависимостей, попадают в `added`-журнал | R1: `repair-added t3 files=api_handlers/server.py`; планы сами создавали `api_handlers/utils.py`, `api_handlers/db.py`, `api_handlers/server.py` |
| 2 | Repair чинил по одному файлу и не видел связей | Контекст ремонта: `_related_paths` (импорты/зависимости, глубина 2, циклы режутся), `_db_schema_note` (схема БД из `db.py`/`schema.sql`/миграций + сверка execute/cursor.callproc), список ВСЕХ путей проекта, `failed_before/after` прошлых итераций (`previous_attempts`), «изменялись вместе» (`_repair_file_linked`) | R3: repair t2 менял тройку `api_handlers/__init__.py + routes.py + server.py` одним оверлеем |
| 3 | `failed=tests` без деталей | `_excerpt_failures`/`_failure_report`: имена тестов, traceback-хвосты, expected/actual, ошибки импорта, без перегрузки логами | R3 `fix-result.json`: «ran: tests.test_integration… ERROR: test_empty_message_400 … Traceback …» |
| 4 | Невалидный JSON, литеральные `\n`, повторы, зависания | `normalize_model_newlines` (AST-first) + корректирующие ретраи (были); overlay_signature против повторов (был); **новое**: wall-clock бюджет `MODEL_CALL_BUDGET=420` на `gateway.complete` и `_open` — зависание становится честным `repair-error` и run продолжается | R3: `repair-error t4 error=model call exceeded wall-clock budget of 420s` → run дошёл до конца (2137 с), ничего не повреждено |
| 5 | Краши движка на нестандартном выводе моделей | **Найдено регрессией**: verify-спека `tool:<выдуманное имя>` → `ToolError: Unknown tool` роняла весь run. Исправлено: `normalize_board` отвергает неизвестные имена инструментов (корректирующая обратная связь архитектору), `run_verify` отвечает честным failed-outcome со списком доступных инструментов | Краш R3-прогона 1 → фикс `a7e6f2b` → R3-прогон 2/3 прошли без крашей |
| 6 | Budget-ошибка не считалась transient → могла уронить run | Сообщение бюджета несло «wall-clock budget» без transient-маркеров; теперь `Model unavailable: TimeoutError…` → ротация моделей/ретраи работают | `cfd4d8b`; в R3-3 ротация lightning↔nano-omni наблюдалась вживую |

Guard-изменения не потеряны: admission работает ТОЛЬКО в repair-путях (generate не тронут), `_validate_files_strict` — repair-оверлей, все прежние guard'ы (ownership, repeat, nochange, oversized) на месте и подтверждены в прогонах (`repair-nochange` в R2, `repair-repeat` по signature, `repair-error` в R3).

## 2. Изменённые файлы (только движок, интерфейс не тронут)

- `backend/planning.py` — admission новых файлов, strict-валидация repair-оверлея, контекст связанных модулей и БД, `_failure_report`, `repair_history` с `signature/failed_before/failed_after/result`, события `repair-added/-error/-repeat/-nochange/-oversized`, flatten verify-списков (краш 1), валидация `tool:`-имён + честный failed-outcome (краш 2).
- `backend/agent_workflow.py` — `_open_with_budget`/`_complete_with_budget`, `MODEL_CALL_BUDGET=420` (оба транспорта модели), бюджет-ошибка = transient.
- `backend/quality.py` — perf_probe: 1-arg seam (баг №3 из отчёта).
- `sandbox/restricted_executor.py` — keyword-only параметры исполнителя (`executor_factory` seam для тестов задач).
- `tests-backend/test_planning.py`, `test_agent_workflow.py` — новые тесты admission/фейлов/бюджета/`tool:`-валидации.
- **Не менялись:** UI, шаблоны, `agent_state.py`, Quality Gates, концепция/архитектура продукта.

## 3. Пройденные тесты

- Полный pytest движка: **361 passed, 1 skipped** (было 342 до задачи; +19 новых тестов P1–P4 и фиксов).
- Компонентные тесты P1–P4: admission (расширение/лимит/назначение/манифест), strict-валидация формата, контекст (импорты, цикл, БД, связанная пара), failure-report, событие added, ошибки repair как данные, oversized-dropped.
- Бюджет: `test_model_call_wall_clock_budget_bounds_hangs`, `test_gateway_complete_wall_clock_budget_bounds_dribble_hangs` (dribble 9 с при бюджете 0,2 с).
- **Не выдаётся за доказательство автономности:** см. п. 4–6 — там живые прогоны.

## 4. Создаёт ли Repair новые файлы? — ДА

Живые прогоны R1–R3 (Mini AI Studio, НЕ пересоздан, `files-pre-repair-fix/` — оригинал 21 файл):
- план (архитектор) создаёт helper-модули первопричины: `api_handlers/utils.py`, `api_handlers/db.py`, `tests/*`;
- **repair** впервые добавил файл в бою: `repair-added t3 files=api_handlers/server.py` (R1);
- admission: принадлежность проекту ✓, лимит ≤3 ✓, проверка назначения ✓, манифест/зависимости ✓; ни один чужой файл не удалялся.

## 5. Исправляет ли Repair межфайловые ошибки? — МЕХАНИКА ДА, СХОДИМОСТЬ НЕТ (честно)

- Межфайловая координация в бою: repair менял связанные тройки файлов одним оверлеем (R3 t2: `__init__.py + routes.py + server.py`), держал контекст прошлых итераций (`previous_attempts` копились через чекпоинты).
- Циклический импорт `_json_body` был устранён (R1→R2), но каждый круг порождал СЛЕДУЮЩИЙ цикл/ошибку (`api_handlers.db` → `routes↔server` → `NameError http`); бесплатные модели не сходятся к рабочему графу импортов.
- P3-информация (traceback, имена тестов, expected/actual, failed_before/after) реально доходит до repair-промпта (журнал `repair_history`).

## 6. Работает ли Mini AI Studio после автономного ремонта? — НЕТ

Честные результаты внешней приёмки (`acceptance.py`, 7 сценариев):
- до задачи: **0/7** (7 прогонов);
- после R1: **0/7** (цикл `api_handlers.db`); после R2: **0/7** (цикл `routes↔server`); после R3: **0/7** (`NameError: name 'http' is not defined`).
Каждый круг улучшает механику (guard'ы, admission, детали ошибок), но приложение не приводится в рабочее состояние силами бесплатных моделей. **Успех не заявляется.**

## 7. Оставшиеся ограничения (честно)

1. **Потолок бесплатных моделей** (blockrun.ai): невалидный JSON, литеральные `\n`, «тупые» циклы правок, несходимость межфайловых циклов импортов. Это ограничение МОДЕЛЕЙ, не механики движка — механика (P1–P4) доказана в живых прогонах.
2. **Зависания моделей**: 15–18 минут dribble-ответов. Теперь ограничены бюджетом 420 с на вызов; суммарная длительность run остаётся большой (R3 — 35 мин из-за ретраев/ротаций).
3. `verify='tests'` для задач только с инфраструктурными файлами честно даёт `not_run` («no testable code in scope») — тесты генерируются отдельной задачей плана.
4. Приёмка по-прежнему 0/7 — до рабочего результата нужен более сильный внешний провайдер (ограничение показано отдельно, как требовалось).

## Хронология прогонов P5 (регрессия Mini AI Studio)

| Прогон | Сценарий | Результат движка | Результат приложения |
|---|---|---|---|
| R1 | утечка `_json_body`, циклический импорт | admission в бою ✓, repair-added ✓, 9 repair-проходов | импорт: цикл устранён, новый `No module named 'api_handlers.db'` |
| R2 | helper `db.py`, API-контракт | план создал `db.py` ✓, `repair-nochange` guard ✓ | импорт: новый цикл `routes↔server`; приёмка 0/7 |
| R3-1 | цикл routes↔server | **краш движка** `Unknown tool` → фикс `a7e6f2b` | — |
| R3-2/3 | то же + budget | resume ✓, budget→repair-error ✓, multi-file repair ✓, P3 ✓ | импорт: `NameError: http`; приёмка 0/7 |

Артефакты: `challenge/mini-ai-studio/plan-regress{,2,3}/` (баг-репорты, планы, `fix-result.json`), `challenge/mini-ai-studio/files/` (26 файлов после R3), `files-pre-repair-fix/` (оригинал).
