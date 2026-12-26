# INVENTORY (generated, read-only)

## 1. Overview
commit: 16833df2e507bb8113cec509754cb8733839c239

log:
16833df Add inventory generation workflow
4413edf docs: SMART REPAIR ENGINE FIX final report (honest, 7 questions)
cfd4d8b fix(agent_workflow): wall-clock budget expiry must be a TRANSIENT error
43aec1c fix(agent_workflow): wall-clock budget on gateway.complete (the real hang path)
a7e6f2b fix(planning): invented verify tool names must not crash the run
ce618bb fix(agent_workflow): wall-clock budget per model call (slow-dribbling hangs)
75d9dfb fix(planning): flatten bare-string deps/files/verify in the board (model sloppiness must not crash the run)
27d4ed1 feat(smart-repair): bounded new-file creation, project-wide context, real failure evidence, output hardening
c026925 fix(contract,project_context): guards against slashless route rules and verb calls on non-paths
b77e72f Autonomous Development Engine upgrade: project context, contract validation, smart repair, multi-agent prompts, real launch validation
5b8026f docs: capability benchmark — 5 live projects verified in practice, Animation Studio audit, readiness table
679ece0 fix(verify): recognize tests.py as a test module — blind repair waves fixed
a471d0a docs: full technical audit report — findings P1-P7, fixes, tests, live acceptance
76d6b0e fix(audit): full technical audit — batch-progress checkpoints, durable files, dependency install, honest checkpoint errors, event details
18429c4 docs: PHASE 2 manifest<->verify audit — implementation results, regression tests, live run cb1e63cb
91a96be fix(planning): manifest<->verify consistency — verify specs must reference the task's own manifest (PHASE 2)
4c58a51 docs: design-stage recovery report — live run 1ccde8a8 results, honest model limitations
4e9e19c fix(planning): reject directory-like file paths in task manifests + design-stage recovery report
7e918d9 fix(autonomous): design-stage timeout recovery — transient markers, bounded retry, checkpointed design/review, REVISE_LIMIT
bb3ca54 docs: 429 recovery fix report — root causes 6c99029d, live runs A/B/C evidence
9092067 fix repair scope and import guidance: repairs may fix any project file; flat layouts import directly
de74d81 fix root cause of failing task tests: models copied the prompt's import example verbatim
abe49a5 fix autonomous recovery: second 429 after resume no longer kills the job (6c99029d)
9a9804f docs: autonomous recovery system report (gap analysis, changes, tests, live evidence)
18eb9da autonomous recovery system: launch gate, component checks, bounded repair with history, quality gates, failure categories
e838aa3 docs: defect-fixes report — live evidence and follow-up fixes
6d6b3f9 fix(planning): file: verify checks presence — a legitimately empty file (e.g. __init__.py) is produced, not failed
0ab22f8 fix(planning): require a non-empty files manifest per task in the architect contract
d7804da fix(spec): honest job outcomes, 429/524 retries, truthful verdict, test statuses, planner validation, resume checkpoints
b5e88ed docs: correct commit id

remote branches:
  origin/main

top level:
.github
.gitignore
Dockerfile
Package.swift
README.md
Scripts
Sources
Tests
backend
docs
project.yml
railway.toml
sandbox
scripts
tests-backend
tests-sandbox
web-tests
web

## 2. Categories (files, lines, bytes)
ci               7      710      35054
config           8      638      16136
deploy           1       44       2057
docs            68     6156     675532
other            7       76      11650
python         114    22444    1071305
swift/apple     84    15890     646125
tests            1       27       1301
web             14     1552     166719

## 3. Expected server-side files
MISSING vision/config.py
MISSING vision/db.py
MISSING vision/llm.py
MISSING vision/safefs.py
MISSING vision/sandbox.py
MISSING vision/checkpoints.py
MISSING vision/engine.py
MISSING vision/worker.py
MISSING vision/api.py
MISSING vision/graph.py
MISSING vision/review.py
MISSING vision/lock.py
MISSING vision/pm.py
MISSING vision/notify.py
MISSING vision/icons.py
MISSING vision/multimodel.py
MISSING vision/modelhub.py
MISSING vision/auth.py
MISSING vision/secrets_store.py
MISSING vision/diag.py
MISSING vision/app.py
MISSING vision/server.py
MISSING vision/updater.py
MISSING vision/worker_main.py
MISSING vision/static/index.html
MISSING vision/static/sw.js
MISSING requirements.txt
MISSING providers.json
PRESENT Dockerfile
MISSING docker-compose.yml
MISSING tests/helpers.py
MISSING tests/test_core.py
MISSING tests/test_engine.py
MISSING tests/test_api.py
MISSING tests/test_stage2.py
MISSING tests/test_docker.py
MISSING tests/test_multimodel.py
MISSING tests/test_gateway.py
MISSING tests/test_modelhub.py
MISSING tests/test_updater.py
MISSING deploy/updater.sh
MISSING PROGRESS.md

## 4. README (first 45 lines)
# VISION AI — персональный автономный ИИ-помощник и программист для iPhone

**Статус: Этапы 1–5 реализованы (каркас, чат, модели, память, голос; AI Developer Engine; креаторы Video/Roblox/Image/App; единая платформа с очередью задач и аудитом).** Открыты: Etап 2 по директиве (сборка на устройстве — после зелёного macOS CI), UI-слой креаторов, финальная сборка.

## Что это

VISION AI — нативное iOS-приложение (SwiftUI), которое общается с пользователем, работает с памятью и (на последующих этапах) самостоятельно проектирует, пишет, тестирует и чинит программы. Подробная архитектура и анализ реализуемости: [`docs/01-feasibility-architecture.md`](docs/01-feasibility-architecture.md).

## Что работает сейчас

- **Чат** с потоковыми ответами и историей, переживающей перезапуск (SQLite).
- **Локальная модель Apple** (Foundation Models, iOS 26+) — бесплатно, офлайн, приватно.
- **Бесплатные облачные модели** — Groq, OpenRouter, Gemini, Mistral + свой OpenAI-совместимый сервер; ключи в Keychain.
- **Переключатель моделей** в шапке чата и в Настройках, честные статусы и ошибки (лимиты, ключи, доступность).
- **Проверка подключения** к любой модели одним нажатием (реальный пробный запрос).
- **Долговровременная память**: устойчивые факты о пользователе извлекает выбранная модель (раз в 3 сообщения), хранятся в SQLite с полнотекстовым поиском (FTS5) и добавляются в контекст ответов; экран «Память» — просмотр, поиск, ручное добавление, архив.
- **Голос**: голосовой ввод в чате и на экране «Голос» (SFSpeechRecognizer), озвучка ответов с настройкой скорости (AVSpeechSynthesizer), честные состояния разрешений.
- **Шесть разделов** из ТЗ: готовые — Чат, Память, Голос, Настройки; «Разработка» и «Проекты» — честные экраны этапов без фиктивных функций.
- **Юнит-тесты** ядра: **75** — SSE, ошибки, каталог, БД, роутер, память (CRUD/FTS/извлечение), проверка подключения.

## Структура

```
vision-ai/
├── project.yml                  # XcodeGen: проект генерируется из этого файла
├── Package.swift                # SPM-цели: 5 модулей + 4 тест-таргета
├── .github/workflows/           # CI: сборка+тесты, auto-rerun, scheduled-retry
├── scripts/ios_destination.sh   # выбор симулятора в CI
├── Sources/
│   ├── VisionCore/              # ядро: драйверы моделей, роутер, SQLite, ключи, ошибки
│   ├── VisionDevEngine/         # AI Developer Engine: планы, генерация, проверки, процессы
│   ├── VisionCreators/          # Video / Roblox / Image / App-креаторы
│   ├── VisionPlatform/          # фасад: очередь задач, события, аудит безопасности
│   └── App/                     # SwiftUI: чат, настройки, навигация, тема
├── Tests/                       # 218 юнит-тестов (4 таргета)
└── docs/
    ├── stage3-architecture.md   # стенд Этапа 3
    ├── stage5-architecture.md   # стенд Этапа 5 (модули, навигация UI)
    ├── stage3/4/5-report.md     # отчёты этапов (5 секций)
    ├── testing-checklist.md     # чек-лист приёмки
    └── ci-run-log.md            # журнал CI-ранов
```

## Быстрый старт

## 5. Component detection (match counts)
multi-model router / fallback: web/app.js(14), backend/planning.py(5), web-tests/model-routing.py(4), Tests/VisionCoreTests/ModelRouterTests.swift(3), Sources/App/VisionAIApp.swift(3), web-tests/chat-fallback.py(2), tests-backend/test_planning.py(2)
LLM HTTP client: tests-backend/test_backend_chat.py(9), backend/vision_backend.py(6), Sources/VisionCore/ProviderCatalog.swift(6), Sources/VisionCore/OpenAICompatibleDriver.swift(5), Scripts/sse_mock_server.py(3), backend/creators.py(2), Sources/VisionCreators/Image/ImageCreator.swift(2)
Planner: Scripts/r4_memory_live.py(14), backend/autonomous.py(4), web/sw.js(1), web/index.html(1), tests-backend/test_worker_integration.py(1), tests-backend/test_requirement_splitter.py(1), Sources/VisionCore/RoadmapStage.swift(1)
Developer/Engine: Tests/VisionDevEngineTests/DevEngineTests.swift(1), Sources/VisionDevEngine/DevEngine.swift(1)
Reviewer: tests-backend/test_worker_integration.py(40), backend/agent_workflow.py(9), tests-backend/test_autonomous.py(6), tests-backend/test_requirement_splitter.py(3), tests-backend/test_agent_workflow.py(3), backend/multi_agent.py(3), backend/intelligence.py(3)
Memory: backend/autonomous.py(34), web/app.js(10), Sources/App/VisionAIApp.swift(7), Sources/App/Chat/ChatViewModel.swift(6), Sources/App/Memory/MemoryView.swift(5), Scripts/l3_validation_extra.py(5), sandbox/probe_engine.py(4)
Smart repair / debugger: backend/planning.py(56), tests-backend/test_smart_repair.py(40), backend/app_studio.py(33), tests-backend/test_worker_integration.py(28), backend/creators.py(24), backend/agent_workflow.py(23), tests-backend/test_app_studio.py(16)
Sandbox / process run: sandbox/probe_engine.py(20), Sources/VisionDevEngine/ProcessExecutionBackend.swift(17), backend/quality.py(15), sandbox/restricted_executor.py(12), tests-backend/test_backend.py(9), tests-backend/test_pwa_transport.py(8), backend/security_preflight.py(8)
Job queue / worker: tests-backend/test_background_jobs.py(16), tests-backend/test_worker_integration.py(15), tests-backend/test_agent_backend.py(9), tests-backend/test_backend.py(8), backend/planning.py(8), backend/agent_workflow.py(8), backend/vision_backend.py(7)
Project graph: backend/tools_registry.py(4), backend/agent_workflow.py(3), tests-backend/test_tools.py(2), tests-backend/test_agent_workflow.py(2), backend/planning.py(2), tests-backend/test_ai_systems.py(1), backend/quality.py(1)
Checkpoints: backend/autonomous.py(35), backend/planning.py(31), tests-backend/test_worker_integration.py(23), backend/project_memory.py(18), backend/agent_workflow.py(12), backend/vision_backend.py(8), tests-backend/test_requirement_splitter.py(7)
FastAPI server: backend/project_context.py(2), Sources/VisionCore/OpenAICompatibleDriver.swift(1)
SwiftUI: Sources/App/Voice/VoiceView.swift(1), Sources/App/VisionAIApp.swift(1), Sources/App/Settings/SettingsView.swift(1), Sources/App/RootView.swift(1), Sources/App/Memory/MemoryView.swift(1), Sources/App/Development/DevHubView.swift(1), Sources/App/DesignSystem.swift(1)
Providers config: none

## 6. Dependencies / configs
--- Dockerfile
FROM python:3.13-slim

# Free media toolchain (R3): Pillow for raster images and animated GIF,
# ffmpeg for MP4 assembly/verification. Both are free open-source components.
RUN pip install --no-cache-dir pillow==13.0.0 && \
    apt-get update && apt-get install -y --no-install-recommends ffmpeg && \
    rm -rf /var/lib/apt/lists/*

# Playwright headless Chromium for the safe web_control module (module 6).
# The engine itself imports playwright lazily and reports an honest refusal
# when the browser cannot run in the current deployment.
RUN pip install --no-cache-dir playwright==1.63.0 && \
    playwright install --with-deps chromium-headless-shell

# Web Push for the Background Job Engine completion notifications (free,
# open-source). The notification module degrades to in-app records when these
# are absent; nothing secret reaches the frontend.
RUN pip install --no-cache-dir 'pywebpush>=1.14' 'py-vapid>=1.9'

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
# VISION_BACKEND_TOKEN

## 7. Signatures
--- Scripts/benchmark_l3.py (255 lines)
def call(path, payload=None, method='GET'):
def run_cycle(project):
def score(project, rec):
def has(pattern):
def main():
--- Scripts/browser_smoke.py (63 lines)
def smoke_game(html_path, timeout_ms=8000):
def smoke_site(dir_path, timeout_ms=8000):
--- Scripts/l3_validation.py (226 lines)
def call(path, payload=None, method='GET'):
def wait_job(job_id, patience=1800):
def submit(kind, payload):
def save_artifacts(tag, files):
def quality_rubrics(result):
def record(name, ok, detail, extra=None):
def main():
--- Scripts/l3_validation_extra.py (120 lines)
def call(path, payload=None, method='GET'):
def wait_job(job_id, patience=2100):
def run(payload, need_files=False, tries=3):
def record(name, ok, detail, extra=None):
--- Scripts/live_battery.py (198 lines)
def record(name, ok, detail=''):
def raw_request(method, path, body=None, timeout=60, stream=False, headers=None):
def _open(req, timeout):
def request(method, path, body=None, timeout=60):
def wait_job(job_id, budget=660):
def main():
--- Scripts/m6_live_e2e.py (133 lines)
def main():
class PWA(SimpleHTTPRequestHandler):
def __init__(self, *args, **kwargs):
def log_message(self, *args):
class Gateway(BaseHTTPRequestHandler):
def log_message(self, *args):
def cors(self):
def do_OPTIONS(self):
def forward(self):
--- Scripts/pwa_live_check.py (109 lines)
def record(name, ok, detail=''):
def main():
--- Scripts/q1_quality_live.py (120 lines)
def request(method, path, body=None):
def wait_job(job_id):
def record(name, ok, note=''):
--- Scripts/q2_understand_live.py (151 lines)
def record(name, ok, note=''):
def req(method, path, body=None):
def wait_job(job_id, budget=360):
def load_dir(src):
--- Scripts/q3_planning_live.py (116 lines)
def record(name, ok, note=''):
def req(method, path, body=None):
def wait_job(job_id, budget=3600):
--- Scripts/q4_knowledge_live.py (96 lines)
def record(name, ok, detail=''):
def call(path, payload=None, method='GET'):
def call_tool(tool, payload):
--- Scripts/q5_build_live.py (111 lines)
def record(name, ok, detail=''):
def call(path, payload=None, method='GET'):
def build(kind, files, name='live-app'):
--- Scripts/q6_webcontrol_live.py (86 lines)
def record(name, ok, detail=''):
def call(path, payload=None, method='GET'):
def session(actions, allow=True):
--- Scripts/q7_autonomous_live.py (119 lines)
def record(name, ok, detail=''):
def call(path, payload=None, method='GET'):
--- Scripts/r1_large_live.py (124 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=60):
def wait_job(job_id, budget=2400):
def run_studio(name, kind, goal, min_files, want_repair=False):
def main():
def want(name):
--- Scripts/r2_improve_live.py (117 lines)
def average(numbers):
def add(a, b):
class T(unittest.TestCase):
def test_add(self):
def test_clamp_low(self):
def test_clamp_high(self):
def test_average_empty(self):
def request(method, path, body=None, timeout=60):
def main():
--- Scripts/r3_media_live.py (168 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=120):
def run_job(kind, payload, budget=240):
def un64(text):
def save(name, data):
def main():
--- Scripts/r4_memory_live.py (143 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=60):
def restart_service():
def wait_service(deadline_s=600):
def main():
def finish(pid=None):
--- Scripts/r5_models_live.py (147 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=60):
def chat(model, text, timeout=150):
def wait_job(job_id, timeout_s=900):
def main():
def re_ok(jid):
def finish():
--- Scripts/r6_tools_live.py (122 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=60):
def wait_job(job_id, timeout_s=900):
def main():
def finish():
--- Scripts/r7_creators_live.py (135 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=60):
def wait_job(job_id, timeout_s=1500):
def run_kind(kind):
def main():
--- Scripts/r8_engines_live.py (97 lines)
def record(name, ok, note):
def request(method, path, body=None, timeout=60):
def wait_job(job_id, timeout_s=1500):
def main():
--- Scripts/sse_mock_server.py (56 lines)
class Handler(BaseHTTPRequestHandler):
def log_message(self, fmt, *args):  # тихий режим
def do_POST(self):
--- Sources/App/Chat/ChatView.swift (335 lines)
struct ChatView: View {
private struct ChatScreen: View {
private func errorBanner(_ text: String) -> some View {
--- Sources/App/Chat/ChatViewModel.swift (316 lines)
final class ChatViewModel {
struct DriverOption: Identifiable {
func onAppear() {
private func reloadConversations() {
func send() {
func insertVoiceText(_ text: String) {
func stop() {
private func startStream(conversationID: String) {
private func persistAssistant(
private func maybeExtractMemory(conversationID: String) {
func newConversation() {
func selectConversation(_ conversation: Conversation) {
private func openConversation(id: String) {
func deleteConversation(_ conversation: Conversation) {
--- Sources/App/Chat/MessageBubbleView.swift (55 lines)
struct MessageBubbleView: View {
--- Sources/App/Creators/AssistantAppCreatorView.swift (208 lines)
struct AssistantAppCreatorView: View {
private func runTest() {
private func exportBundle() {
--- Sources/App/Creators/RobloxImageCreatorViews.swift (477 lines)
struct RobloxCreatorView: View {
private func reload() {
struct RobloxProjectDetailView: View {
private func reload() {
private func loadFileContents() throws -> [(path: String, content: String)] {
private func openFile(_ path: String) {
private func validate() {
private func runAIDevelop() {
private func prepareExport() {
struct ImageCreatorView: View {
private func thumbnail(_ name: String) -> some View {
private func reloadLibrary() {
private func generate() {
private func exportLibrary() {
--- Sources/App/Creators/VideoCreatorView.swift (571 lines)
struct CreatorHubView: View {
private func hubRow(icon: String, title: String, subtitle: String) -> some View {
struct VideoCreatorView: View {
private func reload() {
struct VideoProjectDetailView: View {
private func load() {
private func persistTimeline() {
private func importVideo(_ url: URL) {
private func renderVideo() {
private func addClip() {
private func deleteClips(at offsets: IndexSet) {
private func applySubtitles() {
private func runAIPlan() {
private func validateTimeline() {
private func prepareExport() {
private func formatDuration(_ t: TimeInterval) -> String {
--- Sources/App/Creators/VideoFileRenderer.swift (79 lines)
enum VideoFileRenderer {
enum RenderError: LocalizedError {
--- Sources/App/DesignSystem.swift (38 lines)
enum DesignSystem {
--- Sources/App/Development/DevHubView.swift (616 lines)
func exportToTemp(_ data: Data, name: String) -> URL? {
struct DevHubView: View {
enum Mode: String, CaseIterable {
private func reload() {
private func create() {
struct DevProjectDetailView: View {
private func makeExportURL() -> URL? {
private func prepareExport() {
private func reload() {
private func runCheck() {
private func runDevelop() {
private func runPlan() {
private struct FileViewerSheet: View {
struct QueueContentView: View {
private func taskRow(_ task: QueuedTask) -> some View {
private func stateBadge(_ state: QueuedTask.State) -> some View {
private func refresh() {
--- Sources/App/Memory/MemoryView.swift (279 lines)
struct MemoryView: View {
enum Mode: String, CaseIterable {
private func reload() {
private func perform(_ operation: () throws -> Void) {
private struct MemoryFactRow: View {
--- Sources/App/RootView.swift (163 lines)
struct RootView: View {
private struct StartupWarningBanner: View {
struct RoadmapPlaceholderView: View {
--- Sources/App/Settings/SettingsView.swift (477 lines)
struct SettingsView: View {
private func saveCustomServer() {
private func runProbe(
private struct ProbeStatusView: View {
private struct ProviderKeyRow: View {
private func saveKey() {
--- Sources/App/VisionAIApp.swift (91 lines)
final class AppModel {
struct VisionAIApp: App {
--- Sources/App/Voice/SpeechToTextController.swift (198 lines)
final class SpeechToTextController {
enum State: Equatable {
func toggle() {
func start() async {
func stop() {
func clearTranscript() {
private func finishEngine() {
final class SpeechToTextController {
enum State: Equatable {
func toggle() {}
func start() async {}
func stop() {}
func clearTranscript() { transcript = "" }
--- Sources/App/Voice/TextToSpeechController.swift (86 lines)
final class TextToSpeechController: NSObject, AVSpeechSynthesizerDelegate {
func speak(_ text: String) {
func stop() {
func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) {
func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
--- Sources/App/Voice/VoiceView.swift (192 lines)
struct VoiceView: View {
--- Sources/VisionCore/ChatDriver.swift (50 lines)
public protocol ChatDriver: Sendable {
func stream(history: [ChatMessage], systemPrompt: String?) -> AsyncThrowingStream<ChatStreamEvent, Error>
struct WireMessage: Encodable, Sendable {
struct ChatCompletionRequest: Encodable, Sendable {
struct ChatCompletionChunk: Decodable, Sendable {
struct Choice: Decodable, Sendable {
struct Delta: Decodable, Sendable { let content: String? }
struct Message: Decodable, Sendable { let content: String? }
struct Usage: Decodable, Sendable {
struct ChatCompletionResponse: Decodable, Sendable {
struct Choice: Decodable, Sendable {
struct Message: Decodable, Sendable { let content: String? }
--- Sources/VisionCore/ConnectionProbe.swift (40 lines)
public enum ConnectionProbe {
public enum Result: Sendable, Equatable {
--- Sources/VisionCore/ConversationRepository.swift (161 lines)
public enum AppDatabase {
public final class ConversationRepository: @unchecked Sendable {
public func createConversation(title: String = "Новый диалог") throws -> Conversation {
public func conversations() throws -> [Conversation] {
public func conversation(id: String) throws -> Conversation? {
public func renameConversation(id: String, title: String) throws {
public func touchConversation(id: String) throws {
public func deleteConversation(id: String) throws {
public func appendMessage(_ message: ChatMessage) throws {
public func updateMessageContent(id: String, content: String) throws {
public func messages(conversationID: String) throws -> [ChatMessage] {
public func messageCount(conversationID: String) throws -> Int {
--- Sources/VisionCore/KeychainStore.swift (117 lines)
public struct KeychainStore: Sendable {
private func baseQuery(account: String) -> [String: Any] {
public func save(_ value: String, account: String) throws {
public func load(account: String) -> String? {
public func has(account: String) -> Bool {
public func delete(account: String) {
public func save(_ value: String, account: String) throws {
public func load(account: String) -> String? {
public func has(account: String) -> Bool {
public func delete(account: String) {
final class LinuxKeychainBox: @unchecked Sendable {
private func key(service: String, account: String) -> String {
func save(_ value: String, service: String, account: String) {
func load(service: String, account: String) -> String? {
func delete(service: String, account: String) {
--- Sources/VisionCore/MemoryExtractor.swift (130 lines)
public enum MemoryExtractor {
public enum MemoryContext {
func isMeaningful(_ text: String) -> Bool {
--- Sources/VisionCore/MemoryStore.swift (246 lines)
public struct MemoryFact: Codable, Identifiable, Sendable, Equatable {
public enum MemoryCategory: String, CaseIterable, Sendable {
public enum MemoryStoreError: Error, Sendable, Equatable {
public final class MemoryStore: @unchecked Sendable {
public func add(
public func facts(includeArchived: Bool = false) throws -> [MemoryFact] {
public func search(query: String) throws -> [MemoryFact] {
public func fact(id: String) throws -> MemoryFact? {
public func delete(id: String) throws {
public func setArchived(_ archived: Bool, id: String) throws {
public func count(includeArchived: Bool = false) throws -> Int {
public func containsSimilar(_ text: String) throws -> Bool {
public func contextFacts(limit: Int = 20) throws -> [String] {
private func mapFacts(_ rows: [[String: SQLValue]]) throws -> [MemoryFact] {
private func mapFact(_ row: [String: SQLValue]) throws -> MemoryFact {
--- Sources/VisionCore/ModelRouter.swift (125 lines)
public struct ModelRouter: Sendable {
public func availability(driverID: String) -> DriverAvailability {
public func makeDriver(driverID: String) throws -> any ChatDriver {
public func makeSelectedDriver() throws -> any ChatDriver {
public func allAvailability() -> [DriverAvailability] {
--- Sources/VisionCore/Models.swift (98 lines)
public enum ChatRole: String, Codable, Sendable {
public struct ChatMessage: Codable, Identifiable, Sendable, Equatable {
public struct Conversation: Codable, Identifiable, Sendable, Equatable {
public struct ModelDescriptor: Sendable, Equatable {
public struct TokenUsage: Sendable, Equatable, Codable {
public enum ChatStreamEvent: Sendable, Equatable {
--- Sources/VisionCore/OnDeviceDriver.swift (122 lines)
public struct OnDeviceDriver: ChatDriver {
public enum Status: Sendable, Equatable {
public func stream(
--- Sources/VisionCore/OpenAICompatibleDriver.swift (293 lines)
public struct OpenAICompatibleDriver: ChatDriver {
public func stream(
func handle(payload: String) {
--- Sources/VisionCore/ProviderCatalog.swift (105 lines)
public struct ProviderPreset: Sendable, Identifiable, Hashable {
public enum ProviderCatalog {
public struct DriverAvailability: Sendable, Equatable {
--- Sources/VisionCore/RoadmapStage.swift (62 lines)
public enum RoadmapStage: Int, CaseIterable, Sendable {
--- Sources/VisionCore/SQLiteDB.swift (279 lines)
public enum SQLValue: Sendable, Equatable {
public enum SQLiteDBError: Error, Sendable, Equatable {
public final class SQLiteDB: @unchecked Sendable {
private func migrateIfNeeded() throws {
private func userVersion() throws -> Int {
public func execute(_ sql: String, _ params: [SQLValue] = []) throws {
public func query(_ sql: String, _ params: [SQLValue] = []) throws -> [[String: SQLValue]] {
private func bind(_ params: [SQLValue], to statement: OpaquePointer) throws {
private func value(at index: Int32, in statement: OpaquePointer) -> SQLValue {
private func lastError() -> String {
func strings(_ key: String) -> [String] {
func string(_ key: String) -> String? {
func double(_ key: String) -> Double? {
func optionalString(_ key: String) -> String? {
--- Sources/VisionCore/SSEParser.swift (75 lines)
public struct SSEParser: Sendable {
--- Sources/VisionCore/SettingsStore.swift (89 lines)
public struct SettingsStore: @unchecked Sendable {
private enum Keys {
public func modelOverride(for providerID: String) -> String? {
public func setModelOverride(_ model: String?, for providerID: String) {
public func resolvedModel(for preset: ProviderPreset) -> String {
--- Sources/VisionCore/VisionError.swift (96 lines)
public enum VisionError: Error, Sendable, Equatable {
--- Sources/VisionCreators/AppCreator/AssistantAppCreator.swift (187 lines)
public struct AssistantAppSpec: Codable, Equatable, Sendable {
public struct UIHints: Codable, Equatable, Sendable {
public enum AppCreatorError: Error, Equatable, CustomStringConvertible {
public enum AppSpecValidator {
public struct AssistantAppTester: Sendable {
public struct Result: Equatable, Sendable {
public func test(spec: AssistantAppSpec, driver: ChatDriver, probe: String = "Привет! Кто ты?") async throws -
public enum AssistantAppExporter {
public struct Bundle: Codable, Equatable, Sendable {
--- Sources/VisionCreators/CreatorStore.swift (295 lines)
public struct CreatorManifest: Codable, Equatable, Sendable {
public enum CreatorError: Error, Equatable, CustomStringConvertible {
public final class CreatorStore: @unchecked Sendable {
public func createProject(name: String, kind: String) throws -> CreatorManifest {
public func listProjects() throws -> [CreatorManifest] {
public func loadManifest(id: String) throws -> CreatorManifest {
public func deleteProject(id: String) throws {
public func saveFile(projectID: String, path rawPath: String, content: Data) throws {
public func saveFile(projectID: String, path: String, text: String) throws {
public func readFile(projectID: String, path rawPath: String) throws -> Data {
public func readText(projectID: String, path: String) throws -> String {
public func listFiles(projectID: String) throws -> [String] {
public func readJSON<T: Decodable>(projectID: String, path: String, as type: T.Type) throws -> T {
public func saveJSON(projectID: String, path: String, value: some Encodable) throws {
public func exportZip(projectID: String) throws -> Data {
private func normalized(_ raw: String) throws -> String {
private func existingDirUnlocked(_ id: String) throws -> URL {
private func listManifestsUnlocked() throws -> [CreatorManifest] {
private func readManifestUnlocked(id: String, dir: URL) throws -> CreatorManifest {
private func writeManifestUnlocked(_ manifest: CreatorManifest, dir: URL) throws {
private func touchManifestUnlocked(_ id: String, dir: URL) throws {
--- Sources/VisionCreators/Image/ImageCreator.swift (280 lines)
public struct ImageGenRequest: Equatable, Sendable {
public enum Style: String, CaseIterable, Codable, Sendable {
public struct GeneratedImage: Equatable, Sendable {
public enum ImageCreatorError: Error, Equatable, CustomStringConvertible {
public protocol ImageGenerationDriver: Sendable {
func generate(_ request: ImageGenRequest) async throws -> [GeneratedImage]
public struct OpenAICompatibleImageDriver: ImageGenerationDriver {
struct WireRequest: Encodable {
struct Prompt: Encodable { let prompt: String; let n: Int; let size: String }
struct WireResponse: Decodable {
struct Item: Decodable {
struct APIError: Decodable { let error: ErrBody? }
struct ErrBody: Decodable { let message: String? }
func makeURLRequest(_ request: ImageGenRequest) throws -> URLRequest {
public func generate(_ request: ImageGenRequest) async throws -> [GeneratedImage] {
public final class ImageLibrary: @unchecked Sendable {
public func save(_ image: GeneratedImage, projectID: String) throws -> String {
public func list(projectID: String) -> [String] {
public func loadImage(projectID: String, fileName: String) throws -> Data {
public func exportZip(projectID: String) throws -> Data {
--- Sources/VisionCreators/Roblox/LuaValidator.swift (280 lines)
public struct LuaFinding: Codable, Equatable, Sendable {
public enum Severity: String, Codable, Sendable {
public enum LuaValidator {
func pushBracket(_ ch: Character) {
func popBracket(_ closing: Character, _ opening: Character) {
func readWord() -> String {
--- Sources/VisionCreators/Roblox/RobloxProject.swift (262 lines)
public enum RobloxScriptKind: String, Codable, CaseIterable, Sendable {
public struct RobloxProject: Codable, Equatable, Sendable {
public struct PlannedLuaFile: Codable, Equatable, Sendable {
public enum RobloxValidator {
public enum RobloxPrompt {
public struct RobloxGenerator: Sendable {
public struct Result: Equatable, Sendable {
public func develop(
private func ask(driver: ChatDriver, user: String, system: String) async throws -> String {
private func apply(response: String, store: CreatorStore, projectID: String) throws {
private func collectPaths(_ response: String) -> Set<String> {
private func currentFiles(store: CreatorStore, projectID: String) throws -> [(path: String, content: String)] 
private func currentFindings(store: CreatorStore, projectID: String) -> [LuaFinding] {
public enum RobloxExporter {
--- Sources/VisionCreators/Video/AIEditPlanner.swift (135 lines)
public struct EditPlan: Codable, Equatable, Sendable {
public enum EditPlanError: Error, Equatable, CustomStringConvertible {
public enum EditPlannerPrompt {
public enum EditPlanParser {
public struct AIEditPlanner: Sendable {
public func plan(
public enum VideoExportBuilder {
--- Sources/VisionCreators/Video/Subtitles.swift (155 lines)
public struct SubtitleCue: Codable, Equatable, Sendable {
public struct SubtitleTrack: Codable, Equatable, Sendable {
public func cue(at time: TimeInterval) -> SubtitleCue? {
public enum SubtitleError: Error, Equatable, CustomStringConvertible {
public enum SRT {
--- Sources/VisionCreators/Video/VideoModels.swift (236 lines)
public struct VideoClip: Codable, Equatable, Sendable {
public enum TransitionKind: String, Codable, Sendable {
public enum VideoEffectKind: String, Codable, Sendable {
public struct TimelineSegment: Codable, Equatable, Sendable {
public struct AudioTrackItem: Codable, Equatable, Sendable {
public enum Source: Codable, Equatable, Sendable {
public struct VideoTimeline: Codable, Equatable, Sendable {
public func clip(id: String) -> VideoClip? {
public func totalDuration() -> TimeInterval {
public func cut(clipID: String, from: TimeInterval, to: TimeInterval) -> VideoTimeline {
public func merge(clipIDs: [String]) -> VideoTimeline {
public enum VideoProjectError: Error, Equatable, CustomStringConvertible {
public struct VideoExportManifest: Codable, Equatable, Sendable {
public enum VideoValidator {
--- Sources/VisionCreators/Video/VideoRenderSupport.swift (22 lines)
public enum VideoRenderSupport {
--- Sources/VisionDevEngine/ArchitecturePlan.swift (160 lines)
public struct PlannedFile: Codable, Equatable, Sendable {
public struct ArchitecturePlan: Codable, Equatable, Sendable {
public enum PlanError: Error, Equatable, CustomStringConvertible {
public enum PlanPrompt {
public enum PlanParser {
public struct PlanGenerator: Sendable {
public func generate(
--- Sources/VisionDevEngine/ChangeSet.swift (189 lines)
public struct FileChange: Equatable, Sendable {
public enum ChangeSetError: Error, Equatable, CustomStringConvertible {
public final class ChangeSetParser: @unchecked Sendable {
public func ingest(_ text: String) throws -> [FileChange] {
private func processLine(_ line: String) throws -> FileChange? {
public func flush() throws -> [FileChange] {
public struct ChangeSetApplier {
public func apply(projectID: String, changes: [FileChange]) throws -> [String] {
--- Sources/VisionDevEngine/CheckRunner.swift (98 lines)
public struct FileCheckResult: Codable, Equatable, Sendable {
public struct CheckReport: Codable, Equatable, Sendable {
public enum CheckRunner {
--- Sources/VisionDevEngine/CodeValidator.swift (739 lines)
public struct ValidationFinding: Codable, Equatable, Sendable {
public enum Severity: String, Codable, Sendable {
public enum CodeValidator {
func advance(to next: String.Index) {
func push(_ ch: Character) {
func pop(closing: Character, opening: Character) {
func lineOf() -> Int { line }
func lineNumber(ofOffset offset: Int) -> Int {
--- Sources/VisionDevEngine/DevEngine.swift (174 lines)
public final class DevEngine: @unchecked Sendable {
public func createProject(name: String, kind: ProjectKind) throws -> Project {
public func listProjects() throws -> [ProjectManifest] {
public func applyChanges(projectID: String, responseText: String) throws -> [String] {
public func applyChanges(projectID: String, changes: [FileChange]) throws -> [String] {
public func check(projectID: String) throws -> CheckOutcome {
public func export(projectID: String, requirePassedCheck: Bool = true) throws -> Data {
public func previewPlan(projectID: String) throws -> WebPreviewPlan? {
public func listFiles(projectID: String) throws -> [ProjectFile] {
public func readFile(projectID: String, path: String) throws -> String {
public func writeFile(projectID: String, path: String, content: String) throws {
public func history(projectID: String) throws -> [DevelopmentEvent] {
public func makePlan(
public func generateChanges(
public func develop(
public func checkWithExecution(projectID: String) throws -> CheckOutcome {
--- Sources/VisionDevEngine/DevelopmentLog.swift (84 lines)
public struct DevelopmentEvent: Codable, Equatable, Sendable {
public enum Kind: String, Codable, Sendable {
public enum DevelopmentLog {
--- Sources/VisionDevEngine/ExecutionBackend.swift (104 lines)
public struct CheckOutcome: Codable, Equatable, Sendable {
public protocol ExecutionBackend: Sendable {
func execute(project: Project, sandboxRoot: URL) -> CheckOutcome
func execute(project: Project) -> CheckOutcome {
public struct StaticCheckBackend: ExecutionBackend {
public func execute(project: Project, sandboxRoot: URL) -> CheckOutcome {
public struct WebPreviewPlan: Codable, Equatable, Sendable {
public enum PreviewPlanner {
--- Sources/VisionDevEngine/GenerationLoop.swift (255 lines)
public struct GenerationResult: Equatable, Sendable {
public enum GenerationError: Error, Equatable, CustomStringConvertible {
public enum CodePrompt {
public struct GenerationLoop: Sendable {
public func generateOnce(
public func run(
private func logCheck(
--- Sources/VisionDevEngine/ProcessExecutionBackend.swift (213 lines)
public struct ProcessExecutionBackend: ExecutionBackend {
public func execute(project: Project, sandboxRoot: URL) -> CheckOutcome {
private func pyCompile(sandbox: URL, rel: String) -> ValidationFinding? {
private func runEntryFile(sandbox: URL, project: Project) -> ValidationFinding? {
private func parsePythonTracebackLine(_ stderr: String) -> Int? {
private func nodeCheck(sandbox: URL, rel: String) -> ValidationFinding? {
private func parseNodeLine(rel: String, output: String) -> Int {
--- Sources/VisionDevEngine/ProcessRunner.swift (158 lines)
public struct ProcessResult: Equatable, Sendable {
public enum ProcessRunnerError: Error, Equatable {
public enum ProcessRunner {
private final class OutputBox: @unchecked Sendable {
--- Sources/VisionDevEngine/ProjectExporter.swift (32 lines)
public enum ExportError: Error, Equatable {
public enum ProjectExporter {
--- Sources/VisionDevEngine/ProjectModels.swift (164 lines)
public enum ProjectKind: String, Codable, CaseIterable, Sendable {
public enum ExecutionPolicy: Equatable, Sendable {
public struct ProjectFile: Codable, Equatable, Sendable {
public struct ProjectManifest: Codable, Equatable, Sendable {
public struct Project: Equatable, Sendable {
public func file(path: String) -> ProjectFile? {
public enum ProjectError: Error, Equatable, CustomStringConvertible {
public enum ProjectPath {
--- Sources/VisionDevEngine/ProjectStore.swift (263 lines)
public final class ProjectStore: @unchecked Sendable {
public func createProject(name: String, kind: ProjectKind) throws -> Project {
public func listProjects() throws -> [ProjectManifest] {
public func loadProject(id: String) throws -> Project {
public func saveFile(projectID: String, path rawPath: String, content: String) throws {
public func readFile(projectID: String, path rawPath: String) throws -> String {
public func deleteFile(projectID: String, path rawPath: String) throws {
public func deleteProject(id: String) throws {
public func updateManifest(projectID: String, _ mutate: (inout ProjectManifest) -> Void) throws {
private func listManifestsUnlocked() throws -> [ProjectManifest] {
private func readManifestUnlocked(id: String, dir: URL) throws -> ProjectManifest {
private func writeManifestUnlocked(_ manifest: ProjectManifest, dir: URL) throws {
--- Sources/VisionDevEngine/Templates.swift (679 lines)
public struct TemplateFile: Equatable, Sendable {
public enum Templates {
class App:
--- Sources/VisionDevEngine/ZipArchive.swift (175 lines)
public enum ZipArchive {
public struct Entry: Sendable {
func crc32(_ data: Data) -> UInt32 {
--- Sources/VisionPlatform/SecurityAudit.swift (228 lines)
public struct SecurityCheck: Codable, Equatable, Sendable {
public struct SecurityAuditReport: Codable, Equatable, Sendable {
public enum SecurityAudit {
--- Sources/VisionPlatform/TaskQueue.swift (389 lines)
public struct QueuedTask: Codable, Identifiable, Equatable, Sendable {
public enum State: String, Codable, Sendable {
public enum Kind: String, Codable, Sendable {
public enum TaskQueueEvent: Sendable {
public enum TaskQueueError: Error, Equatable, CustomStringConvertible {
public final class TaskQueue: @unchecked Sendable {
public func submit(
public func start() {
public func stop() {
public func cancel(taskID: String) {
public func snapshot() -> Snapshot {
public func task(id: String) -> QueuedTask? {
public func events() -> AsyncStream<TaskQueueEvent> {
public func waitUntilFinished(taskID: String, timeout: TimeInterval = 30) async -> QueuedTask? {
private func spawnPump() {
private func pumpLoop() async {
private func updateProgress(taskID: String, progress: Double, message: String) {
private func finish(taskID: String, state: QueuedTask.State, error: String?) {
private func recoverInterrupted() {
private func loadOrInit() {
private func persistLocked() {
private func writeStateLocked() throws {
private func emit(_ event: TaskQueueEvent) {
--- backend/agent_workflow.py (590 lines)
class WorkflowError(Exception): pass
class ModelOutputError(WorkflowError):
def is_transient_error(error):
def _open_with_budget(opener, req, call_timeout, budget):
def _read():
def _complete_with_budget(gateway, role, system, user, budget=None):
def _target():
class NoRedirect(urllib.request.HTTPRedirectHandler):
def redirect_request(self, req, fp, code, msg, headers, newurl):
class FreeModelGateway:
def __init__(self, models=None, attempts=2, timeout=120):
def _call_time
...[truncated by budget]

...[truncated by budget]

...[truncated by budget]
