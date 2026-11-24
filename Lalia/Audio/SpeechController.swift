import AVFoundation
import Observation

/// Identifies one word within a reading context (an NT book or a liturgy section).
struct WordRef: Hashable {
    let context: String
    let index: Int
}

/// Speaks Greek with the on-device voice and reports which word is being spoken.
@MainActor
@Observable
final class SpeechController: NSObject {
    static let shared = SpeechController()

    /// Word the user tapped (stays highlighted until another tap).
    var selected: WordRef?
    /// Word currently being spoken.
    var speaking: WordRef?
    var isSpeaking = false

    @ObservationIgnored private let synth = AVSpeechSynthesizer()
    /// For the current utterance: (UTF-16 range in spoken string, word index).
    @ObservationIgnored private var wordRanges: [(NSRange, Int)] = []
    @ObservationIgnored private var context = ""
    @ObservationIgnored private var queue: [(context: String, words: [(Int, String)])] = []
    @ObservationIgnored private var current: AVSpeechUtterance?

    override init() {
        super.init()
        synth.delegate = self
    }

    // MARK: Settings

    static let voiceKey = "voiceIdentifier"
    static let rateKey = "speechRate"

    static var greekVoices: [AVSpeechSynthesisVoice] {
        AVSpeechSynthesisVoice.speechVoices()
            .filter { $0.language.hasPrefix("el") }
            .sorted { ($0.quality.rawValue, $0.name) > ($1.quality.rawValue, $1.name) }
    }

    private var voice: AVSpeechSynthesisVoice? {
        if let id = UserDefaults.standard.string(forKey: Self.voiceKey),
           let v = AVSpeechSynthesisVoice(identifier: id) { return v }
        return Self.greekVoices.first ?? AVSpeechSynthesisVoice(language: "el-GR")
    }

    private var rate: Float {
        let r = UserDefaults.standard.object(forKey: Self.rateKey) as? Double ?? 0.42
        return Float(r)
    }

    // MARK: Speaking

    /// Speak a run of words (one sentence). `words` pairs each context index with its text.
    func speak(context: String, words: [(Int, String)], selecting tapped: Int? = nil) {
        stop()
        ChantPlayer.shared.pause()
        if let tapped { selected = WordRef(context: context, index: tapped) }
        queue = [(context, words)]
        speakNext()
    }

    /// Speak several sentences in order (continuous reading).
    func speakSequence(context: String, sentences: [[(Int, String)]]) {
        stop()
        ChantPlayer.shared.pause()
        queue = sentences.filter { !$0.isEmpty }.map { (context, $0) }
        speakNext()
    }

    func stop() {
        queue.removeAll()
        current = nil
        if synth.isSpeaking { synth.stopSpeaking(at: .immediate) }
        speaking = nil
        isSpeaking = false
    }

    private func speakNext() {
        guard !queue.isEmpty else { isSpeaking = false; speaking = nil; return }
        let item = queue.removeFirst()
        AudioSession.activate()
        var text = ""
        var ranges: [(NSRange, Int)] = []
        for (idx, w) in item.words {
            let spoken = GreekText.monotonic(w)
            if !text.isEmpty { text += " " }
            let loc = (text as NSString).length
            text += spoken
            ranges.append((NSRange(location: loc, length: (spoken as NSString).length), idx))
        }
        wordRanges = ranges
        context = item.context
        let u = AVSpeechUtterance(string: text)
        u.voice = voice
        u.rate = rate
        u.postUtteranceDelay = 0.15
        current = u
        isSpeaking = true
        synth.speak(u)
    }

    fileprivate func willSpeak(_ range: NSRange, of u: AVSpeechUtterance) {
        guard u === current else { return }
        // Pick the word whose span contains the start of the range the synthesizer reports.
        if let hit = wordRanges.first(where: { NSLocationInRange(range.location, $0.0) || $0.0.location >= range.location }) {
            speaking = WordRef(context: context, index: hit.1)
        }
    }

    fileprivate func didFinish(_ u: AVSpeechUtterance) {
        guard u === current else { return }
        current = nil
        speaking = nil
        speakNext()
    }
}

extension SpeechController: AVSpeechSynthesizerDelegate {
    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, willSpeakRangeOfSpeechString r: NSRange, utterance u: AVSpeechUtterance) {
        let box = UncheckedBox(u)
        DispatchQueue.main.async { MainActor.assumeIsolated { self.willSpeak(r, of: box.value) } }
    }
    nonisolated func speechSynthesizer(_ s: AVSpeechSynthesizer, didFinish u: AVSpeechUtterance) {
        let box = UncheckedBox(u)
        DispatchQueue.main.async { MainActor.assumeIsolated { self.didFinish(box.value) } }
    }
}

struct UncheckedBox<T>: @unchecked Sendable { let value: T; init(_ v: T) { value = v } }

enum AudioSession {
    @MainActor static func activate() {
        let s = AVAudioSession.sharedInstance()
        try? s.setCategory(.playback, mode: .spokenAudio)
        try? s.setActive(true)
    }
}
