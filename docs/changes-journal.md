# VISION AI — журнал изменений и резервные копии

Резервные копии: git-история репозитория + метки этапов (`git tag`). Каждый
завершённый этап помечается тегом; перед крупными изменениями код попадает в
коммит, поэтому откат всегда возможен через `git revert`/`git checkout`.

## Формат записи
- **дата — этап — что изменено и почему — проверки**

## 2026-12-18
- **R1** — пофайловая генерация больших проектов (манифест от архитектора, пакеты
  по 2 файла, чекпоинты/резюме, merge-ремонт без удаления файлов). Почему:
  обрезка на бюджете токенов не давала строить проекты 10+ файлов.
  Проверки: юнит-тесты 58/58; живая батарея 15/15; живые проекты 12 и 38 файлов
  с реальными unittest+HTTP-пробой; живой принудительный ремонт (repairs=1 →
  зелёный). Тег `r1-done`.
- **R1/качество модели** — бюджет architect/reviewer 12k + reasoning_effort low,
  терпимый JSON-парсер, алиасы плана, герметичные тесты (tempfile, порт 0),
  ретрай коллизий порта, ретрай HTTP 520–524, динамический бюджет ремонта.
  Почему: живые прогоны выявили обрезку ответов, коллизии фиксированных портов
  в параллельных джобах и падения на таймаутах бесплатного провайдера.
  Проверки: 58/58 юнит; живая батарея 15/15; живой R1 3/3.
- **R2** — режим самоулучшения `improve_run` (анализ → точечные правки →
  повторные реальные проверки → журнал изменений; критерий остановки — «все
  проверки зелёные 2 раза подряд» или предел 3 раундов). Почему: цель 4–5
  дорожной карты — доводить существующий проект до зелёных проверок.
  Проверки: юнит-тесты 63/63 (включая «не удаляет файлы», предел раундов,
  гранулярные per-test чеки); живой прогон на проекте с намеренными дефектами —
  см. отчёт R2. Тег `r2-done` после живой проверки.

## R5: авто-выбор модели (2026-12-14, коммит 5fdf9c4 + 7077674)
- ДОБАВЛЕНО: `backend/model_router.py` — маршрутизация по типу задачи (тяжёлые роли →
  nemotron-3-super-120b, лёгкие → nemotron-3.5-lightning), реестр здоровья моделей
  (каждый реальный вызов, периодические пробы раз в 10 мин), операторское отключение/
  включение модели с полным переключением (POST /models), честные статусы (GET /models).
- ИЗМЕНЕНО: `agent_workflow.FreeModelGateway` — вместо слепой ротации маршрутизация по
  роли с фолбэком; серверные ошибки переключают модель сразу; возвращается реально
  обслужившая модель (провайдер подменяет — раскрывается честно).
- ИЗМЕНЕНО: чат-прокси — отказ при отключённой модели (честный 400), фолбэк на вторую
  модель при недоступности upstream.
- РЕЗУЛЬТАТ ЖИВЬЁМ (r5_models_live_report3.json): 12/12 — обе модели живьём, отключение
  модели → задача выполнена второй (агент-джоб без использования выключенной), восстановление.
- ВНЕШНЕЕ ОГРАНИЧЕНИЕ: бесплатный keyless-провайдер отвечает под другой моделью, чем
  запрошено (observed: nemotron-3-nano-omni-30b-a3b-reasoning); фиксируется в каждом вызове.
- ОТЛОЖЕНО честно: локальная модель Apple Foundation Models — требует iPhone-приложения
  (этап R6/UI), в текущей среде недостижимо.

## Аудит M+R1–R5 (2026-12-14, f78f9a2..adc0eef)
- АУДИТ-ПРОГОН: юниты 79 passed; M 15/15; R1 3/3; R2 5/5; R3 7/7; R4 7/7 (настоящий
  рестарт); R5 12/12. Детали: docs/audit-m-r1-r5.md.
- ИСПРАВЛЕНО: бэкофф между ретраями модели (штормы 429/524 убивали job'ы); бюджет
  ремонта 2→3; критерий repair-чека = приёмка («зелёный ИЛИ честный отчёт»); честное
  раскрытие реально обслужившей модели (провайдер подменяет).
- ЭКСПЛУАТАЦИЯ: хранилище jobs ограничено 100 записями — чистить завершённые
  (DELETE /jobs/<id>); при аудите удалено 99.

## R6: реестр расширений и инструментов (2026-12-14, bcb7c34 + 07e279f)
- ДОБАВЛЕНО: `backend/tools_registry.py` — json_validate, html_check, py_lint (AST),
  py_format (AST round-trip), docs_search (офлайн-бандл); лимиты ввода/вывода, таймаут
  вызова, включение/отключение, журнал; без сети/ФС/исполнения кода (закреплено тестами).
- ДОБАВЛЕНО: job kind `tool_run`; REST GET /tools, /tools/journal, POST /tools/call,
  POST /tools (enable/disable); `tool_checks` в отчётах agent/studio/improve; PWA-панель
  «Инструменты проекта» (статусы, тумблеры, журнал, песочница вызова).
- ИСПРАВЛЕНО по живой приёмке: кэш модулей (реестр терял состояние между запросами),
  whitelist kind в POST /jobs (tool_run отклонялся).
- ЖИВЬЁМ: 11/11 (r6_tools_live_report2.json) — инструменты, лимиты, честные отказы,
  job-отчёт, журнал, tool_checks в отчёте агента.

## R7: глубокие проверки создателей (2026-12-18, 23bd1f8 + 8db1740)
- ДОБАВЛЕНО: `backend/creators_deep.py` — глубокие проверки 7 видов (program: импорты и
  call-graph; app: сборка workflow; site: навигация/доступность/375px; game: playability-
  правила; telegram_bot: 5-апдейтный MockTelegram-сценарий; roblox: Rojo-дерево и
  luau-баланс; video: сцены/тайминги/narration). Repair подключён к глубоким проверкам.
- ДОБАВЛЕНО: `Scripts/browser_smoke.py` — реальный Chromium: кликабельность игры
  (ввод меняет состояние), мобильный вид 375px (без горизонтального overflow, nav).
- ИСПРАВЛЕНО: MockTelegram — пачка апдейтов (до 100 за запрос, как у Bot API);
  deep_program — контракт «импорт не из stdlib и не из проекта = ошибка»; Rojo-чек
  принять root- и parent-relative `$path`; repair включён для static-видов (модель
  генерировала modules-схему); `agent_workflow._call` уважает Retry-After на 429.
- ЖИВЬЁМ: program 3/3, site 6/6 + браузерный smoke, game 8/8 + браузерный smoke,
  telegram_bot 9/9, video 5/5; app — спасён после шторма 429 (recheck PASS);
  roblox — см. R7-хвост (перепроверка place.tree-фикса).

## R8: игровые движки и платформы (2026-12-18, d0da891)
- ДОБАВЛЕНО: `backend/engines.py` — check_godot (INI project.godot, res://-ссылки,
  gdscript-баланс), check_unreal (.uproject JSON, Build.cs, include-резолв только
  project-prefixed), check_unity (ProjectVersion.txt, .asmdef, C#-баланс, YAML-сцены);
  `platform_matrix()` — честная матрица сборки. Виды godot/unity/unreal в студии,
  GET /platforms, шаблоны трёх проектов, deep-подключение engine-проверок.
- ЧЕСТНЫЕ ОГРАНИЧЕНИЯ (закреплены в матрице): iOS = macOS+Xcode + платная Apple
  Program $99/год (не покупали); Unity = свободный Personal-редактор (~5 GB);
  Unreal = движок 30+ GB; Windows = MSVC; Android = free SDK+JDK; Web/PWA — здесь;
  Godot — структурно (бинаря нет).
- ИСПРАВЛЕНО: KINDS в creators.py не содержал новых видов («Unknown creator kind»);
  /version, потерянный в рефакторинге, восстановлен; deep_roblox читает и place.tree.

## R9: AI-системы (2026-12-18, 841b619, в работе)
- ДОБАВЛЕНО: виды ai_app (чат-прокси к LLM), rag (indexer/retriever/composer),
  agent_system (bounded tool-calling loop); MockLLM — реальный OpenAI-совместимый
  мок-апстрим (пишет Authorization, отвечает); `_probe_chat_proxy` — круговой прогон
  сервис→mock LLM→ответ; `RestrictedExecutor.extra_env` (валидация ключей, без VISION_*).

## R9 завершён + итоговый аудит R6–R9 (2026-12-19)
- ЖИВЬЁМ R9: ai_app ✅ (ai_proxy_protocol: bearer_sent=true, answer_seen=true),
  rag ✅, agent_system ✅. Итог по этапам: R6 11/11, R7 9/9, R8 4/4, R9 3/3.
- ИСПРАВЛЕНО по живой приёмке: обрезка генерации (пакетный fill_files, ≤2 файлов/вызов,
  форма ответа в промпте, терпимость к плоскому словарю, спасение path/content-пар из
  сломанного JSON), KINDS, Godot-INI пробелы, place.tree, /version.
- АУДИТ: docs/audit-r6-r9.md; анализ шести возможных модулей: docs/analysis-six-engines.md.

## Модуль 1: Quality Engine (2026-12-19, d1d0949 + 4f49c61 + 4ea069d)
- ДОБАВЛЕНО: complexity_check и security_scan в tools_registry (AST, строка-в-строку);
  backend/quality.py — четыре категории (сложность/безопасность/архитектура/
  производительность), perf-проба реального сервиса в песочнице (p50/p95/max);
  job quality_run (consent только на пробу), submitQuality в PWA-клиенте.
- БЕЗ МОДЕЛИ: анализ детерминированный; статические категории не исполняют код.
- ЖИВЬЁМ 8/8 + подсаженные дефекты найдены с точной привязкой к строкам.
- ИСПРАВЛЕНО: whitelist HTTP для quality_run; деплой до зелёного CI образа
  (ghcr-образ собирает CI — деплой катит готовый образ).

## Модуль 2: Project Understanding Engine (2026-12-19, 0f56266)
- ДОБАВЛЕНО: backend/project_map.py — детерминированная карта проекта (стек, точки
  входа, тесты, внешние зависимости без stdlib, циклы, риски, факт-резюме);
  load_zip (безопасный импорт архива); job understand_run (read-only, без модели);
  improve_safe = карта как history + существующий R2-цикл (интеграционный тест).
- ЖИВЬЁМ 11/11: факты резюме сверены скриптом с файлами; improve_safe: overlay,
  журнал, calc.py реально исправлен (a-b → a+b).
- ИСПРАВЛЕНО: stdlib попадал во «внешние зависимости» общего графа.

## 2026-12-19 — Модули 3–6 (шестизвёздная программа)

### Модуль 3 Planning Engine (commits 0650050..807e8c3e)
- `backend/planning.py`: доска задач (DAG), реальная верификация (file:/tool:/tests),
  PlanExecutor с генерацией по задачам, один переплан, resume с сохранением done.
- Живые итерации вскрыли и починили: scoped-тесты задач (чтобы ранние задачи
  не падали на будущих модулях), отложенная верификация тестов после генерации
  (кросс-файловые тесты в поздних задачах), правило «нет тестируемого кода» для
  __init__/конфигов, ограниченный repair-проход (2 попытки) с контекстом падения,
  матчер области тестов для `from pkg import module`, переоткрытие failed-задач
  при resume, импорт-дисциплина полных пакетных путей в промптах.
- Юнит-тесты planning: 15. Job kind `plan_run` (allow_external_model + allow_trusted_execution).

### Модуль 4 Knowledge Engine (commit c7bee4a..)
- `backend/knowledge/` — 7 самописных шпаргалок (python stdlib, web/http, godot4,
  roblox luau, unity cs, sql, python testing); `backend/knowledge.py` — секционный
  tf-поиск (паттерн R9), ограниченная выдача, нулевой сетевой доступ;
  инструмент `knowledge_search`; авто-подкладка справок в промпт архитектора.
- Тесты: recall@1 ≥ 80% на 20 вопросах, границы выдачи, сетевая изоляция, auto-attach.
- Живая батарея `Scripts/q4_knowledge_live.py`: 6/7 (tool_run-путь ждал свободный диспайчер).

### Модуль 5 Build & Deploy (commit c7bee4a..)
- `backend/builders.py`: web_static/pwa (инъекция manifest+sw+icon), godot_pc
  (валидация main_scene; честный отказ для C#/.NET), android_context (отказ SDK внятно
  указан), docker_context (сборочный tar с Dockerfile), unity/roblox — исходники +
  явный отказ полной сборки. Артефакты детерминированы. Job kind `build_run`.
- Юнит-тесты builders: 10 (детерминизм, отказы, безопасные пути).
- Живая батарея `Scripts/q5_build_live.py`.

### Модуль 6 Computer Control (commit c7bee4a..)
- `backend/web_control.py`: безопасный web_control (Playwright) — действия
  navigate/click/type/press/read_text/screenshot/wait/close; только http/https;
  отказ приватных/loopback/metadata-IP (DNS-rebinding guard); деструктивные
  действия — только с per-action `confirm: true`; полный журнал сессии;
  согласие `allow_browser_control` обязательно; БЕЗ eval JS; локальное управление
  ПК — отдельный этап (не входит).
- Реальный браузерный тест локально: navigate + чтение текста example.com + скриншот — PASS.
- Job kind `web_control_run`; Dockerfile: playwright 1.63.0 + chromium-headless-shell.
- Юнит-тесты web_control: 9 (все предохранители). Живая батарея `Scripts/q6_webcontrol_live.py`.

## 2026-12-19 — Autonomous Engineer (единый цикл автономной разработки)

- `backend/autonomous.py` — ТОНКИЙ оркестратор без дублирования движков: композиция
  Planning Engine (plan/generate/verify/repair), Knowledge Engine (справки идут
  архитектору И программисту — расширено в planning._generate_task_files),
  Quality Engine (финальные общие проверки), Build & Deploy (автовыбор вида сборки
  по стеку: godot_pc/roblox/unity/web_static/docker_context + честные отказы),
  Computer Control (опциональная проверка ПУБЛИЧНОГО url только с явным
  согласием allow_browser_control; локальные адреса движок всё равно отказывает).
- Общий журнал `journal`: одна упорядоченная лента шагов всех агентов и
  инструментов (start/knowledge/plan-engine/quality/build/webcheck/finish) с
  моделями, статусами, артефактами и отказами.
- Job kind `autonomous_run` (consent allow_external_model обязателен;
  webcheck_url ⇔ allow_browser_control); PWA-клиент submitAutonomous.
- Тесты autonomous: 7 (полный цикл, знания доходят до программиста, согласия,
  честные отказы, ok-флаг честен, отсутствие дублирования движков).
- Полный набор: 190 passed, 1 skipped.
