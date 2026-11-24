import SwiftUI
import UniformTypeIdentifiers

/// How a recording was started: from the Record tab (nothing known), from a service, or from one part.
struct RecordStart: Identifiable {
    let id = UUID()
    var service: String?
    var part: PartTag?
}

struct RecordingRef: Hashable { let id: String }

// MARK: - Record tab

struct FieldRecordingsView: View {
    @State private var store = FieldRecordingStore.shared
    @State private var uploader = FieldUploader.shared
    @State private var start: RecordStart?
    @State private var confirmDelete: String?
    @State private var askConsent = false
    @State private var choosingFile = false
    @State private var importProgress: Double?
    @State private var importError: String?
    @AppStorage(Contribute.consentKey) private var consent = false

    private var unsent: [FieldRecording] {
        store.recordings.filter { $0.finished && $0.needsUpload }
    }

    var body: some View {
        List {
            Section {
                Button { start = RecordStart() } label: {
                    HStack(spacing: 16) {
                        ZStack {
                            Circle().fill(.red).frame(width: 56, height: 56)
                            Image(systemName: "mic.fill").font(.title2).foregroundStyle(.white)
                        }
                        VStack(alignment: .leading, spacing: 3) {
                            Text("Record").font(.title3.weight(.semibold)).foregroundStyle(.primary)
                            Text("Record a whole service or any part of it. There’s nothing to tag.")
                                .font(.callout).foregroundStyle(.secondary)
                        }
                    }
                    .padding(.vertical, 6)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel("Start recording")
            } footer: {
                Text("Press Record when the service begins and Stop when it ends. You can lock the screen; recording keeps going.")
            }

            Section {
                if let p = importProgress {
                    HStack { Text("Adding file…"); ProgressView(value: p) }
                } else {
                    Button { choosingFile = true } label: {
                        Label("Add an Audio File…", systemImage: "square.and.arrow.down")
                    }
                }
            } footer: {
                Text("Already recorded a service with Voice Memos or another app? Add the file here and send it the same way.")
            }

            if store.recordings.isEmpty {
                Section {
                    Text("Your recordings will appear here.").foregroundStyle(.secondary)
                }
            } else {
                Section("My Recordings") {
                    ForEach(store.recordings) { r in
                        NavigationLink(value: RecordingRef(id: r.id)) { RecordingRow(recording: r) }
                            .swipeActions {
                                Button("Delete", role: .destructive) { confirmDelete = r.id }
                            }
                    }
                }
                if Contribute.isConfigured, !unsent.isEmpty {
                    Section {
                        Button {
                            if consent { Task { await uploader.submitAll() } } else { askConsent = true }
                        } label: {
                            Label("Send \(unsent.count) Recording\(unsent.count == 1 ? "" : "s") to Help Train Lalia",
                                  systemImage: "paperplane")
                        }
                        .disabled(!store.recordings.filter { uploader.isSending($0.id) }.isEmpty)
                    } footer: {
                        Text("Recordings are sent as they are. Lalia’s developer works out which parts of the service they contain.")
                    }
                }
            }
        }
        .navigationTitle("Record")
        #if DEBUG
        // Simulator testing: `-demoSubmitAll YES` sends every tagged recording.
        .task {
            // `-demoImportFile /path/to/audio.mp3` adds that file as if picked from Files.
            if let path = UserDefaults.standard.string(forKey: "demoImportFile") {
                importProgress = 0
                do { _ = try await store.importFile(from: URL(fileURLWithPath: path)) { importProgress = $0 } }
                catch { importError = error.localizedDescription }
                importProgress = nil
            }
            if UserDefaults.standard.bool(forKey: "demoSubmitAll") { consent = true; await uploader.submitAll() }
        }
        #endif
        .navigationDestination(for: RecordingRef.self) { RecordingDetailView(id: $0.id) }
        .fileImporter(isPresented: $choosingFile, allowedContentTypes: [.audio]) { result in
            guard case .success(let url) = result else { return }
            Task {
                importProgress = 0
                defer { importProgress = nil }
                do {
                    _ = try await store.importFile(from: url) { importProgress = $0 }
                } catch {
                    importError = error.localizedDescription
                }
            }
        }
        .alert("Couldn’t add the file", isPresented: Binding(get: { importError != nil }, set: { if !$0 { importError = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(importError ?? "") }
        .fullScreenCover(item: $start) { FieldRecordView(start: $0) }
        .sheet(isPresented: $askConsent) {
            ContributeConsentView { Task { await uploader.submitAll() } }
        }
        .confirmationDialog("Delete this recording?", isPresented: Binding(get: { confirmDelete != nil }, set: { if !$0 { confirmDelete = nil } }),
                            titleVisibility: .visible) {
            Button("Delete Recording", role: .destructive) {
                if let id = confirmDelete { store.delete(id) }
            }
        } message: {
            Text("This deletes it from this phone. Anything already sent stays with the developer unless you delete it from the recording’s page first.")
        }
    }
}

struct RecordingRow: View {
    let recording: FieldRecording
    @State private var uploader = FieldUploader.shared

    var body: some View {
        HStack(alignment: .top, spacing: 12) {
            VStack(alignment: .leading, spacing: 3) {
                Label {
                    Text(recording.title).font(.body.weight(.medium)).lineLimit(2)
                } icon: {
                    Image(systemName: recording.source == "file" ? "doc" : "waveform").foregroundStyle(.secondary)
                }
                Text("\(recording.created.formatted(date: .abbreviated, time: .shortened)) · \(formatDuration(recording.duration))")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 0)
            status
        }
    }

    @ViewBuilder
    private var status: some View {
        if let p = uploader.progress[recording.id] {
            ProgressView(value: p).frame(width: 44)
        } else if recording.isSubmitted && !recording.needsUpload {
            Image(systemName: "checkmark.icloud").foregroundStyle(.green).accessibilityLabel("Sent")
        } else if recording.isSubmitted {
            Image(systemName: "icloud.and.arrow.up").foregroundStyle(.orange).accessibilityLabel("Changed since sent")
        }
    }
}

// MARK: - Recording screen

/// Starts recording as soon as it opens. While recording, the tester can (optionally) say which
/// part of the service is happening. Each tap is time-stamped, which is what the model learns from.
struct FieldRecordView: View {
    let start: RecordStart

    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var store = FieldRecordingStore.shared
    @State private var recorder = FieldRecorder()
    @State private var recID: String?
    @State private var parts: [PartTag] = []
    @State private var service: String?
    @State private var picking = false
    @State private var finishedID: String?
    @State private var permissionDenied = false
    @State private var error: String?
    @State private var taps = 0
    @AppStorage("fontSize") private var fontSize = 22.0

    var body: some View {
        NavigationStack {
            if let id = finishedID {
                RecordingDetailView(id: id, justRecorded: true)
                    .toolbar {
                        ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() }.bold() }
                    }
            } else {
                live
            }
        }
    }

    private var current: PartTag? { parts.last }
    /// Started from a service or a part in the Liturgy tab: offer the optional Next/Change buttons.
    private var guided: Bool { start.service != nil || start.part != nil }

    private var live: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 14) {
                if let sec = current?.sectionInfo {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(sec.gr).font(.system(.title3, design: .serif).weight(.semibold))
                        Text(sec.en).font(.subheadline).foregroundStyle(.secondary)
                    }
                    ForEach(Array(sec.blocks.enumerated()), id: \.offset) { _, b in
                        if b.r == .rubric {
                            Text(b.t).font(.callout.italic()).foregroundStyle(.red.opacity(0.8))
                        } else {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(b.r.greekLabel + "  ·  " + b.r.englishLabel)
                                    .font(.caption2.weight(.semibold)).textCase(.uppercase).foregroundStyle(.secondary)
                                Text(b.t).font(.system(size: fontSize, design: .serif))
                            }
                        }
                    }
                } else {
                    VStack(alignment: .leading, spacing: 10) {
                        Label("Keep the phone still, close to the chanters if you can.", systemImage: "iphone")
                        Label("You can lock the screen. Recording keeps going.", systemImage: "lock")
                        Label("There’s nothing to tag. Just record, and press Stop at the end.", systemImage: "checkmark.circle")
                    }
                    .font(.callout)
                    .foregroundStyle(.secondary)
                }
            }
            .padding()
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .safeAreaInset(edge: .bottom) { panel }
        .navigationTitle(recorder.state == .recording ? "Recording" : "Record")
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if recorder.state == .idle {
                ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } }
            }
        }
        .sheet(isPresented: $picking) {
            PartPicker(title: "What’s happening now?", service: service ?? current?.service) { addLive($0, correcting: true) }
        }
        .alert("Microphone access is off", isPresented: $permissionDenied) {
            Button("Open Settings") {
                if let url = URL(string: UIApplication.openSettingsURLString) { openURL(url) }
                dismiss()
            }
            Button("Not Now", role: .cancel) { dismiss() }
        } message: {
            Text("To record in Lalia, allow microphone access in Settings › Apps › Lalia.")
        }
        .alert("Recording problem", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error ?? "") }
        .sensoryFeedback(.impact(weight: .medium), trigger: taps)
        .task { await begin() }
        .onChange(of: recorder.state) { _, s in if s == .finished { finish() } }
        .onChange(of: Int(recorder.elapsed) / 30) { _, _ in
            // Save the length now and then, in case the app is closed mid-recording.
            if let id = recID { store.update(id, edited: false) { $0.duration = recorder.elapsed } }
        }
        .onDisappear { if recorder.state == .recording { recorder.stop() } }
    }

    private var panel: some View {
        VStack(spacing: 12) {
            HStack(spacing: 12) {
                Circle().fill(.red).frame(width: 12, height: 12)
                    .opacity(recorder.state == .recording ? 1 : 0.3)
                Text(formatDuration(recorder.elapsed)).font(.title2.monospacedDigit().weight(.semibold))
                GeometryReader { g in
                    Capsule().fill(.quaternary)
                        .overlay(alignment: .leading) {
                            Capsule().fill(.red.opacity(0.8)).frame(width: g.size.width * CGFloat(recorder.level))
                        }
                }
                .frame(height: 8)
                .accessibilityHidden(true)
            }

            if guided {
                Button { picking = true } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("NOW").font(.caption2.weight(.bold)).foregroundStyle(.secondary)
                            Text(current?.title ?? "Not tagged. Tap to say what’s happening")
                                .font(.headline).foregroundStyle(current == nil ? .secondary : .primary)
                                .multilineTextAlignment(.leading)
                            if let sub = current?.subtitle {
                                Text(sub).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                            }
                        }
                        Spacer()
                        Text("Change").font(.subheadline.weight(.semibold))
                    }
                    .padding(12)
                    .background(.thinMaterial, in: RoundedRectangle(cornerRadius: 12))
                }
                .buttonStyle(.plain)
                .disabled(recorder.state != .recording)
    
                if let next = nextSection, let svc = service {
                    Button { addLive(.section(svc, next.id)) } label: {
                        Label("Next: \(next.en)", systemImage: "forward.fill")
                            .lineLimit(1)
                            .frame(maxWidth: .infinity, minHeight: 44)
                    }
                    .buttonStyle(.borderedProminent)
                    .disabled(recorder.state != .recording)
                }
            }

            Button(role: .destructive) { recorder.stop() } label: {
                Label("Stop", systemImage: "stop.fill").frame(maxWidth: .infinity, minHeight: 44)
            }
            .buttonStyle(.bordered)
            .tint(.red)
            .disabled(recorder.state != .recording)
        }
        .padding()
        .background(.regularMaterial)
    }

    /// The part after the current one in the same service, so following along is one tap.
    private var nextSection: LiturgySection? {
        guard let svc = Library.shared.services.first(where: { $0.id == service }) else { return nil }
        // Follow the forms the user chose (Typika or antiphons, which Communion Hymn…).
        let visible = svc.visibleSections()
        guard let cur = current else { return visible.first }
        guard cur.kind == .section, cur.service == svc.id else { return nil }
        let list = visible.contains(where: { $0.id == cur.section }) ? visible : svc.sections
        guard let i = list.firstIndex(where: { $0.id == cur.section }), i + 1 < list.count else { return nil }
        return list[i + 1]
    }

    private func begin() async {
        guard recID == nil else { return }
        guard await FieldRecorder.requestPermission() else { permissionDenied = true; return }
        var initial: [PartTag] = []
        if var p = start.part { p.t = 0; initial = [p] }
        let rec = store.create(parts: initial, service: start.service)
        recID = rec.id
        parts = initial
        service = start.service ?? start.part?.service
        do {
            try recorder.start(in: store.folder(for: rec.id))
        } catch {
            store.delete(rec.id)
            recID = nil
            self.error = error.localizedDescription
        }
        #if DEBUG
        // Simulator testing: `-demoNextEvery 3 -demoStopAfter 10` taps Next every 3 s and stops after 10 s.
        let d = UserDefaults.standard
        let every = d.double(forKey: "demoNextEvery"), stopAfter = d.double(forKey: "demoStopAfter")
        if every > 0 || stopAfter > 0 {
            var t = 0.0
            while recorder.state == .recording {
                try? await Task.sleep(for: .seconds(1))
                t += 1
                if every > 0, Int(t) % Int(every) == 0, let next = nextSection, let svc = service { addLive(.section(svc, next.id)) }
                if stopAfter > 0, t >= stopAfter { recorder.stop() }
            }
        }
        #endif
    }

    /// `correcting`: picked from Change. If they just tagged something, they're fixing it, not moving on.
    private func addLive(_ tag: PartTag, correcting: Bool = false) {
        guard let id = recID, recorder.state == .recording else { return }
        var tag = tag
        let now = recorder.position
        tag.t = now
        if correcting, let last = parts.last, let t = last.t, now - t < 10 {
            tag.t = t
            parts[parts.count - 1] = tag
        } else {
            parts.append(tag)
        }
        if tag.kind == .section { service = tag.service }
        store.update(id) { $0.parts = parts }
        taps += 1
    }

    private func finish() {
        guard let id = recID, finishedID == nil else { return }
        let length = recorder.elapsed
        if length < 1 {
            store.delete(id)
            dismiss()
            return
        }
        store.update(id) {
            $0.duration = length
            $0.parts = parts
            $0.finished = true
        }
        if let problem = recorder.problem { error = problem + " What was recorded up to then has been kept." }
        finishedID = id
    }
}

// MARK: - Review / detail

struct RecordingDetailView: View {
    let id: String
    var justRecorded = false

    private enum Picking: Identifiable {
        case add, replace(UUID)
        var id: String { if case .replace(let u) = self { u.uuidString } else { "add" } }
    }

    @Environment(\.dismiss) private var dismiss
    @State private var store = FieldRecordingStore.shared
    @State private var uploader = FieldUploader.shared
    @State private var playback = FieldPlayback()
    @State private var picking: Picking?
    @State private var note = ""
    @State private var askConsent = false
    @State private var confirmDelete = false
    @State private var exportURL: URL?
    @State private var exporting = false
    @State private var error: String?
    @AppStorage(Contribute.consentKey) private var consent = false

    var body: some View {
        if let r = store.recording(id) {
            content(r)
        } else {
            ContentUnavailableView("Recording deleted", systemImage: "waveform.slash")
        }
    }

    private func content(_ r: FieldRecording) -> some View {
        List {
            Section { player }

            if let name = r.originalName {
                Section { LabeledContent("From file", value: name) }
            }

            Section {
                Picker("Service", selection: Binding(get: { r.service ?? "" },
                                                     set: { v in store.update(id) { $0.service = v.isEmpty ? nil : v } })) {
                    Text("Not sure").tag("")
                    ForEach(Library.shared.services) { Text($0.en).tag($0.id) }
                }
            } footer: {
                Text("Optional. If you’re not sure, leave it. Lalia works it out.")
            }

            Section {
                ForEach(r.parts) { p in partRow(p) }
                    .onDelete { idx in store.update(id) { $0.parts.remove(atOffsets: idx) } }
                Button { picking = .add } label: {
                    Label(r.parts.isEmpty ? "Mark Parts (Optional)" : "Add Another Part", systemImage: "plus")
                }
            } header: {
                Text("Parts")
            } footer: {
                Text("Not needed. Mark parts only if you know exactly what was sung, in order.")
            }

            Section("Note (optional)") {
                TextField("For example: Sunday Liturgy, left chanter, recorded from the back", text: $note, axis: .vertical)
                    .lineLimit(2...5)
                    .onChange(of: note) { _, n in store.update(id) { $0.note = n } }
            }

            sendSection(r)

            Section {
                Button {
                    Task {
                        exporting = true
                        defer { exporting = false }
                        do { exportURL = try await store.exportZip(id) } catch { self.error = error.localizedDescription }
                    }
                } label: {
                    HStack {
                        Label("Export as File…", systemImage: "square.and.arrow.up")
                        if exporting { Spacer(); ProgressView() }
                    }
                }
                .disabled(exporting)
                Button("Delete Recording", role: .destructive) { confirmDelete = true }
            } footer: {
                Text("Export makes a .zip of the audio you can AirDrop or email.")
            }
        }
        .navigationTitle(r.created.formatted(date: .abbreviated, time: .shortened))
        .navigationBarTitleDisplayMode(.inline)
        .task { await playback.load(id) }
        .onAppear {
            note = r.note
        }
        .onDisappear { playback.stop() }
        .sheet(item: $picking) { mode in
            PartPicker(title: r.parts.isEmpty ? "What did you record?" : "Which part?",
                       service: lastService(r)) { tag in
                store.update(id) { rec in
                    switch mode {
                    case .add: rec.parts.append(tag)
                    case .replace(let u):
                        if let i = rec.parts.firstIndex(where: { $0.id == u }) {
                            var t = tag
                            t.t = rec.parts[i].t   // keep the time it was tapped
                            rec.parts[i] = t
                        }
                    }
                }
            }
        }
        .sheet(isPresented: $askConsent) {
            ContributeConsentView { Task { await uploader.submit(id) } }
        }
        .sheet(item: Binding(get: { exportURL.map(ExportItem.init) }, set: { if $0 == nil { exportURL = nil } })) {
            ShareSheet(items: [$0.url])
        }
        .confirmationDialog("Delete this recording?", isPresented: $confirmDelete, titleVisibility: .visible) {
            if r.isSubmitted && Contribute.isConfigured {
                Button("Delete Here and From the Developer", role: .destructive) {
                    Task {
                        do {
                            try await uploader.deleteFromServer(id)
                            store.delete(id)
                            dismiss()
                        } catch { self.error = error.localizedDescription }
                    }
                }
            }
            Button(r.isSubmitted ? "Delete From This Phone Only" : "Delete Recording", role: .destructive) {
                store.delete(id)
                dismiss()
            }
        }
        .alert("Something went wrong", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(error ?? "") }
    }

    private var player: some View {
        HStack(spacing: 14) {
            Button { playback.toggle() } label: {
                Image(systemName: playback.isPlaying ? "pause.circle.fill" : "play.circle.fill").font(.system(size: 44))
            }
            .buttonStyle(.plain)
            .foregroundStyle(.tint)
            .disabled(playback.duration == 0)
            .accessibilityLabel(playback.isPlaying ? "Pause" : "Play recording")
            VStack(alignment: .leading, spacing: 2) {
                Slider(value: Binding(get: { playback.currentTime }, set: { playback.seek(to: $0) }),
                       in: 0...max(playback.duration, 0.1))
                .disabled(playback.duration == 0)
                Text("\(formatDuration(playback.currentTime)) / \(formatDuration(playback.duration))")
                    .font(.caption.monospacedDigit()).foregroundStyle(.secondary)
            }
        }
        .padding(.vertical, 4)
    }

    private func partRow(_ p: PartTag) -> some View {
        HStack(spacing: 12) {
            if let t = p.t {
                Button { playback.play(from: t) } label: {
                    Text(formatDuration(t)).font(.callout.monospacedDigit())
                }
                .buttonStyle(.bordered)
                .accessibilityLabel("Play from \(formatDuration(t))")
            }
            Button { picking = .replace(p.id) } label: {
                VStack(alignment: .leading, spacing: 2) {
                    Text(p.title).foregroundStyle(p.kind == .unknown ? .secondary : .primary)
                    if let s = p.subtitle { Text(s).font(.caption).foregroundStyle(.secondary).lineLimit(1) }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
            }
            .buttonStyle(.plain)
        }
    }

    @ViewBuilder
    private func sendSection(_ r: FieldRecording) -> some View {
        if Contribute.isConfigured {
            Section {
                if let p = uploader.progress[id] {
                    HStack { Text("Sending…"); ProgressView(value: p) }
                } else if r.isSubmitted && !r.needsUpload {
                    Label("Sent \(r.uploadedAt!.formatted(date: .abbreviated, time: .shortened)). Thank you!",
                          systemImage: "checkmark.icloud")
                        .foregroundStyle(.green)
                } else {
                    Button {
                        if consent { Task { await uploader.submit(id) } } else { askConsent = true }
                    } label: {
                        Label(r.isSubmitted ? "Send Changes" : "Send to Help Train Lalia", systemImage: "paperplane.fill")
                            .font(.headline)
                    }
                }
                if let e = uploader.errors[id] {
                    Text(e).font(.footnote).foregroundStyle(.red)
                }
            } footer: {
                Text("Recordings teach Lalia to recognize where you are in the service.")
            }
        }
    }

    private func lastService(_ r: FieldRecording) -> String? {
        r.parts.last(where: { $0.kind == .section })?.service ?? r.service
    }
}

private struct ExportItem: Identifiable {
    let url: URL
    var id: URL { url }
}

struct ShareSheet: UIViewControllerRepresentable {
    let items: [Any]
    func makeUIViewController(context: Context) -> UIActivityViewController {
        UIActivityViewController(activityItems: items, applicationActivities: nil)
    }
    func updateUIViewController(_ vc: UIActivityViewController, context: Context) {}
}

// MARK: - Part picker

/// Choose which part of the service this is. "I don't know" is always first, so nobody gets stuck.
struct PartPicker: View {
    let title: String
    let onPick: (PartTag) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var service: String
    @State private var search = ""
    @State private var askingOther = false
    @State private var otherText = ""
    @AppStorage("lastTaggedService") private var lastService = "chrysostom"

    init(title: String, service: String?, onPick: @escaping (PartTag) -> Void) {
        self.title = title
        self.onPick = onPick
        let stored = UserDefaults.standard.string(forKey: "lastTaggedService")
        _service = State(initialValue: service ?? stored ?? Library.shared.services.first?.id ?? "")
    }

    private static let quick: [(String, String)] = [
        ("Sermon or announcements", "person.wave.2"),
        ("Hymn of the day (not in the app)", "music.note"),
        ("Something in English", "character.bubble"),
    ]

    var body: some View {
        NavigationStack {
            List {
                if search.isEmpty {
                    Section {
                        Button { pick(.unknown()) } label: {
                            row("I don’t know", "That’s fine. It still helps.", icon: "questionmark.circle.fill")
                        }
                        ForEach(Self.quick, id: \.0) { q in
                            Button { pick(.other(q.0)) } label: { row(q.0, nil, icon: q.1) }
                        }
                        Button { askingOther = true } label: { row("Something else…", nil, icon: "ellipsis.circle") }
                    }
                    Section {
                        Picker("Service", selection: $service) {
                            ForEach(Library.shared.services) { Text($0.en).tag($0.id) }
                        }
                        .pickerStyle(.menu)
                        ForEach(sections(of: service), id: \.id) { sec in
                            Button { pick(.section(service, sec.id)) } label: { sectionRow(sec, nil) }
                        }
                    } header: {
                        Text("Part of the service")
                    }
                } else {
                    Section("Matches") {
                        ForEach(matches, id: \.1.id) { svc, sec in
                            Button { pick(.section(svc.id, sec.id)) } label: { sectionRow(sec, svc.en) }
                        }
                    }
                }
            }
            .searchable(text: $search, prompt: "Search (English or Greek)")
            .navigationTitle(title)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
            }
            .alert("What was it?", isPresented: $askingOther) {
                TextField("For example: memorial service", text: $otherText)
                Button("Add") {
                    let s = otherText.trimmingCharacters(in: .whitespacesAndNewlines)
                    pick(s.isEmpty ? .unknown() : .other(s))
                }
                Button("Cancel", role: .cancel) {}
            }
        }
        .presentationDetents([.large])
    }

    private func sections(of id: String) -> [LiturgySection] {
        Library.shared.services.first { $0.id == id }?.sections ?? []
    }

    private var matches: [(Service, LiturgySection)] {
        let q = search.lowercased()
        let qg = GreekText.bare(search)
        return Library.shared.services.flatMap { svc in
            svc.sections.filter { $0.en.lowercased().contains(q) || GreekText.bare($0.gr).contains(qg) }.map { (svc, $0) }
        }
    }

    private func row(_ title: String, _ sub: String?, icon: String) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon).font(.title3).foregroundStyle(.tint).frame(width: 28)
            VStack(alignment: .leading, spacing: 2) {
                Text(title).foregroundStyle(.primary)
                if let sub { Text(sub).font(.caption).foregroundStyle(.secondary) }
            }
        }
    }

    private func sectionRow(_ sec: LiturgySection, _ serviceName: String?) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            Text(sec.en).foregroundStyle(.primary)
            Text(serviceName.map { "\(sec.gr) · \($0)" } ?? sec.gr)
                .font(.system(.caption, design: .serif)).foregroundStyle(.secondary)
        }
    }

    private func pick(_ tag: PartTag) {
        if tag.kind == .section, let s = tag.service { lastService = s }
        onPick(tag)
        dismiss()
    }
}

// MARK: - Consent

struct ContributeConsentView: View {
    let onAgree: () -> Void
    @Environment(\.dismiss) private var dismiss
    @AppStorage(Contribute.consentKey) private var consent = false

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 18) {
                    Text("Help teach Lalia to follow the service").font(.title2.weight(.bold))
                    point("waveform", "Your recording, and anything you noted about it, is sent to the Lalia developer. It is used only to build a model that follows the liturgy.")
                    point("person.crop.circle.badge.questionmark", "Recordings aren’t linked to your name or Apple ID. They’re labeled with a random tester number (\(Contribute.shortTesterID)).")
                    point("building.columns", "Please ask your priest before recording a service. Don’t record confession or private conversations.")
                    point("trash", "You can delete anything you’ve sent from the recording’s page.")
                }
                .padding()
            }
            .safeAreaInset(edge: .bottom) {
                VStack(spacing: 10) {
                    Button {
                        consent = true
                        dismiss()
                        onAgree()
                    } label: { Text("I Agree. Send It").frame(maxWidth: .infinity, minHeight: 44) }
                    .buttonStyle(.borderedProminent)
                    Button("Not Now") { dismiss() }
                }
                .padding()
                .background(.regularMaterial)
            }
        }
        .presentationDetents([.large])
    }

    private func point(_ icon: String, _ text: String) -> some View {
        HStack(alignment: .top, spacing: 14) {
            Image(systemName: icon).font(.title3).foregroundStyle(.tint).frame(width: 30)
            Text(text).font(.body)
        }
    }
}

func formatDuration(_ t: TimeInterval) -> String {
    let s = max(0, Int(t.rounded(.down)))
    return s >= 3600 ? String(format: "%d:%02d:%02d", s / 3600, s / 60 % 60, s % 60)
        : String(format: "%d:%02d", s / 60, s % 60)
}
