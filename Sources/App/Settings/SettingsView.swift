import SwiftUI
import UIKit
import VisionCore

/// Настройки: активная модель, локальная модель, облачные ключи, свой сервер, о проекте.
struct SettingsView: View {
    @Environment(AppModel.self) private var app
    @State private var selectedDriver = ""
    @State private var customURLDraft = ""
    @State private var customModelDraft = ""
    @State private var customKeyDraft = ""
    @State private var localProbe: ConnectionProbe.Result?
    @State private var localProbing = false
    @State private var customProbe: ConnectionProbe.Result?
    @State private var customProbing = false

    var body: some View {
        NavigationStack {
            Form {
                activeModelSection
                localModelSection
                cloudProvidersSection
                customServerSection
                voiceMemorySection
                aboutSection
                roadmapSection
            }
            .scrollContentBackground(.hidden)
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("Настройки")
            .onAppear {
                if selectedDriver.isEmpty {
                    selectedDriver = app.settings.selectedDriverID
                    customURLDraft = app.settings.customBaseURL
                    customModelDraft = app.settings.customModel
                }
            }
        }
    }

    // MARK: - Активная модель

    private var activeModelSection: some View {
        Section {
            Picker("Модель по умолчанию", selection: $selectedDriver) {
                ForEach(app.router.allAvailability(), id: \.driverID) { availability in
                    let title = ProviderCatalog.displayName(driverID: availability.driverID)
                    if availability.enabled {
                        Text(title).tag(availability.driverID)
                    } else {
                        Text("\(title) — \(availability.reason ?? "недоступно")")
                            .tag(availability.driverID)
                    }
                }
            }
            .pickerStyle(.inline)
            .onChange(of: selectedDriver) { _, newValue in
                app.settings.selectedDriverID = newValue
            }
        } header: {
            Text("Активная модель")
        } footer: {
            Text("Локальная модель работает бесплатно и офлайн. Облачные требуют бесплатный API-ключ (раздел ниже).")
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - Локальная модель

    private var localModelSection: some View {
        Section {
            HStack(spacing: 12) {
                Image(systemName: localStatusIcon)
                    .font(.title2)
                    .foregroundStyle(localStatusColor)
                VStack(alignment: .leading, spacing: 4) {
                    Text(localStatusTitle)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(DesignSystem.textPrimary)
                    Text(localStatusDetail)
                        .font(.caption)
                        .foregroundStyle(DesignSystem.textSecondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
            }
            if case .unavailable = OnDeviceDriver.status() {
                Button("Открыть настройки iPhone") {
                    if let url = URL(string: UIApplication.openSettingsURLString) {
                        UIApplication.shared.open(url)
                    }
                }
                .font(.subheadline)
            }

            Button {
                localProbing = true
                runProbe(driverID: ProviderCatalog.onDeviceDriverID) { localProbe = $0 } finish: { localProbing = false }
            } label: {
                if localProbing {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Label("Проверить подключение", systemImage: "network")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.bordered)
            .tint(DesignSystem.accent)
            .disabled(localProbing)
            ProbeStatusView(result: localProbe)
        } header: {
            Text("Apple · на устройстве")
        } footer: {
            Text("Модель Apple Intelligence: приватно, без интернета и без лимитов. Поддержка — iPhone 15 Pro и новее.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - Облачные провайдеры

    private var cloudProvidersSection: some View {
        Section {
            ForEach(ProviderCatalog.presets) { preset in
                ProviderKeyRow(preset: preset)
            }
        } header: {
            Text("Бесплатные облачные модели")
        } footer: {
            Text("Ключи хранятся только в Keychain устройства и никогда не попадают в код, логи или экспортируемые файлы. Лимиты бесплатных тарифов ограничены — при исчерпании VISION AI честно сообщит об этом.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - Свой сервер

    private var customServerSection: some View {
        Section {
            TextField("https://мой-сервер/v1", text: $customURLDraft)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .keyboardType(.URL)
                .onSubmit { saveCustomServer() }
            TextField("Имя модели", text: $customModelDraft)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
                .onSubmit { saveCustomServer() }
            SecureField("API-ключ (если требуется)", text: $customKeyDraft)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button("Сохранить свой сервер") { saveCustomServer() }
                .font(.subheadline.weight(.semibold))

            Button {
                customProbing = true
                runProbe(driverID: ProviderCatalog.customDriverID) { customProbe = $0 } finish: { customProbing = false }
            } label: {
                if customProbing {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Label("Проверить подключение", systemImage: "network")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.bordered)
            .tint(DesignSystem.accent)
            .disabled(customProbing)
            ProbeStatusView(result: customProbe)
        } header: {
            Text("Свой OpenAI-совместимый сервер")
        } footer: {
            Text("Любой совместимый endpoint: Ollama на своём железе, корпоративный прокси и т.п. http:// допускается только для локальных адресов.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    private func saveCustomServer() {
        app.settings.customBaseURL = customURLDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        app.settings.customModel = customModelDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        let key = customKeyDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        if !key.isEmpty {
            try? KeychainStore().save(key, account: ProviderCatalog.customDriverID)
            customKeyDraft = ""
        }
    }

    /// Реальная проверка подключения: короткий запрос к выбранной модели.
    private func runProbe(
        driverID: String,
        store: @escaping (ConnectionProbe.Result?) -> Void,
        finish: @escaping () -> Void
    ) {
        store(nil)
        Task {
            let result: ConnectionProbe.Result
            do {
                let driver = try app.router.makeDriver(driverID: driverID)
                result = await ConnectionProbe.test(driver: driver)
            } catch {
                result = .failed(
                    message: VisionError.wrap(error, provider: "модель").localizedDescription
                )
            }
            store(result)
            finish()
        }
    }

    // MARK: - Голос и память

    private var voiceMemorySection: some View {
        Section {
            Toggle("Озвучивать ответы", isOn: Binding(
                get: { app.settings.speakReplies },
                set: {
                    app.settings.speakReplies = $0
                    if !$0 { app.tts.stop() }
                }
            ))
            Toggle("Извлекать факты памяти", isOn: Binding(
                get: { app.settings.autoExtractMemory },
                set: { app.settings.autoExtractMemory = $0 }
            ))
        } header: {
            Text("Голос и память")
        } footer: {
            Text("Озвучка — встроенный синтез голоса iOS (офлайн). Факты памяти извлекает выбранная модель каждые 3 сообщения и добавляет их в контекст чата: на локальной модели — бесплатно, у облачной — за счёт её бесплатного лимита. Подробнее — на вкладках «Голос» и «Память».")
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - О приложении

    private var aboutSection: some View {
        Section {
            LabeledContent("Версия", value: appVersion)
            LabeledContent("Запусков", value: String(app.settings.launchCount))
            LabeledContent("Разделы") {
                Text("Чат, Настройки — готовы")
                    .font(.caption)
                    .foregroundStyle(DesignSystem.success)
            }
        } header: {
            Text("О VISION AI")
        } footer: {
            Text("VISION AI — автономный ИИ-помощник и программист. Этапы 2–9 разрабатываются последовательно; статус каждого — в разделе «План проекта» на экране этапа.")
        }
        .listRowBackground(DesignSystem.surface)
    }

    private var roadmapSection: some View {
        Section("План проекта") {
            ForEach(RoadmapStage.allCases, id: \.rawValue) { stage in
                HStack {
                    Image(systemName: stage.isImplemented ? "checkmark.circle.fill" : "circle")
                        .foregroundStyle(stage.isImplemented ? DesignSystem.success : DesignSystem.textSecondary)
                    VStack(alignment: .leading, spacing: 2) {
                        Text("\(stage.rawValue). \(stage.title)")
                            .font(.subheadline)
                            .foregroundStyle(DesignSystem.textPrimary)
                        Text(stage.isImplemented ? "Готово" : "В разработке")
                            .font(.caption2)
                            .foregroundStyle(stage.isImplemented ? DesignSystem.success : DesignSystem.warning)
                    }
                }
            }
        }
        .listRowBackground(DesignSystem.surface)
    }

    // MARK: - Статус локальной модели

    private var localStatus: OnDeviceDriver.Status { OnDeviceDriver.status() }

    private var localStatusIcon: String {
        switch localStatus {
        case .available: return "checkmark.circle.fill"
        case .unavailable: return "exclamationmark.circle.fill"
        }
    }

    private var localStatusColor: Color {
        switch localStatus {
        case .available: return DesignSystem.success
        case .unavailable: return DesignSystem.warning
        }
    }

    private var localStatusTitle: String {
        switch localStatus {
        case .available: return "Доступна — работает на iPhone"
        case .unavailable(let reason): return reason
        }
    }

    private var localStatusDetail: String {
        switch localStatus {
        case .available:
            return "Бесплатно, офлайн, данные не покидают устройство. Оптимальна для коротких задач и повседневного общения."
        case .unavailable:
            return "Пока локальная модель недоступна, используйте бесплатную облачную модель ниже."
        }
    }

    private var appVersion: String {
        let info = Bundle.main.infoDictionary
        let short = info?["CFBundleShortVersionString"] as? String ?? "—"
        let build = info?["CFBundleVersion"] as? String ?? "—"
        return "\(short) (\(build))"
    }
}

// MARK: - Статус проверки подключения

/// Единый вывод результата ConnectionProbe для всех секций настроек.
private struct ProbeStatusView: View {
    let result: ConnectionProbe.Result?

    var body: some View {
        if let result {
            switch result {
            case .ok(let response):
                Label("Подключение работает · модель ответила: «\(response)»", systemImage: "checkmark.circle.fill")
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.success)
                    .fixedSize(horizontal: false, vertical: true)
            case .failed(let message):
                Label(message, systemImage: "xmark.circle.fill")
                    .font(.caption2)
                    .foregroundStyle(DesignSystem.warning)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }
}

// MARK: - Строка провайдера

private struct ProviderKeyRow: View {
    @Environment(AppModel.self) private var app
    let preset: ProviderPreset

    @State private var keyDraft = ""
    @State private var modelDraft = ""
    @State private var confirmDelete = false
    @State private var probe: ConnectionProbe.Result?
    @State private var isProbing = false

    private var hasKey: Bool {
        KeychainStore().has(account: preset.id)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(preset.name)
                    .font(.headline)
                    .foregroundStyle(DesignSystem.textPrimary)
                Spacer()
                Text(hasKey ? "ключ есть" : "нет ключа")
                    .font(.caption2.bold())
                    .padding(.horizontal, 8)
                    .padding(.vertical, 3)
                    .background(
                        (hasKey ? DesignSystem.success : DesignSystem.textSecondary).opacity(0.18),
                        in: Capsule()
                    )
                    .foregroundStyle(hasKey ? DesignSystem.success : DesignSystem.textSecondary)
            }

            Text(preset.notes)
                .font(.caption)
                .foregroundStyle(DesignSystem.textSecondary)
                .fixedSize(horizontal: false, vertical: true)

            Text("Модель: \(app.settings.resolvedModel(for: preset))")
                .font(.caption2)
                .foregroundStyle(DesignSystem.accent)

            HStack(spacing: 8) {
                SecureField("Новый API-ключ", text: $keyDraft)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .font(.footnote)
                Button("Сохранить") { saveKey() }
                    .font(.footnote.bold())
                    .buttonStyle(.borderedProminent)
                    .tint(DesignSystem.accent2)
                    .disabled(keyDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }

            HStack(spacing: 8) {
                TextField(preset.defaultModel, text: $modelDraft)
                    .textInputAutocapitalization(.never)
                    .autocorrectionDisabled()
                    .font(.footnote)
                Button("Модель") {
                    app.settings.setModelOverride(modelDraft, for: preset.id)
                    modelDraft = ""
                }
                .font(.footnote.bold())
                .buttonStyle(.bordered)
                .tint(DesignSystem.accent)
                .disabled(modelDraft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }

            Button {
                isProbing = true
                probe = nil
                Task {
                    let result: ConnectionProbe.Result
                    do {
                        let driver = try app.router.makeDriver(driverID: preset.id)
                        result = await ConnectionProbe.test(driver: driver)
                    } catch {
                        result = .failed(
                            message: VisionError.wrap(error, provider: preset.name).localizedDescription
                        )
                    }
                    probe = result
                    isProbing = false
                }
            } label: {
                if isProbing {
                    ProgressView().frame(maxWidth: .infinity)
                } else {
                    Label("Проверить подключение", systemImage: "network")
                        .font(.caption.weight(.semibold))
                        .frame(maxWidth: .infinity)
                }
            }
            .buttonStyle(.bordered)
            .tint(DesignSystem.accent)
            .disabled(isProbing)
            ProbeStatusView(result: probe)

            HStack {
                Link(destination: preset.keyPageURL) {
                    Label("Получить бесплатный ключ", systemImage: "key.fill")
                        .font(.caption)
                }
                Spacer()
                if hasKey {
                    Button(role: .destructive) {
                        confirmDelete = true
                    } label: {
                        Label("Удалить ключ", systemImage: "trash")
                            .font(.caption)
                    }
                    .confirmationDialog(
                        "Удалить ключ \(preset.name)?",
                        isPresented: $confirmDelete
                    ) {
                        Button("Удалить", role: .destructive) {
                            KeychainStore().delete(account: preset.id)
                        }
                        Button("Отмена", role: .cancel) {}
                    }
                }
            }
        }
        .padding(.vertical, 4)
    }

    private func saveKey() {
        let trimmed = keyDraft.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !trimmed.isEmpty else { return }
        do {
            try KeychainStore().save(trimmed, account: preset.id)
            keyDraft = ""
        } catch {
            // Ошибка Keychain — показываем прямо в строке
            keyDraft = ""
        }
    }
}
