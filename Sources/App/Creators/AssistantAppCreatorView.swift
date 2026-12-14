import SwiftUI
import VisionCore
import VisionCreators

// MARK: - AI App Creator (специализированные ассистенты)

struct AssistantAppCreatorView: View {
    @Environment(AppModel.self) private var app

    @State private var name = ""
    @State private var role = ""
    @State private var systemPrompt = ""
    @State private var greeting = ""
    @State private var accentHex = "#4F8CFF"
    @State private var memoryEnabled = true
    @State private var preferredModel = ""
    @State private var suggestedPrompts: [String] = []
    @State private var newSuggestion = ""

    @State private var busy = false
    @State private var statusText: String?
    @State private var errorText: String?
    @State private var testResult: AssistantAppTester.Result?
    @State private var exportURL: URL?

    private var spec: AssistantAppSpec {
        AssistantAppSpec(
            name: name,
            role: role,
            systemPrompt: systemPrompt,
            preferredDriverID: nil,
            preferredModel: preferredModel.trimmingCharacters(in: .whitespaces).isEmpty ? nil : preferredModel,
            memoryEnabled: memoryEnabled,
            ui: AssistantAppSpec.UIHints(
                greeting: greeting,
                suggestedPrompts: suggestedPrompts,
                accentColorHex: accentHex
            )
        )
    }

    private var problems: [String] {
        guard !name.isEmpty || !systemPrompt.isEmpty else { return [] }
        return AppSpecValidator.validate(spec)
    }

    var body: some View {
        List {
            if let errorText {
                Section { Text(errorText).font(.footnote).foregroundStyle(DesignSystem.danger) }
            }
            if let statusText {
                Section { Text(statusText).font(.footnote).foregroundStyle(DesignSystem.success) }
            }

            Section {
                TextField("Название (например: Тренер по фитнесу)", text: $name)
                TextField("Роль (одной строкой)", text: $role)
                TextField("Модель (пусто = активная в Настройках)", text: $preferredModel)
            } header: {
                Text("Идентификация")
            }

            Section {
                TextEditor(text: $systemPrompt)
                    .frame(minHeight: 120)
                    .font(.system(.footnote, design: .monospaced))
                Text("Минимум 20 символов инструкции — из неё ассистент строит поведение.")
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.textSecondary)
            } header: {
                Text("Системный промпт")
            }

            Section {
                TextField("Приветствие", text: $greeting)
                Toggle("Использовать долговременную память", isOn: $memoryEnabled)
                TextField("Акцентный цвет #RRGGBB", text: $accentHex)
            } header: {
                Text("Поведение и интерфейс")
            }

            Section {
                ForEach(Array(suggestedPrompts.enumerated()), id: \.offset) { index, item in
                    Text(item)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textPrimary)
                }
                .onDelete { suggestedPrompts.remove(atOffsets: $0) }
                HStack {
                    TextField("Новая подсказка", text: $newSuggestion)
                    Button("Добавить") {
                        let trimmed = newSuggestion.trimmingCharacters(in: .whitespaces)
                        guard !trimmed.isEmpty, suggestedPrompts.count < 8 else { return }
                        suggestedPrompts.append(trimmed)
                        newSuggestion = ""
                    }
                    .font(.caption.bold())
                    .disabled(newSuggestion.trimmingCharacters(in: .whitespaces).isEmpty)
                }
                Text("Не более 8 подсказок.")
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.textSecondary)
            } header: {
                Text("Подсказки в UI")
            }

            if !problems.isEmpty {
                Section("Проверка спецификации") {
                    ForEach(problems, id: \.self) { problem in
                        Text("• \(problem)")
                            .font(.caption)
                            .foregroundStyle(DesignSystem.warning)
                    }
                }
            }

            if let testResult {
                Section("Тест модели") {
                    HStack {
                        Image(systemName: testResult.passed ? "checkmark.circle.fill" : "xmark.circle.fill")
                            .foregroundStyle(testResult.passed ? DesignSystem.success : DesignSystem.danger)
                        Text(testResult.passed ? "Ответ получен" : "Тест не пройден")
                            .font(.subheadline.weight(.medium))
                    }
                    Text(testResult.replyPreview)
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textPrimary)
                    Text(testResult.detail)
                        .font(.caption)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }

            Section("Действия") {
                Button {
                    runTest()
                } label: {
                    Label("Протестировать реальным запросом", systemImage: "testtube.2")
                }
                .disabled(busy || !problems.isEmpty || name.isEmpty)

                if let exportURL {
                    ShareLink(item: exportURL) {
                        Label("Экспорт ZIP определения", systemImage: "square.and.arrow.up")
                    }
                } else {
                    Button {
                        exportBundle()
                    } label: {
                        Label("Экспорт ZIP определения", systemImage: "square.and.arrow.up")
                    }
                    .disabled(busy || !problems.isEmpty)
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle("AI App Creator")
        .onChange(of: spec) { _, _ in
            exportURL = nil
            testResult = nil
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

    private func runTest() {
        busy = true
        statusText = nil
        errorText = nil
        Task {
            do {
                try AppSpecValidator.assertValid(spec)
                let driver = try app.router.makeSelectedDriver()
                let result = try await AssistantAppTester().test(spec: spec, driver: driver)
                testResult = result
                statusText = result.passed ? "Ассистент отвечает корректно." : nil
            } catch {
                errorText = "Тест не удался: \(error)"
            }
            busy = false
        }
    }

    private func exportBundle() {
        busy = true
        errorText = nil
        Task {
            do {
                try AppSpecValidator.assertValid(spec)
                let data = try AssistantAppExporter.zip(spec: spec)
                exportURL = exportToTemp(data, name: "\(name)-assistant.zip")
                statusText = "Определение экспортировано (\(data.count) байт)."
            } catch {
                errorText = "Экспорт не удался: \(error)"
            }
            busy = false
        }
    }
}
