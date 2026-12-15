import SwiftUI
import VisionCore
import VisionDevEngine
import VisionPlatform

/// Общая выгрузка данных в temp-файл для ShareLink (имя файла сохраняется).
func exportToTemp(_ data: Data, name: String) -> URL? {
    let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString, isDirectory: true)
    let safeName = URL(fileURLWithPath: name).lastPathComponent
    let url = directory.appendingPathComponent(safeName.isEmpty ? "export" : safeName)
    do {
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        try data.write(to: url, options: .atomic)
        return url
    } catch {
        return nil
    }
}

/// Этап 3+5: раздел «Разработка» — проекты AI Developer Engine и очередь задач.
struct DevHubView: View {
    @Environment(AppModel.self) private var app

    @State private var mode: Mode = .projects
    @State private var projects: [ProjectManifest] = []
    @State private var errorText: String?
    @State private var showCreate = false
    @State private var newName = ""
    @State private var newKind: ProjectKind = .website

    enum Mode: String, CaseIterable {
        case projects = "Проекты"
        case queue = "Очередь"
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                Picker("Режим", selection: $mode) {
                    ForEach(Mode.allCases, id: \.self) { item in
                        Text(item.rawValue).tag(item)
                    }
                }
                .pickerStyle(.segmented)
                .padding(.horizontal)
                .padding(.vertical, 8)

                if mode == .projects {
                    projectList
                } else {
                    QueueContentView()
                }
            }
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("Разработка")
            .toolbar {
                if mode == .projects {
                    ToolbarItem(placement: .topBarTrailing) {
                        Button {
                            showCreate = true
                        } label: {
                            Image(systemName: "plus")
                        }
                    }
                }
            }
            .sheet(isPresented: $showCreate) { createForm }
            .onAppear { reload() }
        }
    }

    // MARK: - Список проектов

    private var projectList: some View {
        List {
            if let errorText {
                Section {
                    Text(errorText)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.warning)
                }
            }
            if projects.isEmpty {
                Section {
                    Text("Проектов пока нет. Нажмите «+», чтобы создать проект из шаблона (сайт, веб-приложение, Python, GUI, Telegram-бот или игра).")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            ForEach(projects, id: \.id) { manifest in
                NavigationLink(value: manifest.id) {
                    VStack(alignment: .leading, spacing: 4) {
                        Text(manifest.name)
                            .font(.body.weight(.medium))
                            .foregroundStyle(DesignSystem.textPrimary)
                        HStack(spacing: 8) {
                            Text(manifest.kind.displayName)
                                .font(.caption)
                                .foregroundStyle(DesignSystem.textSecondary)
                            if let passed = manifest.lastCheckPassed {
                                Image(systemName: passed ? "checkmark.circle.fill" : "xmark.circle.fill")
                                    .font(.caption2)
                                    .foregroundStyle(passed ? DesignSystem.success : DesignSystem.danger)
                            }
                        }
                    }
                    .padding(.vertical, 2)
                }
                .listRowBackground(DesignSystem.surface)
            }
        }
        .scrollContentBackground(.hidden)
        .navigationDestination(for: String.self) { projectID in
            DevProjectDetailView(projectID: projectID)
        }
    }

    private var createForm: some View {
        NavigationStack {
            Form {
                Section("Название") {
                    TextField("Мой проект", text: $newName)
                }
                Section("Тип") {
                    Picker("Тип проекта", selection: $newKind) {
                        ForEach(ProjectKind.allCases, id: \.self) { kind in
                            Text(kind.displayName).tag(kind)
                        }
                    }
                }
                Section {
                    Text("Проект создаётся из шаблона с рабочей структурой файлов. Код генерируется моделью по команде «Развить».")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            .scrollContentBackground(.hidden)
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("Новый проект")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Отмена") { showCreate = false }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Создать") { create() }
                        .disabled(newName.trimmingCharacters(in: .whitespaces).isEmpty)
                }
            }
        }
    }

    private func reload() {
        do {
            projects = try app.platform.devEngine.listProjects()
            errorText = nil
        } catch {
            errorText = "Не удалось загрузить проекты: \(error)"
        }
    }

    private func create() {
        do {
            _ = try app.platform.devEngine.createProject(name: newName, kind: newKind)
            newName = ""
            showCreate = false
            reload()
        } catch {
            errorText = "Не удалось создать проект: \(error)"
        }
    }
}

// MARK: - Детали проекта

struct DevProjectDetailView: View {
    @Environment(AppModel.self) private var app
    let projectID: String

    @State private var manifest: ProjectManifest?
    @State private var files: [ProjectFile] = []
    @State private var history: [DevelopmentEvent] = []
    @State private var errorText: String?
    @State private var statusText: String?
    @State private var checkNotes: [String] = []
    @State private var busy = false
    @State private var instruction = ""
    @State private var planRequest = ""
    @State private var viewerFile: ProjectFile?

    var body: some View {
        List {
            if let errorText {
                Section {
                    Text(errorText)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.danger)
                }
            }
            if let statusText {
                Section {
                    Text(statusText)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.success)
                }
            }

            headerSection
            actionsSection
            filesSection
            if !checkNotes.isEmpty {
                Section("Заметки проверки") {
                    ForEach(Array(checkNotes.enumerated()), id: \.offset) { _, note in
                        Text(note)
                            .font(.footnote)
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                }
            }
            historySection
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle(manifest?.name ?? "Проект")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { reload() }
        .sheet(isPresented: Binding(
            get: { viewerFile != nil },
            set: { if !$0 { viewerFile = nil } }
        )) {
            if let viewerFile {
                FileViewerSheet(file: viewerFile)
            }
        }
        .overlay(alignment: .bottom) {
            if busy {
                ProgressView("Выполняется…")
                    .padding(12)
                    .background(DesignSystem.surfaceRaised, in: Capsule())
                    .padding(.bottom, 24)
            }
        }
    }

    private var headerSection: some View {
        Section("Состояние") {
            if let manifest {
                LabeledContent("Тип", value: manifest.kind.displayName)
                if let passed = manifest.lastCheckPassed {
                    LabeledContent("Проверка") {
                        Text(passed ? "Пройдена" : "Есть ошибки")
                            .foregroundStyle(passed ? DesignSystem.success : DesignSystem.danger)
                    }
                }
                if let summary = manifest.lastCheckSummary {
                    Text(summary)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
        }
    }

    private var actionsSection: some View {
        Section("Действия") {
            Button {
                runCheck()
            } label: {
                Label("Проверить (статика + запуск)", systemImage: "checkmark.shield")
            }
            .disabled(busy)

            Button {
                do {
                    _ = try app.platform.submitCheck(projectID: projectID)
                    app.platform.start()
                    statusText = "Проверка добавлена в очередь. Результат — на вкладке «Очередь»."
                    errorText = nil
                } catch {
                    errorText = "Не удалось добавить проверку в очередь: \(error)"
                }
            } label: {
                Label("Добавить проверку в очередь", systemImage: "text.badge.plus")
            }
            .disabled(busy)

            TextField("Задача для модели (например: добавь страницу «О нас»)", text: $instruction, axis: .vertical)
                .lineLimit(2...4)
            Button {
                runDevelop()
            } label: {
                Label("Развить код через ИИ", systemImage: "hammer")
            }
            .disabled(busy || instruction.trimmingCharacters(in: .whitespaces).isEmpty)

            TextField("Запрос плана архитектуры", text: $planRequest, axis: .vertical)
                .lineLimit(2...3)
            Button {
                runPlan()
            } label: {
                Label("Составить план", systemImage: "list.bullet.rectangle")
            }
            .disabled(busy || planRequest.trimmingCharacters(in: .whitespaces).isEmpty)

            if let exportURL = makeExportURL() {
                ShareLink(item: exportURL) {
                    Label("Экспорт ZIP", systemImage: "square.and.arrow.up")
                }
            } else {
                Button {
                    prepareExport()
                } label: {
                    Label("Экспорт ZIP", systemImage: "square.and.arrow.up")
                }
                .disabled(busy)
            }
        }
    }

    @State private var exportURL: URL?
    @State private var exportPrepared = false

    private func makeExportURL() -> URL? {
        exportPrepared ? exportURL : nil
    }

    private func prepareExport() {
        busy = true
        Task {
            do {
                let data = try app.platform.devEngine.export(projectID: projectID)
                exportURL = exportToTemp(data, name: "\(manifest?.name ?? "project").zip")
                exportPrepared = true
                statusText = "Экспорт готов: \(data.count) байт."
            } catch {
                errorText = "Экспорт не удался: \(error)"
            }
            busy = false
        }
    }

    private var filesSection: some View {
        Section("Файлы (\(files.count))") {
            if files.isEmpty {
                Text("Файлов пока нет — запустите «Развить» или план.")
                    .font(.footnote)
                    .foregroundStyle(DesignSystem.textSecondary)
            }
            ForEach(files, id: \.path) { file in
                Button {
                    viewerFile = file
                } label: {
                    HStack {
                        Image(systemName: "doc.text")
                            .foregroundStyle(DesignSystem.accent)
                        Text(file.path)
                            .foregroundStyle(DesignSystem.textPrimary)
                        Spacer()
                        Image(systemName: "eye")
                            .font(.caption)
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                }
            }
        }
    }

    private var historySection: some View {
        Section("История разработки") {
            if history.isEmpty {
                Text("Событий пока нет.")
                    .font(.footnote)
                    .foregroundStyle(DesignSystem.textSecondary)
            }
            ForEach(Array(history.enumerated()), id: \.offset) { _, event in
                VStack(alignment: .leading, spacing: 2) {
                    HStack {
                        Text(event.kind.rawValue)
                            .font(.caption2.bold())
                            .foregroundStyle(DesignSystem.accent2)
                        Spacer()
                        Text(event.at.formatted(date: .omitted, time: .shortened))
                            .font(.caption2)
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                    Text(event.message)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textPrimary)
                    ForEach(Array(event.details.enumerated()), id: \.offset) { _, detail in
                        Text("• \(detail)")
                            .font(.caption2)
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                }
                .padding(.vertical, 2)
            }
        }
    }

    // MARK: - Действия

    private func reload() {
        do {
            manifest = try app.platform.devEngine.listProjects().first { $0.id == projectID }
            files = try app.platform.devEngine.listFiles(projectID: projectID)
            history = try app.platform.devEngine.history(projectID: projectID)
            errorText = nil
        } catch {
            errorText = "Не удалось загрузить проект: \(error)"
        }
    }

    private func runCheck() {
        busy = true
        statusText = nil
        Task {
            do {
                let outcome = try app.platform.devEngine.checkWithExecution(projectID: projectID)
                checkNotes = outcome.notes
                statusText = outcome.passed
                    ? "Проверка пройдена: \(outcome.report.summary)"
                    : "Проверка провалена: \(outcome.report.summary)"
                if !outcome.passed {
                    let errors = outcome.report.allFindings
                        .filter { $0.severity == .error }
                        .prefix(5)
                        .map { "\($0.file):\($0.line) — \($0.message)" }
                    if !errors.isEmpty {
                        errorText = errors.joined(separator: "\n")
                    }
                }
                let displayedError = errorText
                reload()
                errorText = displayedError
            } catch {
                errorText = "Ошибка проверки: \(error)"
            }
            busy = false
        }
    }

    private func runDevelop() {
        busy = true
        statusText = nil
        let request = instruction
        exportURL = nil
        exportPrepared = false
        Task {
            do {
                let driver = try app.router.makeSelectedDriver()
                let result = try await app.platform.devEngine.develop(
                    projectID: projectID, driver: driver, instruction: request
                )
                checkNotes = result.notes
                statusText = (result.passed ? "Готово. " : "Есть проблемы. ")
                    + "Итераций: \(result.iterations), файлы: "
                    + (result.appliedFiles.isEmpty ? "—" : result.appliedFiles.joined(separator: ", "))
                    + ". \(result.finalSummary)"
                instruction = ""
                reload()
            } catch {
                errorText = "Ошибка разработки: \(error)"
            }
            busy = false
        }
    }

    private func runPlan() {
        busy = true
        statusText = nil
        let request = planRequest
        Task {
            do {
                let driver = try app.router.makeSelectedDriver()
                let plan = try await app.platform.devEngine.makePlan(
                    projectID: projectID, driver: driver, request: request
                )
                statusText = "План готов: \(plan.summary) (файлов: \(plan.files.count))."
                planRequest = ""
                reload()
            } catch {
                errorText = "Ошибка плана: \(error)"
            }
            busy = false
        }
    }
}

/// Просмотр содержимого файла.
private struct FileViewerSheet: View {
    @Environment(\.dismiss) private var dismiss
    let file: ProjectFile

    var body: some View {
        NavigationStack {
            ScrollView {
                Text(file.content)
                    .font(.system(.footnote, design: .monospaced))
                    .foregroundStyle(DesignSystem.textPrimary)
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding()
            }
            .background(DesignSystem.background.ignoresSafeArea())
            .navigationTitle(file.path)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("Готово") { dismiss() }
                }
            }
        }
    }
}

// MARK: - Очередь задач

struct QueueContentView: View {
    @Environment(AppModel.self) private var app
    @State private var tasks: [QueuedTask] = []

    var body: some View {
        List {
            if tasks.isEmpty {
                Section {
                    Text("Очередь пуста. Проверку проекта можно добавить в очередь из раздела разработки.")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            ForEach(tasks) { task in
                taskRow(task)
                    .listRowBackground(DesignSystem.surface)
            }
        }
        .scrollContentBackground(.hidden)
        .onAppear {
            app.platform.start()
            refresh()
        }
        .task {
            // Уведомления о ходе: подписка на события очереди.
            for await _ in app.platform.taskQueue.events() {
                refresh()
            }
        }
    }

    private func taskRow(_ task: QueuedTask) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(task.title)
                    .font(.subheadline.weight(.medium))
                    .foregroundStyle(DesignSystem.textPrimary)
                    .lineLimit(2)
                Spacer()
                stateBadge(task.state)
            }
            if task.state == .running {
                ProgressView(value: task.progress)
                if let message = task.progressMessage {
                    Text(message)
                        .font(.caption)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            HStack(spacing: 8) {
                Text(task.kind.rawValue)
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.textSecondary)
                if task.attempts > 1 {
                    Text("попытка \(task.attempts)/\(task.maxAttempts)")
                        .font(.caption2)
                        .foregroundStyle(DesignSystem.warning)
                }
                Spacer()
                if task.state == .pending {
                    Button("Отменить") {
                        app.platform.taskQueue.cancel(taskID: task.id)
                        refresh()
                    }
                    .font(.caption)
                }
            }
            if let error = task.lastError, task.state == .failed || task.state == .pending {
                Text(error)
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.danger)
                    .lineLimit(3)
            }
        }
        .padding(.vertical, 4)
    }

    private func stateBadge(_ state: QueuedTask.State) -> some View {
        let (label, color): (String, Color) = {
            switch state {
            case .pending: return ("в очереди", DesignSystem.textSecondary)
            case .running: return ("выполняется", DesignSystem.accent)
            case .done: return ("готово", DesignSystem.success)
            case .failed: return ("ошибка", DesignSystem.danger)
            case .cancelled: return ("отменено", DesignSystem.warning)
            }
        }()
        return Text(label)
            .font(.caption2.bold())
            .padding(.horizontal, 8)
            .padding(.vertical, 3)
            .background(color.opacity(0.18), in: Capsule())
            .foregroundStyle(color)
    }

    private func refresh() {
        tasks = app.platform.taskQueue.snapshot()
    }
}
