import AVFoundation
import Observation
import UIKit

/// Records a reading or chant from the microphone into a temporary AAC file.
/// The file is only kept if the user saves it (see `ChantStore.adoptRecording`).
@MainActor
@Observable
final class ChantRecorder: NSObject {
    enum State { case idle, recording, finished }

    private(set) var state = State.idle
    /// Length of the recording so far (or in total, once finished).
    private(set) var elapsed: TimeInterval = 0
    /// Input level, 0…1, for the meter.
    private(set) var level: Float = 0

    let fileURL = FileManager.default.temporaryDirectory.appendingPathComponent("lalia-recording.m4a")

    @ObservationIgnored private var recorder: AVAudioRecorder?
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private var interruptionObserver: NSObjectProtocol?

    enum RecordError: LocalizedError {
        case couldNotStart
        var errorDescription: String? { "The microphone couldn’t start recording. Close other apps that use audio and try again." }
    }

    static func requestPermission() async -> Bool {
        await AVAudioApplication.requestRecordPermission()
    }

    /// Precise position in the recording, used for marks.
    var exactTime: TimeInterval { recorder?.currentTime ?? elapsed }

    func start() throws {
        ChantPlayer.shared.stop()
        SpeechController.shared.stop()
        let session = AVAudioSession.sharedInstance()
        try session.setCategory(.playAndRecord, mode: .default, options: [.defaultToSpeaker])
        try session.setActive(true)
        try? FileManager.default.removeItem(at: fileURL)

        let settings: [String: Any] = [
            AVFormatIDKey: kAudioFormatMPEG4AAC,
            AVSampleRateKey: 44_100,
            AVNumberOfChannelsKey: 1,
            AVEncoderBitRateKey: 96_000,
            AVEncoderAudioQualityKey: AVAudioQuality.high.rawValue,
        ]
        let r = try AVAudioRecorder(url: fileURL, settings: settings)
        r.delegate = self
        r.isMeteringEnabled = true
        guard r.record() else {
            AudioSession.activate()
            throw RecordError.couldNotStart
        }
        recorder = r
        elapsed = 0
        state = .recording
        UIApplication.shared.isIdleTimerDisabled = true   // keep the screen on during long services
        timer = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { _ in
            MainActor.assumeIsolated { self.tick() }
        }
        // A phone call pauses the recorder; carry on recording when it ends.
        interruptionObserver = NotificationCenter.default.addObserver(
            forName: AVAudioSession.interruptionNotification, object: nil, queue: .main
        ) { note in
            let ended = (note.userInfo?[AVAudioSessionInterruptionTypeKey] as? UInt) == AVAudioSession.InterruptionType.ended.rawValue
            MainActor.assumeIsolated {
                if ended, self.state == .recording { _ = self.recorder?.record() }
            }
        }
    }

    func stop() {
        guard let r = recorder else { return }
        elapsed = r.currentTime
        r.stop()
        finish()
    }

    /// Throw the recording away and go back to the start.
    func discard() {
        if state == .recording {
            recorder?.stop()
            finish()
        }
        try? FileManager.default.removeItem(at: fileURL)
        elapsed = 0
        state = .idle
    }

    private func finish() {
        timer?.invalidate()
        timer = nil
        if let o = interruptionObserver { NotificationCenter.default.removeObserver(o) }
        interruptionObserver = nil
        recorder = nil
        level = 0
        state = .finished
        UIApplication.shared.isIdleTimerDisabled = false
        AudioSession.activate()
    }

    private func tick() {
        guard let r = recorder else { return }
        r.updateMeters()
        level = max(0, min(1, (r.averagePower(forChannel: 0) + 50) / 50))
        elapsed = r.currentTime
    }
}

extension ChantRecorder: AVAudioRecorderDelegate {
    nonisolated func audioRecorderDidFinishRecording(_ recorder: AVAudioRecorder, successfully flag: Bool) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                // Stopped by the system (for example, the disk filled up): keep what was recorded.
                if self.state == .recording { self.finish() }
            }
        }
    }
}
