import AVFoundation
import SoundAnalysis
import Speech

/// Is someone speaking, or is it being sung? iOS's own sound recognition, 3 s at a time, averaged over about 15 s.
/// (On the New York Liturgy: the homily speech 0.8, sung 0.13; the chant speech 0.1–0.4, sung 0.5–0.8.)
final class TalkJudge: NSObject, SNResultsObserving {
    static let seconds = 3.0
    private(set) var speech = 0.0, sung = 0.0
    private var latest: (speech: Double, sung: Double)?

    var talking: Bool { speech > 0.4 && sung < 0.25 }
    var singing: Bool { sung > 0.45 && sung > speech }

    func reset() { speech = 0; sung = 0 }

    /// The next `seconds` of sound.
    func hear(_ samples: [Float]) {
        guard let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(LiveListener.rate), channels: 1, interleaved: false),
              let buffer = LiveAudio.pcm(samples, format),
              let request = try? SNClassifySoundRequest(classifierIdentifier: .version1) else { return }
        request.windowDuration = CMTime(seconds: Self.seconds, preferredTimescale: 1000)
        let analyzer = SNAudioStreamAnalyzer(format: format)
        latest = nil
        guard (try? analyzer.add(request, withObserver: self)) != nil else { return }
        analyzer.analyze(buffer, atAudioFramePosition: 0)
        analyzer.completeAnalysis()
        guard let l = latest else { return }
        speech += 0.25 * (l.speech - speech); sung += 0.25 * (l.sung - sung)
    }

    func request(_ request: SNRequest, didProduce result: SNResult) {
        guard let r = result as? SNClassificationResult else { return }
        func c(_ name: String) -> Double { r.classification(forIdentifier: name)?.confidence ?? 0 }
        latest = (c("speech"), max(c("singing"), c("choir_singing"), c("music")))
    }
}

/// English captions by iOS's own transcriber (iOS 26 and later, on the device; it downloads its English once).
@available(iOS 26, *)
@MainActor
final class TalkCaptioner {
    private var analyzer: SpeechAnalyzer?
    private var input: AsyncStream<AnalyzerInput>.Continuation?
    private var results: Task<Void, Never>?
    private var converter: AVAudioConverter?
    private var format: AVAudioFormat?

    private static func transcriber() -> SpeechTranscriber {
        SpeechTranscriber(locale: Locale(identifier: "en-US"), preset: .progressiveTranscription)
    }

    /// Gets the English ready ahead of time (a download the first time only). False: no captions on this phone for now.
    static func prepare() async -> Bool {
        guard SpeechTranscriber.isAvailable else { return false }
        do {
            if let r = try await AssetInventory.assetInstallationRequest(supporting: [transcriber()]) { try await r.downloadAndInstall() }
            return true
        } catch { return false }
    }

    /// `heard`: the words so far of the sentence being said, and whether they are final.
    func start(_ heard: @escaping @MainActor (String, Bool) -> Void) async -> Bool {
        let t = Self.transcriber()
        guard let f = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [t]),
              let from = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(LiveListener.rate), channels: 1, interleaved: false) else { return false }
        format = f
        converter = f == from ? nil : AVAudioConverter(from: from, to: f)
        let a = SpeechAnalyzer(modules: [t])
        let (stream, c) = AsyncStream<AnalyzerInput>.makeStream()
        results = Task {
            do { for try await r in t.results { heard(String(r.text.characters), r.isFinal) } } catch {}
        }
        do { try await a.start(inputSequence: stream) } catch { results?.cancel(); return false }
        analyzer = a; input = c
        return true
    }

    func hear(_ samples: [Float]) {
        guard let format, let from = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(LiveListener.rate), channels: 1, interleaved: false),
              let b = LiveAudio.pcm(samples, from) else { return }
        guard let converter else { input?.yield(AnalyzerInput(buffer: b)); return }
        let room = AVAudioFrameCount(Double(b.frameLength) * format.sampleRate / from.sampleRate) + 64
        guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: room) else { return }
        var given = false
        converter.convert(to: out, error: nil) { _, status in
            status.pointee = given ? .noDataNow : .haveData
            defer { given = true }
            return given ? nil : b
        }
        if out.frameLength > 0 { input?.yield(AnalyzerInput(buffer: out)) }
    }

    func stop() {
        input?.finish(); input = nil
        let a = analyzer, r = results
        analyzer = nil; results = nil
        Task { await a?.cancelAndFinishNow(); r?.cancel() }
    }

}

enum LiveAudio {
    static func pcm(_ s: [Float], _ f: AVAudioFormat) -> AVAudioPCMBuffer? {
        guard !s.isEmpty, let b = AVAudioPCMBuffer(pcmFormat: f, frameCapacity: AVAudioFrameCount(s.count)), let p = b.floatChannelData else { return nil }
        b.frameLength = AVAudioFrameCount(s.count)
        s.withUnsafeBufferPointer { p[0].update(from: $0.baseAddress!, count: s.count) }
        return b
    }
}
