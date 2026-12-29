import SwiftUI

/// "Show English" in the Liturgy tab: each Greek line with its English under it (see `Translations`).
enum EnglishLines {
    static let key = "showEnglish"

    struct Line: Identifiable {
        let id: Int                 // the sentence's place in its block
        let range: Range<Int>       // its words, counted from the start of the block
        let english: String?
    }

    /// The lines of a block, cut as `LiveText` cuts them, so their keys are the translations' keys.
    /// Nil if none of them has English: the block then stays in one piece.
    static func of(_ words: [String], block: String) -> [Line]? {
        var out: [Line] = [], start = 0
        func add(to end: Int) {
            out.append(Line(id: out.count, range: start..<end,
                            english: Translations.shared.text(for: "\(block).s\(out.count)", in: .english)))
            start = end
        }
        for (k, w) in words.enumerated() where GreekText.endsSentence(w) { add(to: k + 1) }
        if start < words.count { add(to: words.count) }
        return out.contains { $0.english != nil } ? out : nil
    }
}

/// The English under a Greek line: smaller, in the plain typeface, in a pale blue-grey box, so the Greek still leads.
struct EnglishLine: View {
    let text: String
    let greekSize: Double

    private static let ink = Color(uiColor: UIColor { t in
        t.userInterfaceStyle == .dark ? UIColor(red: 0.62, green: 0.72, blue: 0.84, alpha: 1)
                                      : UIColor(red: 0.29, green: 0.39, blue: 0.52, alpha: 1)
    })

    var body: some View {
        Text(text)
            .font(.system(size: max(14, greekSize * 0.7)))
            .lineSpacing(greekSize * 0.1)
            .foregroundStyle(Self.ink)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 10).padding(.vertical, 7)
            .background(Self.ink.opacity(0.1), in: RoundedRectangle(cornerRadius: 8))
            .overlay { RoundedRectangle(cornerRadius: 8).strokeBorder(Self.ink.opacity(0.22), lineWidth: 1) }
            .padding(.top, 3)
    }
}

/// The small button that turns the English on and off.
struct ShowEnglishButton: View {
    @AppStorage(EnglishLines.key) private var on = false

    var body: some View {
        Button { withAnimation(.snappy) { on.toggle() } } label: {
            Label(on ? "Hide English" : "Show English", systemImage: "character.bubble")
                .font(.caption.weight(.medium))
        }
        .buttonStyle(.bordered).buttonBorderShape(.capsule).controlSize(.small)
        .accessibilityHint("Shows each line's English under the Greek")
    }
}
