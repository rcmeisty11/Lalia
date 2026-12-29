import Foundation

// The text the Live tab follows: one service, in the order it is sung, cut into sentences ("lines").
// Services with a map (the Liturgies, Vespers, Orthros) get the day's own texts (readings, hymns) in their
// slots, as on the day's page; others use their fixed sections.

/// One sentence of the text: the unit the flow view shows and a translation is attached to.
struct LiveLine: Identifiable {
    let id: Int                 // position in LiveText.lines
    let key: String             // translation key, e.g. "chrysostom.great-litany.b1.s0" (see Translations)
    let part: Int               // index into LiveText.parts
    let role: Role
    let words: [String]
    let quiet: Bool             // a priest's prayer often said silently
}

/// A part of the service: a section of liturgy.json or one of the day's texts in its slot.
struct LivePart {
    let key: String             // "chrysostom.great-litany", or the day text's id
    let gr: String
    let en: String
    let optional: Bool          // may well not be sung (the day's texts, sections many parishes omit)
    /// Which form of the antiphons this belongs to: 0, the day's own; 1, the other one some churches sing (the
    /// Typika); nil: every other part. Both are listened for, and only the one being sung is shown.
    let form: Int?
    var lines: Range<Int>
}

struct LiveText {
    let service: Service
    private(set) var parts: [LivePart] = []
    private(set) var lines: [LiveLine] = []
    /// Line index by translation key (a parish leader's phone sends its place as a key).
    private(set) var lineByKey: [String: Int] = [:]
    /// The lines to show when form f of the antiphons is sung, and each line's row among them (its neighbour's, if hidden).
    private(set) var shown: [[LiveLine]] = []
    private(set) var rowOf: [[Int]] = []

    /// Sections many parishes leave out: cheap for the tracker to skip (as in tools/live_track.py).
    static let oftenOmitted: Set<String> = ["catechumens", "faithful"]

    /// The second antiphon's refrain on a weekday («…ὁ ἐν ἁγίοις θαυμαστός»), if this day has it.
    private var weekdayRefrain: [Piece] = []
    /// "lit.antiphons.weekday-refrain", or a feast's until its leave-taking (tools/texts/build_days.py, REFRAINS).
    private static func isRefrain(_ id: String) -> Bool { id.hasPrefix("lit.antiphons.") && id.hasSuffix("-refrain") }

    /// The text of `service` as sung on `day` (nil: the fixed text only).
    @MainActor
    init(service: Service, day: DayRecord?, days: DayLibrary = .shared) {
        self.service = service
        if let map = days.maps?.services[service.id], let fills = day?.fills(for: service.id) {
            for part in map.parts {
                if let slot = part.slot {
                    addSlot(slot, fills: fills, days: days)
                } else if let id = part.section, let sec = service.sections.first(where: { $0.id == id }) {
                    if let items = part.items {
                        for item in items {
                            if let b = item.blocks {
                                addSection(sec, blocks: min(b[0], sec.blocks.count)..<min(b[1], sec.blocks.count))
                            } else if let slot = item.slot {
                                addSlot(slot, fills: fills, days: days)
                            }
                        }
                    } else {
                        addSection(sec)
                    }
                }
            }
        }
        if lines.isEmpty {
            parts = []; lineByKey = [:]
            for sec in service.visibleSections() { addSection(sec) }
        }
        for f in 0...(parts.compactMap(\.form).max() ?? 0) {
            var show: [LiveLine] = [], rows: [Int] = []
            for l in lines {
                rows.append(show.count)
                if parts[l.part].form.map({ $0 == f }) ?? true { show.append(l) }
            }
            shown.append(show); rowOf.append(rows)
        }
    }

    /// Whether the service may go past this part without singing it, given the form of the antiphons it is singing.
    func canSkip(_ p: Int, form: Int) -> Bool { parts[p].form.map { $0 != form } ?? parts[p].optional }

    func part(of line: Int) -> LivePart? {
        lines.indices.contains(line) ? parts[lines[line].part] : nil
    }

    // MARK: building

    private mutating func addSection(_ sec: LiturgySection, blocks: Range<Int>? = nil, form: Int? = nil) {
        let key = "\(service.id).\(sec.id)"
        let optional = Self.oftenOmitted.contains(sec.id)
        let all = (blocks ?? 0..<sec.blocks.count).map { (key: key, index: $0, block: sec.blocks[$0]) }
        addBlocks(sec.id == "antiphons" ? withRefrains(all) : all, key: key, gr: sec.gr, en: sec.en, optional: optional || form != nil, form: form)
    }

    /// A block of text to add, with the key and index its lines are known by.
    private typealias Piece = (key: String, index: Int, block: LiturgyBlock)

    /// The antiphons as they are sung: liturgy.json gives each refrain once and then its verses, but the choir sings
    /// it again after every verse (and after the first antiphon's «Δόξα Πατρί»; the second's goes on to «Ὁ
    /// μονογενής»). On weekdays the second refrain is `weekdayRefrain`. The repeats keep the refrain's key, so its
    /// translation and usual time are found.
    private func withRefrains(_ blocks: [Piece]) -> [Piece] {
        var out: [Piece] = [], refrain: [Piece] = [], second = false
        for b in blocks {
            let text = b.block.t
            if text.hasPrefix("Ταῖς πρεσβείαις") {
                refrain = [b]; second = false
            } else if text.hasPrefix("Σῶσον ἡμᾶς, Υἱὲ Θεοῦ") {
                refrain = weekdayRefrain.isEmpty ? [b] : weekdayRefrain
                second = true
                out += refrain
                continue
            }
            out.append(b)
            guard !refrain.isEmpty, out.last?.block.t != refrain.last?.block.t, b.block.r != .rubric else { continue }
            let glory = text.hasPrefix("Δόξα Πατρὶ")
            if b.block.r == .choir, !(glory && second) { out += refrain }
            if b.block.r != .choir || glory { refrain = [] }
        }
        return out
    }

    @MainActor
    private mutating func addSlot(_ slot: String, fills: [String: SlotFill], days: DayLibrary) {
        guard let fill = fills[slot] else { return }
        let info = days.maps?.slots[slot]
        if fill.pick.contains("lit.antiphons"), let id = fill.pick.first(where: Self.isRefrain),
           let blocks = days.texts[id]?.blocks {
            weekdayRefrain = blocks.indices.filter { blocks[$0].r != .rubric }
                .map { (key: id, index: $0, block: blocks[$0]) }
        }
        // The antiphons have two forms, and the day's record says which is likely: listen for both.
        let other = slot == "antiphons" ? (fill.alts ?? []).first { $0.pick == ["lit.typika"] || $0.pick == ["lit.antiphons"] } : nil
        add(fill.pick, form: other == nil ? nil : 0, info: info, days: days)
        if let other { add(other.pick, form: 1, info: info, days: days) }
    }

    @MainActor
    private mutating func add(_ ids: [String], form: Int?, info: SlotInfo?, days: DayLibrary) {
        for id in ids {
            if Self.isRefrain(id), !weekdayRefrain.isEmpty { continue }      // sung inside the antiphons
            guard let opt = days.texts[id] else { continue }
            if let ids = opt.sections {
                for sid in ids {
                    if let sec = service.sections.first(where: { $0.id == sid }) { addSection(sec, form: form) }
                }
            } else if let blocks = opt.blocks {
                let gr = info?.gr ?? opt.gr ?? ""
                let en = [info?.en, opt.en].compactMap { $0 }.joined(separator: ": ")
                addBlocks(blocks.indices.map { (key: id, index: $0, block: blocks[$0]) }, key: id, gr: gr, en: en, optional: true, form: form)
            }
        }
    }

    private mutating func addBlocks(_ pieces: [Piece], key: String, gr: String, en: String, optional: Bool,
                                    form: Int?) {
        let first = lines.count
        let p = parts.count
        for (key, b, blk) in pieces {
            guard blk.r != .rubric else { continue }
            var cur: [String] = []
            var s = 0
            func flush() {
                guard !cur.isEmpty else { return }
                if lineByKey["\(key).b\(b).s\(s)"] == nil { lineByKey["\(key).b\(b).s\(s)"] = lines.count }
                lines.append(LiveLine(id: lines.count, key: "\(key).b\(b).s\(s)", part: p, role: blk.r, words: cur,
                                      quiet: blk.quiet))
                cur = []; s += 1
            }
            for w in blk.t.split(whereSeparator: \.isWhitespace) {
                cur.append(String(w))
                if GreekText.endsSentence(String(w)) { flush() }
            }
            flush()
        }
        guard lines.count > first else { return }
        parts.append(LivePart(key: key, gr: gr, en: en, optional: optional, form: form, lines: first..<lines.count))
    }
}

// MARK: - Translations

/// Translations shown along the bottom of the Live tab. **To add one,** fill in
/// `Resources/Data/translations/<language>.json` (`en.json`: English, `el.json`: modern Greek):
///
///     { "chrysostom.great-litany.b1.s0": "In peace let us pray to the Lord.",
///       "chrysostom.great-litany.b2":    "For the peace from above…",
///       "chrysostom.great-litany":        "The Great Litany" }
///
/// Keys, most specific first:
/// - **a sentence:** `<part>.b<block>.s<sentence>`, where `<part>` is `<service>.<section>` (sections of
///   liturgy.json) or a day text's id (days/texts.json), `<block>` the block's index in that section or
///   text (rubrics count), and `<sentence>` the sentence's index in the block (counting from 0);
/// - **a whole block:** `<part>.b<block>`, shown for each of its sentences;
/// - **a whole part:** `<part>`.
/// `LiveText` makes the keys; `tools/live_keys.py` lists them all for a service, with the Greek.
final class Translations {
    static let shared = Translations()

    enum Language: String, CaseIterable, Identifiable {
        case english = "en", modernGreek = "el", off
        var id: String { rawValue }
        var name: String {
            switch self {
            case .english: "English"
            case .modernGreek: "Νέα Ελληνικά"
            case .off: "Off"
            }
        }
    }

    private var tables: [Language: [String: String]] = [:]

    func text(for key: String, in language: Language) -> String? {
        guard language != .off else { return nil }
        let t = table(language)
        if let s = t[key], !s.isEmpty { return s }
        var k = Substring(key)
        while let dot = k.lastIndex(of: ".") {         // …b1.s0 → …b1 → section
            k = k[..<dot]
            if let s = t[String(k)], !s.isEmpty { return s }
        }
        return nil
    }

    /// Whether any translation in this language exists yet.
    func has(_ language: Language) -> Bool { language != .off && table(language).values.contains { !$0.isEmpty } }

    private func table(_ l: Language) -> [String: String] {
        if let t = tables[l] { return t }
        let t: [String: String] = Bundle.main.url(forResource: "Data/translations/\(l.rawValue)", withExtension: "json")
            .flatMap { try? Data(contentsOf: $0) }
            .flatMap { try? JSONDecoder().decode([String: String].self, from: $0) } ?? [:]
        tables[l] = t
        return t
    }
}
