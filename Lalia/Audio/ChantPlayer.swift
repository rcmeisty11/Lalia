import AVFoundation
import Observation
import UniformTypeIdentifiers

/// Recorded chant attached to a passage (a liturgy section or an NT chapter).
///
/// Two sources, checked in this order:
/// 1. Recordings the user imported on this device (Application Support/Chants/<key>.<ext>).
/// 2. Recordings bundled with the app (Resources/Chants/<key>.<ext>) so every user gets them.
///
/// Keys: "<serviceID>.<sectionID>" for liturgy (e.g. "chrysostom.cherubic-hymn"),
///       "nt.<bookID>.<chapter>" for the New Testament (e.g. "nt.4.1" for John 1).
@MainActor
@Observable
final class ChantStore {
    static let shared = ChantStore()
    static let audioTypes: [UTType] = [.audio, .mpeg4Audio, .mp3, .wav, .aiff]
    private static let extensions = ["m4a", "mp3", "aac", "wav", "aif", "aiff", "caf"]

    /// Bumped on import/remove so views refresh.
    private(set) var revision = 0

    private var userDir: URL {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("Chants", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }

    func userRecording(for key: String) -> URL? {
        _ = revision
        return Self.extensions.lazy.map { self.userDir.appendingPathComponent("\(key).\($0)") }
            .first { FileManager.default.fileExists(atPath: $0.path) }
    }

    func bundledRecording(for key: String) -> URL? {
        Self.extensions.lazy.compactMap { Bundle.main.url(forResource: key, withExtension: $0, subdirectory: "Chants") }.first
    }

    func recording(for key: String) -> URL? {
        userRecording(for: key) ?? bundledRecording(for: key)
    }

    func importRecording(from source: URL, for key: String) throws {
        let scoped = source.startAccessingSecurityScopedResource()
        defer { if scoped { source.stopAccessingSecurityScopedResource() } }
        removeUserRecording(for: key)
        try? FileManager.default.removeItem(at: userTimingURL(for: key))   // old sync no longer matches
        let ext = source.pathExtension.isEmpty ? "m4a" : source.pathExtension.lowercased()
        let dest = userDir.appendingPathComponent("\(key).\(ext)")
        try FileManager.default.copyItem(at: source, to: dest)
        changed(key)
    }

    /// Keep a recording made in the app (moves the file), replacing any earlier one and its sync.
    func adoptRecording(at source: URL, for key: String) throws {
        removeUserRecording(for: key)
        try? FileManager.default.removeItem(at: userTimingURL(for: key))
        let dest = userDir.appendingPathComponent("\(key).m4a")
        try FileManager.default.moveItem(at: source, to: dest)
        changed(key)
    }

    func removeUserRecording(for key: String) {
        if let url = userRecording(for: key) {
            if ChantPlayer.shared.url == url { ChantPlayer.shared.stop() }
            try? FileManager.default.removeItem(at: url)
            try? FileManager.default.removeItem(at: userTimingURL(for: key))
        }
        changed(key)
    }

    // MARK: Sync (word timings)
    //
    // A sync made on this device is used whenever it exists. A bundled sync is used only with the
    // bundled recording; if the user has added their own recording, the bundled timings won't match it.

    @ObservationIgnored private var timingCache: [String: ChantTiming?] = [:]

    func userTimingURL(for key: String) -> URL { userDir.appendingPathComponent("\(key).timing.json") }

    func hasUserTiming(for key: String) -> Bool {
        _ = revision
        return FileManager.default.fileExists(atPath: userTimingURL(for: key).path)
    }

    func timing(for key: String) -> ChantTiming? {
        _ = revision
        if let cached = timingCache[key] { return cached }
        var url: URL? = hasUserTiming(for: key) ? userTimingURL(for: key) : nil
        if url == nil, userRecording(for: key) == nil {
            url = Bundle.main.url(forResource: "\(key).timing", withExtension: "json", subdirectory: "Chants")
        }
        let t = url.flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode(ChantTiming.self, from: $0) }
            .flatMap { raw in SyncText.forKey(key).map { raw.resolved(against: $0) } }
        timingCache[key] = .some(t)
        return t
    }

    func saveTiming(_ timing: ChantTiming) throws {
        var t = timing
        t.marks = t.marks.map { var m = $0; m.t = (m.t * 100).rounded() / 100; return m }
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .withoutEscapingSlashes]
        try enc.encode(t).write(to: userTimingURL(for: t.key), options: .atomic)
        changed(t.key)
    }

    func removeUserTiming(for key: String) {
        try? FileManager.default.removeItem(at: userTimingURL(for: key))
        changed(key)
    }

    private func changed(_ key: String) {
        timingCache[key] = nil
        revision += 1
        ChantPlayer.shared.reloadTiming(for: key)
    }
}

@MainActor
@Observable
final class ChantPlayer: NSObject {
    static let shared = ChantPlayer()

    private(set) var url: URL?
    /// Chant key of the loaded recording.
    private(set) var key: String?
    private(set) var isPlaying = false
    var currentTime: TimeInterval = 0
    private(set) var duration: TimeInterval = 0
    /// Words being sung now, from the recording's sync (nil if unsynced or before the first mark).
    private(set) var followRange: Range<Int>?
    /// Playback speed (0.5–1.0 is useful for syncing).
    var rate: Float = 1 { didSet { player?.rate = rate } }

    @ObservationIgnored private var player: AVAudioPlayer?
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private(set) var timing: ChantTiming?

    /// Position straight from the audio engine (more precise than `currentTime`, which ticks).
    var exactTime: TimeInterval { player?.currentTime ?? currentTime }

    /// Load a recording without playing it. Does nothing if it is already loaded.
    @discardableResult
    func load(_ url: URL, key: String) -> Bool {
        if self.url == url, player != nil { self.key = key; return true }
        stop()
        guard let p = try? AVAudioPlayer(contentsOf: url) else { return false }
        p.delegate = self
        p.enableRate = true
        p.rate = rate
        p.prepareToPlay()
        player = p
        self.url = url
        self.key = key
        duration = p.duration
        timing = ChantStore.shared.timing(for: key)
        updateFollow()
        return true
    }

    func toggle(_ url: URL, key: String) {
        guard load(url, key: key), let p = player else { return }
        if p.isPlaying { pause() } else { resume() }
    }

    func resume() {
        guard let p = player else { return }
        SpeechController.shared.stop()
        AudioSession.activate()
        p.play()
        isPlaying = true
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { _ in
            MainActor.assumeIsolated { self.tick() }
        }
    }

    func pause() {
        player?.pause()
        isPlaying = false
        timer?.invalidate()
        tick()
    }

    func seek(to t: TimeInterval) {
        let t = min(max(0, t), duration)
        player?.currentTime = t
        currentTime = t
        updateFollow()
    }

    /// If the loaded recording for `key` is synced, jump to `word` and play. Returns false otherwise.
    func play(word: Int, key: String) -> Bool {
        guard self.key == key, player != nil, let m = timing?.mark(atOrBefore: word) else { return false }
        seek(to: m.t)
        if !isPlaying { resume() }
        return true
    }

    func reloadTiming(for key: String) {
        guard self.key == key else { return }
        timing = ChantStore.shared.timing(for: key)
        updateFollow()
    }

    func stop() {
        pause()
        player = nil
        url = nil
        key = nil
        timing = nil
        currentTime = 0
        duration = 0
        followRange = nil
    }

    private func tick() {
        currentTime = player?.currentTime ?? 0
        updateFollow()
    }

    private func updateFollow() {
        let r = timing?.span(at: exactTime)
        if r != followRange { followRange = r }
    }
}

extension ChantPlayer: AVAudioPlayerDelegate {
    nonisolated func audioPlayerDidFinishPlaying(_ player: AVAudioPlayer, successfully flag: Bool) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated {
                self.pause()
                self.seek(to: 0)
            }
        }
    }
}
