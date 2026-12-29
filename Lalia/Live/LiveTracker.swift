import Foundation

/// "Where are we": follows one service's text word by word, knowing only what has been heard so far.
/// A Swift port of tools/live_track.py (keep the two in step; the constants are the same):
/// - words are compared by how they sound in modern Greek,
/// - runs of agreeing words score,
/// - a jump (a sermon, a hymn not in the text, a part not sung) costs `gapOpen` once,
/// - skipping text costs a little per word, so of two copies of a repeated litany the nearer one wins,
/// - a jump anywhere from the best place costs `jump`, so an early wrong place can be left.
/// Each heard word updates every text word's score in one sweep (well under a millisecond).
final class LiveTracker {
    static let minSim = 0.5
    static let gapOpen = 0.8
    static let skipText = 0.002     // optional text: nearly free to skip
    static let skipFixed = 0.005    // the fixed text costs more, so a lone look-alike word far ahead doesn't pull
    static let margin = 1.0         // the shown part changes when elsewhere beats it by this (about two good words)
    static let pace = 1.0           // text words a second the service can plausibly move on by…
    static let paceCost = 0.05      // …and the extra lead needed per word beyond that
    static let jump = 16.0
    /// The shown part also changes once the best place elsewhere has led it (by `margin`) for this many heard
    /// words in a row. Without it a place reached by a jump back trails the true place by exactly `jump`, and a
    /// far jump ahead (opening Live in the middle of a service) never wins.
    static let persist = 12
    /// Walking in: show nothing ("Listening…") until the best place has this much evidence (about four
    /// well-heard words), rather than a guess from one or two look-alikes…
    static let showMin = 4.0
    /// …and for the first `coldWords` heard words after that, change part after only `coldPersist` words
    /// of lead (the first place shown is the least sure).
    static let coldPersist = 4
    static let coldWords = 80
    private static let neg = -1e9

    let text: LiveText
    /// For each tracked word: its line and its index in the line.
    let lineOf: [Int]
    let wordOf: [Int]
    /// The tracked words themselves.
    let words: [String]

    private let f: [Int32]                  // form of each tracked word
    private let forms: [[UInt32]]           // the forms' sounds as scalars
    private let formIndex: [String: Int]
    private let weight: [Double]
    private let skip: [Double]
    private let cum: [Double]
    private let pid: [Int32]                // part of each tracked word
    private let spell: [String: [Int]]

    private var M: [Double], X: [Double], Y: [Double]
    private var LM: [Int], LX: [Int], LY: [Int]
    private var TM: [Double], TX: [Double], TY: [Double]
    private var rows: [String: [Double]] = [:]

    /// The place shown: (tracked word, when it was heard, score).
    private(set) var shown: (j: Int, t: Double, score: Double)?
    private var since = 0.0
    private var lead = 0
    private var firstShown: Int?
    private(set) var heard = 0
    /// How many heard words moved (or confirmed) the place: words recognised, not just heard.
    private(set) var matched = 0

    /// `english`: follow the text in its English translation instead (the lines that have one).
    init(_ text: LiveText, english: Bool = false) {
        self.text = text
        var words: [String] = []
        var lineOf: [Int] = [], wordOf: [Int] = [], f: [Int32] = [], skip: [Double] = [], cumv: [Double] = []
        var pid: [Int32] = []
        var formIndex: [String: Int] = [:], forms: [[UInt32]] = []
        var total = 0.0
        for line in text.lines {
            let part = text.parts[line.part]
            let cheap = part.optional || line.quiet
            let said = english ? (Translations.shared.text(for: line.key, in: .english) ?? "").split(whereSeparator: \.isWhitespace).map(String.init) : line.words
            for (k, w) in said.enumerated() {
                let s = Self.sound(w)
                guard !s.isEmpty else { continue }
                lineOf.append(line.id); wordOf.append(k); words.append(w)
                let fi = formIndex[s] ?? { forms.append(Array(s.unicodeScalars.map(\.value))); formIndex[s] = forms.count - 1; return forms.count - 1 }()
                f.append(Int32(fi))
                skip.append(cheap ? Self.skipText : Self.skipFixed)
                total += cheap ? 0 : 1
                cumv.append(total)
                pid.append(Int32(line.part))
            }
        }
        self.words = words
        self.lineOf = lineOf; self.wordOf = wordOf; self.f = f; self.skip = skip; self.cum = cumv; self.pid = pid
        self.forms = forms; self.formIndex = formIndex
        // Short words (καί, τοῦ, ὁ) agree by chance; they count for less. (Counting words found all through
        // the text, like ἀμήν, for less too was tried on 12-01 and made it worse: 68% → 55% right part.)
        self.weight = f.map { let n = forms[Int($0)].count; return n <= 2 ? 0.25 : n <= 3 ? 0.5 : 1.0 }
        self.spell = (english ? [:] : Self.spellings()).mapValues { d in d.compactMap { x, n in n >= 2 ? formIndex[x] : nil } }
        let m = f.count
        M = Array(repeating: Self.neg, count: m + 1); X = M; Y = Array(repeating: 0, count: m + 1)
        LM = Array(repeating: -1, count: m + 1); LX = LM; LY = LM
        TM = Array(repeating: -1, count: m + 1); TX = TM; TY = TM
    }

    var count: Int { f.count }

    // MARK: hearing

    /// One heard word, `t` = when it ended (seconds since listening began).
    func hear(_ word: String, at t: Double) {
        let s = Self.sound(word)
        guard !s.isEmpty, !f.isEmpty else { return }
        step(row(s), t)
        heard += 1
        let before = shown
        update()
        if let s = shown, before == nil || before!.j != s.j || before!.t != s.t { matched += 1 }
    }

    private func row(_ s: String) -> [Double] {
        if let r = rows[s] { return r }
        let a = Array(s.unicodeScalars.map(\.value))
        var r = forms.map { Self.similarity(a, $0) }
        for k in spell[s] ?? [] { r[k] = max(r[k], 0.9) }
        if rows.count > 20_000 { rows.removeAll() }
        rows[s] = r
        return r
    }

    private func step(_ sim: [Double], _ t: Double) {
        let m = f.count, neg = Self.neg, gap = Self.gapOpen, minSim = Self.minSim
        let pM = M, pX = X, pY = Y, pLM = LM, pLX = LX, pLY = LY, pTM = TM, pTX = TX, pTY = TY
        var top = neg
        for j in 0...m { top = max(top, pM[j], pX[j], pY[j]) }
        M[0] = neg; Y[0] = neg
        X[0] = 0; LX[0] = -1; TX[0] = -1                // heard words before the text starts: free
        for j in 1...m {
            let s = sim[Int(f[j - 1])]
            if s >= minSim {
                let gain = ((s - minSim) * 2 + 0.2) * weight[j - 1]
                M[j] = max(pM[j - 1], pX[j - 1], pY[j - 1], top - Self.jump) + gain
                LM[j] = j - 1; TM[j] = t
            } else {
                M[j] = neg
            }
            // skip this heard word
            var best = pM[j] - gap, l = pLM[j], tt = pTM[j]
            if pX[j] > best { best = pX[j]; l = pLX[j]; tt = pTX[j] }
            if pY[j] - gap > best { best = pY[j] - gap; l = pLY[j]; tt = pTY[j] }
            X[j] = best; LX[j] = l; TX[j] = tt
            // skip text word j
            best = M[j - 1] - gap; l = LM[j - 1]; tt = TM[j - 1]
            if X[j - 1] - gap > best { best = X[j - 1] - gap; l = LX[j - 1]; tt = TX[j - 1] }
            if Y[j - 1] > best { best = Y[j - 1]; l = LY[j - 1]; tt = TY[j - 1] }
            Y[j] = best - skip[j - 1]; LY[j] = l; TY[j] = tt
        }
    }

    /// (score, last paired word, its time) of the best pairing, or of the best ending in `part`.
    private func best(inPart part: Int32? = nil) -> (Double, Int, Double) {
        var b = 0.0, bl = -1, bt = -1.0
        for (S, L, T) in [(M, LM, TM), (X, LX, TX), (Y, LY, TY)] {
            for j in S.indices where S[j] > b {
                let l = L[j]
                if let part { guard l >= 0, pid[l] == part else { continue } }
                b = S[j]; bl = l; bt = T[j]
            }
        }
        return (b, bl, bt)
    }

    /// Move the shown place: freely within the shown part; to another part only when the best place there
    /// beats the shown part's best by `margin` (more for a long jump ahead in little time).
    private func update() {
        let (b, l, t) = best()
        guard l >= 0 else { return }
        if shown == nil && b < Self.showMin { return }
        guard let cur = shown, pid[l] != pid[cur.j] else {
            if shown == nil { since = t; firstShown = heard }
            shown = (l, t, b); return
        }
        let here = best(inPart: pid[cur.j])
        let ahead = cum[l] - cum[cur.j] - Self.pace * max(0, t - (here.1 >= 0 ? here.2 : since))
        let need = Self.margin + Self.paceCost * max(0, ahead)
        lead = b - here.0 >= Self.margin ? lead + 1 : 0
        let cold = firstShown.map { heard - $0 < Self.coldWords } ?? false
        if b - here.0 >= need || here.1 < 0 || lead >= (cold ? Self.coldPersist : Self.persist) {
            shown = (l, t, b); since = t; lead = 0
        } else {
            shown = (here.1, here.2, here.0)
        }
    }

    /// Someone tapped this word ("we're here"): make it the best place, ahead of everything by `jump`, so
    /// the next words heard carry on from it (and a wrong tap is still left once the sound disagrees).
    func place(at j: Int, t: Double) {
        guard f.indices.contains(j) else { return }
        var top = 0.0
        for k in M.indices { top = max(top, M[k], X[k], Y[k]) }
        let s = top + Self.jump
        X[j + 1] = s; LX[j + 1] = j; TX[j + 1] = t
        shown = (j, t, s); since = t; lead = 0
        if firstShown == nil { firstShown = heard }
    }

    /// The same place was found in the other language: go on from this word, only just ahead of the rest, so that
    /// what is heard next decides. `recognised`: a word was, there (not only keeping the two in step).
    func carry(to j: Int, t: Double, recognised: Bool) {
        guard f.indices.contains(j) else { return }
        var top = 0.0
        for k in M.indices { top = max(top, M[k], X[k], Y[k]) }
        let s = max(top, Self.showMin) + 0.01
        X[j + 1] = s; LX[j + 1] = j; TX[j + 1] = t
        if shown == nil || pid[shown!.j] != pid[j] { since = t; lead = 0 }
        shown = (j, t, s)
        if firstShown == nil { firstShown = heard }
        if recognised { matched += 1 }
    }

    /// The voice may go on from any of these words: none of them costs a jump, so what is heard next decides.
    func open(at starts: [Int]) {
        var top = 0.0
        for k in M.indices { top = max(top, M[k], X[k], Y[k]) }
        for j in starts where j > 0 && f.indices.contains(j) && X[j] < top - 0.2 { X[j] = top - 0.2; LX[j] = j - 1; TX[j] = -1 }
    }

    /// The sound fits the text up to this word (LineFitter): carry on from here, as from a recognised word.
    func fitted(at j: Int, t: Double) {
        place(at: j, t: t)
        matched += 1
    }

    /// The first tracked word of a line (nil: a line with nothing to track).
    func first(ofLine line: Int) -> Int? { lineOf.firstIndex(of: line) }

    /// The best score so far (how sure this text is the one being sung, relative to other services).
    var score: Double { shown?.score ?? 0 }

    // MARK: sound

    private static let subs: [(String, String)] = [("ου", "u"), ("αυ", "αβ"), ("ευ", "εβ"), ("ηυ", "ιβ"), ("ει", "ι"),
                                                   ("οι", "ι"), ("υι", "ι"), ("αι", "ε"), ("η", "ι"), ("υ", "ι"),
                                                   ("ω", "ο"), ("γγ", "γκ")]

    /// How a Greek word sounds in modern pronunciation, as plain letters: «δεηθῶμεν» → «διθομεν»
    /// (match_text.sound).
    static func sound(_ word: String) -> String {
        var w = ""
        for u in word.lowercased().decomposedStringWithCanonicalMapping.unicodeScalars {
            if u.properties.canonicalCombiningClass != .notReordered { continue }
            let v = u.value == 0x03C2 ? 0x03C3 : u.value              // ς → σ
            if (0x03B1...0x03C9).contains(v) || (0x61...0x7A).contains(v) { w.unicodeScalars.append(Unicode.Scalar(v)!) }
        }
        for (a, b) in subs { w = w.replacingOccurrences(of: a, with: b) }
        // double letters sound single (re.sub(r"(.)\1", r"\1"))
        let s = Array(w.unicodeScalars)
        var out = String.UnicodeScalarView(), i = 0
        while i < s.count {
            out.append(s[i])
            i += (i + 1 < s.count && s[i + 1] == s[i]) ? 2 : 1
        }
        return String(out)
    }

    /// 1 − Levenshtein distance / longer length (rapidfuzz's normalized_similarity).
    static func similarity(_ a: [UInt32], _ b: [UInt32]) -> Double {
        if a.isEmpty && b.isEmpty { return 1 }
        if a.isEmpty || b.isEmpty { return 0 }
        var prev = Array(0...b.count), cur = Array(repeating: 0, count: b.count + 1)
        for i in 1...a.count {
            cur[0] = i
            for j in 1...b.count {
                cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] == b[j - 1] ? 0 : 1))
            }
            swap(&prev, &cur)
        }
        return 1 - Double(prev[b.count]) / Double(max(a.count, b.count))
    }

    /// Whisper's habitual misspellings, learned from tagged services (tools/learn.py → Data/live/spellings.json):
    /// {heard sound: {text sound: count}}.
    private static let spellingTable: [String: [String: Int]] = {
        guard let url = Bundle.main.url(forResource: "Data/live/spellings", withExtension: "json"),
              let data = try? Data(contentsOf: url) else { return [:] }
        return (try? JSONDecoder().decode([String: [String: Int]].self, from: data)) ?? [:]
    }()
    static func spellings() -> [String: [String: Int]] { spellingTable }
}
