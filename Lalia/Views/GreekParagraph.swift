import SwiftUI

/// A paragraph of Greek in which every word is tappable.
/// Rendered as a single `Text` with one link per word, so it wraps naturally and stays cheap.
struct GreekParagraph: View, Equatable {
    let words: [(index: Int, text: String)]
    var lead: String? = nil            // e.g. a verse number
    let selected: Int?                 // pass nil when the selection is outside this paragraph
    let speaking: Range<Int>?          // words being read or sung now (clip to this paragraph)
    var marked: Set<Int> = []          // sync editor: words that already have a time
    let fontSize: Double
    let onTap: (Int) -> Void

    static func == (a: Self, b: Self) -> Bool {
        a.selected == b.selected && a.speaking == b.speaking && a.marked == b.marked && a.fontSize == b.fontSize &&
        a.lead == b.lead && a.words.count == b.words.count &&
        a.words.first?.index == b.words.first?.index && a.words.first?.text == b.words.first?.text
    }

    var body: some View {
        Text(attributed)
            .font(.system(size: fontSize, design: .serif))
            .lineSpacing(fontSize * 0.35)
            .tint(.primary)
            .environment(\.openURL, OpenURLAction { url in
                if url.scheme == "lalia", let i = Int(url.lastPathComponent) { onTap(i) }
                return .handled
            })
            .frame(maxWidth: .infinity, alignment: .leading)
            .textSelection(.disabled)
    }

    private var attributed: AttributedString {
        var s = AttributedString()
        if let lead {
            var n = AttributedString(lead + " ")
            n.font = .system(size: fontSize * 0.6, weight: .semibold)
            n.foregroundColor = .secondary
            n.baselineOffset = fontSize * 0.3
            s += n
        }
        for (k, w) in words.enumerated() {
            var a = AttributedString(w.text)
            a.link = URL(string: "lalia://w/\(w.index)")
            if marked.contains(w.index) {
                a.foregroundColor = .accentColor
            }
            if w.index == selected {
                a.backgroundColor = Color.accentColor.opacity(0.28)
            }
            if speaking?.contains(w.index) == true {
                a.backgroundColor = Color.yellow.opacity(0.55)
                a.underlineStyle = .single
            }
            s += a
            if k < words.count - 1 { s += AttributedString(" ") }
        }
        return s
    }
}

/// Info card for the selected word, shown at the bottom of a reader.
struct WordCard: View {
    let surface: String
    let lemma: String?
    let gloss: String?
    let analysis: String?
    let onSpeakWord: () -> Void
    let onSpeakSentence: () -> Void
    let onClose: () -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(alignment: .firstTextBaseline) {
                Text(GreekText.stripPunctuation(surface))
                    .font(.system(.title2, design: .serif).weight(.semibold))
                if let lemma, GreekText.bare(lemma) != GreekText.bare(GreekText.stripPunctuation(surface)) {
                    Text("from \(lemma)").font(.system(.body, design: .serif)).foregroundStyle(.secondary)
                }
                Spacer()
                Button(action: onClose) { Image(systemName: "xmark.circle.fill").font(.title3) }
                    .foregroundStyle(.secondary)
                    .accessibilityLabel("Close")
            }
            if let gloss, !gloss.isEmpty { Text(gloss).font(.body) }
            if let analysis { Text(analysis).font(.footnote).foregroundStyle(.secondary) }
            HStack {
                Button(action: onSpeakWord) { Label("Word", systemImage: "speaker.wave.1") }
                Button(action: onSpeakSentence) { Label("Sentence", systemImage: "text.bubble") }
            }
            .buttonStyle(.bordered)
            .padding(.top, 2)
        }
        .padding()
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
        .padding(.horizontal)
        .padding(.bottom, 6)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}

/// Play/pause and scrub a recorded chant, when one is attached to `key`.
struct ChantBar: View {
    let key: String
    @State private var store = ChantStore.shared
    @State private var player = ChantPlayer.shared

    var body: some View {
        if let url = store.recording(for: key) {
            let active = player.url == url
            HStack(spacing: 12) {
                Button { player.toggle(url, key: key) } label: {
                    Image(systemName: active && player.isPlaying ? "pause.circle.fill" : "play.circle.fill")
                        .font(.system(size: 34))
                }
                .accessibilityLabel(active && player.isPlaying ? "Pause chant" : "Play chant")
                VStack(alignment: .leading, spacing: 2) {
                    HStack(spacing: 6) {
                        Text("Chant").font(.subheadline.weight(.semibold))
                        if store.timing(for: key)?.marks.isEmpty == false {
                            Label("Synced", systemImage: "text.word.spacing")
                                .font(.caption2.weight(.semibold))
                                .foregroundStyle(.tint)
                        }
                    }
                    if active && player.duration > 0 {
                        Slider(value: Binding(get: { player.currentTime }, set: { player.seek(to: $0) }),
                               in: 0...player.duration)
                        Text("\(format(player.currentTime)) / \(format(player.duration))")
                            .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
                    } else {
                        Text(store.userRecording(for: key) != nil ? "Your recording" : "Included recording")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
            .padding(12)
            .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 14))
            #if DEBUG
            // Simulator testing: `-demoChant <key>` starts this recording automatically.
            .onAppear {
                if UserDefaults.standard.string(forKey: "demoChant") == key {
                    DispatchQueue.main.asyncAfter(deadline: .now() + 1) { player.toggle(url, key: key) }
                }
            }
            #endif
        }
    }

    private func format(_ t: TimeInterval) -> String {
        let s = Int(t.rounded()); return String(format: "%d:%02d", s / 60, s % 60)
    }
}

/// Toolbar menu to attach, sync or remove a chant recording for `key`.
struct ChantMenu: View {
    let key: String
    @State private var store = ChantStore.shared
    @State private var importing = false
    @State private var screen: Screen?
    @State private var error: String?

    enum Screen: String, Identifiable { case record, sync; var id: String { rawValue } }

    var body: some View {
        Menu {
            Button { screen = .record } label: {
                Label(store.userRecording(for: key) == nil ? "Record and Sync to Text…" : "Record and Sync Again…", systemImage: "mic")
            }
            Button { importing = true } label: {
                Label(store.userRecording(for: key) == nil ? "Add Recording from Files…" : "Replace from Files…",
                      systemImage: "waveform.badge.plus")
            }
            if store.recording(for: key) != nil {
                let synced = store.timing(for: key)?.marks.isEmpty == false
                Button { screen = .sync } label: {
                    Label(synced ? "Edit Sync…" : "Sync Text to Recording…", systemImage: "text.word.spacing")
                }
            }
            if store.hasUserTiming(for: key) {
                ShareLink(item: store.userTimingURL(for: key)) {
                    Label("Export Sync File", systemImage: "square.and.arrow.up")
                }
                Button(role: .destructive) { store.removeUserTiming(for: key) } label: {
                    Label("Remove My Sync", systemImage: "eraser")
                }
            }
            if store.userRecording(for: key) != nil {
                Button(role: .destructive) { store.removeUserRecording(for: key) } label: {
                    Label("Remove My Recording", systemImage: "trash")
                }
            }
        } label: {
            Image(systemName: "waveform")
        }
        .accessibilityLabel("Chant recording")
        .fileImporter(isPresented: $importing, allowedContentTypes: ChantStore.audioTypes) { result in
            do { try store.importRecording(from: result.get(), for: key) } catch { self.error = error.localizedDescription }
        }
        #if DEBUG
        // Simulator testing: `-demoSync <key>` / `-demoRecord <key>` open the sync editor / recorder.
        .onAppear {
            if UserDefaults.standard.string(forKey: "demoSync") == key {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { screen = .sync }
            }
            if UserDefaults.standard.string(forKey: "demoRecord") == key {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) { screen = .record }
            }
        }
        #endif
        .fullScreenCover(item: $screen) { screen in
            if let text = SyncText.forKey(key) {
                switch screen {
                case .record:
                    RecorderView(key: key, text: text, replacing: store.userRecording(for: key) != nil)
                case .sync:
                    if let url = store.recording(for: key) { SyncEditorView(key: key, url: url, text: text) }
                }
            }
        }
        .alert("Couldn’t add recording", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error ?? "") }
    }
}

/// The part of `r` inside paragraph `p`, or nil if they don't overlap.
func clip(_ r: Range<Int>?, to p: Range<Int>) -> Range<Int>? {
    guard let r, r.overlaps(p) else { return nil }
    return r.clamped(to: p)
}
