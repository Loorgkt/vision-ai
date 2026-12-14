import SwiftUI
import VisionCore

/// Пузырь сообщения: пользователь — справа с акцентным градиентом, ассистент — слева.
struct MessageBubbleView: View {
    let message: ChatMessage
    var isStreaming: Bool = false

    var body: some View {
        HStack {
            if message.role == .user { Spacer(minLength: 40) }

            VStack(alignment: message.role == .user ? .trailing : .leading, spacing: 4) {
                Text(displayText)
                    .font(.body)
                    .foregroundStyle(message.role == .user ? .white : DesignSystem.textPrimary)
                    .textSelection(.enabled)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 10)
                    .background(background)
                    .clipShape(RoundedRectangle(cornerRadius: DesignSystem.cornerRadius))

                HStack(spacing: 6) {
                    if let modelName = message.modelName, message.role == .assistant {
                        Text(modelName)
                            .font(.caption2)
                            .foregroundStyle(DesignSystem.textSecondary)
                    }
                    if isStreaming {
                        Text("генерация…")
                            .font(.caption2)
                            .foregroundStyle(DesignSystem.accent)
                    }
                }
            }

            if message.role == .assistant { Spacer(minLength: 40) }
        }
    }

    private var displayText: String {
        if isStreaming {
            return message.content + " ▍"
        }
        return message.content
    }

    private var background: AnyShapeStyle {
        if message.role == .user {
            return AnyShapeStyle(DesignSystem.buttonGradient)
        }
        return AnyShapeStyle(DesignSystem.surfaceRaised)
    }
}
