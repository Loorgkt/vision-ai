import SwiftUI
import VisionCore

/// Шесть разделов из ТЗ. Готовые разделы — рабочие; остальные — честные заглушки
/// с описанием этапа (без фиктивных кнопок и демонстрационных функций).
struct RootView: View {
    @Environment(AppModel.self) private var app
    /// Активная вкладка (0 = чат) — используется для перехода «Голос → Чат».
    @State private var selectedTab = 0

    var body: some View {
        TabView(selection: $selectedTab) {
            ChatView()
                .tabItem { Label("Чат", systemImage: "bubble.left.and.bubble.right.fill") }
                .tag(0)

            DevHubView()
                .tabItem { Label("Разработка", systemImage: "hammer.fill") }
                .tag(1)

            CreatorHubView()
                .tabItem { Label("Проекты", systemImage: "folder.fill") }
                .tag(2)

            MemoryView()
                .tabItem { Label("Память", systemImage: "brain.head.profile") }
                .tag(3)

            VoiceView()
                .tabItem { Label("Голос", systemImage: "mic.fill") }
                .tag(4)

            SettingsView()
                .tabItem { Label("Настройки", systemImage: "gearshape.fill") }
                .tag(5)
        }
        .tint(DesignSystem.accent)
        .background(DesignSystem.background.ignoresSafeArea())
        .onAppear {
            // Очередь задач платформы: запускаем один раз (идемпотентно).
            app.platform.start()
        }
        .onChange(of: app.pendingVoiceText) { _, newValue in
            // «Вставить в чат» с экрана голоса → открываем чат.
            if newValue != nil {
                selectedTab = 0
            }
        }
        .overlay(alignment: .top) {
            if let warning = app.startupWarning {
                StartupWarningBanner(text: warning)
            }
        }
    }
}

private struct StartupWarningBanner: View {
    let text: String

    var body: some View {
        Text(text)
            .font(.caption2)
            .foregroundStyle(.white)
            .padding(.horizontal, 12)
            .padding(.vertical, 6)
            .background(DesignSystem.warning.opacity(0.9), in: Capsule())
            .padding(.top, 4)
    }
}

/// Честная заглушка этапа: что это, когда появится, что уже сделано.
struct RoadmapPlaceholderView: View {
    let stage: RoadmapStage

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 20) {
                    Image(systemName: symbolName)
                        .font(.system(size: 56, weight: .light))
                        .foregroundStyle(DesignSystem.headerGradient)
                        .padding(.top, 32)

                    Text("Этап \(stage.rawValue): \(stage.title)")
                        .font(.title2.bold())
                        .foregroundStyle(DesignSystem.textPrimary)
                        .multilineTextAlignment(.center)

                    Text(statusBadge)
                        .font(.caption.bold())
                        .padding(.horizontal, 12)
                        .padding(.vertical, 6)
                        .background(
                            (stage.isImplemented ? DesignSystem.success : DesignSystem.warning).opacity(0.18),
                            in: Capsule()
                        )
                        .foregroundStyle(stage.isImplemented ? DesignSystem.success : DesignSystem.warning)

                    Text(stage.summary)
                        .font(.body)
                        .foregroundStyle(DesignSystem.textSecondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 8)

                    VStack(alignment: .leading, spacing: 10) {
                        Text("План проекта")
                            .font(.subheadline.bold())
                            .foregroundStyle(DesignSystem.textPrimary)
                        ForEach(RoadmapStage.allCases, id: \.rawValue) { item in
                            HStack(spacing: 10) {
                                Image(systemName: item.isImplemented ? "checkmark.circle.fill" : "circle")
                                    .foregroundStyle(item.isImplemented ? DesignSystem.success : DesignSystem.textSecondary)
                                Text("\(item.rawValue). \(item.title)")
                                    .font(.footnote)
                                    .foregroundStyle(
                                        item == stage ? DesignSystem.textPrimary : DesignSystem.textSecondary
                                    )
                                Spacer()
                                if item == stage {
                                    Image(systemName: "arrow.right.circle.fill")
                                        .foregroundStyle(DesignSystem.accent)
                                }
                            }
                        }
                    }
                    .padding()
                    .background(DesignSystem.surface, in: RoundedRectangle(cornerRadius: DesignSystem.cornerRadius))
                    .padding(.horizontal)

                    Text("Раздел станет интерактивным, когда этап будет реализован и протестирован. Фиктивные кнопки здесь не создаются.")
                        .font(.caption2)
                        .foregroundStyle(DesignSystem.textSecondary)
                        .multilineTextAlignment(.center)
                        .padding(.horizontal, 24)
                        .padding(.bottom, 24)
                }
                .frame(maxWidth: .infinity)
            }
            .background(DesignSystem.backgroundGradient.ignoresSafeArea())
            .navigationTitle("VISION AI")
            .navigationBarTitleDisplayMode(.inline)
        }
    }

    private var statusBadge: String {
        stage.isImplemented ? "Реализовано" : "В разработке — Этап \(stage.rawValue)"
    }

    private var symbolName: String {
        switch stage {
        case .developer: return "hammer.fill"
        case .projects: return "folder.fill"
        case .memory: return "brain.head.profile"
        case .voice: return "mic.fill"
        case .foundation: return "sparkles"
        case .testing: return "checkmark.shield.fill"
        case .agents: return "person.3.fill"
        case .aiProducts: return "cpu.fill"
        case .polish: return "gearshape.2.fill"
        }
    }
}
