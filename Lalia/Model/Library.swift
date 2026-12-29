import Foundation
import Observation

// MARK: - New Testament

struct BookInfo: Codable, Identifiable, Hashable {
    let id: Int
    let en: String
    let gr: String
    let abbr: String
    let chapters: Int
}

/// One word of the SBLGNT with its MorphGNT analysis.
struct NTWord {
    let text: String      // surface form incl. punctuation, polytonic
    let lemmaID: Int
    let pos: String       // MorphGNT part-of-speech code, e.g. "N", "V", "RA"
    let parse: String     // MorphGNT 8-char parse code
}

struct Verse {
    let chapter: Int
    let verse: Int
    let range: Range<Int> // indices into Book.words
}

final class Book {
    let info: BookInfo
    let words: [NTWord]
    let verses: [Verse]
    /// Sentence start indices (sorted). A sentence runs to the next start.
    let sentenceStarts: [Int]

    init(info: BookInfo, words: [NTWord], verses: [Verse], sentenceStarts: [Int]) {
        self.info = info; self.words = words; self.verses = verses; self.sentenceStarts = sentenceStarts
    }

    func verses(inChapter c: Int) -> ArraySlice<Verse> {
        let lo = verses.firstIndex { $0.chapter == c } ?? 0
        let hi = verses[lo...].firstIndex { $0.chapter != c } ?? verses.endIndex
        return verses[lo..<hi]
    }

    func sentenceRange(containing i: Int) -> Range<Int> {
        var lo = 0, hi = sentenceStarts.count
        while lo < hi { // last start <= i
            let mid = (lo + hi) / 2
            if sentenceStarts[mid] <= i { lo = mid + 1 } else { hi = mid }
        }
        let k = max(lo - 1, 0)
        let start = sentenceStarts[k]
        let end = k + 1 < sentenceStarts.count ? sentenceStarts[k + 1] : words.count
        return start..<end
    }

    func sentences(inChapter c: Int) -> [Range<Int>] {
        let vs = verses(inChapter: c)
        guard let first = vs.first, let last = vs.last else { return [] }
        var out: [Range<Int>] = []
        var i = first.range.lowerBound
        while i < last.range.upperBound {
            let r = sentenceRange(containing: i)
            out.append(max(r.lowerBound, first.range.lowerBound)..<min(r.upperBound, last.range.upperBound))
            i = r.upperBound
        }
        return out
    }
}

// MARK: - Liturgy

enum Role: String, Codable {
    case deacon, priest, choir, people, reader, rubric

    var greekLabel: String {
        switch self {
        case .deacon: "Ὁ Διάκονος"
        case .priest: "Ὁ Ἱερεύς"
        case .choir: "Ὁ Χορός"
        case .people: "Ὁ Λαός"
        case .reader: "Ὁ Ἀναγνώστης"
        case .rubric: ""
        }
    }
    var englishLabel: String { rawValue.capitalized }
}

struct LiturgyBlock: Codable {
    let r: Role
    let t: String
    /// 1 for a priest's prayer that is often said silently (shown smaller, and labeled so).
    var q: Int? = nil
    var quiet: Bool { q == 1 }
}

struct LiturgySection: Codable, Identifiable, Hashable {
    let id: String
    let gr: String
    let en: String
    let blocks: [LiturgyBlock]
    /// Set when this section is one of several forms of a part (e.g. the Typika instead of the
    /// «Ταῖς πρεσβείαις» antiphons): `alt` names the slot, `variant` the form it belongs to.
    var alt: String? = nil
    var variant: String? = nil
    static func == (a: Self, b: Self) -> Bool { a.id == b.id && a.gr == b.gr }
    func hash(into h: inout Hasher) { h.combine(id); h.combine(gr) }
}

struct AltName: Codable, Hashable { let gr: String; let en: String }

struct Service: Codable, Identifiable, Hashable {
    let id: String
    let gr: String
    let en: String
    let about: String
    var alts: [String: AltName]? = nil
    let sections: [LiturgySection]
    static func == (a: Self, b: Self) -> Bool { a.id == b.id }
    func hash(into h: inout Hasher) { h.combine(id) }

    /// The forms a slot can take, in book order (the first is the default).
    func variants(of slot: String) -> [String] {
        var seen: [String] = []
        for s in sections where s.alt == slot {
            if let v = s.variant, !seen.contains(v) { seen.append(v) }
        }
        return seen
    }

    func chosenVariant(of slot: String, _ choices: LiturgyChoices = .shared) -> String? {
        let all = variants(of: slot)
        if let v = choices.variant(service: id, slot: slot), all.contains(v) { return v }
        return all.first
    }

    /// The sections as this parish sings them: shared parts plus the chosen form of each slot.
    func visibleSections(_ choices: LiturgyChoices = .shared) -> [LiturgySection] {
        sections.filter { s in
            guard let slot = s.alt else { return true }
            return s.variant == chosenVariant(of: slot, choices)
        }
    }
}

/// Which form of each alternative part the user follows (Typika or «Ταῖς πρεσβείαις», which
/// Communion Hymn…), remembered per service.
@Observable
final class LiturgyChoices {
    static let shared = LiturgyChoices()
    private static let storeKey = "liturgyChoices"
    private(set) var picks: [String: String]

    private init() {
        picks = UserDefaults.standard.dictionary(forKey: Self.storeKey) as? [String: String] ?? [:]
    }

    func variant(service: String, slot: String) -> String? { picks["\(service).\(slot)"] }

    func choose(_ variant: String, service: String, slot: String) {
        picks["\(service).\(slot)"] = variant
        UserDefaults.standard.set(picks, forKey: Self.storeKey)
    }
}

/// A liturgy section flattened into tappable words, with per-block sentence ranges.
struct FlatSection {
    struct Paragraph { let role: Role; let text: String; let range: Range<Int>; var quiet = false; var block = 0 }
    let words: [String]
    let paragraphs: [Paragraph]
    let sentences: [Range<Int>]

    init(_ section: LiturgySection) {
        var words: [String] = [], paras: [Paragraph] = [], sents: [Range<Int>] = []
        for (n, b) in section.blocks.enumerated() {
            if b.r == .rubric {
                paras.append(Paragraph(role: .rubric, text: b.t, range: words.count..<words.count))
                continue
            }
            let start = words.count
            var sentStart = start
            for w in b.t.split(whereSeparator: \.isWhitespace) {
                words.append(String(w))
                if GreekText.endsSentence(String(w)) {
                    sents.append(sentStart..<words.count); sentStart = words.count
                }
            }
            if sentStart < words.count { sents.append(sentStart..<words.count) }
            paras.append(Paragraph(role: b.r, text: b.t, range: start..<words.count, quiet: b.quiet, block: n))
        }
        self.words = words; self.paragraphs = paras; self.sentences = sents
    }

    func sentenceRange(containing i: Int) -> Range<Int> {
        sentences.first { $0.contains(i) } ?? i..<(i + 1)
    }
}

// MARK: - Lexicon

struct Lexicon {
    struct Entry { let lemma: String; let gloss: String }
    let lemmas: [Entry]
    let forms: [String: Int]

    func entry(_ id: Int) -> Entry? { lemmas.indices.contains(id) ? lemmas[id] : nil }

    /// Best-effort lookup of an arbitrary inflected form (used for liturgical texts).
    func lookup(form: String) -> Entry? {
        let key = GreekText.bare(GreekText.stripPunctuation(form))
        guard let id = forms[key] else { return nil }
        return entry(id)
    }
}

// MARK: - Loading

@MainActor
final class Library {
    static let shared = Library()

    let books: [BookInfo]
    let services: [Service]
    let lexicon: Lexicon
    private var cache: [Int: Book] = [:]

    private init() {
        books = Library.decode([BookInfo].self, "nt/books") ?? []
        services = Library.decode(LiturgyFile.self, "liturgy")?.services ?? []
        if let raw = Library.decode(RawLexicon.self, "lexicon") {
            lexicon = Lexicon(lemmas: raw.lemmas.map { .init(lemma: $0.first ?? "", gloss: $0.dropFirst().first ?? "") },
                              forms: raw.forms)
        } else {
            lexicon = Lexicon(lemmas: [], forms: [:])
        }
    }

    func book(_ id: Int) -> Book? {
        if let b = cache[id] { return b }
        guard let info = books.first(where: { $0.id == id }),
              let raw = Library.decode(RawBook.self, String(format: "nt/%02d", id)) else { return nil }
        let words = raw.w.map { NTWord(text: $0.text, lemmaID: $0.lemma, pos: $0.pos, parse: $0.parse) }
        var verses: [Verse] = []
        for (k, v) in raw.v.enumerated() {
            let end = k + 1 < raw.v.count ? raw.v[k + 1][2] : words.count
            verses.append(Verse(chapter: v[0], verse: v[1], range: v[2]..<end))
        }
        let b = Book(info: info, words: words, verses: verses, sentenceStarts: raw.s)
        cache[id] = b
        return b
    }

    private struct LiturgyFile: Codable { let services: [Service] }
    private struct RawLexicon: Codable { let lemmas: [[String]]; let forms: [String: Int] }
    private struct RawBook: Codable {
        struct W: Codable {
            let text: String, lemma: Int, pos: String, parse: String
            init(from d: Decoder) throws {
                var c = try d.unkeyedContainer()
                text = try c.decode(String.self); lemma = try c.decode(Int.self)
                pos = try c.decode(String.self); parse = try c.decode(String.self)
            }
            func encode(to e: Encoder) throws {}
        }
        let w: [W]; let v: [[Int]]; let s: [Int]
    }

    private static func decode<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
        guard let url = Bundle.main.url(forResource: "Data/\(name)", withExtension: "json"),
              let data = try? Data(contentsOf: url) else {
            assertionFailure("missing resource Data/\(name).json")
            return nil
        }
        do { return try JSONDecoder().decode(T.self, from: data) } catch {
            assertionFailure("decode \(name): \(error)")
            return nil
        }
    }
}
