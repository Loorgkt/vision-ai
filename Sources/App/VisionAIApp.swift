import Foundation
import SwiftUI
import VisionCore

/// Корневая модель приложения: сервисы, открытые один раз.
@MainActor
@Observable
final class AppModel {
    let router: ModelRouter
    let settings: SettingsStore
    let conversations: ConversationRepository
    /// Некритичные проблемы старта (например, не удалось открыть постоянную БД — работаем во временной).
    let startupWarning: String?

    init(
        router: ModelRouter,
        settings: SettingsStore,
        conversations: ConversationRepository,
        startupWarning: String?
    ) {
        self.router = router
        self.settings = settings
        self.conversations = conversations
        self.startupWarning = startupWarning
    }

    static func make() -> AppModel {
        let settings = SettingsStore()
        let router = ModelRouter(settings: settings)
        settings.launchCount += 1

        do {
            let db = try AppDatabase.openDefault()
            return AppModel(
                router: router,
                settings: settings,
                conversations: ConversationRepository(db: db),
                startupWarning: nil
            )
        } catch {
            // Честная деградация: диалоги работают, но не переживают перезапуск.
            let warning = "Постоянная база недоступна (\(error.localizedDescription)). История не сохранится после закрытия."
            guard let memoryDB = try? SQLiteDB(path: ":memory:") else {
                // Абсолютный крайний случай — приложение не должно упасть на старте.
                fatalError("Ни постоянная, ни временная БД недоступны: \(error)")
            }
            return AppModel(
                router: router,
                settings: settings,
                conversations: ConversationRepository(db: memoryDB),
                startupWarning: warning
            )
        }
    }
}

@main
struct VisionAIApp: App {
    @State private var appModel = AppModel.make()

    var body: some Scene {
        WindowGroup {
            RootView()
                .environment(appModel)
                .preferredColorScheme(.dark)
        }
    }
}
