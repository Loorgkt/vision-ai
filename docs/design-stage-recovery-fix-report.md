# Отчёт: восстановление этапа Design (ревью архитектуры) — задача 234366f0

**Дата:** 2026-12-14
**Коммиты:** `7e918d9`, `4e9e19c` · **Деплои:** `b4a7659c`, `2aa7458a`
**Тесты:** 293 passed, 1 skipped (tests-backend)
**Живые прогоны:** `e010f83d…`, `a000e7cf…`, `1ccde8a8…` (prod, журналы ниже)

---

## 1. Причина сбоя (задача 234366f0)

Журнал: requirements analyzed → design produced → `review verdict: revise` →
`design failed: Model unavailable: TimeoutError` → `done_with_errors`
(failed_phase: design), задачи не созданы, `attempts: 1` — пауз не было.

Диагноз (по коду, не по догадкам):

**RCd1 — ложный «structured result» вместо паузы (главная причина).**
`_TRANSIENT_MARKERS` в `autonomous.py`/`planning.py` (регистрозависимые) содержали
`'timed out'`, но НЕ `'TimeoutError'` и НЕ `'Model unavailable'`. Строка
`'Model unavailable: TimeoutError'` не признавалась временной → перехватчик
превращал её в «структурный результат» (`done_with_errors`), исключение никогда
не доходило до механизмов паузы `background_jobs` (где `'Model unavailable'`
как раз считался паузируемым). Модель была временно недоступна — а система
«закрыла» этап как провальный без паузы.

**RCd2 — тайм-ауты этапа design были САМЫМИ короткими.**
`FreeModelGateway(timeout=120)`: `call_timeout = timeout` (120s) для ролей
`architect`/`reviewer` — то есть для design/review/refine, и `timeout*2` (240s)
для остальных. Живые вызовы этапа идут 93–312s → urllib `TimeoutError` →
`WorkflowError('Model unavailable: TimeoutError')`. Падение именно на
«доработке дизайна» (refine после revise) — это тот же вызов `refine_design`
ролью architect, уложившийся в гибельные 120s×2 попытки.

**RCd3 — архитектура сохранялась только в конце этапа.**
`mark_stage('architecture', design=…, review=…)` выполнялся ПОСЛЕ
design+review+refine. Падение refine теряло дизайн (93s работы) и вердикт
ревью; resume (если бы он был) пересоздавал архитектуру с нуля.

**RCd4 — не было ограниченного retry с backoff на вызовах модели и лимита
циклов revise.** Один refine без повторного ревью, «бесконечное
проектирование» ничем не ограничено.

## 2. Что сделано (п.1–п.7)

**П.1/П.7 — единый классификатор временных ошибок** (`agent_workflow.
is_transient_error`; `planning`/`autonomous` делегируют, `background_jobs.
is_rate_limit_error` согласован) — регистронезависимый, по ПРИЧИНЕ:
`TimeoutError / timed out / timeout / 429 / 5xx / 524 / connection* /
unreachable / getaddrinfo / rate limit / temporarily unavailable` — временные
→ пауза с сохранением состояния; `Model unavailable: provider decommissioned`
и прочие постоянные отказы — честная ошибка/structured result, без
бесконечных повторов (тесты прежних кругов это требуют).

**П.2 — тайм-ауты design-вызовов:** `FreeModelGateway._call_timeout` — все
роли получают единый щедрый бюджет `timeout*2` = **240s на запрос** (design
93s, review 130s, refine >150s живьём — прежние 120s их голодали).

**П.3 — ограниченный retry с backoff** в `intelligence._call` (общая воронка
requirements/design/review/refine): до `MODEL_RETRY_ATTEMPTS=3` попыток с
экспоненциальной задержкой (8s→16s) через шов `transient_sleep`; повторяются
ТОЛЬКО временные ошибки; исчерпание честно пробрасывается дальше — к паузе.

**П.4/П.5 — чекпоинты design и review:** `design produced` сохраняется сразу
после создания (`architecture-draft`), `review verdict` — сразу после проверки
(`architecture-reviewed`); refine инвалидирует сохранённый review; resume
восстанавливает оба и продолжает с последнего успешного состояния —
архитектура НЕ пересоздаётся (живое доказательство ниже: `design produced`
count = 1 после паузы/резюме).

**П.6 — ограниченные циклы revise:** `REVISE_LIMIT = 2` цикла
refine + повторное ревью (счётчик `review_cycles` переживает паузы/рестарты);
если ревью всё ещё просит правки — продолжаем с уточнённого дизайна и пишем
об этом в журнал честно (`revisions still requested after N cycle(s) —
continuing with the refined design (bounded)`). Бесконечного проектирования
нет.

**П.7 — временная недоступность модели → paused:** при исчерпании
in-process retry ошибка временного класса пробрасывается → Worker ставит
паузу с причиной (`Rate limited: …`) и растущим backoff (60→1800s),
состояние (чекпоинты) сохраняется; после паузы цикл продолжается с
восстановленного места.

## 3. Тесты (п.8)

| Тест | Проверяет |
|---|---|
| `test_s23_timeout_after_design_produced_reuses_design` | тайм-аут ПОСЛЕ design produced (ревью): пауза, resume без пересоздания дизайна, завершение |
| `test_s24_timeout_after_revise_resumes_at_refine` | тайм-аут ПОСЛЕ revise (refine): resume продолжает с refine, review восстанавливается из чекпоинта |
| `test_s25_recovery_after_multiple_design_timeouts` | успешное восстановление после НЕСКОЛЬКИХ тайм-аутов (review + refine) |
| `test_s26_repeated_provider_outage_stays_paused` | повторный отказ провайдера → paused (не failed), дизайн сохранён и не пересоздаётся |
| `test_intelligence_retry_absorbs_timeouts` | bounded retry поглощает тайм-ауты; постоянная ошибка — после 3 попыток честный re-raise |
| `test_timeout_errors_are_transient_everywhere` | точная строка `Model unavailable: TimeoutError` — временная во ВСЕХ классификаторах |
| `test_design_roles_get_long_call_timeout` | architect/reviewer получают бюджет 2×timeout |

Сценарии используют ТУ ЖЕ строку ошибки, что живой сбой 234366f0
(`Model unavailable: TimeoutError`), реальный Worker и реальный механизм
пауз. Харнесс: подсчёт пауз по событиям движка (устойчиво к гонкам),
швы `MODEL_RETRY_ATTEMPTS=1`/`transient_sleep` для планировщика и
intelligence.

**Результат: 293 passed, 1 skipped** (включая S27 и юнит-тест манифеста — §5.1).

## 4. Живая проверка на Railway (п.9)

Задача `e010f83d0fe44658a88f57d565b5f49d` (goal: habit tracker web app,
web_static) на проде после деплоя `b4a7659c`. Журнал этапов design/review
(дословно):

```
phase  requirements   анализ требований пользователя
phase  requirements   requirements analyzed
phase  architecture   проектирование архитектуры
phase  architecture   design produced
phase  design-review  review verdict: revise
phase  architecture   design refined after review            (цикл 1)
phase  design-review  review verdict: revise                 (re-review, новый шаг)
paused                Rate limited: Model unavailable: HTTP 429
resumed
phase  requirements   этап восстановлен из контрольной точки (успешные этапы не перезапускаются)
phase  architecture   этап восстановлен из контрольной точки (успешные этапы не перезапускаются)
phase  design-review  review restored from checkpoint        (промежуточный чекпоинт)
phase  architecture   design refined after review            (цикл 2, со восстановленного места)
phase  design-review  review verdict: revise
phase  design-review  revisions still requested after 2 cycle(s) — continuing with the refined design (bounded)
phase  coordinator    составление плана и распределение задач
phase  coordinator    components mapped
phase  knowledge      reference docs selected
phase  plan-engine    создание файлов, код и тесты
```

Что видно в этом журнале (сопоставление с пунктами):

- **п.4/п.5:** `design produced` появляется РОВНО один раз; после паузы 429
  и resume — `этап восстановлен из контрольной точки` + `review restored from
  checkpoint`; доработка продолжена, архитектура не пересоздана.
- **п.6:** живой `review verdict: revise` дважды → два цикла refine+re-review
  (лимит 2) → честное продолжение с уточнённым дизайна (`bounded`), дальше
  план и генерация — «бесконечного проектирования» нет.
- **п.7:** временная недоступность провайдера (HTTP 429 во время refine)
  дала `paused` с сохранённым состоянием и честной причиной, затем `resumed`
  и продолжение с последнего успешного шага — тот самый сценарий, который
  234366f0 проигрывал полной потерей этапа.
- **п.1/п.2:** тайм-аут/429 на вызовах design теперь не превращаются в
  `done_with_errors`: живой прогон дошёл до генерации файлов через
  design→revise→refine×2→пауза→resume.

### Итоговое состояние живого прогона e010f83d (честно)

Задача завершилась `done_with_errors` (`ok: false`) — и это **НЕ** сбой
design-этапа, который был предметом работы:

- **Design-этап пройден полностью:** дизайн создан 1 раз, ревью, 2 цикла
  refine+re-review (bounded), пауза 429 с resume из чекпоинта — дальше план,
  генерация 9 файлов и финальная валидация (см. журнал выше).
- Все 9 задач плана: `done` (status_counts: done=9, failed=0); сборка
  `web_static`: passed.
- Причина `ok: false`: `integrity: failed — no-entry-point` (модель создала
  React-компоненты/сервисы без файла точки входа) и `tests: not_run=9` —
  тесты не запускались без entry-point. Это качество генерации внешней
  модели (ограничение модели, показанное честно), а не зависание/потеря
  этапа Design. Журнал честно показывает `mandatory_failures` и не
  маскирует результат.

Для сквозного доказательства с новым механизмом design-этапа запущен второй
живой прогон `a000e7cfe8d54dfd893f431cab6b04f4` (goal: calculator app).

### Итоговое состояние живого прогона a000e7cf (честно)

Тот же вылеченный design-этап в действии: `design produced` (1 раз) →
`review verdict: revise` → `design refined after review` (цикл 1) →
re-review `revise` → `design refined after review` (цикл 2) →
`revisions still requested after 2 cycle(s) — continuing with the refined
design (bounded)` → план → генерация.

Завершение: `done_with_errors` (`ok: false`) по ПОЗДНЕЙ генерации, не по
design-этапу: план модели дал задаче t1 файл-путь `src/` (КАТАЛОГ вместо
файла) — генерация не могла создать файл с таким именем
(`generate-error: Generate exactly these files: src/ in developer response`),
t1 failed, 7 pending; итог: `integrity: no-entry-point`, `build: refused
(files must be a non-empty list)`.

**Эта ловушка устранена дополнительным фиксом** (см. §5.1): валидатор манифеста
теперь отвергает директории/неполные пути (`src/`) с корректирующей подсказкой
модели (`declare CONCRETE files (e.g. src/app.py)`) — модель получает
правильный повтор уже на этапе планирования. Тест S27 закрепляет сценарий
(плохой план → корректирующий повтор → проект завершается).

Ограничение внешней модели (честно): оба живых прогона шли в условиях активных
429/тайм-аутов провайдера (см. паузы в журнале); качество итоговой генерации
зависит от модели — failure-причины (`no-entry-point`, `src/`) видимы в
журнале и не маскируются. Цель настоящей работы — восстановление этапа
Design — в обоих прогонах достигнута полностью.

### Живой прогон 1ccde8a8 (после фикса манифеста, deploy 2aa7458a)

Третий прогон той же цели calculator. Design-этап в очередной раз пройден по
новому механизму (design produced ×1 → revise → refine ×2 + re-review →
`bounded`-продолжение → план). Итог: `done_with_errors` (`ok: false`):

- **Прогресс против прошлых прогонов:** `integrity: passed` (entry-point на
  месте — класс `no-entry-point` закрыт), `build: passed`, `launch: passed`
  (запуск реально проверен), Quality Engine отработал.
- Причина `ok: false`: t1 провалил свой verify-спек `file:calculator_test.py`
  — модель заявила в verify файл, который не входит в манифест задачи
  (рассогласование verify↔manifest), t1 failed → t2–t4 pending →
  `тесты не выполнялись для t4`. Авто-ремонт (root-cause wave) не смог
  исправить t1. Это качество генерации внешней модели (ограничение показано
  честно), не сбой восстановления Design.

Итог по живым прогонам (для п.9): во ВСЕХ трёх запусках (`e010f83d`,
`a000e7cf`, `1ccde8a8`) новый механизм design-этапа отработал полностью —
дизайн создаётся один раз, ревью/revise/refine идут ограниченным циклом,
временная недоступность провайдера даёт paused с сохранением состояния и
resume с последнего успешного шага. Оставшиеся `done_with_errors` относятся
к качеству генерации файлов внешней моделью и видимы в журналах без
маскировки.

## 5. Изменённые файлы

| Файл | Изменение |
|---|---|
| `backend/agent_workflow.py` | канонический `is_transient_error` (по причине, регистронезависимо); `_call_timeout` — единый бюджет 2×timeout для всех ролей |
| `backend/intelligence.py` | ограниченный retry с backoff (`MODEL_RETRY_ATTEMPTS=3`, шов `transient_sleep`) в общей воронке `_call` |
| `backend/autonomous.py` | чекпоинты `architecture-draft`/`architecture-reviewed`, инвалидация review при refine, `review_cycles`, `REVISE_LIMIT=2` цикла refine+re-review, делегирование классификатора |
| `backend/planning.py` | делегирование классификатора временных ошибок; `_valid_path` отвергает директории/неполные пути (`src/`) с подсказкой модели |
| `backend/background_jobs.py` | согласованные маркеры паузы (timeouts/429/5xx/сеть) без слепого `'Model unavailable'` |
| `tests-backend/test_worker_integration.py` | S23–S27 + 3 юнит-теста; харнесс: подсчёт пауз по событиям, швы intelligence |
| `tests-backend/test_planning.py` | `test_directory_like_file_paths_rejected` |

### 5.1 Дополнительный фикс по итогам живых прогонов

`_valid_path` (planning) пропускал `'src/'` — модель выдавала каталог в
манифесте файлов, и каждый раунд генерации был обречён (`Generate exactly
these files: src/`). Теперь манифест требует КОНКРЕТНЫХ файлов; ошибка
уходит архитектору в корректирующий повтор с подсказкой. Это продолжение
уроков RC5/RC6 (подсказки против копирования-ловушек), а не новая
retry-система.

**Тесты после фикса: 293 passed, 1 skipped.**

## 6. Ограничения внешних моделей (честно)

- Повторные попытки ограничены (3 in-process + паузы с backoff до 30 мин,
  бюджет `MAX_JOB_ATTEMPTS=25`); при длительном простое провайдера задача
  остаётся в paused с честной причиной — это ограничение внешней модели, а не
  молчаливый сбой.
- Постоянные отказы (например, «provider decommissioned») не ретраятся
  бесконечно и не маскируются под паузу — это честная ошибка по правилу
  «не маскировать ошибки».
- Повторное ревью после refine выполняется моделью же; лимит 2 циклов —
  инженерное ограничение против «бесконечного проектирования».
