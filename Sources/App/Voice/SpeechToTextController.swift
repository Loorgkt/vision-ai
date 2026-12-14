#if canImport(Speech)
import Foundation
import Observation
import Speech
import AVFoundation

/// Голосовой ввод: распознавание речи системным движком Apple (SFSpeechRecognizer).
/// Без имитаций: реальные разрешения, реальный аудиодвижок, честные состояния ошибок.
@MainActor
@Observable
final class SpeechToTextController {
    enum State: Equatable {
        case idle
        case listening
        /// Причина, по которой слушать нельзя (разрешения, оборудование, сбой).
        case unavailable(String)
    }

    var state: State = .idle
    /// Последний распознанный текст (частичный или финальный).
    var transcript = ""

    private let recognizer: SFSpeechRecognizer?
    private let audioEngine = AVAudioEngine()
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?

    init() {
        let locale = Locale.current
        self.recognizer =
            SFSpeechRecognizer(locale: locale)
            ?? SFSpeechRecognizer(locale: Locale(identifier: "ru-RU"))
            ?? SFSpeechRecognizer(locale: Locale(identifier: "en-US"))
    }

    var isListening: Bool {
        if case .listening = state { return true }
        return false
    }

    var unavailableReason: String? {
        if case .unavailable(let reason) = state { return reason }
        return nil
    }

    func toggle() {
        if isListening {
            stop()
        } else {
            Task { await start() }
        }
    }

    func start() async {
        guard !isListening else { return }

        guard let recognizer, recognizer.isAvailable else {
            state = .unavailable("Распознавание речи недоступно на этом устройстве.")
            return
        }

        switch await Self.requestSpeechAuthorization() {
        case .authorized:
            break
        case .denied, .restricted:
            state = .unavailable(
                "Доступ к распознаванию речи запрещён. Разрешите его в Настройках iPhone: Конфиденциальность → Распознавание речи."
            )
            return
        case .notDetermined:
            state = .unavailable("Разрешение на распознавание речи не получено — попробуйте ещё раз.")
            return
        @unknown default:
            state = .unavailable("Неизвестный статус разрешения распознавания речи.")
            return
        }

        let microphoneGranted = await AVAudioApplication.requestRecordPermission()
        guard microphoneGranted else {
            state = .unavailable(
                "Нет доступа к микрофону. Разрешите микрофон в Настройках iPhone: Конфиденциальность → Микрофон."
            )
            return
        }

        let session = AVAudioSession.sharedInstance()
        do {
            try session.setCategory(.playAndRecord, mode: .default, options: [.duckOthers, .defaultToSpeaker])
            try session.setActive(true)
        } catch {
            state = .unavailable("Не удалось настроить звуковую сессию: \(error.localizedDescription)")
            return
        }

        transcript = ""
        let request = SFSpeechAudioBufferRecognitionRequest()
        request.shouldReportPartialResults = true
        request.addsPunctuation = false
        self.request = request

        task = recognizer.recognitionTask(with: request) { [weak self] result, error in
            Task { @MainActor in
                guard let self else { return }
                if let result {
                    self.transcript = result.bestTranscription.formattedString
                    if result.isFinal, self.isListening {
                        // Модель сама завершила фразу — аккуратно останавливаемся.
                        self.finishEngine()
                        self.state = .idle
                    }
                }
                if let error {
                    // Своя остановка тоже приходит сюда с ошибкой — показываем причину,
                    // только если мы действительно ещё слушали.
                    if self.isListening {
                        self.finishEngine()
                        self.state = .unavailable("Распознавание прервано: \(error.localizedDescription)")
                    }
                }
            }
        }

        let input = audioEngine.inputNode
        let format = input.outputFormat(forBus: 0)
        input.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            request.append(buffer)
        }
        audioEngine.prepare()
        do {
            try audioEngine.start()
            state = .listening
        } catch {
            finishEngine()
            state = .unavailable("Не удалось запустить микрофон: \(error.localizedDescription)")
        }
    }

    /// Остановить прослушивание; распознанный текст остаётся в `transcript`.
    func stop() {
        guard isListening else { return }
        finishEngine()
        state = .idle
    }

    /// Очистить текст (после вставки в чат).
    func clearTranscript() {
        transcript = ""
    }

    // MARK: - Внутренее

    private func finishEngine() {
        if audioEngine.isRunning {
            audioEngine.inputNode.removeTap(onBus: 0)
            audioEngine.stop()
        }
        request?.endAudio()
        request = nil
        task?.cancel()
        task = nil
    }

    private static func requestSpeechAuthorization() async -> SFSpeechRecognizerAuthorizationStatus {
        await withCheckedContinuation { continuation in
            SFSpeechRecognizer.requestAuthorization { status in
                continuation.resume(returning: status)
            }
        }
    }
}
#else
import Foundation
import Observation

/// Запасной вариант (платформа без Speech): честное «недоступно», без имитации.
@MainActor
@Observable
final class SpeechToTextController {
    enum State: Equatable {
        case idle
        case listening
        case unavailable(String)
    }

    var state: State = .unavailable("Распознавание речи недоступно на этой платформе.")
    var transcript = ""
    var isListening: Bool { false }
    var unavailableReason: String? {
        if case .unavailable(let reason) = state { return reason }
        return nil
    }
    func toggle() {}
    func start() async {}
    func stop() {}
    func clearTranscript() { transcript = "" }
}
#endif
