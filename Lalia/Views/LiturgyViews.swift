import SwiftUI

struct SectionRef: Hashable { let service: String; let section: String }

struct ServiceListView: View {
    var body: some View {
        List {
            Section {
                NavigationLink(value: DayRef(date: .now)) {
                    Label {
                        VStack(alignment: .leading, spacing: 2) {
                            Text("Today's Liturgy").font(.headline)
                            Text("What is sung today, where it comes from, and what changes")
                                .font(.caption).foregroundStyle(.secondary)
                        }
                    } icon: { Image(systemName: "calendar") }
                }
            }
            Section("Services") {
                ForEach(Library.shared.services) { s in
                    NavigationLink(value: s) {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(s.gr).font(.system(.body, design: .serif))
                            Text(s.en).font(.subheadline.weight(.medium))
                            Text(s.about).font(.caption).foregroundStyle(.secondary)
                        }
                        .padding(.vertical, 4)
                    }
                }
            }
        }
        .navigationTitle("Λειτουργικά")
        .navigationDestination(for: Service.self) { ServiceView(service: $0) }
        .navigationDestination(for: DayRef.self) { DayServiceView(date: $0.date) }
        .navigationDestination(for: SectionRef.self) { SectionReaderView(ref: $0) }
    }
}

/// "⇄ Antiphons: [Typika ▾]": chooses which form of a part the service list and Next/Previous follow.
struct AltPicker: View {
    let service: Service
    let slot: String
    @State private var choices = LiturgyChoices.shared

    var body: some View {
        let name = service.alts?[slot]
        Picker(selection: Binding(
            get: { service.chosenVariant(of: slot, choices) ?? "" },
            set: { choices.choose($0, service: service.id, slot: slot) }
        )) {
            ForEach(service.variants(of: slot), id: \.self) { Text($0).tag($0) }
        } label: {
            Label {
                VStack(alignment: .leading, spacing: 2) {
                    Text(name?.gr ?? slot).font(.system(.body, design: .serif))
                    Text("\(name?.en ?? slot) · \(service.variants(of: slot).count) forms")
                        .font(.caption).foregroundStyle(.secondary)
                }
            } icon: { Image(systemName: "arrow.left.arrow.right") }
        }
        .pickerStyle(.menu)
    }
}

struct ServiceView: View {
    let service: Service
    @State private var chants = ChantStore.shared
    @State private var choices = LiturgyChoices.shared
    @State private var recording: RecordStart?

    var body: some View {
        List {
            Section { Text(service.about).font(.callout).foregroundStyle(.secondary) }
            Section {
                Button { recording = RecordStart(service: service.id) } label: {
                    Label("Record This Service", systemImage: "mic.fill").font(.headline)
                }
            } footer: {
                Text("Records while you follow along. Tap Next as each part begins, or just record and tag it later.")
            }
            Section {
                let visible = service.visibleSections(choices)
                ForEach(Array(visible.enumerated()), id: \.element.id) { k, sec in
                    // Where a part has several forms, a picker comes first; it shows the chosen form below.
                    if let slot = sec.alt, k == 0 || visible[k - 1].alt != slot {
                        AltPicker(service: service, slot: slot)
                    }
                    NavigationLink(value: SectionRef(service: service.id, section: sec.id)) {
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(sec.gr).font(.system(.body, design: .serif))
                                Text(sec.en).font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if chants.recording(for: "\(service.id).\(sec.id)") != nil {
                                Image(systemName: "waveform").foregroundStyle(.tint)
                                    .accessibilityLabel("Has chant recording")
                            }
                        }
                        .padding(.leading, sec.alt != nil ? 12 : 0)
                    }
                }
            } header: {
                Text("Sections")
            } footer: {
                if !(service.alts ?? [:]).isEmpty {
                    Text("Parts marked ⇄ have more than one form. Choose the one your parish sings.")
                }
            }
        }
        .navigationTitle(service.en)
        .navigationBarTitleDisplayMode(.inline)
        .fullScreenCover(item: $recording) { FieldRecordView(start: $0) }
    }
}

struct SectionReaderView: View {
    @State var ref: SectionRef
    @State private var speech = SpeechController.shared
    @State private var chant = ChantPlayer.shared
    @State private var recording: RecordStart?
    @State private var choices = LiturgyChoices.shared
    @AppStorage("fontSize") private var fontSize = 22.0
    @AppStorage("showRoles") private var showRoles = true
    @AppStorage(EnglishLines.key) private var showEnglish = false

    private var service: Service? { Library.shared.services.first { $0.id == ref.service } }
    private var section: LiturgySection? { service?.sections.first { $0.id == ref.section } }
    private var context: String { "lit.\(ref.service).\(ref.section)" }
    private var chantKey: String { "\(ref.service).\(ref.section)" }

    var body: some View {
        if let service, let section {
            reader(service, section, FlatSection(section))
        } else {
            ContentUnavailableView("Section not found", systemImage: "exclamationmark.triangle")
        }
    }

    private func reader(_ service: Service, _ section: LiturgySection, _ flat: FlatSection) -> some View {
        let sel = speech.selected?.context == context ? speech.selected?.index : nil
        // Highlight the word being spoken, or else the words being sung in a synced recording.
        let spk: Range<Int>? = speech.speaking?.context == context ? speech.speaking.map { $0.index..<($0.index + 1) }
            : chant.key == chantKey ? chant.followRange : nil
        return ScrollViewReader { proxy in
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(section.gr).font(.system(.title2, design: .serif).weight(.semibold))
                        Text(section.en).font(.subheadline).foregroundStyle(.secondary)
                        if let slot = section.alt { altBadge(service, section, slot) }
                        ShowEnglishButton().padding(.top, 8)
                    }
                    ChantBar(key: chantKey)
                    ForEach(Array(flat.paragraphs.enumerated()), id: \.offset) { k, p in
                        paragraph(p, flat: flat, sel: sel, spk: spk).id(k)
                    }
                    sectionNav(service, section)
                }
                .padding()
                .padding(.bottom, sel != nil ? 160 : 0)
            }
            .onChange(of: spk?.lowerBound) { _, new in
                guard let new, let k = flat.paragraphs.firstIndex(where: { $0.range.contains(new) }) else { return }
                withAnimation { proxy.scrollTo(k, anchor: .center) }
            }
            .onChange(of: ref) { _, _ in proxy.scrollTo(0, anchor: .top) }
        }
        .safeAreaInset(edge: .bottom) {
            if let i = sel { card(i, flat) }
        }
        .animation(.snappy, value: sel)
        .navigationTitle(section.en)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button {
                    speech.stop()
                    recording = RecordStart(service: ref.service, part: .section(ref.service, ref.section))
                } label: { Image(systemName: "mic") }
                .accessibilityLabel("Record this part")
                ChantMenu(key: chantKey)
                Button {
                    if speech.isSpeaking { speech.stop() } else {
                        speech.selected = nil
                        speech.speakSequence(context: context, sentences: flat.sentences.map { r in r.map { ($0, flat.words[$0]) } })
                    }
                } label: { Image(systemName: speech.isSpeaking ? "stop.fill" : "play.fill") }
                .accessibilityLabel(speech.isSpeaking ? "Stop" : "Read section aloud")
            }
        }
        .onDisappear { if speech.speaking?.context == context { speech.stop() } }
        .fullScreenCover(item: $recording) { FieldRecordView(start: $0) }
    }

    @ViewBuilder
    private func paragraph(_ p: FlatSection.Paragraph, flat: FlatSection, sel: Int?, spk: Range<Int>?) -> some View {
        if p.role == .rubric {
            Text(p.text)
                .font(.callout.italic())
                .foregroundStyle(.red.opacity(0.8))   // rubrics are traditionally printed in red
        } else {
            VStack(alignment: .leading, spacing: 3) {
                if showRoles || p.quiet {
                    Text(p.quiet ? "Ὁ Ἱερεύς  ·  Priest · often said silently"
                                 : p.role.greekLabel + "  ·  " + p.role.englishLabel)
                        .font(.caption2.weight(.semibold)).textCase(.uppercase)
                        .foregroundStyle(.secondary)
                }
                let size = p.quiet ? fontSize * 0.85 : fontSize
                if showEnglish, let lines = EnglishLines.of(Array(flat.words[p.range]), block: "\(chantKey).b\(p.block)") {
                    VStack(alignment: .leading, spacing: size * 0.55) {
                        ForEach(lines) { l in
                            let r = (p.range.lowerBound + l.range.lowerBound)..<(p.range.lowerBound + l.range.upperBound)
                            VStack(alignment: .leading, spacing: size * 0.18) {
                                greek(r, flat: flat, sel: sel, spk: spk, size: size)
                                if let en = l.english { EnglishLine(text: en, greekSize: size) }
                            }
                        }
                    }
                    .opacity(p.quiet ? 0.75 : 1)
                } else {
                    greek(p.range, flat: flat, sel: sel, spk: spk, size: size).opacity(p.quiet ? 0.75 : 1)
                }
            }
            .padding(.leading, p.quiet ? 10 : 0)
            .overlay(alignment: .leading) {
                if p.quiet { Rectangle().fill(.secondary.opacity(0.3)).frame(width: 2) }
            }
        }
    }

    private func greek(_ range: Range<Int>, flat: FlatSection, sel: Int?, spk: Range<Int>?, size: Double) -> some View {
        GreekParagraph(
            words: range.map { ($0, flat.words[$0]) },
            selected: sel.flatMap { range.contains($0) ? $0 : nil },
            speaking: clip(spk, to: range),
            fontSize: size,
            onTap: { i in tap(i, flat) }
        )
        .equatable()
    }

    private func card(_ i: Int, _ flat: FlatSection) -> some View {
        let w = flat.words[i]
        let entry = Library.shared.lexicon.lookup(form: w)
        return WordCard(
            surface: w, lemma: entry?.lemma, gloss: entry?.gloss, analysis: nil,
            onSpeakWord: { speech.speak(context: context, words: [(i, w)]) },
            onSpeakSentence: { speakSentence(i, flat) },
            onClose: { speech.stop(); speech.selected = nil }
        )
    }

    /// Tapping a word jumps a synced recording there if one is loaded; otherwise reads the sentence aloud.
    private func tap(_ i: Int, _ flat: FlatSection) {
        if chant.play(word: i, key: chantKey) {
            speech.selected = WordRef(context: context, index: i)
        } else {
            speakSentence(i, flat)
        }
    }

    private func speakSentence(_ i: Int, _ flat: FlatSection) {
        let r = flat.sentenceRange(containing: i)
        speech.speak(context: context, words: r.map { ($0, flat.words[$0]) }, selecting: i)
    }

    /// "⇄ Τυπικά · Typika, one of 2 forms of the Antiphons", with a menu to switch to another form.
    private func altBadge(_ service: Service, _ section: LiturgySection, _ slot: String) -> some View {
        let forms = service.variants(of: slot)
        let name = service.alts?[slot]?.en ?? slot
        return Menu {
            Section("Forms of the \(name)") {
                ForEach(forms, id: \.self) { v in
                    Button {
                        choices.choose(v, service: service.id, slot: slot)
                        if v != section.variant,
                           let first = service.sections.first(where: { $0.alt == slot && $0.variant == v }) {
                            move(to: first)
                        }
                    } label: {
                        if v == section.variant { Label(v, systemImage: "checkmark") } else { Text(v) }
                    }
                }
            }
        } label: {
            Label("\(section.variant ?? "") · one of \(forms.count) forms of the \(name)",
                  systemImage: "arrow.left.arrow.right")
                .font(.caption.weight(.medium))
                .padding(.horizontal, 8).padding(.vertical, 4)
                .background(.tint.opacity(0.12), in: Capsule())
        }
        .padding(.top, 4)
    }

    @ViewBuilder
    private func sectionNav(_ service: Service, _ section: LiturgySection) -> some View {
        // Follow the parish's chosen forms; if this section isn't one of them, walk the whole book.
        let visible = service.visibleSections(choices)
        let list = visible.contains(section) ? visible : service.sections
        let idx = list.firstIndex(of: section) ?? 0
        HStack {
            if idx > 0 {
                Button { move(to: list[idx - 1]) } label: {
                    Label(list[idx - 1].en, systemImage: "chevron.left")
                }
            }
            Spacer()
            if idx + 1 < list.count {
                Button { move(to: list[idx + 1]) } label: {
                    Label(list[idx + 1].en, systemImage: "chevron.right").labelStyle(TrailingIcon())
                }
            }
        }
        .buttonStyle(.bordered)
        .lineLimit(1)
        .font(.footnote)
        .padding(.top, 12)
    }

    private func move(to s: LiturgySection) {
        speech.stop(); speech.selected = nil
        ref = SectionRef(service: ref.service, section: s.id)
    }
}
