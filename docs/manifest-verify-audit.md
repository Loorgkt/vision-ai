# PHASE 2 — Аудит Manifest ↔ Verify (задача 1ccde8a8 / кейс calculator_test.py)

**Дата:** 2026-12-14 · **Статус: АУДИТ (исправления — только после согласования плана)**
**Объект:** живой прогон `1ccde8a8a07a4be6ace6564fef450cdf` (Railway, deploy `2aa7458a`), вспомогательно `a000e7cf`, `e010f83d`.

---

## 0. Резюме причины (одной строкой)

`calculator_test.py` **не был «вне Manifest» проекта** — он значится в манифесте
задачи **t4**. Он был вне манифеста **t1** (`files: ['calculator.py']`), но при
этом **verify-спека t1 требовала `file:calculator_test.py`** — файл, который
генерирует ПОЗДНЯЯ задача t4. Проверка `file:X` сверяет X со списком файлов,
существующих НА МОМЕНТ проверки t1, — t4 ещё не отработала, поэтому t1 честно
упал, блокируя всю зависимую цепочку. Ни один валидатор плана не проверяет, что
`file:X` вообще достижим из манифеста проверяемой задачи.

## 1. Полный путь Manifest: Planning → Generation → Repair → Verify → Resume

| Шаг | Код | Что происходит с манифестом |
|---|---|---|
| **Planning** | `planning.py:373 plan_board` → `normalize_board` (`planning.py:58`) | Модель создаёт `tasks[].files` (манифест) и `tasks[].verify` (спеки). Валидация: пути файлов (`_valid_path`, L48), непустой манифест, DAG, конфликты путей. **`verify` валидируется ТОЛЬКО как `list[str]`** (L83–84) — семантика `file:X`/`tool:n:X` НЕ проверяется. |
| **Generation** | `planning.py:493–524` цикл → `_generate_task_files` (L392) → `agent_workflow.fill_files` (L322) | Генерируются ТОЛЬКО `missing = task['files'] − have`. Батчи `max_batch=2`; файлы попадают в `accumulated` **после** успешной валидации батча (`accumulated.extend` L522). Манифест НЕ мутируется. |
| **Verify (ранний)** | `planning.py:533–534` → `run_verify` (L149) | Сразу после генерации задачи: `run_verify(task['verify'] без 'tests', accumulated)`. Спека `file:X` = «X ∈ accumulated **сейчас**» (L155–161). `tests` — отложена (deferred, L538) на финал с областью `_test_scope_for` — **уже защищено** от «файлов поздних задач». |
| **Repair (волна плана)** | `planning.py:566–598` `_repair_task_files` (L422) | `allowed = accumulated ∪ task['files']`; новые пути отбрасываются и логируются (`last_repair_dropped`). Overlay-смерживание контента. Манифест НЕ мутируется. |
| **Repair (поздняя волна)** | `autonomous.py:740–780` diagnostics `fix_and_verify` | `repair_fn`: `allowed = task['files'] ∪ текущие файлы` (L767) — чинит только существующее/манифестное; `run_verify` здесь = только `['tests']` в scope задачи. |
| **Verify (поздний)** | `planning.py:576–615` `recheck` | `component_checks(task['files'], accumulated)` + отложенные `tests` в scope. Повторно проверяет ВСЕ done-задачи (включая восстановленные). |
| **Resume** | `planning.py:466–476` `_load_run_checkpoint` (L319) + `autonomous.py:643–651` | План-чекпоинт `plan-run-checkpoint.json` хранит `board` (со статусами) + `files` (полные содержимое) + `verify` + `repair_history` (атомарно, tmp.replace, L340–354). Resume: done — не перегенерируются; `failed → pending` (L469–471). Цикл-чекпоинт `mark_stage('plan-engine', board, files, verify, …)` (autonomous L687) — второй слой. |

## 2. Почему `calculator_test.py` оказался вне Manifest (доказательства)

**Дословный board прогона `1ccde8a8` (из API):**

```
t1 | files: ['calculator.py']        | verify: ['file:calculator_test.py']  ← чужой файл!
t2 | files: ['ui_tkinter.py']        | verify: ['file:calculator_test.py']  ← чужой файл!
t3 | files: ['api.py']               | verify: ['file:calculator_test.py']  ← чужой файл!
t4 | files: ['calculator_test.py']   | verify: ['tests']                    ← владелец файла
```

- Журнал: `plan (tasks: 5)` → `generate t1 (calculator.py)` → `verify t1: failed
  [file:calculator_test.py]` → **`replan`** → повторный `verify: failed` →
  `diagnostics: root cause t1 / fix wave t1 -> failed` → итог
  `verify log: {"t1": [{"spec": "file:calculator_test.py", "ok": false}]}`.
- Событий `paused` в прогоне **0** (`attempts: 1`) — 429-шторма в этом прогоне
  НЕ было; рассогласование возникло **на этапе планирования**, не из-за сети.
- Цепочка блокировки: t1 failed → t2/t3/t4 (deps → t1) никогда не `ready_tasks`
  (`planning.py:142–147`) → остались `pending` → `status_counts: {pending:3, failed:1}`.
- Поздний repair не мог помочь: `allowed = task['files'] ∪ файлы` = `{calculator.py}`
  — создать `calculator_test.py` запрещено (`autonomous.py:767`), `fix wave t1 -> failed`.
- **Replan повторил ту же ошибку**: перевыпущенный план снова дал t1–t3 спеку
  `file:calculator_test.py` при манифесте без этого файла — модель системно
  записывает «файл с тестами» в verify каждой задачи, и никто это не отвергает.

**Корень (2 части):**
1. **План-время:** `normalize_board` не требует `file:X` ∈ `task['files']`
   (и `tool:name:path` → `path` ∈ `task['files']`) — семантическая дыра
   (`planning.py:83–84`).
2. **Время проверки:** ранний `file:X` сверяется с `accumulated` МОМЕНТА задачи
   (L155–161) — любой кросс-задачный reference обречён. Для `tests` эта проблема
   УЖЕ решена отложенной проверкой с scope (комментарий L151–153: «a task is
   never blocked by modules that later tasks have not generated yet») — для
   `file:`/`tool:` — нет.

## 3. Обновляется ли Manifest после создания/изменения/удаления файлов

- **Создание:** генерация создаёт только пути из `task['files']`; repair не может
  добавить новые пути (отбрасываются, `planning.py:445–447`). Манифест **не
  растёт**. Следствие: если новая зависимость реально требует нового файла —
  сделать это можно только через `replan` (полная замена board).
- **Изменение:** repair меняет контент существующих путей (overlay, L596–598) —
  манифест не меняется ✓ консистентно.
- **Удаление:** **никто и никогда не удаляет файлы** (ни в `accumulated`, ни на
  диске; `unlink` только для служебных чекпоинтов, L632, autonomous L147).
  Замена board через `replan` оставляет файлы старого плана «сиротами» в
  `accumulated` (попадают в результат; на проверки не влияют, но засоряют).
- **Мутаций `task['files']` в коде НЕТ** (проверено grep: нет
  append/extend/remove/pop) — манифест заморожен с момента плана.

## 4. Использует ли Verify устаревший Manifest / список файлов

- Verify всегда берёт **живой `accumulated`** (не диск, не старый снимок) +
  **замороженные** `task['verify']`/`task['files']`. «Устаревание» возникает в
  двух окнах:
  1. **Ранний verify** работает до того, как поздние задачи создадут свои файлы
     (главная причина падения t1) — для `tests` закрыто deferred+scope, для
     `file:`/`tool:` — нет.
  2. **`replan` меняет манифесты done-задач** без перегенерации: статусы
     сохраняются по id (`planning.py:548–549`, `565–567`), а `missing_manifest`
     проверяется только для задач, проходящих цикл. Done-задача с НОВЫМ
     манифестом может «висеть» done без новых файлов (окно рассогласования).
- `verify_log` при resume **пересоздаётся пустым** (`verify_log = {}`, L484):
  `_load_run_checkpoint` возвращает `'verify'` (L336), но run() его не
  использует. Ущерб малый (поздняя фаза перепроверяет done-задачи и пишет свежие
  outcomes), но журнал проверок прошлых попыток теряется.

## 5. Поведение Manifest и Verify после Checkpoint/Resume

- Двойной слой: план-чекпоинт (`board+files+verify+repair_history`, атомарная
  запись) и цикл-чекпоинт (`mark_stage('plan-engine', board, files, verify, …)`).
  Восстановление: `autonomous.py:643–651` (весь plan-engine целиком) или
  `_load_run_checkpoint` (внутри недоделанного run). ✓ done-работа не
  пересоздаётся (подтверждено живыми прогонами с «этап восстановлен из
  контрольной точки»).
- `failed → pending` на resume — честный повтор ✓.
- Состояние файлов после resume **консистентно**: `accumulated` и `board`
  сохраняются вместе в одном атомарном снимке (L340–354).
- Риск: resume после `replan` наследует окно из п.4.2 (done-задачи с новым
  манифестом).

## 6. Может ли 429 приводить к рассогласованию файлов и Manifest

Проверено по коду — **прямого рассогласования НЕТ**, механизм транзакционный:
- батч попадает в `accumulated` только ПОСЛЕ валидации (`fill_files` L356–357:
  `files.extend(got)` после успешного `call`); 429 посреди батча теряет только
  незавершённый батч, который на диск не пишется (планировщик не пишет файлы в
  work_root — `AgentWorkflow.run`-стейт-машина с записью/checkpoint НЕ
  используется планировщиком, только `call_validated` L421);
- `missing`-логика (L496) после resume перегенерирует ВСЕ недостающие пути
  манифеста заново → дублей и потерь нет;
- чекпоинт пишется атомарно (tmp.replace) после каждого шага (L487–490, 522–524).
- **Косвенный эффект 429:** пауза/резюме удлиняет жизнь задачи и повышает шанс
  `replan` при последующей content-ошибке — а `replan` несёт окно п.4.2. В живом
  C-прогоне 429 вообще не было (`attempts: 1`, 0 пауз) — причина там чисто
  план-временная.

## 7–8. Регрессионные тесты и интеграционные проверки (в плане ниже)

## ПЛАН ИСПРАВЛЕНИЙ (к согласованию)

**F1 — план-время, главный фикс (`planning.normalize_board`):**
каждая спека `file:X` должна указывать на файл ИЗ МАНИФЕСТА ЭТОЙ ЗАДАЧИ
(`X ∈ task['files']`); `tool:name:path` — аналогично `path ∈ task['files']`.
Нарушение → `PlanningError` с корректирующей подсказкой («verify 'file:X' у tN
ссылается на файл задачи tM — используй 'tests' или свои файлы») →
штатный corrective retry вернёт исправленный план (как в S27 с `src/`).
Ничего не удаляется, Quality Gates не трогаются.

**F2 — окно `replan` (`PlanExecutor.run`):** после замены board done-задача,
чей новый манифест не покрыт `accumulated`, возвращается в `pending` (догенерация
недостающего), а не остаётся done с пустым манифестом.

**F3 — верификация поведения 429 (тесты, без изменений кода):** закрепить
транзакционность генерации тестом «429 посреди батча → pause → resume → манифест
и файлы консистентны, задача завершается».

**Тесты (п.7):**
1. юнит: `file:X` вне манифеста задачи → `normalize_board` отвергает с подсказкой;
2. юнит: `tool:n:X` вне манифеста → отвергает; `file:X` В манифесте → проходит;
3. интеграционный (регрессия C): board как в `1ccde8a8` (t1 verify на чужой
   файл) → corrective retry → исправленный план → проект завершается;
4. интеграционный: `replan` с меняющимся манифестом done-задачи →
   догенерация/консистентность;
5. интеграционный: 429 посреди батча генерации → pause → resume без drift.

**Интеграционная проверка (п.8):** реальный Railway-запуск той же цели
calculator после деплоя; критерий — отсутствие `file:<чужой путь>` в verify
проваленных задач (план отвергает такие спеки), журнал design/plan/verify
прилагается.

**Изменяемые файлы (ожидаемо):** `backend/planning.py`,
`tests-backend/test_planning.py`, `tests-backend/test_worker_integration.py`
(+ `docs/manifest-verify-audit.md` — этот документ). Переписывание с нуля,
удаление функций и отключение гейтов — не предполагается.

**Не делается (честно):** авто-подмена verify-спек (маскировка ошибки плана) —
спеки или отвергаются с подсказкой, или остаются как есть; удаление «сирот»
после replan — отдельная тема, вне данного сбоя.

---

# РЕЗУЛЬТАТЫ РЕАЛИЗАЦИИ (план согласован, исправления внедрены)

**Коммит `91a96be` · Деплой `539c50ef-d78a-4ebd-8da0-05727988d6f6` (CI green)**
**Тесты: 298 passed, 1 skipped** (было 293; +5: 2 юнита F1/F2, S28–S30)

## Изменённые файлы

| Файл | Изменение |
|---|---|
| `backend/planning.py` | **F1:** `normalize_board` отвергает `file:X`/`tool:name:path` вне манифеста задачи с подсказкой владельца файла (корректирующий повтор архитектора); **F2:** после `replan` done-задача с непокрытым новым манифестом возвращается в `pending` (оба места replan) |
| `tests-backend/test_planning.py` | юнит F1 (`test_verify_specs_must_reference_own_manifest`), юнит F2 (`test_replan_regenerates_done_task_with_new_manifest`); 2 фикстуры адаптированы под F1-контракт (`tests:a.py` вместо `file:missing.py` — намерение тестов сохранено) |
| `tests-backend/test_autonomous.py` | фикстура `bad_board` адаптирована (`tests:x.py`) — намерение «failed ≠ ok» сохранено |
| `tests-backend/test_worker_integration.py` | S28–S30 (ниже) |
| `docs/manifest-verify-audit.md` | этот документ |

## Регрессионные тесты (п.7)

| Тест | Проверяет |
|---|---|
| `test_verify_specs_must_reference_own_manifest` | F1: спека на чужой/несуществующий файл отвергается с указанием владельца; `tool:` — тоже; свои файлы — проходят |
| `test_replan_regenerates_done_task_with_new_manifest` | F2: рост манифеста done-задачи после replan → догенерация |
| `test_s28_cross_task_verify_spec_gets_corrective_retry` | регрессия ЖИВОГО board `1ccde8a8` (t1 verify на файл t2) → corrective retry дошёл до модели (assert по тексту фидбека) → проект завершается |
| `test_s29_replan_regenerates_done_task_with_new_manifest` | интеграционная F2: сбой генерации → replan → расширенный манифест → файлы догенерированы, всё done |
| `test_s30_429_mid_batch_leaves_no_manifest_drift` | п.6 аудита: 429 посреди батча → pause → resume → файлы без дублей/потерь, манифест консистентен |

## Реальный запуск на Railway (п.8)

**Прогон `cb1e63cb5d7f4967b2f6ef535b779103`** (та же цель calculator, что дала сломанный board в `1ccde8a8`), deploy `539c50ef`:

```
phase plan          (board t1–t8, все verify-спеки прошли F1-валидацию)
phase verify  t1..t8  ok=True (ранний verify прошли ВСЕ 8 задач)
phase verify-late  t1,t2,t4,t5  ok=False failed=['tests']   (настоящие юнит-тесты)
phase verify-late  t3,t6,t7,t8  ok=True
phase diagnostics  root-cause wave: fix t1/t2/t4/t5 (в границах) -> failed
phase coordinator  integrity report (syntax error в сгенерированном src/calculator.py)
phase quality / build packaging kind=web_static (passed) / launch (failed)
finish  done_with_errors, attempts: 1, пауз 0
```

**Критерии PHASE 2 выполнены (подтверждено живым прогоном):**
- рассогласований `file:<чужой путь>` **нет ни в одной задаче** (в `1ccde8a8`
  t1 умер именно на этом на первой же задаче);
- ранний verify прошли все 8 задач подряд — блокировки цепочки нет;
- `generate-error`/`replan` не понадобились: план валиден с первого раза;
- манифесты задач точно соответствуют сгенерированным файлам (без дублей и
  сирот); 429 в прогоне не участвовал (`attempts: 1`).

**Остаточные падения — иного класса (честно, не маскируются):** 4 задачи
провалили ПОЗДНИЕ реальные тесты (качество кода/тестов бесплатной модели:
синтаксическая ошибка в `src/calculator.py`, missing-export в `src/errors.py`),
launch-проба не прошла. Это ограничение внешней модели на этапе генерации
кода, а не рассогласование Manifest ↔ Verify. Авто-ремонт (repair-волны +
root-cause волна) отработал в границах и не скрыл результат.

## Проверки аудита — итоговые ответы (после фикса)

1. **Путь Manifest** — см. таблицу §1; изменения не затронули конвейер.
2. **Причина `calculator_test.py`** — устранена на план-времени (F1) + S28.
3. **Мутации манифеста** — по-прежнему нет (заморожен); окно роста манифеста
   через replan закрыто (F2).
4. **Stale verify** — ранний `file:`/`tool:` больше не может ссылаться на
   поздние файлы (F1); окно replan закрыто (F2); `verify_log` не
   восстанавливается из чекпоинта — зафиксировано как известная мелочь
   (поздняя фаза перепроверяет done-задачи и пишет свежие outcomes).
5. **Checkpoint/Resume** — консистентность подтверждена; S30 закрепляет
   поведение файлов/манифеста при паузе посреди генерации.
6. **429 → рассогласование** — прямого канала нет (доказано кодом + S30).
