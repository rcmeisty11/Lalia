import SwiftUI

struct ChapterRef: Hashable { let book: Int; let chapter: Int }

struct BookListView: View {
    @Binding var path: NavigationPath
    private let books = Library.shared.books
    private let groups: [(String, ClosedRange<Int>)] = [
        ("Gospels and Acts", 1...5), ("Letters of Paul", 6...19), ("General Letters", 20...26), ("Revelation", 27...27),
    ]

    var body: some View {
        List {
            ForEach(groups, id: \.0) { title, ids in
                Section(title) {
                    ForEach(books.filter { ids.contains($0.id) }) { b in
                        NavigationLink(value: b) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(b.gr).font(.system(.body, design: .serif))
                                Text(b.en).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
        }
        .navigationTitle("Καινὴ Διαθήκη")
        .navigationDestination(for: BookInfo.self) { ChapterGrid(book: $0) }
        .navigationDestination(for: ChapterRef.self) { ChapterView(ref: $0, path: $path) }
    }
}

struct ChapterGrid: View {
    let book: BookInfo
    var body: some View {
        ScrollView {
            LazyVGrid(columns: [GridItem(.adaptive(minimum: 56), spacing: 12)], spacing: 12) {
                ForEach(1...book.chapters, id: \.self) { c in
                    NavigationLink(value: ChapterRef(book: book.id, chapter: c)) {
                        Text("\(c)").font(.title3.monospacedDigit())
                            .frame(maxWidth: .infinity, minHeight: 52)
                            .background(.quaternary.opacity(0.6), in: RoundedRectangle(cornerRadius: 10))
                    }
                    .buttonStyle(.plain)
                }
            }
            .padding()
        }
        .navigationTitle(book.en)
    }
}

struct ChapterView: View {
    let ref: ChapterRef
    @Binding var path: NavigationPath
    @State private var speech = SpeechController.shared
    @State private var chant = ChantPlayer.shared
    @AppStorage("fontSize") private var fontSize = 22.0
    @AppStorage("lastChapter") private var lastChapter = ""

    private var book: Book? { Library.shared.book(ref.book) }
    private var context: String { "nt.\(ref.book)" }
    private var chantKey: String { "nt.\(ref.book).\(ref.chapter)" }

    var body: some View {
        Group {
            if let book {
                reader(book)
            } else {
                ContentUnavailableView("Couldn’t load this book", systemImage: "exclamationmark.triangle")
            }
        }
        .navigationTitle("\(book?.info.en ?? "") \(ref.chapter)")
        .navigationBarTitleDisplayMode(.inline)
        .onAppear {
            lastChapter = "\(ref.book):\(ref.chapter)"
            #if DEBUG
            // Simulator testing: launch with `-demoTap <word index>` to tap a word automatically.
            let demo = UserDefaults.standard.integer(forKey: "demoTap")
            if demo > 0, let book { DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) { tap(demo, in: book) } }
            #endif
        }
        .onDisappear { if speech.speaking?.context == context { speech.stop() } }
    }

    @ViewBuilder
    private func reader(_ book: Book) -> some View {
        let sel = speech.selected?.context == context ? speech.selected?.index : nil
        // Highlight the word being spoken, or else the words being sung in a synced recording.
        let spk: Range<Int>? = speech.speaking?.context == context ? speech.speaking.map { $0.index..<($0.index + 1) }
            : chant.key == chantKey ? chant.followRange : nil
        ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    Text(book.info.gr + " \(greekNumeral(ref.chapter))")
                        .font(.system(.title2, design: .serif).weight(.semibold))
                        .padding(.bottom, 4)
                    ChantBar(key: chantKey)
                    ForEach(book.verses(inChapter: ref.chapter), id: \.range.lowerBound) { v in
                        GreekParagraph(
                            words: v.range.map { ($0, book.words[$0].text) },
                            lead: "\(v.verse)",
                            selected: sel.flatMap { v.range.contains($0) ? $0 : nil },
                            speaking: clip(spk, to: v.range),
                            fontSize: fontSize,
                            onTap: { tap($0, in: book) }
                        )
                        .equatable()
                        .id(v.range.lowerBound)
                    }
                    chapterNav(book)
                }
                .padding()
                .padding(.bottom, sel != nil ? 180 : 0)
            }
            .onChange(of: spk?.lowerBound) { _, new in
                guard let new, let v = book.verses.last(where: { $0.range.lowerBound <= new }) else { return }
                withAnimation { proxy.scrollTo(v.range.lowerBound, anchor: .center) }
            }
        }
        .safeAreaInset(edge: .bottom) {
            if let i = sel { card(for: i, in: book) }
        }
        .animation(.snappy, value: sel)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                ChantMenu(key: chantKey)
                Button {
                    if speech.isSpeaking { speech.stop() } else { playChapter(book) }
                } label: {
                    Image(systemName: speech.isSpeaking ? "stop.fill" : "play.fill")
                }
                .accessibilityLabel(speech.isSpeaking ? "Stop" : "Read chapter aloud")
            }
        }
    }

    private func card(for i: Int, in book: Book) -> some View {
        let w = book.words[i]
        let entry = Library.shared.lexicon.entry(w.lemmaID)
        return WordCard(
            surface: w.text, lemma: entry?.lemma, gloss: entry?.gloss,
            analysis: Morphology.describe(pos: w.pos, parse: w.parse),
            onSpeakWord: { speech.speak(context: context, words: [(i, w.text)]) },
            onSpeakSentence: { speakSentence(i, in: book) },
            onClose: { speech.stop(); speech.selected = nil }
        )
    }

    /// Tapping a word jumps a synced recording there if one is loaded; otherwise reads the sentence aloud.
    private func tap(_ i: Int, in book: Book) {
        if chant.play(word: i, key: chantKey) {
            speech.selected = WordRef(context: context, index: i)
        } else {
            speakSentence(i, in: book)
        }
    }

    private func speakSentence(_ i: Int, in book: Book) {
        let r = book.sentenceRange(containing: i)
        speech.speak(context: context, words: r.map { ($0, book.words[$0].text) }, selecting: i)
    }

    private func playChapter(_ book: Book) {
        speech.selected = nil
        let sentences = book.sentences(inChapter: ref.chapter).map { r in r.map { ($0, book.words[$0].text) } }
        speech.speakSequence(context: context, sentences: sentences)
    }

    @ViewBuilder
    private func chapterNav(_ book: Book) -> some View {
        HStack {
            if ref.chapter > 1 {
                Button { go(ref.chapter - 1) } label: { Label("Chapter \(ref.chapter - 1)", systemImage: "chevron.left") }
            }
            Spacer()
            if ref.chapter < book.info.chapters {
                Button { go(ref.chapter + 1) } label: {
                    Label("Chapter \(ref.chapter + 1)", systemImage: "chevron.right").labelStyle(TrailingIcon())
                }
            }
        }
        .buttonStyle(.bordered)
        .padding(.top, 12)
    }

    private func go(_ c: Int) {
        speech.stop(); speech.selected = nil
        path.removeLast()
        path.append(ChapterRef(book: ref.book, chapter: c))
    }
}

struct TrailingIcon: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 6) { configuration.title; configuration.icon }
    }
}

/// Greek alphabetic numeral (1 → Αʹ, 12 → ΙΒʹ, 28 → ΚΗʹ).
func greekNumeral(_ n: Int) -> String {
    let ones = ["", "Α", "Β", "Γ", "Δ", "Ε", "ΣΤ", "Ζ", "Η", "Θ"]
    let tens = ["", "Ι", "Κ", "Λ", "Μ", "Ν", "Ξ", "Ο", "Π", "Ϙ"]
    return tens[(n / 10) % 10] + ones[n % 10] + "ʹ"
}
