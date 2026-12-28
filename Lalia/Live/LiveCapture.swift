import Foundation

/// Keeping Live listening for training (Settings › "Keep Live listening for training", off by default).
///
/// The whole time Live listens, the microphone's sound is saved as a Field Recording (source "live"),
/// so it is sent or exported like any other: Settings › Field Recordings. With it, in `live.json`:
/// - **words:** what the phone's model heard, and when;
/// - **places:** each part Lalia followed, when, and whether it was sure (`sure`) or waiting (`lost`);
/// - **lost:** the stretches of 20 s or more where Lalia couldn't tell the place (long chant, a sermon),
///   with the part before and after: what to tag by hand first;
/// - **taps:** where someone tapped a line to correct it (the surest labels there are).
/// The parts Lalia was sure of also become the recording's tags (with times), so on the Mac
/// `tools/fetch_uploads.py` starts from them. Nothing leaves the phone unless the person sends it.
@MainActor
final class LiveCapture {
    static let enabledKey = "liveKeepRecordings"
    static var isEnabled: Bool { UserDefaults.standard.bool(forKey: enabledKey) }

    private struct Log: Encodable {
        struct Word: Encodable { let t: Double; let w: String }
        struct Place: Encodable {
            let t: Double; let part: String; let line: String; let state: String   // "sure", "lost"
        }
        struct Lost: Encodable { let from: Double; let to: Double; let before: String?; let after: String?; let hint: String? }
        struct Tap: Encodable { let t: Double; let line: String }
        var schema = 1
        var model: String?
        var service: String?
        var date: String?
        var words: [Word] = []
        var places: [Place] = []
        var lost: [Lost] = []
        var taps: [Tap] = []
    }

    private var id: String?
    private var writer: ChunkWriter?
    private var log = Log()
    private var tags: [PartTag] = []
    private var lastPart: String?
    private var lastState: String?
    private var lostSince: (t: Double, before: String?, hint: String?)?

    /// Start a recording if the person has turned this on; the writer goes to the listener.
    func begin() -> ChunkWriter? {
        guard Self.isEnabled else { return nil }
        let store = FieldRecordingStore.shared
        var r = store.create(parts: [])
        store.update(r.id, edited: false) { $0.source = "live"; $0.note = "Live listening" }
        r.source = "live"
        id = r.id
        log = Log(model: LiveListener.modelFolder()?.lastPathComponent)
        tags = []; lastPart = nil; lastState = nil; lostSince = nil
        let w = ChunkWriter(folder: store.folder(for: r.id), chunkSeconds: FieldRecorder.chunkSeconds)
        writer = w
        return w
    }

    var isRecording: Bool { id != nil }

    func heard(_ words: [HeardWord]) {
        guard id != nil else { return }
        log.words += words.map { .init(t: ($0.end * 100).rounded() / 100, w: $0.text) }
    }

    /// The place shown, each tick. `sure`: following words as they come (not waiting in a chant).
    func place(t: Double, service: String, date: String?, text: LiveText, line: Int, sure: Bool, hint: String?) {
        guard id != nil, text.lines.indices.contains(line) else { return }
        let part = text.parts[text.lines[line].part]
        let state = sure ? "sure" : "lost"
        log.service = service; log.date = date
        if part.key != lastPart || state != lastState {
            log.places.append(.init(t: t.rounded(), part: part.key, line: text.lines[line].key, state: state))
        }
        if sure, part.key != lastPart, !tags.contains(where: { $0.note == part.key || "\($0.service ?? "").\($0.section ?? "")" == part.key }) {
            if part.key.hasPrefix(service + ".") {
                tags.append(.section(service, String(part.key.dropFirst(service.count + 1)), at: t))
            } else {
                tags.append(.other(part.key, at: t))      // a day text: its id (days/texts.json)
            }
        }
        if !sure, lostSince == nil { lostSince = (t, lastPart, hint) }
        if sure, let l = lostSince {
            if t - l.t >= 20 { log.lost.append(.init(from: l.t.rounded(), to: t.rounded(), before: l.before, after: part.key, hint: l.hint)) }
            lostSince = nil
        }
        lastPart = part.key; lastState = state
    }

    func tapped(t: Double, line: String) {
        guard id != nil else { return }
        log.taps.append(.init(t: t, line: line))
    }

    func finish() {
        guard let id else { return }
        let store = FieldRecordingStore.shared
        writer?.close()
        let seconds = writer?.seconds ?? 0
        if let l = lostSince, seconds - l.t >= 20 {
            log.lost.append(.init(from: l.t.rounded(), to: seconds.rounded(), before: l.before, after: nil, hint: l.hint))
        }
        if seconds < 5 {
            store.delete(id)                      // nothing worth keeping
        } else {
            let enc = JSONEncoder()
            enc.outputFormatting = [.sortedKeys]
            try? enc.encode(log).write(to: store.folder(for: id).appendingPathComponent("live.json"), options: .atomic)
            store.update(id) {
                $0.duration = seconds
                $0.parts = tags
                $0.service = log.service
                $0.finished = true
            }
        }
        self.id = nil; writer = nil
    }
}
