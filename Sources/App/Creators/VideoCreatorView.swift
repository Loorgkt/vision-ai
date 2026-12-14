import SwiftUI
import VisionCore
import VisionCreators

/// Этап 4: раздел «Проекты» — четыре специализированных креатора.
struct CreatorHubView: View {
    var body: some View {
        NavigationStack {
            List {
                Section {
                    NavigationLink {
                        VideoCreatorView()
                    } label: {
                        hubRow(
                            icon: "film.fill",
                            title: "Video AI Creator",
                            subtitle: "Клипы, переходы, эффекты, субтитры, ИИ-монтаж, экспорт-манифест"
                        )
                    }
                    NavigationLink {
                        RobloxCreatorView()
                    } label: {
                        hubRow(
                            icon: "cube.fill",
                            title: "Roblox AI Creator",
                            subtitle: "Концепты и карты, Lua-скрипты, проверка, ИИ-разработка, экспорт Rojo"
                        )
                    }
                    NavigationLink {
                        ImageCreatorView()
                    } label: {
                        hubRow(
                            icon: "photo.fill",
                            title: "Image AI Creator",
                            subtitle: "Генерация по описанию, стили, варианты, библиотека, экспорт"
                        )
                    }
                    NavigationLink {
                        AssistantAppCreatorView()
                    } label: {
                        hubRow(
                            icon: "person.crop.circle.badge.checkmark",
                            title: "AI App Creator",
                            subtitle: "Спец-ассистенты: спецификация, память, тест модели, экспорт"
                        )
                    }
                } header: {
                    Text("Создание с помощью ИИ")
                } footer: {
                    Text("Каждый креатор работает с реальными модулями платформы; ключи моделей — в Настройках (Keychain).")
                        .font(.caption)
                }
            }
            .scrollContentBackground(.hidden)
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("Проекты")
        }
    }

    private func hubRow(icon: String, title: String, subtitle: String) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.title3)
                .foregroundStyle(DesignSystem.headerGradient)
                .frame(width: 36)
            VStack(alignment: .leading, spacing: 3) {
                Text(title)
                    .font(.body.weight(.medium))
                    .foregroundStyle(DesignSystem.textPrimary)
                Text(subtitle)
                    .font(.caption)
                    .foregroundStyle(DesignSystem.textSecondary)
            }
        }
        .padding(.vertical, 4)
    }
}

// MARK: - Video AI Creator

struct VideoCreatorView: View {
    @Environment(AppModel.self) private var app
    @State private var projects: [CreatorManifest] = []
    @State private var errorText: String?
    @State private var showCreate = false
    @State private var newName = ""

    var body: some View {
        List {
            if let errorText {
                Section {
                    Text(errorText).font(.footnote).foregroundStyle(DesignSystem.warning)
                }
            }
            if projects.isEmpty {
                Section {
                    Text("Создайте проект: добавляйте клипы, собирайте таймлайн с переходами и эффектами, вставляйте субтитры SRT, планируйте монтаж через ИИ и экспортируйте манифест для рендера.")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
            }
            ForEach(projects, id: \.id) { manifest in
                NavigationLink {
                    VideoProjectDetailView(projectID: manifest.id, title: manifest.name)
                } label: {
                    Text(manifest.name)
                        .foregroundStyle(DesignSystem.textPrimary)
                }
                .listRowBackground(DesignSystem.surface)
            }
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle("Video AI")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button { showCreate = true } label: { Image(systemName: "plus") }
            }
        }
        .sheet(isPresented: $showCreate) {
            NavigationStack {
                Form {
                    Section("Название") {
                        TextField("Мой видео-проект", text: $newName)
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
                                _ = try app.platform.creatorStore.createProject(name: newName, kind: "video")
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
            projects = try app.platform.creatorStore.listProjects().filter { $0.kind == "video" }
            errorText = nil
        } catch {
            errorText = "Не удалось загрузить проекты: \(error)"
        }
    }
}

struct VideoProjectDetailView: View {
    @Environment(AppModel.self) private var app
    let projectID: String
    let title: String

    @State private var timeline: VideoTimeline = VideoTimeline(clips: [])
    @State private var subtitlesText = ""
    @State private var subtitleInfo: String?
    @State private var aiRequest = ""
    @State private var statusText: String?
    @State private var errorText: String?
    @State private var validationProblems: [String] = []
    @State private var busy = false
    @State private var showAddClip = false
    @State private var newClipName = ""
    @State private var newClipDuration = "10"
    @State private var exportURL: URL?

    var body: some View {
        List {
            if let errorText {
                Section { Text(errorText).font(.footnote).foregroundStyle(DesignSystem.danger) }
            }
            if let statusText {
                Section { Text(statusText).font(.footnote).foregroundStyle(DesignSystem.success) }
            }

            Section {
                LabeledContent("Длительность", value: formatDuration(timeline.totalDuration()))
                LabeledContent("Клипы", value: "\(timeline.clips.count)")
                LabeledContent("Сегменты", value: "\(timeline.segments.count)")
                LabeledContent("Разрешение", value: "\(timeline.width)×\(timeline.height) @\(timeline.fps)fps")
            } header: {
                Text("Таймлайн")
            } footer: {
                Text("Экспортируется только манифест; импорт видеофайлов и рендер в приложении пока не реализованы.")
                    .font(.caption)
            }

            Section("Клипы") {
                ForEach(timeline.clips, id: \.id) { clip in
                    HStack {
                        Text(clip.name)
                            .foregroundStyle(DesignSystem.textPrimary)
                        Spacer()
                        Text(formatDuration(clip.duration))
                            .font(.caption)
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                }
                .onDelete(perform: deleteClips)
                Button {
                    showAddClip = true
                } label: {
                    Label("Добавить клип", systemImage: "plus")
                }
                .disabled(busy)
            }

            Section("Сегменты и переходы") {
                if timeline.segments.isEmpty {
                    Text("Сегментов нет — добавьте клипы или составьте план через ИИ.")
                        .font(.footnote)
                        .foregroundStyle(DesignSystem.textSecondary)
                }
                ForEach(Array(timeline.segments.enumerated()), id: \.offset) { index, segment in
                    VStack(alignment: .leading, spacing: 6) {
                        Text("Сегмент \(index + 1): \(timeline.clip(id: segment.clipID)?.name ?? segment.clipID)")
                            .font(.footnote.weight(.medium))
                            .foregroundStyle(DesignSystem.textPrimary)
                        Text("\(formatDuration(segment.startInClip)) → \(formatDuration(segment.endInClip))")
                            .font(.caption)
                            .foregroundStyle(DesignSystem.textSecondary)
                        Picker("Переход", selection: Binding(
                            get: { segment.transitionAfter },
                            set: { newValue in
                                guard index < timeline.segments.count else { return }
                                timeline.segments[index].transitionAfter = newValue
                                persistTimeline()
                            }
                        )) {
                            Text("Склейка").tag(TransitionKind.cut)
                            Text("Кроссфейд").tag(TransitionKind.crossfade)
                            Text("Раствор").tag(TransitionKind.dissolve)
                            Text("Шторка").tag(TransitionKind.wipeLeft)
                        }
                        .pickerStyle(.segmented)
                    }
                    .padding(.vertical, 4)
                }
            }

            Section("Субтитры (SRT)") {
                if let subtitleInfo {
                    Text(subtitleInfo)
                        .font(.caption)
                        .foregroundStyle(DesignSystem.success)
                }
                TextEditor(text: $subtitlesText)
                    .frame(minHeight: 80)
                    .font(.system(.footnote, design: .monospaced))
                Button("Применить субтитры") { applySubtitles() }
                    .disabled(busy)
            }

            Section("ИИ-монтаж") {
                TextField("Например: склей первые два клипа, добавь кроссфейд и субтитры", text: $aiRequest, axis: .vertical)
                    .lineLimit(2...4)
                Button {
                    runAIPlan()
                } label: {
                    Label("Составить план монтажа", systemImage: "sparkles")
                }
                .disabled(busy || aiRequest.trimmingCharacters(in: .whitespaces).isEmpty)
            }

            Section("Проверка и экспорт") {
                Button {
                    validateTimeline()
                } label: {
                    Label("Проверить таймлайн", systemImage: "checkmark.shield")
                }
                ForEach(validationProblems, id: \.self) { problem in
                    Text("• \(problem)")
                        .font(.caption)
                        .foregroundStyle(DesignSystem.danger)
                }
                if let exportURL {
                    ShareLink(item: exportURL) {
                        Label("Экспорт манифеста (JSON)", systemImage: "square.and.arrow.up")
                    }
                } else {
                    Button {
                        prepareExport()
                    } label: {
                        Label("Экспорт манифеста (JSON)", systemImage: "square.and.arrow.up")
                    }
                    .disabled(busy || timeline.segments.isEmpty)
                }
            }
        }
        .scrollContentBackground(.hidden)
        .background(DesignSystem.backgroundGradient.ignoresSafeArea())
        .navigationTitle(title)
        .navigationBarTitleDisplayMode(.inline)
        .onAppear { load() }
        .onChange(of: timeline) { _, _ in exportURL = nil }
        .onChange(of: subtitlesText) { _, _ in exportURL = nil }
        .overlay(alignment: .bottom) {
            if busy {
                ProgressView("Выполняется…")
                    .padding(12)
                    .background(DesignSystem.surfaceRaised, in: Capsule())
                    .padding(.bottom, 24)
            }
        }
        .sheet(isPresented: $showAddClip) {
            NavigationStack {
                Form {
                    Section("Клип") {
                        TextField("Название", text: $newClipName)
                        TextField("Длительность (сек)", text: $newClipDuration)
                            .keyboardType(.decimalPad)
                    }
                }
                .scrollContentBackground(.hidden)
                .background(DesignSystem.backgroundGradient.ignoresSafeArea())
                .navigationTitle("Новый клип")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Отмена") { showAddClip = false }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Добавить") { addClip() }
                            .disabled(newClipName.trimmingCharacters(in: .whitespaces).isEmpty)
                    }
                }
            }
        }
    }

    // MARK: - Данные

    private func load() {
        do {
            let store = app.platform.creatorStore
            if let existing = try? store.readJSON(projectID: projectID, path: "timeline.json", as: VideoTimeline.self) {
                timeline = existing
            }
            subtitlesText = (try? store.readText(projectID: projectID, path: "subtitles.srt")) ?? ""
            errorText = nil
        } catch {
            errorText = "Не удалось загрузить проект: \(error)"
        }
    }

    private func persistTimeline() {
        do {
            try app.platform.creatorStore.saveJSON(projectID: projectID, path: "timeline.json", value: timeline)
        } catch {
            errorText = "Не удалось сохранить таймлайн: \(error)"
        }
    }

    private func addClip() {
        guard let duration = Double(newClipDuration.replacingOccurrences(of: ",", with: ".")),
              duration > 0 else {
            errorText = "Длительность должна быть положительным числом."
            return
        }
        let clip = VideoClip(
            id: "clip-\(UUID().uuidString.prefix(6))",
            name: newClipName,
            duration: duration
        )
        timeline.clips.append(clip)
        timeline.segments.append(TimelineSegment(
            clipID: clip.id, startInClip: 0, endInClip: duration
        ))
        newClipName = ""
        newClipDuration = "10"
        showAddClip = false
        persistTimeline()
    }

    private func deleteClips(at offsets: IndexSet) {
        let removedIDs = offsets.map { timeline.clips[$0].id }
        timeline.clips.remove(atOffsets: offsets)
        timeline.segments.removeAll { removedIDs.contains($0.clipID) }
        persistTimeline()
    }

    private func applySubtitles() {
        do {
            if subtitlesText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                subtitleInfo = nil
                try? app.platform.creatorStore.saveFile(projectID: projectID, path: "subtitles.srt", text: "")
                return
            }
            let track = try SRT.parse(subtitlesText)
            try app.platform.creatorStore.saveFile(projectID: projectID, path: "subtitles.srt", text: subtitlesText)
            subtitleInfo = "Субтитры применены: \(track.cues.count) реплик."
            errorText = nil
        } catch {
            errorText = "Ошибка SRT: \(error)"
            subtitleInfo = nil
        }
    }

    private func runAIPlan() {
        busy = true
        statusText = nil
        let request = aiRequest
        Task {
            do {
                guard !timeline.clips.isEmpty else {
                    errorText = "Сначала добавьте клипы — план строится по ним."
                    busy = false
                    return
                }
                let driver = try app.router.makeSelectedDriver()
                let plan = try await AIEditPlanner().plan(
                    driver: driver, clips: timeline.clips, request: request
                )
                timeline = plan.timeline
                persistTimeline()
                if let srt = plan.subtitlesSRT, !srt.isEmpty {
                    subtitlesText = srt
                    applySubtitles()
                }
                statusText = "План монтажа применён: \(plan.summary)"
                aiRequest = ""
                validationProblems = VideoValidator.validate(timeline)
            } catch {
                errorText = "Ошибка плана: \(error)"
            }
            busy = false
        }
    }

    private func validateTimeline() {
        validationProblems = VideoValidator.validate(timeline)
        if validationProblems.isEmpty {
            statusText = "Таймлайн валиден."
            errorText = nil
        }
    }

    private func prepareExport() {
        busy = true
        Task {
            do {
                let srt = subtitlesText.trimmingCharacters(in: .whitespacesAndNewlines)
                let plan = EditPlan(
                    summary: "экспорт из редактора",
                    timeline: timeline,
                    subtitlesSRT: srt.isEmpty ? nil : srt
                )
                let manifest = try VideoExportBuilder.build(plan: plan, outputName: title)
                let encoder = JSONEncoder()
                encoder.dateEncodingStrategy = .iso8601
                encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
                let data = try encoder.encode(manifest)
                exportURL = exportToTemp(data, name: "\(title)-manifest.json")
                statusText = "Манифест экспортирован (\(data.count) байт). Рендер видео в приложении пока не реализован."
            } catch {
                errorText = "Экспорт не удался: \(error)"
            }
            busy = false
        }
    }

    private func formatDuration(_ t: TimeInterval) -> String {
        String(format: "%.1f с", t)
    }
}
