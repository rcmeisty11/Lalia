import Foundation

/// How long each part of a service usually lasts (Data/live/durations.json, made by
/// tools/live_durations.py from the tagged services). While a long chant gives Lalia few words, it
/// keeps its place by time: "Cherubic Hymn, about 3 of 5 minutes", and then expects the next part.
final class LiveTiming {
    static let shared = LiveTiming()

    private struct File: Decodable {
        struct Part: Decodable { let seconds: Double; let services: Int; let whole: Double? }
        let perWord: [String: Double]
        let parts: [String: Part]
    }

    private let parts: [String: Double]
    private let wholes: [String: Double]
    private let perWord: [String: Double]
    /// Usual seconds for each line, by its key (Data/live/lines.json, made by tools/live_lines.py).
    private let lines: [String: Double]

    private struct LineFile: Decodable { let lines: [String: Double] }

    private static func url(_ name: String, _ arg: String) -> URL? {
        #if DEBUG
        // Testing: `-liveDurations held.json`, `-liveLines held-lines.json` (in Documents/whisper), tables made
        // without the service being replayed; a name that isn't there means no table.
        if let f = UserDefaults.standard.string(forKey: arg) {
            return FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("whisper/" + f)
        }
        #endif
        return Bundle.main.url(forResource: "Data/live/" + name, withExtension: "json")
    }

    private init() {
        lines = Self.url("lines", "liveLines").flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode(LineFile.self, from: $0) }?.lines ?? [:]
        let file = Self.url("durations", "liveDurations")
            .flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode(File.self, from: $0) }
        parts = file?.parts.mapValues { $0.whole ?? $0.seconds } ?? [:]
        wholes = file?.parts.compactMapValues(\.whole) ?? [:]
        perWord = file?.perWord ?? [:]
    }

    /// Usual seconds for each tracked word (0: a prayer said silently). A line's usual time is shared out by its
    /// words' syllables; a part whose lines have no times has its usual length shared out by who says what. The
    /// sung parts are stretched to their usual length where that is longer (repeats and held notes aren't tagged).
    /// The clock in LiveSession moves by these.
    func paces(_ tr: LiveTracker) -> [Double] {
        let text = tr.text
        var sec = tr.lineOf.map { i -> Double in
            let l = text.lines[i]
            return l.quiet ? 0 : perWord[l.role.rawValue] ?? 0.7
        }
        var total = Array(repeating: 0.0, count: text.parts.count)
        for j in sec.indices { total[text.lines[tr.lineOf[j]].part] += sec[j] }
        let scale = text.parts.indices.map { total[$0] > 0 ? expected($0, in: text) / total[$0] : 0 }
        for j in sec.indices { sec[j] *= scale[text.lines[tr.lineOf[j]].part] }

        var j = 0
        while j < sec.count {
            var end = j + 1
            while end < sec.count, tr.lineOf[end] == tr.lineOf[j] { end += 1 }
            let line = text.lines[tr.lineOf[j]]
            if !line.quiet, let usual = lines[line.key] {
                let syl = (j..<end).map { Self.syllables(line.words[tr.wordOf[$0]]) }
                let all = syl.reduce(0, +)
                for k in j..<end { sec[k] = usual * syl[k - j] / all }
            }
            j = end
        }
        total = Array(repeating: 0.0, count: text.parts.count)
        for j in sec.indices { total[text.lines[tr.lineOf[j]].part] += sec[j] }
        for j in sec.indices {
            let p = text.lines[tr.lineOf[j]].part
            if let w = whole(text.parts[p].key), total[p] > 0, w > total[p] { sec[j] *= w / total[p] }
        }
        return sec
    }

    /// Seconds to read each word of the prayers said silently (0 for all other words), for when the place is in one.
    func reading(_ tr: LiveTracker) -> [Double] {
        tr.lineOf.indices.map { j in
            let line = tr.text.lines[tr.lineOf[j]]
            return line.quiet ? 0.18 * Self.syllables(line.words[tr.wordOf[j]]) : 0
        }
    }

    /// Vowel sounds (`sound` already writes ου, ει, αι… as one letter), as tools/live_lines.py counts them.
    private static func syllables(_ word: String) -> Double {
        Double(max(1, LiveTracker.sound(word).filter { "αειοu".contains($0) }.count))
    }

    /// Seconds until the next part begins, for the parts timed that way.
    private func whole(_ key: String) -> Double? {
        if let w = wholes[key] { return w }
        guard let dot = key.firstIndex(of: ".") else { return nil }
        return wholes["chrysostom" + key[dot...]]
    }

    /// Seconds `part` usually lasts: as tagged, else (St Basil's shares St John's) as tagged in
    /// St John's, else from its words.
    func expected(_ p: Int, in text: LiveText) -> Double {
        let part = text.parts[p]
        if let s = parts[part.key] { return s }
        if let dot = part.key.firstIndex(of: "."), let s = parts["chrysostom" + part.key[dot...]] {
            return s
        }
        var byRole: [Role: Int] = [:]
        for l in text.lines[part.lines] where !l.quiet { byRole[l.role, default: 0] += l.words.count }
        let total = byRole.values.reduce(0, +)
        guard total > 0 else { return 30 }
        if Double(byRole[.choir] ?? 0) >= 0.8 * Double(total) {
            return Double(total) * (perWord["hymn"] ?? 1.2)
        }
        var seconds = 0.0
        for (role, n) in byRole { seconds += Double(n) * (perWord[role.rawValue] ?? 0.7) }
        return seconds
    }
}

/// Where Lalia thinks a long chant has got to, by time (shown as a progress bar instead of word by word).
struct ChantProgress: Equatable, Codable {
    var part: Int               // index into LiveText.parts
    var elapsed: Double         // seconds since the part began (estimated)
    var expected: Double        // seconds it usually lasts
    var next: String?           // the part that usually comes next (English), once this one is running long

    var fraction: Double { min(1, elapsed / max(1, expected)) }
    var overdue: Bool { elapsed > expected * 1.1 }
}
