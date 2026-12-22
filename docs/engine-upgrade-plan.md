# Autonomous Development Engine Upgrade — аудит и план

Дата: 2026-12-14 · База: `5b8026f` (прод `9d45968c`) · Бенчмарк (источник требований): `docs/capability-benchmark-report.md`

## 1. Аудит текущей архитектуры (что есть и где пробелы)

| Компонент | Состояние | Пробел (по данным бенчмарка) |
|---|---|---|
| `coordinator.verify_interfaces` | AST-проверка `from X import name` (missing-export) + syntax | Запускается ТОЛЬКО в финальном integrity (autonomous, шаг 8) — **после** всех repair-волн; видит «что сломано», но не отдаёт это в ремонт |
| `planning._repair_task_files` | repair с failure-output + allowed paths (любой файл проекта) | **Нет контекста проекта**: модель не видит, какие символы экспортируют соседние файлы → дрейф API не лечится (R1/R2/R3/R5b) |
| Поздняя фаза `recheck()` | component_checks + реальные тесты | **Нет contract-проверок** в цикле repair: missing-export/api-mismatch не участвуют в решениях до финала |
| `quality.launch_check` | Пробы service/serve/run/import (одна точка входа) | **Ложный passed** (R1: проба импортировала tracker_logic, а сломан gui_app) и **ложный failed** (R4: рабочий CLI с usage-выходом) — проба одного entry |
| Роли (agent_workflow/model_router) | architect/developer/debugger/reviewer (+routing по ролям) | Нет специализированных агентов по доменам; промпты не разделяют единый интерфейсный контракт → разные модели генерируют несовместимые API |
| Checkpoint/resume/retry/repair/Quality Gates | Полностью рабочие (бенчмарк: 7 попыток + рестарт деплоя без потерь) | **Не трогать** (условие 6 задачи) |
| `intelligence` (root_cause, component_checks, fix-волны, MAX_FIX_ATTEMPTS=3, regression accounting) | Рабочие, ограничены | Root-cause не знает о contract-нарушениях; fix-волны не получают связанные файлы |

**Вывод аудита:** система честная и устойчивая, но «слепая» на межфайловые контракты в
момент ремонта и проверяет запуск одной точкой входа. Ровно это ломало 4 из 5 проектов
бенчмарка при бесплатных моделях.

## 2. План изменений (6 малых этапов; после каждого — тесты)

| Этап | Что делаем | Файлы | Критерий |
|---|---|---|---|
| **S1 Project Context Engine** | Разбор проекта: дерево, модули, импорты, классы/функции с сигнатурами, публичные интерфейсы, маршруты backend (Flask/FastAPI), вызовы fetch в frontend, библиотеки (stdlib/third-party/local), entry-кандидаты | новое `backend/project_context.py` + тесты | юниты на синтетических проектах; чистый stdlib |
| **S2 API Contract Validation** | missing-module / missing-export / missing-attribute / call-arity / missing-class / frontend↔backend api-mismatch; `coordinator.verify_interfaces` делегирует в новый модуль (API не меняем) | новое `backend/contract.py`, правка `coordinator.py` + тесты (кейсы бенчмарка: gui↔tracker, snake↔main, /todos↔/api/todos) | все кейсы бенчмарка обнаруживаются; старые тесты зелёные |
| **S3 Smart Repair Engine** | contract-исходы в поздний recheck; repair-промпт с контекстом связанных файлов + явными нарушениями контракта; guard «без прогресса» (repair вернул то же содержимое → стоп без траты попыток) | `backend/planning.py` + тесты | дрейф-кейс чинится repair-ом в интеграционном тесте; циклы ограничены |
| **S4 Multi-Agent Development** | Архитектура специализированных агентов (Architect/Backend/Frontend/GameDev/AIDev/Tester/Debugger/Reviewer) поверх текущего gateway; общий Project Context + единый «INTERFACE CONTRACT» в каждом промпте; диспетчеризация по типам файлов; роль в событиях журнала | новое `backend/multi_agent.py`, интеграция в `planning.py` + тесты | dispatch + промпты покрыты тестами; роутинг моделей не нарушен (роль gateway остаётся developer/debugger) |
| **S5 Real Project Validation** | `launch_check`: импорт-смоук ВСЕХ модулей проекта + run-пробы всех `__main__`-entry (≤3); терпимость к usage-выходу CLI (без Traceback = работает); прежние service/serve-пробы | `backend/quality.py` + тесты | R1-кейс (сломан secondary entry) → failed; R4-кейс (CLI с usage) → passed; старые тесты зелёные |
| **S6 Регрессия и приёмка** | Полный pytest; живой прогон на проде; итоговый отчёт | — | 300+ passed, без регрессий; живой результат честно описан |

## 3. Что НЕ меняем (условия)

- Продукт, интерфейс PWA (web/), API задач (POST /jobs …), систему управления проектами — без изменений.
- checkpoint/resume/retry/pause-429/repair-волны/Quality Gates (`_final_verdict`, обязательные проверки) — сохраняются; новые проверки только ДОБАВЛЯЮТ факты.
- creators.py / app_studio.py / improve.py (другие студии) — не трогаем (кроме делегирования verify_interfaces — без изменения его API).
- Новые модули — чистый stdlib, без новых зависимостей.

## 4. Результаты исполнения (2026-12-14)

Все 6 этапов выполнены и проверены. Полный прогон: **342 passed, 1 skipped**
(база аудита 304 + 9 S1 + 14 S2 + 3 S3 + 6 S4 + 5 S5 + 2 R3-фикса).

| Этап | Статус | Проверка |
|---|---|---|
| S1 Project Context Engine | ✅ ГОТОВО | `tests-backend/test_project_context.py` — 9 passed |
| S2 API Contract Validation | ✅ ГОТОВО | `tests-backend/test_contract.py` — 14 passed (кейсы R1/R2/R3 бенчмарка) |
| S3 Smart Repair Engine | ✅ ГОТОВО | `tests-backend/test_smart_repair.py` — 3 passed (дрейф чинится repair-ом; no-progress guard) |
| S4 Multi-Agent Development | ✅ ГОТОВО | `tests-backend/test_multi_agent.py` — 6 passed (dispatch, роли, общий контракт в промптах) |
| S5 Real Project Validation | ✅ ГОТОВО | `tests-backend/test_real_project_validation.py` — 5 passed |
| S6 Регрессия и приёмка | ✅ ГОТОВО | 342 passed, 1 skipped; живой смоук: 31 модуль импортируется, сервер стартует (`/health` ok, `/` 200) |

### Приёмочные сценарии (прогнаны через реальные API движка, не через тестовый фреймворк)

| Кейс бенчмарка | Было (бенчмарк) | Стало (доказано) |
|---|---|---|
| R1: сломанный импорт во вторичном модуле (gui_app ↔ tracker_logic) | launch_check «passed» | `launch_check` → **failed**, import-all ловит `ModuleNotFoundError` |
| R2: класс вместо функции (snake_logic.draw_world) | пропускался | `missing-export` (S2, test_contract) |
| R3: дрейф `/todos` на function-based бэкенде | пропускался | `missing-export` «no backend function serves "todos"»; семейство имён (list_todos) — не дрейф |
| R4: рабочий CLI с usage-выходом (fetch.py) | ложный «failed» | `launch_check` → **passed** (CLEAN-CLI: exit 2 с usage и без Traceback = запуск работает) |
| R5: имитация stub'ом | честно фиксировался | контракт-заметки в repair-контексте; вердикты не изменились |

### Технические итоги

- `backend/project_context.py` — дерево, модули (функции/классы/сигнатуры/вызовы с kwargs),
  маршруты Flask/FastAPI, fetch'и frontend, библиотеки, entry-кандидаты, `render_contract()`.
- `backend/contract.py` — 7 видов нарушений; function-based pairing URL→функция (R3);
  `interface_problems` (API `coordinator.verify_interfaces` сохранён); `contract_summary`.
- `backend/planning.py` — repair получает контекст связанных файлов + нарушения контракта;
  contract-исходы в позднем recheck; guard «без прогресса» (repair вернул байт-в-байт то же — стоп).
- `backend/autonomous.py` — root_cause-ремонт через mission('debugger') + contract-сводка.
- `backend/multi_agent.py` — 8 агентных профилей (Architect/Backend/Frontend/GameDev/AIDev/
  Tester/Debugger/Reviewer); диспетчеризация по файлам; единый INTERFACE CONTRACT в промптах;
  роутинг моделей не нарушен (роль gateway — developer/debugger).
- `backend/quality.py` — launch_check: импорт-смоук всех модулей + run-пробы всех entry (≤3);
  CLI-usage терпимость; статический линт распознаёт класс-vs-функцию (import_from_class).

### Ограничения (честно)

- Специализированные агенты S4 — профили промптов поверх одного LLM-gateway
  (модель-роутинг сохранён); это не разные модели-исполнители.
- Function-based URL pairing — по последнему сегменту URL и семействам имён; экзотические
  схемы именования маршрутов могут потребовать фреймворк-декораторов (тогда работает api-mismatch).
- Импорт-смоук в sandbox выполняется с network='none'; сетевые зависимости проекта на этапе
  импорта (редкая практика) дадут честный failed — это реальный риск запуска.
