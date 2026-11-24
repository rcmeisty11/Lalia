import AVFoundation
import Observation
import UIKit

/// Records from the microphone into a folder of AAC chunks (`chunk-000.m4a`, `chunk-001.m4a`, …),
/// each up to five minutes long. A crash, a full disk or a dead battery loses at most the chunk
/// being written, which matters when someone records a whole 90-minute service.
///
/// Keeps recording with the screen locked (the app has the `audio` background mode).
@MainActor
@Observable
final class FieldRecorder {
    enum State { case idle, recording, finished }

    private(set) var state = State.idle
    /// Seconds of audio recorded so far (display only; use `position` for tags).
    private(set) var elapsed: TimeInterval = 0
    /// Input level, 0…1, for the meter.
    private(set) var level: Float = 0
    /// Set if recording stopped on its own (for example, the disk filled up).
    private(set) var problem: String?

    static let chunkSeconds: Double = 300

    @ObservationIgnored private let engine = AVAudioEngine()
    @ObservationIgnored private var writer: ChunkWriter?
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private var observers: [NSObjectProtocol] = []

    enum RecordError: LocalizedError {
        case noInput
        var errorDescription: String? {
            "The microphone isn’t available. Close other apps that use audio and try again."
        }
    }

    static func requestPermission() async -> Bool {
        await AVAudioApplication.requestRecordPermission()
    }

    /// Exact position in the recording, in seconds. Used to time-stamp tags.
    var position: TimeInterval { writer?.seconds ?? elapsed }

    func start(in folder: URL) throws {
        ChantPlayer.shared.stop()
        SpeechController.shared.stop()
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        try session.setActive(true)

        let w = ChunkWriter(folder: folder, chunkSeconds: Self.chunkSeconds)
        writer = w
        do {
            try startEngine()
        } catch {
            writer = nil
            AudioSession.activate()
            throw error
        }
        elapsed = 0
        problem = nil
        state = .recording
        UIApplication.shared.isIdleTimerDisabled = true
        timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { _ in
            MainActor.assumeIsolated { self.tick() }
        }
        observe()
    }

    func stop() {
        guard state == .recording else { return }
        engine.inputNode.removeTap(onBus: 0)
        engine.stop()
        writer?.close()
        elapsed = writer?.seconds ?? elapsed
        timer?.invalidate()
        timer = nil
        observers.forEach(NotificationCenter.default.removeObserver)
        observers = []
        level = 0
        state = .finished
        UIApplication.shared.isIdleTimerDisabled = false
        AudioSession.activate()
    }

    private func startEngine() throws {
        let input = engine.inputNode
        let format = input.outputFormat(forBus: 0)
        guard format.sampleRate > 0, format.channelCount > 0, let w = writer else { throw RecordError.noInput }
        input.removeTap(onBus: 0)
        input.installTap(onBus: 0, bufferSize: 4096, format: format, block: Self.tapBlock(w))
        engine.prepare()
        try engine.start()
    }

    /// Built outside the main actor: the tap runs on an audio thread.
    private nonisolated static func tapBlock(_ w: ChunkWriter) -> AVAudioNodeTapBlock {
        { buffer, _ in w.write(buffer) }
    }

    private func observe() {
        let nc = NotificationCenter.default
        // A phone call stops the engine; carry on when it ends.
        observers.append(nc.addObserver(forName: AVAudioSession.interruptionNotification, object: nil, queue: .main) { note in
            let ended = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt) == AVAudioSession.InterruptionType.ended.rawValue
            MainActor.assumeIsolated {
                guard ended, self.state == .recording else { return }
                try? AVAudioSession.sharedInstance().setActive(true)
                try? self.startEngine()
            }
        })
        // Plugging in a mic or headphones changes the input format; the writer starts a new chunk.
        observers.append(nc.addObserver(forName: .AVAudioEngineConfigurationChange, object: engine, queue: .main) { _ in
            MainActor.assumeIsolated {
                guard self.state == .recording else { return }
                try? self.startEngine()
            }
        })
    }

    private func tick() {
        guard let w = writer else { return }
        elapsed = w.seconds
        level = w.level
        if let failure = w.failure {
            problem = failure
            stop()
        }
    }
}

/// Writes microphone buffers to rolling AAC files. Called from the audio tap thread.
final class ChunkWriter: @unchecked Sendable {
    private let lock = NSLock()
    private let folder: URL
    private let chunkSeconds: Double
    private var file: AVAudioFile?
    private var index = 0
    private var framesInChunk: AVAudioFramePosition = 0
    private var total: Double = 0
    private var lastLevel: Float = 0
    private var error: String?
    private var closed = false

    init(folder: URL, chunkSeconds: Double) {
        self.folder = folder
        self.chunkSeconds = chunkSeconds
    }

    var seconds: Double { lock.withLock { total } }
    var level: Float { lock.withLock { lastLevel } }
    var failure: String? { lock.withLock { error } }

    func write(_ buffer: AVAudioPCMBuffer) {
        lock.lock()
        defer { lock.unlock() }
        guard !closed, error == nil, buffer.frameLength > 0 else { return }
        let format = buffer.format
        let full = framesInChunk >= AVAudioFramePosition(chunkSeconds * format.sampleRate)
        if file == nil || full || file?.processingFormat != format {
            file = nil   // releasing an AVAudioFile finishes writing it
            do {
                file = try open(format)
            } catch {
                self.error = "Lalia couldn’t save the recording. Your phone may be out of storage."
                return
            }
        }
        do {
            try file?.write(from: buffer)
        } catch {
            file = nil
            self.error = "Recording stopped because the phone couldn’t save any more audio. Your phone may be out of storage."
            return
        }
        framesInChunk += AVAudioFramePosition(buffer.frameLength)
        total += Double(buffer.frameLength) / format.sampleRate
        lastLevel = Self.meter(buffer)
    }

    func close() {
        lock.withLock {
            file = nil
            closed = true
        }
    }

    private func open(_ format: AVAudioFormat) throws -> AVAudioFile {
        let url = folder.appendingPathComponent(String(format: "chunk-%03d.m4a", index))
        index += 1
        framesInChunk = 0
        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatMPEG4AAC,
            AVSampleRateKey: format.sampleRate,
            AVNumberOfChannelsKey: format.channelCount,
            AVEncoderAudioQualityKey: AVAudioQuality.high.rawValue,
        ]
        return try AVAudioFile(forWriting: url, settings: settings,
                               commonFormat: format.commonFormat, interleaved: format.isInterleaved)
    }

    /// Loudness of the buffer, 0…1 on a 50 dB scale.
    private static func meter(_ buffer: AVAudioPCMBuffer) -> Float {
        guard let data = buffer.floatChannelData?[0] else { return 0 }
        let n = Int(buffer.frameLength)
        var sum: Float = 0
        for i in 0..<n { sum += data[i] * data[i] }
        let rms = (sum / Float(max(n, 1))).squareRoot()
        let db = 20 * log10(max(rms, 1e-6))
        return max(0, min(1, (db + 50) / 50))
    }
}
