import SwiftUI

/// Record a reading or chant in the app, reading from the text on screen.
/// Tapping Mark while recording syncs the text as you go; that part is optional.
struct RecorderView: View {
    let key: String
    let text: SyncText
    /// True if this will replace a recording the user already made.
    let replacing: Bool

    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var recorder = ChantRecorder()
    @State private var player = ChantPlayer.shared
    @State private var draft: ChantTiming
    @State private var cursor: Int
    @State private var history: [(ChantTiming, Int)] = []
    @State private var taps = 0
    @State private var permissionDenied = false
    @State private var confirmDiscard = false
    @State private var error: String?
    @AppStorage("recordMarkByLine") private var byLine = true
    @AppStorage("fontSize") private var fontSize = 22.0

    private static let previewKey = "recording-preview"

    init(key: String, text: SyncText, replacing: Bool) {
        self.key = key
        self.text = text
        self.replacing = replacing
        var t = ChantTiming(key: key)
        t.end = text.end
        _draft = State(initialValue: t)
        _cursor = State(initialValue: text.base)
    }

    private var previewing: Bool { player.key == Self.previewKey }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(alignment: .leading, spacing: 14) {
                        Text(instructions).font(.footnote).foregroundStyle(.secondary)
                        MarkableText(
                            text: text,
                            cursor: recorder.state == .finished ? nil : cursor,
                            playing: previewing ? draft.span(at: player.currentTime) : nil,
                            marked: Set(draft.marks.map(\.word)),
                            fontSize: fontSize,
                            onTap: { cursor = $0 }
                        )
                    }
                    .padding()
                }
                .onChange(of: cursor) { _, c in
                    guard let k = text.paragraphIndex(containing: c) else { return }
                    withAnimation { proxy.scrollTo(k, anchor: .center) }
                }
            }
            .safeAreaInset(edge: .bottom) { controls }
            .navigationTitle("Record")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("Cancel") {
                        if recorder.state == .idle { close() } else { confirmDiscard = true }
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save", action: save).bold().disabled(recorder.state != .finished)
                }
            }
            .confirmationDialog("Discard this recording?", isPresented: $confirmDiscard, titleVisibility: .visible) {
                Button("Discard Recording", role: .destructive) { recorder.discard(); close() }
            }
            .alert("Microphone access is off", isPresented: $permissionDenied) {
                Button("Open Settings") {
                    if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                }
                Button("Not Now", role: .cancel) {}
            } message: {
                Text("To record in Lalia, allow microphone access in Settings › Apps › Lalia.")
            }
            .alert("Recording problem", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
                Button("OK", role: .cancel) {}
            } message: { Text(error ?? "") }
        }
        .interactiveDismissDisabled(recorder.state != .idle)
        .sensoryFeedback(.impact(weight: .light), trigger: taps)
        .onDisappear {
            if recorder.state == .recording { recorder.discard() }
            if previewing { player.stop() }
        }
    }

    private var instructions: String {
        switch recorder.state {
        case .idle:
            return "Read or chant from the text below. While recording, you can tap Mark as each \(byLine ? "line" : "word") begins, so the text is synced when you finish. Or skip that and sync later."
        case .recording:
            return "Recording. Tap Mark as each \(byLine ? "line" : "word") begins (optional). Tap a word in the text to move the Mark button to it."
        case .finished:
            return replacing
                ? "Listen back, then Save to replace your earlier recording, or record again."
                : "Listen back, then Save, or record again."
        }
    }

    // MARK: Controls

    @ViewBuilder
    private var controls: some View {
        VStack(spacing: 12) {
            switch recorder.state {
            case .idle: idleControls
            case .recording: recordingControls
            case .finished: finishedControls
            }
        }
        .padding()
        .frame(maxWidth: .infinity)
        .background(.regularMaterial)
    }

    private var idleControls: some View {
        VStack(spacing: 12) {
            Picker("Mark by", selection: $byLine) {
                Text("Mark lines").tag(true)
                Text("Mark words").tag(false)
            }
            .pickerStyle(.segmented)
            Button(action: start) {
                ZStack {
                    Circle().stroke(.secondary, lineWidth: 3).frame(width: 72, height: 72)
                    Circle().fill(.red).frame(width: 58, height: 58)
                }
            }
            .accessibilityLabel("Start recording")
        }
    }

    private var recordingControls: some View {
        VStack(spacing: 12) {
            HStack(spacing: 12) {
                Circle().fill(.red).frame(width: 10, height: 10)
                Text(format(recorder.elapsed)).font(.body.monospacedDigit().weight(.semibold))
                GeometryReader { g in
                    Capsule().fill(.quaternary)
                        .overlay(alignment: .leading) {
                            Capsule().fill(.red.opacity(0.8)).frame(width: g.size.width * CGFloat(recorder.level))
                        }
                }
                .frame(height: 8)
                .accessibilityHidden(true)
                Button { recorder.stop() } label: {
                    ZStack {
                        Circle().stroke(.secondary, lineWidth: 3).frame(width: 52, height: 52)
                        RoundedRectangle(cornerRadius: 5).fill(.red).frame(width: 22, height: 22)
                    }
                }
                .accessibilityLabel("Stop recording")
            }
            HStack(spacing: 10) {
                Button(action: undo) {
                    Image(systemName: "arrow.uturn.backward").frame(height: 44)
                }
                .buttonStyle(.bordered)
                .disabled(history.isEmpty)
                .accessibilityLabel("Undo mark")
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
            }
        }
    }

    private var finishedControls: some View {
        VStack(spacing: 12) {
            HStack(spacing: 14) {
                Button {
                    if previewing { player.toggle(recorder.fileURL, key: Self.previewKey) }
                    else { player.stop(); player.toggle(recorder.fileURL, key: Self.previewKey) }
                } label: {
                    Image(systemName: previewing && player.isPlaying ? "pause.circle.fill" : "play.circle.fill")
                        .font(.system(size: 44))
                }
                .accessibilityLabel(previewing && player.isPlaying ? "Pause" : "Play recording")
                VStack(alignment: .leading, spacing: 2) {
                    if previewing && player.duration > 0 {
                        Slider(value: Binding(get: { player.currentTime }, set: { player.seek(to: $0) }),
                               in: 0...player.duration)
                    }
                    Text("\(format(previewing ? player.currentTime : 0)) / \(format(recorder.elapsed))")
                        .font(.caption.monospacedDigit())
                        .foregroundStyle(.secondary)
                    Text(draft.marks.isEmpty ? "Not synced. You can sync it later." : "\(draft.marks.count) marks")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
                Spacer(minLength: 0)
            }
            HStack(spacing: 10) {
                Button(role: .destructive, action: recordAgain) {
                    Label("Record Again", systemImage: "arrow.counterclockwise").frame(maxWidth: .infinity, minHeight: 36)
                }
                .buttonStyle(.bordered)
                Button(action: save) {
                    Label(replacing ? "Replace" : "Save", systemImage: "checkmark").frame(maxWidth: .infinity, minHeight: 36)
                }
                .buttonStyle(.borderedProminent)
            }
        }
    }

    // MARK: Actions

    private func start() {
        Task {
            guard await ChantRecorder.requestPermission() else { permissionDenied = true; return }
            do {
                try recorder.start()
            } catch {
                self.error = error.localizedDescription
            }
        }
    }

    private func mark() {
        guard recorder.state == .recording, let w = text.word(cursor) else { return }
        history.append((draft, cursor))
        draft.set(cursor, at: recorder.exactTime, text: w)
        taps += 1
        cursor = text.next(after: cursor, byLine: byLine)
    }

    private func undo() {
        guard let (previous, c) = history.popLast() else { return }
        draft = previous
        cursor = c
    }

    private func recordAgain() {
        if previewing { player.stop() }
        recorder.discard()
        draft.marks = []
        history = []
        cursor = text.base
    }

    private func save() {
        if previewing { player.stop() }
        do {
            try ChantStore.shared.adoptRecording(at: recorder.fileURL, for: key)
            if !draft.marks.isEmpty { try ChantStore.shared.saveTiming(draft) }
            close()
        } catch {
            self.error = error.localizedDescription
        }
    }

    private func close() { dismiss() }

    private func format(_ t: TimeInterval) -> String {
        let s = Int(t.rounded(.down))
        return String(format: "%d:%02d", s / 60, s % 60)
    }
}
