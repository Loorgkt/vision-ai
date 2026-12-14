# 03 — Загрузка VISION AI на GitHub с iPhone (пошагово)

**Цель:** положить проект в репозиторий GitHub и запустить CI-сборку **без компьютера, без токенов и паролей** — только ваша сессия в Safari на iPhone.

**Способ:** веб-интерфейс GitHub (сессия браузера = авторизация; мне пароли и токены НЕ нужны и не передаются).

---

## Шаг 0. Подготовка архива (5 минут)

1. Скачайте `vision-ai-stage1.zip` из Workspace Arena.
2. Откройте приложение **«Файлы»** → «Загрузки» → нажмите на `vision-ai-stage1.zip` — iOS распакует его в папку **`vision-ai`**.
3. Внутри папка `vision-ai` — это и есть весь проект (**40 файлов**: 33 исходных + 7 инструментальных и документальных: `Package.swift`, `Sources/CSQLite/module.modulemap`, `Scripts/…` — сборка и тесты ядра, плюс инструкции в `docs/`).

> Важно: папки и файлы с точкой в начале (`.github`, `.gitignore`) в «Файлах» не видно — это нормально: их содержимое вы вставите в веб-редактор GitHub из обычных файлов `docs/github-copy-ci-workflow.txt` и `docs/github-copy-gitignore.txt` (шаг 3).

## Шаг 1. Аккаунт и репозиторий (5 минут)

1. В Safari откройте **github.com** → зарегистрируйте бесплатный аккаунт (если его ещё нет; потребуется почта и подтверждение).
2. Откройте **github.com/new** и заполните:
   - **Repository name:** `vision-ai`
   - **Public** ← обязательно (иначе бесплатные минуты CI будут ограничены ~25 сборками в месяц)
   - НИЧЕГО не отмечайте: без README, без .gitignore, без лицензии (репозиторий должен быть пустым)
   - В «Advanced» убедитесь, что **Default branch: main**
   - **Create repository**
3. Если откроется экран с кнопкой «creating a new file» / «uploading a file» — вы в нужном месте (пустой репозиторий).

## Шаг 2. Два «скрытых» файла через веб-редактор (5 минут)

Их нельзя выбрать в «Файлах» (iOS прячет файлы с точкой), поэтому вставляем текстом.

### 2a. Файл `.gitignore`
1. В «Файлах» откройте `vision-ai/docs/github-copy-gitignore.txt` (быстрый просмотр) → **Выделить всё → Копировать**.
2. В Safari: репозиторий → кнопка **Add file ▾ → Create new file**.
3. В поле имени файла введите точно: `.gitignore` (с точкой в начале).
4. Вставьте скопированное содержимое внизу → зелёная кнопка **Commit changes**.

### 2b. Файл `.github/workflows/ci.yml` — это и есть CI
1. «Файлы» → `vision-ai/docs/github-copy-ci-workflow.txt` → **Выделить всё → Копировать** (файл большой, копируйте целиком).
2. GitHub: **Add file ▾ → Create new file**.
3. В поле имени введите с косой чертой (она создаёт папки): `.github/workflows/ci.yml`
4. Вставьте содержимое → **Commit changes**.

> После этого во вкладке **Actions** репозитория появится.workflow «CI».

## Шаг 3. Загрузка файлов по папкам (15–20 минут)

Скрытые файлы `.gitignore` и `.github/workflows/ci.yml` уже были добавлены на шаге 2 — в эту таблицу они не входят.

Для каждой строки таблицы: в Safari откройте нужную папку в репозитории (нажимайте по названиям папок) → **Add file ▾ → Upload files** → в открывшемся выборе файлов «Файлы» → перейдите в `vision-ai/…` → выделите файлы ЭТОЙ папки → **Continue / Добавить** → зелёная **Commit changes**.

| № | Папка в репозитории | Файлы для загрузки (в `vision-ai/…`) |
|---|---|---|
| 1 | `корень репозитория` | `Package.swift`, `README.md`, `project.yml` |
| 2 | `Scripts` | `sse_mock_server.py` |
| 3 | `Scripts/StreamSmoke` | `main.swift` |
| 4 | `Sources/App` | `DesignSystem.swift`, `RootView.swift`, `VisionAIApp.swift` |
| 5 | `Sources/App/Chat` | `ChatView.swift`, `ChatViewModel.swift`, `MessageBubbleView.swift` |
| 6 | `Sources/App/Settings` | `SettingsView.swift` |
| 7 | `Sources/CSQLite` | `module.modulemap` |
| 8 | `Sources/VisionCore` | `ChatDriver.swift`, `ConversationRepository.swift`, `KeychainStore.swift`, `ModelRouter.swift`, `Models.swift`, `OnDeviceDriver.swift`, `OpenAICompatibleDriver.swift`, `ProviderCatalog.swift`, `RoadmapStage.swift`, `SQLiteDB.swift`, `SSEParser.swift`, `SettingsStore.swift`, `VisionError.swift` |
| 9 | `Tests/VisionCoreTests` | `ConversationRepositoryTests.swift`, `ErrorMappingTests.swift`, `ModelRouterTests.swift`, `ProviderCatalogTests.swift`, `SSEParserTests.swift` |
| 10 | `docs` | `01-feasibility-architecture.md`, `02-build-and-install.md`, `03-upload-to-github-from-iphone.md`, `github-copy-ci-workflow.txt`, `github-copy-gitignore.txt`, `testing-checklist.md` |
| 11 | `scripts` | `ios_destination.sh` |

Примечания:
- Загружать нужно ровно те файлы, что указаны в строке (веб-интерфейс кладёт их в текущую папку).
- Имя коммита можно оставить предложенным.
- Порядок строк не важен; `.gitignore` и `ci.yml` (шаг 2) удобно сделать первыми.

## Шаг 4. Запуск CI и просмотр результата

### Автозапуск
Каждая загрузка/коммит в ветку `main` запускает CI автоматически. Самый быстрый способ дождаться полного результата после всех загрузок:

1. Вкладка **Actions** (вверху страницы репозитория) → слева выберите **CI** → справа **Run workflow** → ветка `main` → зелёная кнопка **Run workflow**.

### Что вы увидите (3 job'а)
| Job | Что делает | Ожидание |
|---|---|---|
| **Ядро: swift test (Linux)** | 47 юнит-тестов + интеграционный SSE-smoke | ~2–4 мин, зелёный |
| **Сборка и тесты** | XcodeGen → сборка приложения → тесты на iPhone-симуляторе | ~8–15 мин (первый раз дольше), зелёный |
| **Подпись и публикация** | Печатает «Секреты не настроены — этап публикации пропущен» | зелёный — это нормально (подпись настраивается позже, Часть B док. 02) |

- ⏳ жёлтый — выполняется · ✅ зелёный — успех · ❌ красный — ошибка.
- Тап по job → лог прокручивается снизу; ошибки помечены красным `error:`.

### Если сборка красная — как прислать мне лог
1. Тап на красный job → пролистайте до первого блока `error:` (или вниз).
2. Либо: страница job → раздел **Artifacts** → `build-and-test-results` → скачать `xcodebuild.log` (Safari положит его в «Файлы → Загрузки»).
3. Пришлите файл `xcodebuild.log` в чат Arena (прикрепить) **или** вставьте текстом первый кусок ошибок (~50 строк). Я исправлю и подготовлю обновлённый архив.

## Шаг 5. Цикл исправления (если будут ошибки)

1. Вы присылаете лог → я правлю код → генерирую `vision-ai-stage1.zip` заново.
2. Вы распаковываете новый архив и обновляете **только изменённые файлы**: на GitHub откройте файл → **⋯ → Delete**, затем Add file → Upload files заново (загрузка файла с тем же именем просто заменяет его). Список изменённых файлов я всегда указываю явно.
3. CI запустится сам → повторяем, пока не станет зелёным.

## Шаг 6. После зелёного CI

1. Убедитесь, что в логах «Сборка и тесты» — `Test Suite 'All tests' passed`.
2. Дальше — **Часть B документа `docs/02-build-and-install.md`**: установка на iPhone 17 Pro Max (UDID → подпись → ссылка установки) и прогон чек-листа `docs/testing-checklist.md` на устройстве.

---

## Частые вопросы

**Это безопасно?** Да: вы авторизуетесь только на github.com в своём браузере. Пароли и токены мне не передаются (и не нужны).

**Кнопки нет / интерфейс мелкий?** В Safari: «Действия → Запросить десктопную версию сайта» — интерфейс GitHub станет как на компьютере.

**Репозиторий вышел приватным?** Settings → General → Change visibility → Public (иначе лимит ~200 macOS-минут/мес).

**Actions не запускается?** Settings → Actions → General → Actions permissions → **Allow all actions** → Save.

**Можно быстрее?** При появлении доступа к любому компьютеру (даже чужому, без установки ПО) — распаковать архив и перетащить все папки в веб-интерфейс GitHub за 2 минуты. Либо приложение Working Copy из App Store (бесплатное чтение/коммит, но Push там открывается разовой покупкой в приложении) — поэтому веб-загрузка выше остаётся полностью бесплатным путём.

**Сколько по времени?** Первая загрузка — 25–35 минут (13 операций). Обновления после моих исправлений — 1–3 файла, 2–3 минуты.
