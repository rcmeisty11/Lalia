import Foundation

/// Word timings for one recording: "word N starts at t seconds".
///
/// Stored next to the recording as `<key>.timing.json`. Marks don't have to cover every word.
/// A mark on the first word of each line gives line-by-line highlighting.
/// Each mark also stores the word's text, so a sync survives later corrections to the text
/// (see `resolved(against:)`).
struct ChantTiming: Codable, Equatable {
    struct Mark: Codable, Equatable {
        var word: Int
        var t: Double
        var text: String
    }

    var version = 1
    var key: String
    /// Sorted by word; times strictly increase.
    var marks: [Mark] = []
    /// One past the last word of the passage. Not stored; filled in by `resolved(against:)`.
    var end = 0

    enum CodingKeys: String, CodingKey { case version, key, marks }

    /// Longest run highlighted from one mark, so a half-finished sync doesn't light up the whole page.
    static let maxSpan = 60

    func mark(for word: Int) -> Mark? { marks.first { $0.word == word } }

    /// The nearest mark at or before `word`, used to seek when a word is tapped.
    func mark(atOrBefore word: Int) -> Mark? { marks.last { $0.word <= word } }

    /// Index of the last mark whose time is ≤ `time`.
    private func index(at time: Double) -> Int? {
        var lo = 0, hi = marks.count
        while lo < hi {
            let mid = (lo + hi) / 2
            if marks[mid].t <= time { lo = mid + 1 } else { hi = mid }
        }
        return lo == 0 ? nil : lo - 1
    }

    /// The words being sung at `time`: from the current mark up to the next one.
    func span(at time: Double) -> Range<Int>? {
        guard let k = index(at: time) else { return nil }
        let start = marks[k].word
        let next = k + 1 < marks.count ? marks[k + 1].word : max(end, start + 1)
        return start..<max(start + 1, min(next, start + Self.maxSpan))
    }

    /// Set `word` to start at `t`. Removes any marks that would now be out of order,
    /// so re-tapping from the middle of a passage overwrites what follows.
    mutating func set(_ word: Int, at t: Double, text: String) {
        let t = max(0, t)
        marks.removeAll { $0.word == word || ($0.word < word && $0.t >= t) || ($0.word > word && $0.t <= t) }
        let i = marks.firstIndex { $0.word > word } ?? marks.count
        marks.insert(Mark(word: word, t: t, text: text), at: i)
    }

    mutating func remove(_ word: Int) { marks.removeAll { $0.word == word } }

    /// Shift one mark by `delta` seconds, staying between its neighbours.
    mutating func nudge(_ word: Int, by delta: Double) {
        guard let i = marks.firstIndex(where: { $0.word == word }) else { return }
        let lo = i > 0 ? marks[i - 1].t + 0.01 : 0
        let hi = i + 1 < marks.count ? marks[i + 1].t - 0.01 : .infinity
        marks[i].t = min(max(marks[i].t + delta, lo), hi)
    }

    /// Re-attach marks to the current text. If a word was added or removed since syncing,
    /// each mark is moved to the nearest word with the same spelling, or dropped if none is found.
    func resolved(against text: SyncText) -> ChantTiming {
        var out = self
        out.marks = []
        out.end = text.end
        let offsets = [0] + (1...40).flatMap { [$0, -$0] }
        for m in marks {
            let want = Self.norm(m.text)
            let after = out.marks.last?.word ?? Int.min
            guard let w = offsets.lazy.map({ m.word + $0 })
                    .first(where: { $0 > after && text.word($0).map(Self.norm) == want }),
                  (out.marks.last?.t ?? -1) < m.t
            else { continue }
            out.marks.append(Mark(word: w, t: m.t, text: text.word(w) ?? m.text))
        }
        return out
    }

    private static func norm(_ s: String) -> String { GreekText.bare(GreekText.stripPunctuation(s)) }
}

/// The words of the passage a recording belongs to, in the same numbering the readers use.
struct SyncText {
    struct Para {
        var lead: String? = nil     // verse number
        var label: String? = nil    // who says it (liturgy)
        var rubric: String? = nil   // red instruction, no words
        let range: Range<Int>
    }

    let base: Int
    let words: [String]
    let paras: [Para]
    /// First word of each sentence or line, used when marking line by line.
    let lineStarts: [Int]

    var end: Int { base + words.count }
    var range: Range<Int> { base..<end }
    func word(_ i: Int) -> String? { range.contains(i) ? words[i - base] : nil }

    /// Build from a chant key: `nt.<book>.<chapter>` or `<service>.<section>`.
    @MainActor
    static func forKey(_ key: String) -> SyncText? {
        let p = key.split(separator: ".").map(String.init)
        if p.count == 3, p[0] == "nt", let b = Int(p[1]), let c = Int(p[2]), let book = Library.shared.book(b) {
            let verses = book.verses(inChapter: c)
            guard let first = verses.first, let last = verses.last else { return nil }
            let r = first.range.lowerBound..<last.range.upperBound
            return SyncText(
                base: r.lowerBound,
                words: r.map { book.words[$0].text },
                paras: verses.map { Para(lead: "\($0.verse)", range: $0.range) },
                lineStarts: book.sentences(inChapter: c).map(\.lowerBound)
            )
        }
        if p.count == 2,
           let svc = Library.shared.services.first(where: { $0.id == p[0] }),
           let sec = svc.sections.first(where: { $0.id == p[1] }) {
            let flat = FlatSection(sec)
            return SyncText(
                base: 0,
                words: flat.words,
                paras: flat.paragraphs.map {
                    $0.role == .rubric
                        ? Para(rubric: $0.text, range: $0.range)
                        : Para(label: $0.role.greekLabel + "  ·  " + $0.role.englishLabel, range: $0.range)
                },
                lineStarts: flat.sentences.map(\.lowerBound)
            )
        }
        return nil
    }
}
