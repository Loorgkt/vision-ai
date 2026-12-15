import Foundation
import Observation
import AVFoundation
import VisionCore

/// Озвучка ответов ассистента (AVSpeechSynthesizer).
/// Класс обычный (не @MainActor) — так требует AVSpeechSynthesizerDelegate;
/// делегатские колбэки приходят на поток создания синтезатора (главный).
@Observable
final class TextToSpeechController: NSObject, AVSpeechSynthesizerDelegate {
    private let synthesizer = AVSpeechSynthesizer()
    private let settings: SettingsStore

    var isSpeaking = false

    init(settings: SettingsStore) {
        self.settings = settings
        super.init()
        synthesizer.delegate = self
    }

    /// Озвучка включена (хранится в настройках).
    var isEnabled: Bool {
        get { settings.speakReplies }
        set {
            settings.speakReplies = newValue
            if !newValue { stop() }
        }
    }

    /// Скорость речи (0.25…0.75 в интерфейсе; 0.5 — по умолчанию).
    var rate: Double {
        get { settings.voiceRate }
        set { settings.voiceRate = newValue }
    }

    /// Озвучить текст (прерывая предыдущую речь). Ничего не делает, если озвучка выключена.
    func speak(_ text: String) {
        guard isEnabled else { return }
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard trimmed.count >= 2 else { return }

        stop()
        // Ограничение длины: синтез очень длинных текстов упирается в лимиты платформы.
        let chunk = String(trimmed.prefix(4000))
        let utterance = AVSpeechUtterance(string: chunk)
        utterance.rate = Float(max(0.1, min(1.0, settings.voiceRate)))
        utterance.voice = Self.bestVoice(for: chunk)
        synthesizer.speak(utterance)
    }

    func stop() {
        guard synthesizer.isSpeaking else { return }
        synthesizer.stopSpeaking(at: .immediate)
    }

    /// Подбор голоса: кириллица → русский, иначе локаль устройства, иначе первый подходящий.
    private static func bestVoice(for text: String) -> AVSpeechSynthesisVoice? {
        let language: String
        if text.contains(where: { $0.isCyrillic }) {
            language = "ru-RU"
        } else if text.contains(where: { $0.isLatin }) {
            let deviceLanguage = Locale.current.identifier // например, ru_RU или en_US
            language = deviceLanguage.replacingOccurrences(of: "_", with: "-")
        } else {
            language = Locale.current.identifier.replacingOccurrences(of: "_", with: "-")
        }

        let voices = AVSpeechSynthesisVoice.speechVoices()
        return voices.first { $0.language == language }
            ?? voices.first { $0.language.hasPrefix(String(language.prefix(2))) }
            ?? AVSpeechSynthesisVoice(language: language)
    }

    // MARK: - AVSpeechSynthesizerDelegate

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didStart utterance: AVSpeechUtterance) {
        isSpeaking = true
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didFinish utterance: AVSpeechUtterance) {
        isSpeaking = false
    }

    func speechSynthesizer(_ synthesizer: AVSpeechSynthesizer, didCancel utterance: AVSpeechUtterance) {
        isSpeaking = false
    }
}
