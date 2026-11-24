import Foundation

enum GreekText {
    static let sentenceEnders: Set<Character> = [".", ";", "\u{037E}", "\u{0387}", "\u{00B7}"]
    private static let trailingQuotes: Set<Character> = ["’", "'", "”", "\"", "»", ")", "]"]

    static func endsSentence(_ word: String) -> Bool {
        var w = Substring(word)
        while let last = w.last, trailingQuotes.contains(last) { w = w.dropLast() }
        guard let last = w.last else { return false }
        // An elided word ends in an apostrophe, never a sentence mark.
        return sentenceEnders.contains(last)
    }

    static func stripPunctuation(_ s: String) -> String {
        String(s.unicodeScalars.filter { CharacterSet.letters.contains($0) || CharacterSet.nonBaseCharacters.contains($0) }
            .map(Character.init))
    }

    /// Lowercase, without diacritics, final sigma folded: matches the build script's `bare()`.
    static func bare(_ s: String) -> String {
        s.lowercased()
            .decomposedStringWithCanonicalMapping
            .unicodeScalars.filter { !CharacterSet.nonBaseCharacters.contains($0) }
            .reduce(into: "") { $0.unicodeScalars.append($1) }
            .precomposedStringWithCanonicalMapping
            .replacingOccurrences(of: "ς", with: "σ")
    }

    /// Convert polytonic Greek to the monotonic orthography that the iOS Greek voice reads best.
    /// Breathings, circumflex and iota subscript are dropped; grave and circumflex become the acute (tonos).
    static func monotonic(_ s: String) -> String {
        var out = String.UnicodeScalarView()
        for u in s.decomposedStringWithCanonicalMapping.unicodeScalars {
            switch u.value {
            case 0x0313, 0x0314, 0x0345, 0x0343: continue        // psili, dasia, ypogegrammeni, koronis
            case 0x0300, 0x0342, 0x0341: out.append(Unicode.Scalar(0x0301)!) // grave, perispomeni → acute
            case 0x00B7, 0x0387: out.append(",")                 // ano teleia: a pause
            case 0x2019, 0x02BC, 0x1FBD, 0x0027: continue        // elision marks
            default: out.append(u)
            }
        }
        // A word may now carry two acutes (enclitic accent); keep the first.
        let words = String(out).precomposedStringWithCanonicalMapping.split(separator: " ", omittingEmptySubsequences: false)
        return words.map(keepOneAccent).joined(separator: " ")
    }

    private static func keepOneAccent(_ w: Substring) -> String {
        var seen = false
        var out = String.UnicodeScalarView()
        for u in String(w).decomposedStringWithCanonicalMapping.unicodeScalars {
            if u.value == 0x0301 { if seen { continue }; seen = true }
            out.append(u)
        }
        return String(out).precomposedStringWithCanonicalMapping
    }
}

/// Human-readable MorphGNT analysis.
enum Morphology {
    static func partOfSpeech(_ pos: String) -> String {
        switch pos {
        case "A": "Adjective"; case "C": "Conjunction"; case "D": "Adverb"; case "I": "Interjection"
        case "N": "Noun"; case "P": "Preposition"; case "RA": "Article"; case "RD": "Demonstrative pronoun"
        case "RI": "Interrogative/indefinite pronoun"; case "RP": "Personal pronoun"; case "RR": "Relative pronoun"
        case "V": "Verb"; case "X": "Particle"
        default: pos
        }
    }

    static func describe(pos: String, parse: String) -> String {
        let c = Array(parse)
        guard c.count == 8 else { return partOfSpeech(pos) }
        func m(_ ch: Character, _ table: [Character: String]) -> String? { table[ch] }
        let person = m(c[0], ["1": "1st person", "2": "2nd person", "3": "3rd person"])
        let tense = m(c[1], ["P": "present", "I": "imperfect", "F": "future", "A": "aorist", "X": "perfect", "Y": "pluperfect"])
        let voice = m(c[2], ["A": "active", "M": "middle", "P": "passive"])
        let mood = m(c[3], ["I": "indicative", "D": "imperative", "S": "subjunctive", "O": "optative", "N": "infinitive", "P": "participle"])
        let gcase = m(c[4], ["N": "nominative", "G": "genitive", "D": "dative", "A": "accusative", "V": "vocative"])
        let number = m(c[5], ["S": "singular", "P": "plural"])
        let gender = m(c[6], ["M": "masculine", "F": "feminine", "N": "neuter"])
        let degree = m(c[7], ["C": "comparative", "S": "superlative"])
        let parts = [tense, voice, mood, person, gcase, number, gender, degree].compactMap { $0 }
        return ([partOfSpeech(pos)] + (parts.isEmpty ? [] : [parts.joined(separator: " ")])).joined(separator: " · ")
    }
}
