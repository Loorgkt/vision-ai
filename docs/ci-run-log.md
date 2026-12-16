# Журнал запусков CI VISION AI

Правило: каждый запуск фиксируется здесь (id, попытка, итог, причина).
Лимиты автоматики (2026-12-14): auto-rerun — ≤3 попыток на ран;
scheduled-retry — ≤3 автодиспатча в сутки, 2 окна/сутки; ежедневный cron CI — 1/сутки.
Эксперименты с другими пулами раннеров — не более 2 подряд, затем остановка до лучших окон.

| # | Ран (id) | Попытка | Пул | Итог | Время (UTC) | Причина / заметки |
|---|---|---|---|---|---|---|
| 1 | 49294919554 | 1 | macos-26 | failure | 13:16–13:31 | Linux ✓1m3s; macOS cancelled 15m01, 0 шагов — «not acquired by Runner» |
| 2 | 49294919554 | 2 | macos-26 | failure | 13:36–13:51 | Linux ✓; macOS cancelled 15m01 (тот же дефицит) |
| 3 | 49303617074 | 1 | macos-26 | failure | 14:01–14:16 | Этап 2: Linux ✓55s (72/72); macOS cancelled 15m01 |
| 4 | 49303617074 | 2 | macos-26 | failure | 14:26–14:41 | auto-rerun #1; macOS cancelled 15m01 |
| 5 | 49303617074 | 3 | macos-26 | failure | 14:51–15:06 | auto-rerun #2; macOS cancelled 15m01; попытки рана исчерпаны |
| 6 | 49317507094 | 1 | macos-15 | failure | 15:07–15:22 | перенос пула + Xcode 26; Linux ✓; macOS cancelled 15m01 |
| 7 | 49321342315 | 1 | macos-15 | failure | 15:25–15:40 | cron-workflow в репо; macOS cancelled 15m01 |
| 8 | 49317507094 | 2 | macos-15 | failure | 15:40–15:55 | auto-rerun; macOS cancelled 15m00 |
| 9 | 49317507094 | 3 | macos-15 | failure | 16:05 | auto-rerun; macOS cancelled; попытки исчерпаны |
| 10 | 49321342315 | 2 | macos-15 | failure | 15:50–16:05 | macOS cancelled 15m01 |
| 11 | 49321342315 | 3 | macos-15 | failure | 16:00–16:20 | macOS cancelled; попытки исчерпаны; после — auto-rerun skipped (кап) |

**Сводка:** 11 попыток, 0 выполненных macOS-сборок (все отказы — инфраструктура GitHub, 0 шагов),
Linux-джобы зелёные в каждом ране. Худшие потери: macos-26 ×5, macos-15 ×6.

| Правило лимита | Значение |
|---|---|
| auto-rerun на ран | ≤3 попыток (run_attempt < 3) |
| scheduled-retry | 2 окна/сутки (03:23, 11:23 UTC), ≤3 диспатча/сутки, только «lost-runner» отказы |
| ежедневный cron CI | 1/сутки (04:17 UTC) |
| смена пула (эксперимент) | ≤2 подряд (intel → xcode-27), затем стоп до лучшего окна |

## Следующие запуски (заполнять по факту)

| # | Ран (id) | Попытка | Пул | Итог | Время (UTC) | Причина / заметки |
|---|---|---|---|---|---|---|
| 12 | 49344593023 | 1 (Intel) | macos-15-intel | failure | 17:12–17:27 | первый Intel-эксперимент; Linux ✓56s (75/75); macOS 15m1s, 0 шагов — не получен раннер |
| 13 | 49343860170 | schedule | — | failure (скрипт) | 17:08 | scheduled-retry упал: `Unknown JSON field: runAttempt` → заменено на `attempt`; CI не диспатчен |
| 14 | 49348243521 | 1 (xcode-27) | xcode-27 | failure | 17:29–17:44 | последний эксперимент; Linux ✓1m6s; macOS 15m1s, 0 шагов — не получен раннер |
| 15 | 49352049753 | 1 | xcode-27 | failure | 17:47–18:02 | docs-коммит (окна/лимиты); Linux ✓; macOS потерян |
| 16 | 49352049753 | 2 | xcode-27 | failure | 18:17–18:32 | auto-rerun; macOS 15m без раннера |
| 17 | 49360449178 | 1 (код Этапа 3) | xcode-27 | failure | 18:32–18:47 | **Linux ✓54s: 133 теста (75+58) зелёные в CI**; macOS 15m1s, 0 шагов |
| — | 49352049753 | 3 | xcode-27 | в очереди (наблюдать) | с 18:47 | последняя попытка рана (кап auto-rerun) |
| — | 49348243521 | 2–3 | xcode-27 | cancelled | ~18:02–18:17 | auto-rerun-цепочка остановлена вручную (стоп-окно) |

**СТАП-ОКНО (17:44 UTC):** все три авторизованных пула испытаны и потеряны
(macos-15 ×6, macos-15-intel ×1, xcode-27 ×1; плюс macos-26 ×5 в начале).
Новых экспериментов с пулами НЕ будет. Дальше работает только ограниченная
механика: auto-rerun ≤3/ран → окна scheduled-retry 03:23 и 11:23 UTC
(≤3 диспатча/сутки) → ежедневный cron 04:17.

**Наблюдения 18:00–18:47:** macOS-пул по-прежнему пуст (все попытки —
15m00-05s, 0 шагов); Linux-джоб стабильно зелёный; худшие потери
не изменились. Всего попыток macOS: **17** (0 сборок).
- 49369640857 | push 7849be6 (Этап 3) | Linux ✓54s/160; macOS job потерян (runner), run → failure
- 49370713447 | workflow_run (auto-rerun для 49360449178=ef31b71) | rerun-failed-jobs: LOST=2 REAL=0 → перезапуск потерянных джоб; статус success (шаг), джобы: Linux ✓, macOS queued (19:27Z+)
- 49372272897 | push 9b34171 (Этап 4) | отменён в 19:27:42Z (причина не установлена — в логах GitHub нет; вмешательство автоматизации отрицается, concurrency только для PR); перезапуск откладывается до разрешения очереди macOS
- 49372824993 | workflow_run для 9b34171 | skipped (фильтр conclusion=failure, а ран отменён)
- 49373801835 | workflow_run auto-rerun для 9b34171 | in_progress (sleep 600 → LOST-эвристика по отменённому рану; jobs отсутствуют → ожидаем «ручной разбор», вмешательства не будет)
- 49374736506 | push c6b8bec (Этап 5) | pending — macOS в общей очереди (стакание не планируем: обрабатываются последовательно)
- 49374736506 | push c6b8bec (Этап 5) | отменён 19:38:28 (0 джоб) — при входе de7f43d в группу concurrency
- 49375008911 | push de7f43d (доки) | отменён 19:42:44 (0 джоб) — через 5 с после rerun-failed-jobs(49369640857): подтверждена закономерность «вход нового/перезапущенного рана в группу ci-refs/heads/main отменяет стоящий в очереди»
- ДИАГНОЗ: cancel-in-progress с выражением ${{ github.event_name == 'pull_request' }} вёл себя как true для push. ФИКС: 0094048 — литеральный false.
- 49376619860 | push 0094048 (фикс CI) | Linux ✓ success (218 тестов), macOS queued с 19:47:33Z; старый macOS-джоб ef31b71 при входе нового рана отменён (слот освобождён)
- 49376619860 (0094048) | итог: Linux ✓ (218 тестов), macOS cancelled в 20:02:33Z — раннер не получен за 15 мин (дефицит мощностей); sign skipped
- 49377838990 (79d98a2) | после завершения первого — должен стартовать по очереди (проверка фикса literal false)

## Состояние по интеграции UI (14 декабря, после 20:48 UTC)
- 49386388795 (e9c3cbd): отменён вручную как устаревший после push ac8e822; macOS-сборка не выполнялась.
- 49389170569 (ac8e822): Linux job success; macOS job queued при последнем наблюдении. Финальный результат неизвестен; сборка iOS не подтверждена.
- Исправлены установка DEVELOPER_DIR и аргумент -resultBundlePath в workflow. Данные правки и последующие UI-правки не входят в ран ac8e822.
- Новые эксперименты с пулами не проводятся. Автоматические повторы ограничены существующими правилами. Коммит отчёта пропускает push-CI, чтобы не создавать второй macOS-джоб одновременно.
- 49467403395 (7a7056d), workflow_dispatch: macOS-раннер получен, Xcode 27.1 выполнил сборку симулятора; BUILD FAILED: SettingsStore let/mutating setter, отсутствующий import VisionCore в TextToSpeechController, неверное присваивание ConversationRepository. Linux job success. Журнал сохранён артефактом build-and-test-results. Ошибки исправлены в следующем коммите; необходим повтор настоящей iOS-сборки.
- 49473562025 (fcdb7a4), push: macOS-раннер получен, Xcode 27.1; первые ошибки исправлены, затем компилятор обнаружил отсутствующие Character.isCyrillic/isLatin и несовпадающие Color/LinearGradient в VoiceView. BUILD FAILED; Linux tests + SSE smoke success. Исправлено в следующем коммите, iOS-проверка необходима повторно.
- 49473830214 (37b5ab8), push: Xcode 27.1 **BUILD SUCCEEDED** для приложения и frameworks на iOS Simulator; затем TEST FAILED при компиляции VisionCoreTests: XCTest overrides setUpWithError/tearDownWithError без throws. Linux tests + SSE smoke success; подпись пропущена. Исправление тестов — следующий коммит; общая iOS-задача не пройдена.
- 49474114008 (86195cd), push: Xcode 27.1 BUILD SUCCEEDED для iOS Simulator; тестовый target также скомпилирован, но TEST FAILED до запуска тестов: xctest раннер аварийно завершился до подключения; лог указывает на отсутствующий superclass в Vision.framework runtime iOS 27.2. Подпись пропущена. Linux tests + SSE smoke success. Причина сбоя runtime окончательно не установлена; не считать тесты пройденными.
- 49474864656 (86195cd), schedule: в работе при последнем наблюдении. Новые ручные повторы не запускались.
- 49474864656 (86195cd), schedule: Linux success; Xcode simulator BUILD SUCCEEDED, но xctest завершился до соединения (iOS 27.2 simulator, Xcode 27.1), TEST FAILED; подпись skipped. Выбор симулятора по имени неоднозначен; теперь выбирается UDID доступного устройства с runtime не новее SDK, с тестами. Добавлена отдельная неподписанная сборка generic iOS для проверки компиляции под iPhone; результат ещё неизвестен.
- 49524501867 (f61ad0c), push: Linux success (включая тесты выбора симулятора), macOS queued при последнем наблюдении; итог сборки generic iOS и тестов неизвестен. Коммит 2f5f355 добавляет кнопку проверки через очередь и исправляет гонки очереди; локальные 218 тестов пройдены, Xcode после этих изменений не запускался. Повторы вручную не запускались.
- 49524501867 (f61ad0c), attempt 2: macOS job queued, Linux success при наблюдении; не подтверждает generic iPhone build. Защита очереди: повреждённый файл больше не перезаписывается при submit, неудачное сохранение возвращает ошибку; добавлены два теста. Повтор Xcode после последующих правок необходим.
- 49544175308 (feff77e), workflow_dispatch: Linux success; macOS cancelled после 15 минут ожидания, 0 шагов; подпись skipped. Новая версия содержит начальный импорт и ограниченный рендер видео для iOS; проверены синтаксис UI и 223 теста Swift на Linux, но AVFoundation и iOS-сборка этой версии не проверены.

## Развёртывание PWA после аудита и модернизации
- `49763846302` | workflow_dispatch PWA Pages | commit `8e48482` | success: синтаксис веб-кода, GitHub Pages deployment; опубликованные сценарии model-routing и json-checks после развёртывания прошли с мок-провайдером в Chromium. Это не iOS-сборка и не тест реальной модели. Автоматические повторы macOS не запускались.

## Безопасные пробы Docker на отдельном Linux CI
- `49777235501` | workflow_dispatch `sandbox-probes.yml` | `6b31df5` | success: 6 фиксированных доверенных проб Docker (filesystem/secret, network, tmpfs, CPU/PID configuration, memory, timeout); `test_missing_runtime` skipped, так как Docker на runner установлен. Это временный CI runner, не постоянный backend и не доказательство безопасности недоверенного кода. macOS-пулы не запускались.
- `49778168772` | workflow_dispatch `sandbox-probes.yml` | `ea6431a` | success: семь доверенных Docker-проб, включая фактический предел числа процессов; проверка отсутствующего Docker skipped, т.к. Docker доступен. Это не тест безопасности production-хоста.
- `49778172447` | workflow_dispatch `pwa-pages.yml` | `ea6431a` | failure: upload успешно завершён, но deploy-pages через 0,4 с не видел `github-pages`; после завершения артефакт присутствует в API. Вероятна задержка доступности метаданных. Добавлена ограниченная пауза 10 секунд перед deploy; повтор будет один, без затрагивания macOS CI.
- `49778334134` | workflow_dispatch `pwa-pages.yml` | `512ef26` | success: артефакт найден после ограниченной паузы и Pages опубликован; backend-client и chat-fallback проверены на опубликованном сайте с тестовым API. Это не проверка реального iPhone или внешнего backend.

## Настоящие модели на backend (14 декабря, вечер)
- `49788361709` | push CI | `8e95d37` | failure итогово: Linux «Ядро: swift test (Linux)» success; macOS «Сборка и тесты» cancelled в очереди без шагов (известный дефицит macOS-мощностей), «Подпись» skipped. Новые пулы не пробуются, ручные повторы не запускались.
- `49790973425` | auto-rerun lost runners | `8e95d37` | in_progress при наблюдении (встроенный sleep 600, лимит ≤3 на ран); `49791312751` scheduled-retry completed success в рамках лимита диспатчей. Ручной rerun сверх лимитов не выполнялся.
- Deploy PWA для `8e95d37` не запускался: web/** не менялся. Локально перед push: 25 Python-тестов (tests-backend + tests-sandbox) PASS, 1 SKIP (Docker отсутствует ожидаемо); цикл agent_run проверен настоящей моделью (docs/agent-loop-report.md).

## AppStudio и ограниченный исполнитель (14 декабря, ночь)
- `49799067870` | push CI | `f700500` | Linux «Ядро: swift test (Linux)» completed success (Swift + scripts/sse-smoke); macOS «Сборка и тесты» queued при наблюдении (известная задержка мощностей, авто-повторы включены, ручные не запускались). Локально перед push: 40 Python-тестов PASS + 1 SKIP; настоящий E2E моделью (создание→тесты→починка→запуск→roundtrip) в docs/studio-e2e-report.md.

## Релизный этап M4–M8 (14 декабря, ночь)
- `49820048855` | Deploy PWA | `3dd0189` | success: PWA с панелью креаторов опубликована; живой https://loorgkt.github.io/vision-ai/ проверен извне (панель и настройки backend присутствуют).
- `49820048658` | push CI | `3dd0189` | Linux «Ядро: swift test (Linux)» completed success; macOS «Сборка и тесты» queued при наблюдении (известный дефицит мощностей, ручные повторы не запускались).
- Локально перед push: 56 Python-тестов PASS + 1 SKIP, 16/16 браузерных Playwright PASS (включая creators UI), Swift Linux 223/223 PASS. Живой E2E с настоящей моделью (creators UI → HTTPS → backend → модель → «✓ unittest») — Scripts/m6_live_e2e.py. Итоговый аудит: docs/release-audit.md.
