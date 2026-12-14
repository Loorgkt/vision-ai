import SwiftUI

/// Единая тёмная «футуристическая» тема VISION AI.
enum DesignSystem {
    // Палитра
    static let background = Color(red: 0.039, green: 0.055, blue: 0.078)   // почти чёрный с синевой
    static let surface = Color(red: 0.078, green: 0.098, blue: 0.133)
    static let surfaceRaised = Color(red: 0.110, green: 0.133, blue: 0.180)
    static let accent = Color(red: 0.30, green: 0.84, blue: 1.00)           // cyan-свечение
    static let accent2 = Color(red: 0.61, green: 0.47, blue: 1.00)          // фиолет
    static let textPrimary = Color(red: 0.91, green: 0.93, blue: 0.97)
    static let textSecondary = Color(red: 0.55, green: 0.60, blue: 0.67)
    static let danger = Color(red: 1.00, green: 0.42, blue: 0.42)
    static let success = Color(red: 0.35, green: 0.85, blue: 0.55)
    static let warning = Color(red: 1.00, green: 0.76, blue: 0.35)

    static var headerGradient: LinearGradient {
        LinearGradient(colors: [accent, accent2], startPoint: .leading, endPoint: .trailing)
    }

    static var buttonGradient: LinearGradient {
        LinearGradient(colors: [Color(red: 0.16, green: 0.66, blue: 1.0), accent2],
                       startPoint: .topLeading, endPoint: .bottomTrailing)
    }

    static var backgroundGradient: LinearGradient {
        LinearGradient(
            colors: [background, Color(red: 0.055, green: 0.075, blue: 0.12)],
            startPoint: .top, endPoint: .bottom
        )
    }

    // Скругления и отступы
    static let cornerRadius: CGFloat = 16
    static let smallCornerRadius: CGFloat = 10
    static let spacing: CGFloat = 12
}
