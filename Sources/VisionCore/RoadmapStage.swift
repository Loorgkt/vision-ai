import Foundation

/// Этапы разработки VISION AI (по порядку из ТЗ).
/// Используется в разделах-заглушках: показываем честный статус, а не фиктивные кнопки.
public enum RoadmapStage: Int, CaseIterable, Sendable {
    case foundation = 1
    case memory = 2
    case voice = 3
    case developer = 4
    case projects = 5
    case testing = 6
    case agents = 7
    case aiProducts = 8
    case polish = 9

    public var title: String {
        switch self {
        case .foundation: return "Основа: чат и модели"
        case .memory: return "Долговременная память"
        case .voice: return "Голосовое общение"
        case .developer: return "AI Developer Engine"
        case .projects: return "Управление проектами"
        case .testing: return "Тесты и автоисправление"
        case .agents: return "Система AI-агентов"
        case .aiProducts: return "Создание сложных ИИ"
        case .polish: return "Оптимизация и безопасность"
        }
    }

    public var summary: String {
        switch self {
        case .foundation:
            return "Каркас приложения, чат с потоковыми ответами, локальная модель Apple и бесплатные облачные модели, настройки и хранение истории."
        case .memory:
            return "Долговременная память: предпочтения, факты о проектах, поиск по прошлым разговорам, просмотр и редактирование памяти."
        case .voice:
            return "Распознавание речи, голосовые ответы, прерывание ответа, настройка голоса и скорости."
        case .developer:
            return "Автономный программист: план → код → тесты → анализ → исправление → повтор. Песочницы JavaScript и Python на устройстве."
        case .projects:
            return "Список проектов, структура файлов, история версий, отчёты тестов, экспорт готовых результатов."
        case .testing:
            return "Автоматические тесты сгенерированного кода и циклическое исправление ошибок Debugger-ролью."
        case .agents:
            return "Роли Planner, Architect, Developer, Debugger, Tester, Researcher, Reviewer и координация главным VISION AI."
        case .aiProducts:
            return "AI Application Generator, инструменты для Roblox, Video AI и создание других ИИ-систем по описанию пользователя."
        case .polish:
            return "Оптимизация памяти и батареи, безопасность, Evaluations, финальное тестирование по чек-листу готовности."
        }
    }

    public var isImplemented: Bool {
        switch self {
        case .foundation: return true   // Этап 1: чат, модели, история, CI
        case .memory: return true       // Этап 2: MemoryStore + FTS5 + извлечение фактов + экран
        case .voice: return true        // Этап 2: SFSpeechRecognizer + AVSpeechSynthesizer + экран
        default: return false
        }
    }
}
