import AVFoundation
import Foundation
import Observation

// MARK: - Model

/// "This part of the service is in the recording." A recording has a list of these, in order.
/// Tags added while recording carry the time they were tapped; tags added afterwards don't.
struct PartTag: Codable, Identifiable, Hashable {
    enum Kind: String, Codable { case section, unknown, other }

    var id = UUID()
    var kind: Kind
    var service: String?
    var section: String?
    /// For `.other`: what the tester typed or picked ("Sermon", "Hymn of the day"…).
    var note: String?
    /// Seconds into the recording where this part began, if it was tagged live.
    var t: Double?

    static func section(_ service: String, _ section: String, at t: Double? = nil) -> PartTag {
        PartTag(kind: .section, service: service, section: section, t: t)
    }
    static func unknown(at t: Double? = nil) -> PartTag { PartTag(kind: .unknown, t: t) }
    static func other(_ note: String, at t: Double? = nil) -> PartTag { PartTag(kind: .other, note: note, t: t) }

    @MainActor var serviceInfo: Service? { Library.shared.services.first { $0.id == service } }
    @MainActor var sectionInfo: LiturgySection? { serviceInfo?.sections.first { $0.id == section } }

    @MainActor var title: String {
        switch kind {
        case .section: sectionInfo?.en ?? section ?? "Unknown part"
        case .unknown: "I don’t know"
        case .other: note?.isEmpty == false ? note! : "Something else"
        }
    }

    @MainActor var subtitle: String? {
        guard kind == .section, let sec = sectionInfo, let svc = serviceInfo else { return nil }
        return "\(sec.gr) · \(svc.en)"
    }
}

/// One recording made with the Record tab. Lives in Application Support/FieldRecordings/<id>/
/// as `info.json` plus `chunk-NNN.m4a` files.
struct FieldRecording: Codable, Identifiable, Hashable {
    var id = UUID().uuidString
    var created = Date()
    var duration: Double = 0
    var parts: [PartTag] = []
    var note = ""
    /// False while recording (or if the app was closed mid-recording).
    var finished = false
    /// When the tags or note last changed.
    var edited = Date()
    var uploadedAt: Date?
    /// Audio chunks already on the server, so a resend only sends `info.json`.
    var uploadedFiles: [String] = []
    /// Which service this is, if the tester said (a `Service.id`). Optional: the developer works it out.
    var service: String?
    /// "app" (recorded in Lalia) or "file" (an audio file the tester added).
    var source: String?
    /// For an added file: its original name.
    var originalName: String?

    var isSubmitted: Bool { uploadedAt != nil }

    @MainActor var serviceInfo: Service? { Library.shared.services.first { $0.id == service } }

    /// What to call it in the list.
    @MainActor var title: String {
        if source == "live" { return "Live: " + (serviceInfo?.en ?? "service") }
        if !parts.isEmpty { return parts.map(\.title).joined(separator: ", ") }
        if let s = serviceInfo { return s.en }
        if let n = originalName { return (n as NSString).deletingPathExtension }
        return "Recording"
    }
    var needsUpload: Bool { uploadedAt.map { edited > $0 } ?? true }
}

// MARK: - Store

@MainActor
@Observable
final class FieldRecordingStore {
    static let shared = FieldRecordingStore()

    /// Newest first.
    private(set) var recordings: [FieldRecording] = []

    private let root: URL = {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        let dir = base.appendingPathComponent("FieldRecordings", isDirectory: true)
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return dir
    }()

    private init() { load() }

    func folder(for id: String) -> URL { root.appendingPathComponent(id, isDirectory: true) }

    func recording(_ id: String) -> FieldRecording? { recordings.first { $0.id == id } }

    /// Audio files of a recording, in order.
    func chunks(for id: String) -> [URL] {
        let files = (try? FileManager.default.contentsOfDirectory(at: folder(for: id), includingPropertiesForKeys: nil)) ?? []
        return files.filter { $0.lastPathComponent.hasPrefix("chunk-") && $0.pathExtension == "m4a" }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    func create(parts: [PartTag], service: String? = nil) -> FieldRecording {
        var r = FieldRecording(parts: parts)
        r.service = service ?? parts.first(where: { $0.kind == .section })?.service
        r.source = "app"
        try? FileManager.default.createDirectory(at: folder(for: r.id), withIntermediateDirectories: true)
        recordings.insert(r, at: 0)
        write(r)
        return r
    }

    /// Change a recording and save it. `edited: false` for bookkeeping that shouldn't trigger a resend.
    func update(_ id: String, edited: Bool = true, _ change: (inout FieldRecording) -> Void) {
        guard let i = recordings.firstIndex(where: { $0.id == id }) else { return }
        var r = recordings[i]
        change(&r)
        if edited { r.edited = Date() }
        recordings[i] = r
        write(r)
    }

    func delete(_ id: String) {
        try? FileManager.default.removeItem(at: folder(for: id))
        recordings.removeAll { $0.id == id }
    }

    enum ImportError: LocalizedError {
        case unreadable, conversion(String)
        var errorDescription: String? {
            switch self {
            case .unreadable: "Lalia couldn’t read that file. Try an audio file such as .m4a, .mp3 or .wav."
            case .conversion(let why): "Lalia couldn’t convert that file (\(why))."
            }
        }
    }

    /// Add an audio file the tester already has (Voice Memos, another recorder app, an emailed file).
    /// It's converted into the same 5-minute AAC chunks the recorder makes, so sending works the same way.
    /// `progress` gets 0…1. Returns the new recording's id.
    func importFile(from source: URL, progress: @escaping @MainActor (Double) -> Void) async throws -> String {
        let scoped = source.startAccessingSecurityScopedResource()
        defer { if scoped { source.stopAccessingSecurityScopedResource() } }
        let tmp = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString)
            .appendingPathExtension(source.pathExtension.isEmpty ? "audio" : source.pathExtension)
        try FileManager.default.copyItem(at: source, to: tmp)
        defer { try? FileManager.default.removeItem(at: tmp) }

        let asset = AVURLAsset(url: tmp)
        let duration = (try? await asset.load(.duration).seconds) ?? 0
        let tracks = (try? await asset.loadTracks(withMediaType: .audio)) ?? []
        guard duration.isFinite, duration > 0, !tracks.isEmpty else { throw ImportError.unreadable }

        var r = FieldRecording(parts: [])
        r.source = "file"
        r.originalName = source.lastPathComponent
        r.duration = duration
        r.created = (try? source.resourceValues(forKeys: [.creationDateKey]).creationDate) ?? Date()
        let dir = folder(for: r.id)
        try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        recordings.insert(r, at: 0)
        write(r)

        do {
            let step = FieldRecorder.chunkSeconds
            var start = 0.0, k = 0
            while start < duration - 0.05 {
                let len = min(step, duration - start)
                guard let ex = AVAssetExportSession(asset: asset, presetName: AVAssetExportPresetAppleM4A) else {
                    throw ImportError.conversion("no AAC exporter")
                }
                let out = dir.appendingPathComponent(String(format: "chunk-%03d.m4a", k))
                ex.timeRange = CMTimeRange(start: CMTime(seconds: start, preferredTimescale: 600),
                                           duration: CMTime(seconds: len, preferredTimescale: 600))
                if #available(iOS 18, *) {
                    try await ex.export(to: out, as: .m4a)
                } else {
                    ex.outputURL = out
                    ex.outputFileType = .m4a
                    await ex.export()
                    if ex.status != .completed {
                        throw ex.error ?? ImportError.conversion("export stopped")
                    }
                }
                start += len
                k += 1
                progress(min(1, start / duration))
            }
        } catch {
            delete(r.id)
            throw error
        }
        update(r.id) { $0.finished = true }
        return r.id
    }

    private func write(_ r: FieldRecording) {
        let enc = JSONEncoder()
        enc.dateEncodingStrategy = .iso8601
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        try? enc.encode(r).write(to: folder(for: r.id).appendingPathComponent("info.json"), options: .atomic)
    }

    private func load() {
        let dec = JSONDecoder()
        dec.dateDecodingStrategy = .iso8601
        let dirs = (try? FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)) ?? []
        var out: [FieldRecording] = []
        for d in dirs {
            guard let data = try? Data(contentsOf: d.appendingPathComponent("info.json")),
                  var r = try? dec.decode(FieldRecording.self, from: data) else { continue }
            if !r.finished {
                // The app closed while recording. Keep what was saved.
                r.finished = true
                if r.note.isEmpty { r.note = "Recording was interrupted." }
                out.append(r)
                write(r)
            } else {
                out.append(r)
            }
        }
        recordings = out.sorted { $0.created > $1.created }
    }

    // MARK: Manifest (what the developer receives)

    struct Manifest: Encodable {
        struct Chunk: Encodable { let file: String; let seconds: Double }
        struct Block: Encodable { let role: String; let text: String }
        struct Part: Encodable {
            let kind: String
            let service: String?
            let section: String?
            let note: String?
            let t: Double?
            let titleEn: String?
            let titleGr: String?
            /// The text of the part as the app had it, so the data is self-contained.
            let text: [Block]?
        }
        let schema = 2
        let recording: String
        let tester: String
        let created: Date
        let duration: Double
        let note: String
        let parish: String?
        /// Which service the tester said it was (nil = not sure).
        let service: String?
        /// "app" or "file"; for a file, its original name.
        let source: String
        let original: String?
        let app: String
        let device: String
        let chunks: [Chunk]
        let parts: [Part]
    }

    func manifest(for id: String) async -> Data? {
        guard let r = recording(id) else { return nil }
        var chunks: [Manifest.Chunk] = []
        for url in self.chunks(for: id) {
            let d = (try? await AVURLAsset(url: url).load(.duration).seconds) ?? 0
            chunks.append(.init(file: url.lastPathComponent, seconds: (d * 1000).rounded() / 1000))
        }
        let parts = r.parts.map { p in
            Manifest.Part(
                kind: p.kind.rawValue, service: p.service, section: p.section, note: p.note,
                t: p.t.map { ($0 * 100).rounded() / 100 },
                titleEn: p.kind == .section ? p.sectionInfo?.en : nil,
                titleGr: p.kind == .section ? p.sectionInfo?.gr : nil,
                text: p.sectionInfo?.blocks.map { .init(role: $0.r.rawValue, text: $0.t) }
            )
        }
        let parish = UserDefaults.standard.string(forKey: "parish")?.trimmingCharacters(in: .whitespacesAndNewlines)
        let info = Bundle.main.infoDictionary
        let m = Manifest(
            recording: r.id, tester: Contribute.testerID, created: r.created, duration: r.duration,
            note: r.note, parish: parish?.isEmpty == false ? parish : nil,
            service: r.service, source: r.source ?? "app", original: r.originalName,
            app: "\(info?["CFBundleShortVersionString"] ?? "?") (\(info?["CFBundleVersion"] ?? "?"))",
            device: Contribute.deviceModel, chunks: chunks, parts: parts
        )
        let enc = JSONEncoder()
        enc.dateEncodingStrategy = .iso8601
        enc.outputFormatting = [.prettyPrinted, .sortedKeys, .withoutEscapingSlashes]
        return try? enc.encode(m)
    }

    /// Zip the recording (audio + manifest) for AirDrop, Mail or Files.
    func exportZip(_ id: String) async throws -> URL {
        guard let r = recording(id), let data = await manifest(for: id) else { throw CocoaError(.fileNoSuchFile) }
        let dir = folder(for: id)
        try data.write(to: dir.appendingPathComponent("manifest.json"), options: .atomic)
        let stamp = r.created.formatted(.iso8601.year().month().day().time(includingFractionalSeconds: false))
            .replacingOccurrences(of: ":", with: "")
        let dest = FileManager.default.temporaryDirectory.appendingPathComponent("Lalia-\(stamp)-\(id.prefix(8)).zip")
        return try await Task.detached {
            var result: Result<URL, Error> = .failure(CocoaError(.fileWriteUnknown))
            var coordError: NSError?
            NSFileCoordinator().coordinate(readingItemAt: dir, options: .forUploading, error: &coordError) { zip in
                do {
                    try? FileManager.default.removeItem(at: dest)
                    try FileManager.default.copyItem(at: zip, to: dest)
                    result = .success(dest)
                } catch { result = .failure(error) }
            }
            if let coordError { throw coordError }
            return try result.get()
        }.value
    }
}

// MARK: - Contributing (upload)

/// Settings for sending recordings to the developer. The server address and token come from
/// `LALIA_UPLOAD_URL` / `LALIA_UPLOAD_TOKEN` in Config/Secrets.xcconfig; if they're empty, testers can still
/// export a zip and AirDrop or email it.
enum Contribute {
    static let consentKey = "contributeConsent"

    static var baseURL: URL? {
        guard let s = Bundle.main.object(forInfoDictionaryKey: "LaliaUploadURL") as? String,
              s.hasPrefix("http"), let url = URL(string: s) else { return nil }
        return url
    }
    static var token: String { Bundle.main.object(forInfoDictionaryKey: "LaliaUploadToken") as? String ?? "" }
    static var isConfigured: Bool { baseURL != nil }

    /// A random ID for this install, so a tester's recordings can be grouped or deleted without knowing who they are.
    static var testerID: String {
        if let id = UserDefaults.standard.string(forKey: "testerID") { return id }
        let id = UUID().uuidString
        UserDefaults.standard.set(id, forKey: "testerID")
        return id
    }

    static var shortTesterID: String { String(testerID.prefix(8)) }

    static var deviceModel: String {
        var u = utsname()
        uname(&u)
        return withUnsafeBytes(of: &u.machine) { String(decoding: $0.prefix { $0 != 0 }, as: UTF8.self) }
    }
}

@MainActor
@Observable
final class FieldUploader {
    static let shared = FieldUploader()

    /// Progress (0…1) of recordings being sent.
    private(set) var progress: [String: Double] = [:]
    private(set) var errors: [String: String] = [:]

    func isSending(_ id: String) -> Bool { progress[id] != nil }

    enum UploadError: LocalizedError {
        case server(Int)
        var errorDescription: String? {
            switch self {
            case .server(401), .server(403): "The upload server refused this app version. Update from TestFlight and try again."
            case .server(let code): "The upload server had a problem (\(code)). Try again later."
            }
        }
    }

    func submit(_ id: String) async {
        let store = FieldRecordingStore.shared
        guard let base = Contribute.baseURL, !isSending(id), let r = store.recording(id), r.finished else { return }
        progress[id] = 0
        errors[id] = nil
        defer { progress[id] = nil }
        let files = store.chunks(for: id)
        do {
            for (k, file) in files.enumerated() {
                let name = file.lastPathComponent
                if store.recording(id)?.uploadedFiles.contains(name) != true {
                    try await put(file, name: name, type: "audio/mp4", id: id, base: base)
                    store.update(id, edited: false) { $0.uploadedFiles.append(name) }
                }
                progress[id] = Double(k + 1) / Double(files.count + 1)
            }
            // Live listening: what the phone heard and where it could and couldn't follow (LiveCapture)
            let live = store.folder(for: id).appendingPathComponent("live.json")
            if FileManager.default.fileExists(atPath: live.path),
               store.recording(id)?.uploadedFiles.contains("live.json") != true {
                try await put(live, name: "live.json", type: "application/json", id: id, base: base)
                store.update(id, edited: false) { $0.uploadedFiles.append("live.json") }
            }
            guard let manifest = await store.manifest(for: id) else { return }
            let tmp = FileManager.default.temporaryDirectory.appendingPathComponent("\(id)-info.json")
            try manifest.write(to: tmp, options: .atomic)
            defer { try? FileManager.default.removeItem(at: tmp) }
            try await put(tmp, name: "info.json", type: "application/json", id: id, base: base)
            store.update(id, edited: false) { $0.uploadedAt = Date() }
        } catch {
            errors[id] = (error as? URLError)?.code == .notConnectedToInternet
                ? "No internet connection. It will be here when you’re back online."
                : error.localizedDescription
        }
    }

    func submitAll() async {
        for r in FieldRecordingStore.shared.recordings where r.finished && r.needsUpload {
            await submit(r.id)
        }
    }

    /// Ask the server to delete everything sent for this recording.
    func deleteFromServer(_ id: String) async throws {
        guard let base = Contribute.baseURL else { return }
        var req = URLRequest(url: base.appending(path: "\(Contribute.testerID)/\(id)/"))
        req.httpMethod = "DELETE"
        req.setValue("Bearer \(Contribute.token)", forHTTPHeaderField: "Authorization")
        let (_, resp) = try await URLSession.shared.data(for: req)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) || code == 404 else { throw UploadError.server(code) }
    }

    private func put(_ file: URL, name: String, type: String, id: String, base: URL) async throws {
        var req = URLRequest(url: base.appending(path: "\(Contribute.testerID)/\(id)/\(name)"))
        req.httpMethod = "PUT"
        req.setValue(type, forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(Contribute.token)", forHTTPHeaderField: "Authorization")
        req.timeoutInterval = 300
        let (_, resp) = try await URLSession.shared.upload(for: req, fromFile: file)
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard (200..<300).contains(code) else { throw UploadError.server(code) }
    }
}

// MARK: - Playback of a chunked recording

@MainActor
@Observable
final class FieldPlayback {
    private(set) var isPlaying = false
    private(set) var duration: Double = 0
    var currentTime: Double = 0

    @ObservationIgnored private var player: AVPlayer?
    @ObservationIgnored private var timeObserver: Any?
    @ObservationIgnored private var endObserver: NSObjectProtocol?
    @ObservationIgnored private var loadedID: String?

    /// Join the chunks into one timeline. Chunks that can't be read (an unfinished one) are skipped.
    func load(_ id: String) async {
        guard loadedID != id else { return }
        stop()
        let comp = AVMutableComposition()
        guard let track = comp.addMutableTrack(withMediaType: .audio, preferredTrackID: kCMPersistentTrackID_Invalid) else { return }
        var cursor = CMTime.zero
        for url in FieldRecordingStore.shared.chunks(for: id) {
            let asset = AVURLAsset(url: url)
            guard let src = try? await asset.loadTracks(withMediaType: .audio).first,
                  let d = try? await asset.load(.duration), d.seconds > 0 else { continue }
            try? track.insertTimeRange(CMTimeRange(start: .zero, duration: d), of: src, at: cursor)
            cursor = cursor + d
        }
        let item = AVPlayerItem(asset: comp)
        let p = AVPlayer(playerItem: item)
        player = p
        loadedID = id
        duration = cursor.seconds
        timeObserver = p.addPeriodicTimeObserver(forInterval: CMTime(value: 1, timescale: 10), queue: .main) { t in
            MainActor.assumeIsolated { self.currentTime = t.seconds }
        }
        endObserver = NotificationCenter.default.addObserver(forName: .AVPlayerItemDidPlayToEndTime, object: item, queue: .main) { _ in
            MainActor.assumeIsolated {
                self.isPlaying = false
                self.seek(to: 0)
            }
        }
    }

    func toggle() {
        guard let p = player else { return }
        if isPlaying {
            p.pause()
            isPlaying = false
        } else {
            ChantPlayer.shared.stop()
            SpeechController.shared.stop()
            AudioSession.activate()
            p.play()
            isPlaying = true
        }
    }

    func play(from t: Double) {
        seek(to: t)
        if !isPlaying { toggle() }
    }

    func seek(to t: Double) {
        let t = min(max(0, t), duration)
        currentTime = t
        player?.seek(to: CMTime(seconds: t, preferredTimescale: 600), toleranceBefore: .zero, toleranceAfter: .zero)
    }

    func stop() {
        player?.pause()
        if let o = timeObserver { player?.removeTimeObserver(o) }
        if let o = endObserver { NotificationCenter.default.removeObserver(o) }
        timeObserver = nil
        endObserver = nil
        player = nil
        loadedID = nil
        isPlaying = false
        currentTime = 0
        duration = 0
    }
}
