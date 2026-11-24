import SwiftUI

/// Tap-along editor: play a recording and tap "Mark" as each word (or line) begins.
/// Words that already have a time are shown in the accent color; the cursor word is highlighted.
struct SyncEditorView: View {
    let key: String
    let url: URL
    let text: SyncText

    @Environment(\.dismiss) private var dismiss
    @State private var player = ChantPlayer.shared
    @State private var draft: ChantTiming
    @State private var original: ChantTiming
    @State private var cursor: Int
    @State private var focus: Int?                       // mark shown in the nudge row
    @State private var history: [(ChantTiming, Int)] = []
    @State private var taps = 0
    @State private var confirmDiscard = false
    @State private var confirmClear = false
    @State private var error: String?
    @AppStorage("syncByLine") private var byLine = false
    @AppStorage("fontSize") private var fontSize = 22.0

    init(key: String, url: URL, text: SyncText) {
        self.key = key
        self.url = url
        self.text = text
        var t = ChantStore.shared.timing(for: key) ?? ChantTiming(key: key)
        t.key = key
        t.end = text.end
        _draft = State(initialValue: t)
        _original = State(initialValue: t)
        let next = t.marks.last.map { $0.word + 1 } ?? text.base
        _cursor = State(initialValue: min(max(next, text.base), max(text.end - 1, text.base)))
    }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        Text("Play the recording and tap Mark as each \(byLine ? "line" : "word") begins. Tap any word in the text to jump back to it. Marked words change color.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                        MarkableText(text: text, cursor: cursor, playing: draft.span(at: player.currentTime),
                                     marked: Set(draft.marks.map(\.word)), fontSize: fontSize, onTap: jump)
                    }
                    .padding()
                }
                .onChange(of: cursor) { _, c in
                    guard let k = text.paragraphIndex(containing: c) else { return }
                    withAnimation { proxy.scrollTo(k, anchor: .center) }
                }
            }
            .safeAreaInset(edge: .bottom) { controls }
            .navigationTitle("Sync")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") { if draft != original { confirmDiscard = true } else { close() } }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", action: save).bold()
                }
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Button(role: .destructive) { confirmClear = true } label: {
                            Label("Clear All Marks", systemImage: "trash")
                        }
                    } label: { Image(systemName: "ellipsis.circle") }
                }
            }
            .confirmationDialog("Discard your changes?", isPresented: $confirmDiscard, titleVisibility: .visible) {
                Button("Discard Changes", role: .destructive, action: close)
            }
            .confirmationDialog("Clear every mark?", isPresented: $confirmClear, titleVisibility: .visible) {
                Button("Clear All Marks", role: .destructive, action: clearAll)
            }
            .alert("Couldn’t save sync", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(error ?? "") }
        }
        .sensoryFeedback(.impact(weight: .light), trigger: taps)
        .onAppear {
            SpeechController.shared.stop()
            player.load(url, key: key)
        }
        .onDisappear {
            player.pause()
            player.rate = 1
        }
    }

    // MARK: Controls

    private var controls: some View {
        VStack(spacing: 10) {
            HStack(spacing: 8) {
                Text(format(player.currentTime))
                Slider(value: Binding(get: { player.currentTime }, set: { player.seek(to: $0) }),
                       in: 0...max(player.duration, 0.1))
                Text(format(player.duration))
            }
            .font(.caption.monospacedDigit())
            .foregroundStyle(.secondary)

            HStack(spacing: 16) {
                Button { player.seek(to: player.exactTime - 5) } label: {
                    Image(systemName: "gobackward.5").font(.title2)
                }
                .accessibilityLabel("Back 5 seconds")
                Button { player.isPlaying ? player.pause() : player.resume() } label: {
                    Image(systemName: player.isPlaying ? "pause.circle.fill" : "play.circle.fill").font(.system(size: 40))
                }
                .accessibilityLabel(player.isPlaying ? "Pause" : "Play")
                Menu {
                    Picker("Speed", selection: $player.rate) {
                        Text("Half speed").tag(Float(0.5))
                        Text("¾ speed").tag(Float(0.75))
                        Text("Normal speed").tag(Float(1))
                    }
                } label: {
                    Text(String(format: "%g×", player.rate)).font(.body.monospacedDigit().weight(.semibold))
                }
                .accessibilityLabel("Playback speed")
                Spacer()
                Picker("Mark by", selection: $byLine) {
                    Text("Word").tag(false)
                    Text("Line").tag(true)
                }
                .pickerStyle(.segmented)
                .frame(width: 130)
            }

            if let f = focus, let m = draft.mark(for: f) {
                HStack(spacing: 8) {
                    Text("\(GreekText.stripPunctuation(m.text)) at \(String(format: "%.2f", m.t))s")
                        .font(.system(.footnote, design: .serif))
                        .lineLimit(1)
                    Spacer()
                    Button("−0.1s") { nudge(f, -0.1) }
                    Button("+0.1s") { nudge(f, 0.1) }
                    Button(role: .destructive) { removeMark(f) } label: { Image(systemName: "trash") }
                        .accessibilityLabel("Remove this mark")
                }
                .font(.footnote)
                .buttonStyle(.bordered)
            }

            HStack(spacing: 10) {
                Button(action: undo) {
                    Image(systemName: "arrow.uturn.backward").frame(height: 44)
                }
                .buttonStyle(.bordered)
                .disabled(history.isEmpty)
                .accessibilityLabel("Undo")
                Button(action: mark) {
                    VStack(spacing: 0) {
                        Text("Mark").font(.caption.weight(.semibold))
                        Text(GreekText.stripPunctuation(text.word(cursor) ?? ""))
                            .font(.system(.title3, design: .serif).weight(.semibold))
                            .lineLimit(1)
                    }
                    .frame(maxWidth: .infinity, minHeight: 44)
                }
                .buttonStyle(.borderedProminent)
                .disabled(player.url == nil || text.word(cursor) == nil)
            }

            Text("\(draft.marks.count) of \(text.words.count) words marked")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .padding()
        .background(.regularMaterial)
    }

    // MARK: Actions

    private func remember() {
        history.append((draft, cursor))
        if history.count > 500 { history.removeFirst() }
    }

    private func mark() {
        guard let w = text.word(cursor) else { return }
        remember()
        draft.set(cursor, at: player.exactTime, text: w)
        focus = cursor
        taps += 1
        cursor = text.next(after: cursor, byLine: byLine)
    }


    /// Tap a word in the text: make it the next word to mark, and replay from around there.
    private func jump(_ i: Int) {
        cursor = i
        if let m = draft.mark(for: i) {
            focus = i
            player.seek(to: m.t - 0.5)
        } else {
            focus = nil
            if let m = draft.mark(atOrBefore: i) { player.seek(to: m.t) }
        }
    }

    private func undo() {
        guard let (previous, c) = history.popLast() else { return }
        let t = draft.mark(for: c)?.t
        draft = previous
        cursor = c
        focus = draft.mark(for: c) != nil ? c : nil
        if let t { player.seek(to: t - 2) }
    }

    private func nudge(_ word: Int, _ delta: Double) {
        remember()
        draft.nudge(word, by: delta)
        if let m = draft.mark(for: word) { player.seek(to: m.t - 0.5) }
    }

    private func removeMark(_ word: Int) {
        remember()
        draft.remove(word)
        focus = nil
    }

    private func clearAll() {
        remember()
        draft.marks = []
        cursor = text.base
        focus = nil
        player.seek(to: 0)
    }

    private func save() {
        do {
            if draft.marks.isEmpty {
                ChantStore.shared.removeUserTiming(for: key)
            } else {
                try ChantStore.shared.saveTiming(draft)
            }
            close()
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func close() {
        player.pause()
        player.rate = 1
        dismiss()
    }

    private func format(_ t: TimeInterval) -> String {
        let s = Int(t.rounded(.down))
        return String(format: "%d:%02d", s / 60, s % 60)
    }
}

/// The passage being synced or recorded. Marked words are tinted, the cursor word is highlighted,
/// and each paragraph has `.id(paragraph index)` for scrolling.
struct MarkableText: View {
    let text: SyncText
    let cursor: Int?
    let playing: Range<Int>?
    let marked: Set<Int>
    let fontSize: Double
    let onTap: (Int) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            ForEach(Array(text.paras.enumerated()), id: \.offset) { k, p in
                paragraph(p).id(k)
            }
        }
    }

    @ViewBuilder
    private func paragraph(_ p: SyncText.Para) -> some View {
        if let rubric = p.rubric {
            Text(rubric).font(.callout.italic()).foregroundStyle(.red.opacity(0.8))
        } else {
            VStack(alignment: .leading, spacing: 3) {
                if let label = p.label {
                    Text(label).font(.caption2.weight(.semibold)).textCase(.uppercase).foregroundStyle(.secondary)
                }
                GreekParagraph(
                    words: p.range.map { ($0, text.word($0) ?? "") },
                    lead: p.lead,
                    selected: cursor.flatMap { p.range.contains($0) ? $0 : nil },
                    speaking: clip(playing, to: p.range),
                    marked: Set(p.range.filter(marked.contains)),
                    fontSize: fontSize,
                    onTap: onTap
                )
                .equatable()
            }
        }
    }
}

extension SyncText {
    /// The paragraph holding word `i`, for scrolling.
    func paragraphIndex(containing i: Int) -> Int? { paras.firstIndex { $0.range.contains(i) } }

    /// The word to mark after `c`: the next word, or the start of the next line.
    func next(after c: Int, byLine: Bool) -> Int {
        if byLine { return lineStarts.first { $0 > c } ?? c }
        return min(c + 1, end - 1)
    }
}
