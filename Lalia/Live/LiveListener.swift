import AVFoundation
import Observation
import UIKit
import WhisperKit

/// A word Whisper heard, with when (seconds since listening began).
struct HeardWord: Sendable {
    let text: String
    let start: Double
    let end: Double
}

/// Listens to the microphone (or, for testing, plays a file in real time) and turns it into Greek words
/// with the on-device Whisper model (WhisperKit, Core ML), a few seconds behind the voice.
///
/// Streaming: every ~1.5 s the audio since `windowStart` (at most ~24 s) is transcribed again. A word is
/// *confirmed* (sent to `onWords`) once two passes in a row agree on it, so the tracker never gets a word
/// Whisper is still unsure of. When the window grows long, finished sentences are dropped from its start.
@MainActor
@Observable
final class LiveListener {
    enum State: Equatable { case idle, loading, listening, failed(String) }

    private(set) var state = State.idle
    /// Input level, 0…1.
    private(set) var level: Float = 0
    /// What Whisper hears but hasn't confirmed yet (shown faintly while searching).
    private(set) var tentative = ""
    /// Seconds of audio heard so far.
    private(set) var clock: Double = 0
    @ObservationIgnored var onWords: (([HeardWord]) -> Void)?
    /// Which lines the voice may be singing now, and how well each turned out to fit the sound up to a time (LineFitter).
    @ObservationIgnored var linesToFit: (() -> (service: String, lines: [LineFitter.Line])?)?
    @ObservationIgnored var onFits: (([LineFitter.Fit], Double, String) -> Void)?
    @ObservationIgnored private var fitter: LineFitter?
    /// Testing, or to go back to words only: `-liveFit NO`.
    static let fits = UserDefaults.standard.object(forKey: "liveFit") == nil || UserDefaults.standard.bool(forKey: "liveFit")
    /// Also save the microphone's sound here (LiveCapture: keeping Live listening for training).
    /// Set before `start`.
    @ObservationIgnored var recordTo: ChunkWriter?

    enum Source { case microphone, file(URL) }

    static let rate = 16_000
    private static let maxWindow = 24.0          // s: past this, all but the last sentence are confirmed
    private static let passEvery = 1.5           // s of new audio between passes

    private var whisper: WhisperKit?
    @ObservationIgnored private var loadingTask: Task<WhisperKit, Error>?
    var isReady: Bool { whisper != nil }
    @ObservationIgnored private let buffer = SampleBuffer()
    @ObservationIgnored private let engine = AVAudioEngine()
    @ObservationIgnored private var loop: Task<Void, Never>?
    @ObservationIgnored private var fitLoop: Task<Void, Never>?
    @ObservationIgnored private var feeder: Task<Void, Never>?
    @ObservationIgnored private var meter: Timer?
    @ObservationIgnored private var windowStart = 0
    @ObservationIgnored private var previous: [HeardWord] = []
    @ObservationIgnored private var emitted = 0

    // MARK: model

    /// Where the Core ML model is: bundled as `WhisperModel/`, or copied to Documents/whisper/models/
    /// (tools/to_coreml.py makes it; small-2 preferred).
    static func modelFolder() -> URL? {
        if let b = Bundle.main.url(forResource: "WhisperModel", withExtension: nil) { return b }
        let d = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("whisper/models")
        let names = ((try? FileManager.default.contentsOfDirectory(atPath: d.path)) ?? []).filter { !$0.hasPrefix(".") }
        let pick = UserDefaults.standard.string(forKey: "liveModel").flatMap { names.contains($0) ? $0 : nil }
            ?? ["small-2", "small-1"].first(where: names.contains) ?? names.sorted().last
        return pick.map { d.appendingPathComponent($0) }
    }

    static var hasModel: Bool { modelFolder() != nil }

    private func loadModel() async throws -> WhisperKit {
        if let w = whisper { return w }
        if let t = loadingTask { return try await t.value }      // already on its way (prepare)
        let t = Task { try await self.makeModel() }
        loadingTask = t
        defer { loadingTask = nil }
        let w = try await t.value
        whisper = w
        return w
    }

    /// Nothing is downloaded: the model is on the device. The first load after installing the app, or
    /// updating iOS, is slow (~35 s) while Core ML fits the model to the phone; iOS then keeps the result.
    /// `prewarm` does that one piece at a time, to need less memory, but doubles every later load, so it is
    /// only for that first time.
    private func makeModel() async throws -> WhisperKit {
        guard let folder = Self.modelFolder() else { throw ListenError.noModel }
        let key = "livePreparedModel"
        let stamp = [folder.lastPathComponent, Bundle.main.bundlePath, UIDevice.current.systemVersion].joined(separator: "|")
        let first = UserDefaults.standard.string(forKey: key) != stamp
        let config = WhisperKitConfig(modelFolder: folder.path, tokenizerFolder: folder, verbose: false,
                                      logLevel: .error, prewarm: first, load: true, download: false)
        let began = Date()
        Self.note("loading \(folder.lastPathComponent), first \(first)")
        let w: WhisperKit
        do { w = try await WhisperKit(config) } catch { Self.note("failed: \(error)"); throw error }
        UserDefaults.standard.set(stamp, forKey: key)
        Self.note(String(format: "ready in %.1f s", Date().timeIntervalSince(began)))
        if Self.fits {
            // Afterwards and by itself: Lalia listens by words alone until it is there.
            Task {
                let began = Date()
                let f = await LineFitter(folder: folder, whisper: w)
                guard self.whisper === w else { return }
                fitter = f
                Self.note(String(format: "line fitting \(f != nil ? "ready" : "not available") in %.1f s", Date().timeIntervalSince(began)))
            }
        }
        return w
    }

    /// Debug builds: how long loading takes, in Documents/whisper/loads.txt (read it with devicectl).
    private static func note(_ line: String) {
        #if DEBUG
        let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("whisper/loads.txt")
        let old = (try? String(contentsOf: url, encoding: .utf8)) ?? ""
        let new = (old + "\(Date().formatted(date: .omitted, time: .standard)) \(line)\n").suffix(4000)
        try? String(new).write(to: url, atomically: true, encoding: .utf8)
        #endif
    }

    /// Load the model ahead of time (the Live tab is open), so tapping the ear starts at once.
    func prepare() {
        guard whisper == nil, loadingTask == nil, Self.hasModel else { return }
        Task { _ = try? await loadModel() }
    }

    enum ListenError: LocalizedError {
        case noModel, noInput, noPermission
        var errorDescription: String? {
            switch self {
            case .noModel: "The listening model isn’t on this device yet."
            case .noInput: "The microphone isn’t available. Close other apps that use audio and try again."
            case .noPermission: "Lalia needs the microphone to hear the service. Turn it on in Settings › Lalia."
            }
        }
    }

    // MARK: start / stop

    func start(_ source: Source = .microphone) async {
        guard state != .listening, state != .loading else { return }
        state = .loading
        do {
            let w = try await loadModel()
            reset()
            switch source {
            case .microphone:
                guard await AVAudioApplication.requestRecordPermission() else { throw ListenError.noPermission }
                try startMicrophone()
            case .file(let url):
                try startFile(url)
            }
            state = .listening
            UIApplication.shared.isIdleTimerDisabled = true
            meter = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { _ in
                MainActor.assumeIsolated {
                    self.level = self.buffer.level
                    self.clock = Double(self.buffer.total) / Double(Self.rate)
                }
            }
            loop = Task { await self.run(w) }
            fitLoop = Task { await self.fitLines() }
        } catch {
            state = .failed(error.localizedDescription)
        }
    }

    func stop() {
        loop?.cancel(); loop = nil
        fitLoop?.cancel(); fitLoop = nil
        feeder?.cancel(); feeder = nil
        meter?.invalidate(); meter = nil
        if engine.isRunning {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        level = 0
        tentative = ""
        if state == .listening || state == .loading { state = .idle }
        UIApplication.shared.isIdleTimerDisabled = false
        AudioSession.activate()
    }

    /// Frees the model's memory (~600 MB); the next start loads it again.
    func unload() {
        stop()
        whisper = nil; fitter = nil
    }

    private func reset() {
        buffer.reset()
        windowStart = 0; previous = []; emitted = 0; tentative = ""; clock = 0
    }

    private func startMicrophone() throws {
        ChantPlayer.shared.stop()
        SpeechController.shared.stop()
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        try session.setActive(true)
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0,
              let out = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: Double(Self.rate), channels: 1,
                                      interleaved: false),
              let conv = AVAudioConverter(from: format, to: out) else { throw ListenError.noInput }
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 4096, format: format,
                         block: Self.tapBlock(Resampler(converter: conv, out: out), buffer, recordTo))
        engine.prepare()
        try engine.start()
    }

    private nonisolated static func tapBlock(_ r: Resampler, _ b: SampleBuffer, _ w: ChunkWriter?) -> AVAudioNodeTapBlock {
        { buffer, _ in
            w?.write(buffer)
            if let s = r.convert(buffer) { b.append(s) }
        }
    }

    /// Testing: plays a file into the buffer at `-liveSpeed` × real time (default 1).
    private func startFile(_ url: URL) throws {
        let samples = try AudioProcessor.loadAudioAsFloatArray(fromPath: url.path)
        let speed = max(0.25, UserDefaults.standard.double(forKey: "liveSpeed").nonZero ?? 1)
        let b = buffer
        feeder = Task.detached {
            let step = Self.rate / 10
            var i = 0
            while i < samples.count, !Task.isCancelled {
                b.append(Array(samples[i..<min(i + step, samples.count)]))
                i += step
                try? await Task.sleep(for: .milliseconds(Int(100 / speed)))
            }
        }
    }

    // MARK: streaming

    private func run(_ w: WhisperKit) async {
        let options = DecodingOptions(task: .transcribe, language: "el",
                                      temperatureFallbackCount: 0,   // fallback turns repetitive chant into noise
                                      usePrefillPrompt: true, skipSpecialTokens: true, withoutTimestamps: false)
        var lastPass = 0
        while !Task.isCancelled {
            let end = buffer.total
            guard end - lastPass >= Int(Self.passEvery * Double(Self.rate)), end - windowStart >= Self.rate else {
                try? await Task.sleep(for: .milliseconds(200))
                continue
            }
            lastPass = end
            let audio = buffer.slice(from: windowStart, to: end)
            let results = (try? await w.transcribe(audioArray: audio, decodeOptions: options)) ?? []
            guard !Task.isCancelled else { break }
            absorb(results.flatMap(\.segments), end: end)
        }
    }

    /// Fitting lines goes on beside the listening , in its own task, so it never
    /// holds the words up. A phone that is too slow at it looks less often; far too slow, and it stops.
    private func fitLines() async {
        while fitter == nil, !Task.isCancelled { try? await Task.sleep(for: .seconds(1)) }
        guard let fitter, !Task.isCancelled else { return }
        var last = 0, slow = 0
        let need = Int(LineFitter.seconds * Double(Self.rate))
        while !Task.isCancelled {
            let now = buffer.total
            let wait = max(LineFitter.every, 2 * fitter.took)
            guard now >= need, now - last >= Int(wait * Double(Self.rate)), let ask = linesToFit?() else {
                try? await Task.sleep(for: .milliseconds(300))
                continue
            }
            last = now
            let fits = await fitter.fit(buffer.slice(from: now - need, to: now), ask.lines, in: ask.service)
            guard !Task.isCancelled else { break }
            let late = Double(buffer.total - now) / Double(Self.rate)
            Self.note(String(format: "%.0f s: fitted %d lines in %.2f s", Double(now) / Double(Self.rate), ask.lines.count, fitter.took))
            slow = late > 10 ? slow + 1 : 0
            if slow >= 3 { Self.note("line fitting is too slow here: stopped"); break }
            if late < 10 { onFits?(fits, Double(now) / Double(Self.rate), ask.service) }
        }
    }

    /// One pass's segments (times from windowStart): confirm the words this pass and the last agree on.
    private func absorb(_ segments: [TranscriptionSegment], end: Int) {
        let t0 = Double(windowStart) / Double(Self.rate)
        let tEnd = Double(end) / Double(Self.rate)
        var segs: [(words: [HeardWord], end: Double)] = []
        for s in segments {
            let text = s.text.replacingOccurrences(of: #"<\|[^|]*\|>"#, with: " ", options: .regularExpression)
            let ws = text.split(whereSeparator: \.isWhitespace).map(String.init)
            guard !ws.isEmpty else { continue }
            let a = min(t0 + Double(s.start), tEnd), b = min(max(t0 + Double(s.end), a), tEnd)
            let step = (b - a) / Double(ws.count)       // no word times from the model: spread them evenly
            segs.append((ws.enumerated().map { k, w in
                HeardWord(text: w, start: a + step * Double(k), end: a + step * Double(k + 1))
            }, b))
        }
        let hyp = segs.flatMap(\.words)
        let winLen = tEnd - t0
        let forced = winLen >= Self.maxWindow

        var agree = 0
        while agree < min(previous.count, hyp.count),
              LiveTracker.sound(previous[agree].text) == LiveTracker.sound(hyp[agree].text) { agree += 1 }
        var upTo = agree
        if forced { upTo = segs.count > 1 ? hyp.count - (segs.last?.words.count ?? 0) : hyp.count }
        if upTo > emitted {
            onWords?(Array(hyp[emitted..<upTo]))
            emitted = upTo
        }
        tentative = hyp.dropFirst(emitted).map(\.text).joined(separator: " ")

        // Drop finished sentences from the window's start (keep some context unless forced).
        var count = 0
        var cut: (words: Int, time: Double)?
        for (i, s) in segs.enumerated() {
            count += s.words.count
            if count <= emitted && (i < segs.count - 1 || forced) { cut = (count, s.end) }
        }
        if let cut, winLen > 8 || forced {
            windowStart = max(windowStart, min(end, Int(cut.time * Double(Self.rate))))
            emitted -= cut.words
            previous = Array(hyp.dropFirst(cut.words))
        } else if hyp.isEmpty && winLen > 8 || forced {
            windowStart = max(windowStart, end - 2 * Self.rate)   // nothing usable: keep only the last 2 s
            previous = []; emitted = 0
        } else {
            previous = hyp
        }
        buffer.trim(before: min(windowStart, end - Int(LineFitter.seconds + 6) * Self.rate))
    }
}

private extension Double {
    var nonZero: Double? { self == 0 ? nil : self }
}

/// 16 kHz mono samples since listening began; older audio is dropped once the window has passed it.
final class SampleBuffer: @unchecked Sendable {
    private let lock = NSLock()
    private var samples: [Float] = []
    private var dropped = 0
    private var _level: Float = 0

    var total: Int { lock.withLock { dropped + samples.count } }
    var level: Float { lock.withLock { _level } }

    func reset() { lock.withLock { samples = []; dropped = 0; _level = 0 } }

    func append(_ s: [Float]) {
        var sum: Float = 0
        for x in s { sum += x * x }
        let rms = s.isEmpty ? 0 : (sum / Float(s.count)).squareRoot()
        lock.withLock {
            samples.append(contentsOf: s)
            _level = max(min(1, rms * 8), _level * 0.85)
        }
    }

    func slice(from a: Int, to b: Int) -> [Float] {
        lock.withLock {
            let lo = max(0, a - dropped), hi = min(samples.count, b - dropped)
            return lo < hi ? Array(samples[lo..<hi]) : []
        }
    }

    func trim(before a: Int) {
        lock.withLock {
            let n = min(samples.count, a - dropped)
            if n > Int(LiveListener.rate) * 5 {          // in batches, not every pass
                samples.removeFirst(n)
                dropped += n
            }
        }
    }
}

/// Converts microphone buffers to 16 kHz mono. Runs on the audio thread.
final class Resampler: @unchecked Sendable {
    private let converter: AVAudioConverter
    private let out: AVAudioFormat

    init(converter: AVAudioConverter, out: AVAudioFormat) {
        self.converter = converter
        self.out = out
    }

    func convert(_ input: AVAudioPCMBuffer) -> [Float]? {
        let ratio = out.sampleRate / input.format.sampleRate
        let cap = AVAudioFrameCount(Double(input.frameLength) * ratio) + 32
        guard let buf = AVAudioPCMBuffer(pcmFormat: out, frameCapacity: cap) else { return nil }
        var given = false
        var error: NSError?
        converter.convert(to: buf, error: &error) { _, status in
            if given { status.pointee = .noDataNow; return nil }
            given = true
            status.pointee = .haveData
            return input
        }
        guard error == nil, let ch = buf.floatChannelData else { return nil }
        return Array(UnsafeBufferPointer(start: ch[0], count: Int(buf.frameLength)))
    }
}
