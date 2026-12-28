import SwiftUI

@main
struct LaliaApp: App {
    var body: some Scene {
        WindowGroup { RootView() }
    }
}

struct RootView: View {
    @State private var ntPath = NavigationPath()
    @State private var liturgyPath = NavigationPath()
    @AppStorage("lastChapter") private var lastChapter = ""
    @State private var restored = false
    @State private var tab = 0
    @State private var demoRecord: RecordStart?

    var body: some View {
        TabView(selection: $tab) {
            NavigationStack(path: $ntPath) { BookListView(path: $ntPath) }
                .tabItem { Label("New Testament", systemImage: "book") }.tag(0)
            NavigationStack(path: $liturgyPath) { ServiceListView() }
                .tabItem { Label("Liturgy", systemImage: "music.note.list") }.tag(1)
            LiveView()
                .tabItem { Label("Live", systemImage: "ear") }.tag(2)
            NavigationStack { SettingsView() }
                .tabItem { Label("Settings", systemImage: "gearshape") }.tag(3)
        }
        .onAppear(perform: restore)
        .fullScreenCover(item: $demoRecord) { FieldRecordView(start: $0) }
    }

    /// Reopen the chapter the reader last had open.
    private func restore() {
        guard !restored else { return }
        restored = true
        #if DEBUG
        // Simulator testing: `-demoTab 2` opens the Live tab; `-demoFieldRecord chrysostom.great-litany`
        // (or `-demoFieldRecord chrysostom`, or `-demoFieldRecord any`) opens the recorder.
        let d = UserDefaults.standard
        // On-device Whisper test: `-whisperBench small-stock` (or `all`); see WhisperBenchView.swift.
        WhisperBench.runFromLaunchArgument()
        if d.object(forKey: "demoTab") != nil { tab = d.integer(forKey: "demoTab") }
        if let fr = d.string(forKey: "demoFieldRecord") {
            let p = fr.split(separator: ".").map(String.init)
            demoRecord = RecordStart(service: p.first == "any" ? nil : p.first,
                                     part: p.count == 2 ? .section(p[0], p[1]) : nil)
            return
        }
        // Simulator testing: `-demoDay 2026-11-22` opens that day's Liturgy.
        if let demo = d.string(forKey: "demoDay"),
           let day = ISO8601DateFormatter.dateOnly.date(from: demo) {
            tab = 1
            liturgyPath.append(DayRef(date: day))
            return
        }
        // Simulator testing: `-demoService chrysostom` opens a service's list of parts.
        if let demo = d.string(forKey: "demoService"),
           let svc = Library.shared.services.first(where: { $0.id == demo }) {
            tab = 1
            liturgyPath.append(svc)
            return
        }
        // Simulator testing: `-demoSection chrysostom.anaphora` opens a liturgy section.
        if let demo = UserDefaults.standard.string(forKey: "demoSection") {
            let p = demo.split(separator: ".").map(String.init)
            if p.count == 2, let svc = Library.shared.services.first(where: { $0.id == p[0] }) {
                tab = 1
                liturgyPath.append(svc)
                liturgyPath.append(SectionRef(service: p[0], section: p[1]))
                return
            }
        }
        #endif
        let parts = lastChapter.split(separator: ":").compactMap { Int($0) }
        guard parts.count == 2, let info = Library.shared.books.first(where: { $0.id == parts[0] }),
              (1...info.chapters).contains(parts[1]) else { return }
        ntPath.append(info)
        ntPath.append(ChapterRef(book: parts[0], chapter: parts[1]))
    }
}

extension ISO8601DateFormatter {
    /// "2026-11-22" in the device's time zone (for launch arguments).
    static let dateOnly: ISO8601DateFormatter = {
        let f = ISO8601DateFormatter()
        f.formatOptions = [.withFullDate]
        f.timeZone = .current
        return f
    }()
}
