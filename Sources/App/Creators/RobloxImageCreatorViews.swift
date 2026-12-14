import SwiftUI
import UIKit
import VisionCore
import VisionCreators

// MARK: - Roblox AI Creator

struct RobloxCreatorView: View {
    @Environment(AppModel.self) private var app
    @State private var projects: [CreatorManifest] = []
    @State private var errorText: String?
    @State private var showCreate = false
    @State private var newName = ""

    var body: some View {
        List {
            if let errorText {
                Section { Text(errorText).font(.footnote).foregroundStyle(DesignSystem.warning) }
            }
            if projects.isEmpty {
                Section {
                    Text("Создайте проект: ИИ генерирует концепт, карту и Lua-скрипты, валидатор проверяет синтаксис и структуру, экспорт — ZIP в формате Rojo для Roblox Studio.")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            ForEach(projects, id: \.id) { manifest in
                NavigationLink {
                    RobloxProjectDetailView(projectID: manifest.id, title: manifest.name)
                } label: {
                    Text(manifest.name).foregroundStyle(DesignSystem.textPrimary)
                }
                .listRowBackground(DesignSystem.surface)
            }
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle("Roblox AI")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { showCreate = true } label: { Image(systemName: "plus") }
            }
        }
        .sheet(isPresented: $showCreate) {
            NavigationStack {
                Form {
                    Section("Название") {
                        TextField("Оборона базы", text: $newName)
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
                        Button("Создать") {
                            do {
                                _ = try app.platform.creatorStore.createProject(name: newName, kind: "roblox")
                                newName = ""
                                showCreate = false
                                reload()
                            } catch {
                                errorText = "\(error)"
                            }
                        }
                        .disabled(newName.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
        .onAppear { reload() }
    }

    private func reload() {
        do {
            projects = try app.platform.creatorStore.listProjects().filter { $0.kind == "roblox" }
            errorText = nil
        } catch {
            errorText = "Не удалось загрузить проекты: \(error)"
        }
    }
}

struct RobloxProjectDetailView: View {
    @Environment(AppModel.self) private var app
    let projectID: String
    let title: String

    @State private var filePaths: [String] = []
    @State private var findings: [LuaFinding] = []
    @State private var hasValidated = false
    @State private var aiRequest = ""
    @State private var statusText: String?
    @State private var errorText: String?
    @State private var busy = false
    @State private var exportURL: URL?
    @State private var viewerPath: String?
    @State private var viewerContent = ""

    var body: some View {
        List {
            if let errorText {
                Section { Text(errorText).font(.footnote).foregroundStyle(DesignSystem.danger) }
            }
            if let statusText {
                Section { Text(statusText).font(.footnote).foregroundStyle(DesignSystem.success) }
            }

            Section {
                LabeledContent("Скрипты", value: "\(filePaths.count)")
                if hasValidated {
                    LabeledContent("Проверка") {
                        Text(RobloxValidator.passed(findings) ? "Пройдена" : "Есть ошибки")
                            .foregroundStyle(RobloxValidator.passed(findings) ? DesignSystem.success : DesignSystem.danger)
                    }
                }
            } header: {
                Text("Состояние")
            } footer: {
                Text("Lua-валидатор — статический (баланс блоков, строки, комментарии); запуск скриптов — в Roblox Studio.")
                    .font(.caption)
            }

            Section("Файлы") {
                if filePaths.isEmpty {
                    Text("Файлов нет — запустите ИИ-разработку ниже.")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
                ForEach(filePaths, id: \.self) { path in
                    Button {
                        openFile(path)
                    } label: {
                        HStack {
                            Image(systemName: "doc.text").foregroundStyle(DesignSystem.accent)
                            Text(path).foregroundStyle(DesignSystem.textPrimary)
                            Spacer()
                            Image(systemName: "eye").font(.caption).foregroundStyle(DesignSystem.textSecondary)
                        }
                    }
                }
            }

            if hasValidated && !findings.isEmpty {
                Section("Результат проверки") {
                    ForEach(Array(findings.enumerated()), id: \.offset) { _, finding in
                        VStack(alignment: .leading, spacing: 2) {
                            HStack {
                                Text(finding.severity.rawValue.uppercased())
                                    .font(.caption2.bold())
                                    .foregroundStyle(finding.severity == .error ? DesignSystem.danger : DesignSystem.warning)
                                Text("\(finding.file)\(finding.line > 0 ? ":\(finding.line)" : "")")
                                    .font(.caption2)
                                    .foregroundStyle(DesignSystem.textSecondary)
                            }
                            Text(finding.message)
                                .font(.footnote)
                                .foregroundStyle(DesignSystem.textPrimary)
                        }
                        .padding(.vertical, 2)
                    }
                }
            }

            Section("Действия") {
                Button {
                    validate()
                } label: {
                    Label("Проверить Lua-скрипты", systemImage: "checkmark.shield")
                }
                .disabled(busy || filePaths.isEmpty)

                TextField("Например: добавь систему волн и визуализацию здоровья", text: $aiRequest, axis: .vertical)
                    .lineLimit(2...4)
                Button {
                    runAIDevelop()
                } label: {
                    Label("ИИ-разработка (генерация + фиксы)", systemImage: "hammer")
                }
                .disabled(busy || aiRequest.trimmingCharacters(in: .whitespaces).isEmpty)

                if let exportURL {
                    ShareLink(item: exportURL) {
                        Label("Экспорт ZIP (Rojo)", systemImage: "square.and.arrow.up")
                    }
                } else {
                    Button {
                        prepareExport()
                    } label: {
                        Label("Экспорт ZIP (Rojo)", systemImage: "square.and.arrow.up")
                    }
                    .disabled(busy || filePaths.isEmpty)
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { reload() }
        .overlay(alignment: .bottom) {
            if busy {
                ProgressView("Выполняется…")
                    .padding(12)
                    .background(DesignSystem.surfaceRaised, in: Capsule())
                    .padding(.bottom, 24)
            }
        }
        .sheet(isPresented: Binding(
            get: { viewerPath != nil },
            set: { if !$0 { viewerPath = nil } }
        )) {
            NavigationStack {
                ScrollView {
                    Text(viewerContent)
                        .font(.system(.footnote, design: .monospaced))
                        .foregroundStyle(DesignSystem.textPrimary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding()
                }
                .background(DesignSystem.background.ignoresSafeArea())
                .navigationTitle(viewerPath ?? "Файл")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Готово") { viewerPath = nil }
                    }
                }
            }
        }
    }

    private func reload() {
        do {
            filePaths = try app.platform.creatorStore.listFiles(projectID: projectID)
            errorText = nil
        } catch {
            errorText = "Не удалось загрузить файлы: \(error)"
        }
    }

    private func loadFileContents() throws -> [(path: String, content: String)] {
        try filePaths.map { path in
            (path, try app.platform.creatorStore.readText(projectID: projectID, path: path))
        }
    }

    private func openFile(_ path: String) {
        do {
            viewerContent = try app.platform.creatorStore.readText(projectID: projectID, path: path)
            viewerPath = path
        } catch {
            errorText = "Не удалось прочитать \(path): \(error)"
        }
    }

    private func validate() {
        do {
            findings = RobloxValidator.validate(files: try loadFileContents())
            hasValidated = true
            statusText = RobloxValidator.passed(findings)
                ? "Проверка пройдена (\(findings.count) замечаний)."
                : "Найдено ошибок: \(findings.filter { $0.severity == .error }.count)."
        } catch {
            errorText = "Ошибка проверки: \(error)"
        }
    }

    private func runAIDevelop() {
        busy = true
        statusText = nil
        let request = aiRequest
        exportURL = nil
        Task {
            do {
                let driver = try app.router.makeSelectedDriver()
                let result = try await RobloxGenerator(maxIterations: 3).develop(
                    driver: driver,
                    store: app.platform.creatorStore,
                    projectID: projectID,
                    request: request
                )
                findings = result.findings
                hasValidated = true
                statusText = (result.passed ? "Готово. " : "Есть проблемы. ")
                    + "Итераций: \(result.iterations), файлов: \(result.appliedFiles.count)."
                aiRequest = ""
                reload()
            } catch {
                errorText = "Ошибка ИИ-разработки: \(error)"
            }
            busy = false
        }
    }

    private func prepareExport() {
        busy = true
        Task {
            do {
                let data = try RobloxExporter.export(
                    store: app.platform.creatorStore, projectID: projectID
                )
                exportURL = exportToTemp(data, name: "\(title)-rojo.zip")
                statusText = "Экспорт готов (\(data.count) байт): скрипты + default.project.json + README."
            } catch {
                errorText = "Экспорт не удался: \(error)"
            }
            busy = false
        }
    }
}

// MARK: - Image AI Creator

struct ImageCreatorView: View {
    @Environment(AppModel.self) private var app
    @State private var prompt = ""
    @State private var style: ImageGenRequest.Style = .none
    @State private var variants = 1
    @State private var busy = false
    @State private var statusText: String?
    @State private var errorText: String?
    @State private var savedFiles: [String] = []
    @State private var exportURL: URL?
    @State private var library = ImageLibrary(root: ImageLibrary.defaultRoot())

    private let libraryID = "default"

    var body: some View {
        List {
            if let errorText {
                Section { Text(errorText).font(.footnote).foregroundStyle(DesignSystem.danger) }
            }
            if let statusText {
                Section { Text(statusText).font(.footnote).foregroundStyle(DesignSystem.success) }
            }

            Section {
                TextField("Опишите изображение…", text: $prompt, axis: .vertical)
                    .lineLimit(3...6)
                Picker("Стиль", selection: $style) {
                    ForEach(ImageGenRequest.Style.allCases, id: \.rawValue) { item in
                        Text(item.label).tag(item)
                    }
                }
                Stepper("Вариантов: \(variants)", value: $variants, in: 1...4)
            } header: {
                Text("Генерация")
            } footer: {
                Text("Источник: ваш OpenAI-совместимый сервер (Настройки → Свой сервер), ключ в Keychain. Генерация может быть платной — проверьте тариф провайдера до запуска.")
                    .font(.caption)
            }

            Section {
                Button {
                    generate()
                } label: {
                    Label(busy ? "Генерация…" : "Сгенерировать", systemImage: "sparkles")
                }
                .disabled(busy || prompt.trimmingCharacters(in: .whitespaces).isEmpty)
            }

            if !savedFiles.isEmpty {
                Section("Библиотека (\(savedFiles.count))") {
                    ScrollView(.horizontal, showsIndicators: false) {
                        HStack(spacing: 10) {
                            ForEach(savedFiles, id: \.self) { name in
                                thumbnail(name)
                            }
                        }
                        .padding(.vertical, 4)
                    }
                    if let exportURL {
                        ShareLink(item: exportURL) {
                            Label("Экспорт ZIP библиотеки", systemImage: "square.and.arrow.up")
                        }
                    } else {
                        Button {
                            exportLibrary()
                        } label: {
                            Label("Экспорт ZIP библиотеки", systemImage: "square.and.arrow.up")
                        }
                    }
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle("Image AI")
        .onAppear { reloadLibrary() }
        .overlay(alignment: .bottom) {
            if busy {
                ProgressView("Генерация…")
                    .padding(12)
                    .background(DesignSystem.surfaceRaised, in: Capsule())
                    .padding(.bottom, 24)
            }
        }
    }

    private func thumbnail(_ name: String) -> some View {
        Group {
            if let data = try? library.loadImage(projectID: libraryID, fileName: name),
               let uiImage = UIImage(data: data) {
                Image(uiImage: uiImage)
                    .resizable()
                    .scaledToFill()
            } else {
                RoundedRectangle(cornerRadius: 8)
                    .fill(DesignSystem.surfaceRaised)
                    .overlay {
                        Image(systemName: "photo")
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
            }
        }
        .frame(width: 96, height: 96)
        .clipShape(RoundedRectangle(cornerRadius: 8))
    }

    private func reloadLibrary() {
        savedFiles = library.list(projectID: libraryID)
    }

    private func generate() {
        busy = true
        statusText = nil
        errorText = nil
        let request = ImageGenRequest(
            prompt: prompt, style: style, variants: variants, size: "1024x1024"
        )
        Task {
            do {
                let baseURLString = app.settings.customBaseURL
                    .trimmingCharacters(in: .whitespacesAndNewlines)
                guard !baseURLString.isEmpty, let baseURL = URL(string: baseURLString) else {
                    errorText = "Базовый URL сервера не задан. Настройки → Свой сервер (поле URL)."
                    busy = false
                    return
                }
                let key = KeychainStore().load(account: ProviderCatalog.customDriverID) ?? ""
                guard !key.isEmpty else {
                    errorText = "API-ключ не найден. Настройки → Свой сервер (ключ в Keychain)."
                    busy = false
                    return
                }
                let imageBaseURL = baseURL.lastPathComponent == "v1" ? baseURL.deletingLastPathComponent() : baseURL
                let driver = OpenAICompatibleImageDriver(baseURL: imageBaseURL, apiKey: key)
                let images = try await driver.generate(request)
                for image in images {
                    _ = try library.save(image, projectID: libraryID)
                }
                exportURL = nil
                statusText = "Сохранено изображений: \(images.count)."
                prompt = ""
                reloadLibrary()
            } catch {
                errorText = "Генерация не удалась: \(error)"
            }
            busy = false
        }
    }

    private func exportLibrary() {
        do {
            let data = try library.exportZip(projectID: libraryID)
            exportURL = exportToTemp(data, name: "vision-images.zip")
        } catch {
            errorText = "Экспорт не удался: \(error)"
        }
    }
}
