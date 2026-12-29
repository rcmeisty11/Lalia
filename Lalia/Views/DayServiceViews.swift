import SwiftUI

struct DayRef: Hashable { let date: Date }

/// The day's Liturgy as one scroll: fixed parts in plain type, the parts that change today marked by a
/// thin bar with where they come from, why they were chosen, and the other forms a parish may use.
/// The header of the section you're in stays pinned at the top while you scroll.
struct DayServiceView: View {
    @State var date: Date
    @State private var loaded = DayLibrary.shared.isLoaded
    @State private var overrides: [String: Int] = [:]      // slot → index into its choices
    @State private var showDatePicker = false
    // "vespers", "orthros" or the Liturgy; nil: the Liturgy. (`-demoDayService vespers` for simulator testing.)
    @State private var which: String? = UserDefaults.standard.string(forKey: "demoDayService")
    @AppStorage("fontSize") private var fontSize = 22.0
    @AppStorage(EnglishLines.key) private var showEnglish = false

    private var lib: DayLibrary { .shared }

    var body: some View {
        Group {
            if !loaded {
                ProgressView("Loading the calendar…").task { await lib.load(); loaded = true }
            } else if let rec = lib.record(for: date) {
                content(rec)
            } else {
                ContentUnavailableView("No calendar for this date", systemImage: "calendar.badge.exclamationmark",
                                       description: Text("The calendar covers the years built into the app."))
            }
        }
        .navigationTitle(date.formatted(.dateTime.day().month(.abbreviated)))
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItemGroup(placement: .topBarTrailing) {
                Button { shift(-1) } label: { Image(systemName: "chevron.left") }.accessibilityLabel("Previous day")
                Button { showDatePicker = true } label: { Image(systemName: "calendar") }.accessibilityLabel("Choose a date")
                Button { shift(1) } label: { Image(systemName: "chevron.right") }.accessibilityLabel("Next day")
            }
        }
        .sheet(isPresented: $showDatePicker) {
            NavigationStack {
                DatePicker("Date", selection: $date, in: lib.range, displayedComponents: .date)
                    .datePickerStyle(.graphical).padding()
                    .toolbar { Button("Done") { showDatePicker = false } }
                    .navigationTitle("Choose a Day").navigationBarTitleDisplayMode(.inline)
            }
            .presentationDetents([.medium, .large])
        }
        .onChange(of: date) { _, _ in overrides = [:] }
    }

    private func shift(_ days: Int) {
        if let d = Calendar.current.date(byAdding: .day, value: days, to: date), lib.range.contains(d) { date = d }
    }

    @ViewBuilder
    private func content(_ rec: DayRecord) -> some View {
        let id = which.flatMap { rec.services.contains($0) ? $0 : nil } ?? rec.service ?? "orthros"
        let service = Library.shared.services.first { $0.id == id }
        let map = lib.maps?.services[id]
        let fills = rec.fills(for: id)
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 0, pinnedViews: [.sectionHeaders]) {
                    DayHeader(rec: rec, service: service).padding(.horizontal).padding(.bottom, 8)
                    Picker("Service", selection: Binding(get: { id }, set: { which = $0 })) {
                        ForEach(rec.services, id: \.self) { s in Text(Self.serviceName(s)).tag(s) }
                    }
                    .pickerStyle(.segmented).padding(.horizontal).padding(.bottom, 4)
                    if id == "vespers" {
                        Text("Sung the evening before").font(.caption).foregroundStyle(.secondary)
                            .padding(.horizontal).padding(.bottom, 8)
                    }
                    if let map, let service {
                        HStack {
                            Legend()
                            Spacer(minLength: 8)
                            ShowEnglishButton()
                        }
                        .padding(.horizontal).padding(.bottom, 8)
                        ForEach(Array(map.parts.enumerated()), id: \.offset) { k, part in
                            Section {
                                partBody(part, service: service, fills: fills)
                                    .padding(.horizontal).padding(.vertical, 10)
                            } header: {
                                PartHeader(title: title(of: part, service), changes: changes(part, fills))
                            }
                            .id(k)
                        }
                    } else if let service {
                        NavigationLink(value: service) {
                            Label("Open \(service.en)", systemImage: "book")
                        }
                        .buttonStyle(.bordered).padding()
                    }
                    NavigationLink { CreditsView() } label: {
                        Text("Texts: AGES Initiatives Greek library · Sources and Licenses")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    .padding(.horizontal).padding(.top, 24)
                }
                .padding(.bottom, 40)
            }
            #if DEBUG
            .task {
                // Simulator testing: `-demoPart entrance` scrolls to that section or slot.
                if let p = UserDefaults.standard.string(forKey: "demoPart"),
                   let k = map?.parts.firstIndex(where: { $0.section == p || $0.slot == p }) {
                    try? await Task.sleep(for: .milliseconds(400))
                    proxy.scrollTo(k, anchor: .top)
                }
            }
            #endif
            .toolbar {
                if let map, let service {
                    ToolbarItem(placement: .topBarLeading) {
                        Menu {
                            Toggle("Show English", systemImage: "character.bubble", isOn: $showEnglish)
                            Divider()
                            ForEach(Array(map.parts.enumerated()), id: \.offset) { k, part in
                                let t = title(of: part, service)
                                Button { withAnimation { proxy.scrollTo(k, anchor: .top) } } label: {
                                    Label(t.en, systemImage: changes(part, fills) ? "circle.lefthalf.filled" : "circle")
                                }
                            }
                        } label: { Image(systemName: "list.bullet") }
                        .accessibilityLabel("Parts of the service")
                    }
                }
            }
        }
    }

    // MARK: parts

    private func title(of part: MapPart, _ service: Service) -> (gr: String, en: String) {
        if let s = part.section, let sec = service.sections.first(where: { $0.id == s }) { return (sec.gr, sec.en) }
        if let slot = part.slot, let info = lib.maps?.slots[slot] { return (info.gr, info.en) }
        return ("", "")
    }

    private func changes(_ part: MapPart, _ fills: [String: SlotFill]?) -> Bool {
        let slots = [part.slot].compactMap { $0 } + (part.items ?? []).compactMap(\.slot)
        return slots.contains { slot in
            guard let f = fills?[slot] else { return false }
            return f.pick.contains { !(lib.texts[$0]?.isFixed ?? false) }
        }
    }

    static func serviceName(_ id: String) -> String {
        switch id {
        case "vespers": "Vespers"
        case "orthros": "Orthros"
        case "presanctified": "Presanctified"
        default: "Liturgy"
        }
    }

    @ViewBuilder
    private func partBody(_ part: MapPart, service: Service, fills: [String: SlotFill]?) -> some View {
        VStack(alignment: .leading, spacing: 12) {
            if let slot = part.slot {
                slotView(slot, service: service, fills: fills, inSection: false)
            } else if let id = part.section, let sec = service.sections.first(where: { $0.id == id }) {
                if let items = part.items {
                    ForEach(Array(items.enumerated()), id: \.offset) { _, item in
                        if let b = item.blocks {
                            blocks(sec, min(b[0], sec.blocks.count)..<min(b[1], sec.blocks.count), service)
                        } else if let slot = item.slot {
                            slotView(slot, service: service, fills: fills, inSection: true)
                        }
                    }
                } else {
                    blocks(sec, 0..<sec.blocks.count, service)
                }
            }
        }
    }

    @ViewBuilder
    private func slotView(_ slot: String, service: Service, fills: [String: SlotFill]?, inSection: Bool) -> some View {
        if let fill = fills?[slot] {
            let choices = fill.choices
            let k = min(overrides[slot] ?? 0, choices.count - 1)
            ProperView(slot: slot, info: lib.maps?.slots[slot], fill: fill, choice: k, showTitle: inSection,
                       options: choices[k].pick.compactMap { id in lib.texts[id].map { (id, $0) } },
                       service: service, fontSize: fontSize,
                       choose: { overrides[slot] = $0 })
        }
    }

    private func blocks(_ sec: LiturgySection, _ range: Range<Int>, _ service: Service) -> some View {
        ForEach(Array(range), id: \.self) { k in
            BlockView(block: sec.blocks[k], key: "\(service.id).\(sec.id).b\(k)", fontSize: fontSize)
        }
    }
}

// MARK: - Pieces

private struct DayHeader: View {
    let rec: DayRecord
    let service: Service?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if let feast = rec.feast {
                Text(feast.uppercased()).font(.caption.weight(.bold)).foregroundStyle(.tint)
            }
            if let day = rec.day, !day.isEmpty {
                Text(day).font(.system(.title3, design: .serif).weight(.semibold))
            }
            if let week = rec.week, !week.isEmpty {
                Text(week).font(.system(.body, design: .serif)).foregroundStyle(.secondary)
            }
            HStack(spacing: 12) {
                if let t = rec.tone { Label("Tone \(t)", systemImage: "music.quarternote.3") }
                if let e = rec.eothinon { Label("Eothinon \(e)", systemImage: "sunrise") }
                if let s = service { Label(s.en, systemImage: "building.columns") }
            }
            .font(.caption).foregroundStyle(.secondary)
            if let note = rec.note, !note.isEmpty {
                Text(note).font(.callout).padding(.top, 2)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.top, 8)
    }
}

private struct Legend: View {
    var body: some View {
        HStack(spacing: 16) {
            HStack(spacing: 6) {
                RoundedRectangle(cornerRadius: 1).fill(.secondary.opacity(0.3)).frame(width: 3, height: 14)
                Text("Every service")
            }
            HStack(spacing: 6) {
                RoundedRectangle(cornerRadius: 1).fill(.tint).frame(width: 3, height: 14)
                Text("Changes today")
            }
        }
        .font(.caption).foregroundStyle(.secondary)
    }
}

/// The pinned header: which part of the service you are in, and a dot if something in it changes today.
private struct PartHeader: View {
    let title: (gr: String, en: String)
    let changes: Bool

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 8) {
            Circle().fill(changes ? AnyShapeStyle(.tint) : AnyShapeStyle(.clear)).frame(width: 7, height: 7)
            Text(title.gr).font(.system(.headline, design: .serif))
            Text(title.en).font(.caption).foregroundStyle(.secondary).lineLimit(1)
            Spacer(minLength: 0)
        }
        .padding(.horizontal).padding(.vertical, 8)
        .background(.bar)
    }
}

struct BlockView: View {
    let block: LiturgyBlock
    /// Its key in the translations, e.g. "chrysostom.great-litany.b1".
    let key: String
    let fontSize: Double
    @AppStorage("showRoles") private var showRoles = true
    @AppStorage(EnglishLines.key) private var showEnglish = false

    var body: some View {
        if block.r == .rubric {
            Text(block.t).font(.callout.italic()).foregroundStyle(.red.opacity(0.8))
                .fixedSize(horizontal: false, vertical: true)
                .frame(maxWidth: .infinity, alignment: .leading)
        } else {
            let size = block.quiet ? fontSize * 0.85 : fontSize
            VStack(alignment: .leading, spacing: 3) {
                if showRoles || block.quiet {
                    Text(block.quiet ? "Ὁ Ἱερεύς  ·  Priest · often said silently"
                                     : block.r.greekLabel + "  ·  " + block.r.englishLabel)
                        .font(.caption2.weight(.semibold)).textCase(.uppercase).foregroundStyle(.secondary)
                }
                let words = showEnglish ? block.t.split(whereSeparator: \.isWhitespace).map(String.init) : []
                if showEnglish, let lines = EnglishLines.of(words, block: key) {
                    VStack(alignment: .leading, spacing: size * 0.55) {
                        ForEach(lines) { l in
                            VStack(alignment: .leading, spacing: size * 0.18) {
                                greek(words[l.range].joined(separator: " "), size)
                                if let en = l.english { EnglishLine(text: en, greekSize: size) }
                            }
                        }
                    }
                    .opacity(block.quiet ? 0.75 : 1)
                } else {
                    greek(block.t, size).opacity(block.quiet ? 0.75 : 1)
                }
            }
            .padding(.leading, block.quiet ? 10 : 0)
            .overlay(alignment: .leading) {
                if block.quiet { Rectangle().fill(.secondary.opacity(0.3)).frame(width: 2) }
            }
        }
    }
}

private extension BlockView {
    func greek(_ t: String, _ size: Double) -> some View {
        Text(t).font(.system(size: size, design: .serif)).lineSpacing(size * 0.3)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// A part that changes: today's text with a thin accent bar, its source and certainty; "Why?" explains
/// the choice and what this part is; ⇄ switches to another form a parish may use.
private struct ProperView: View {
    let slot: String
    let info: SlotInfo?
    let fill: SlotFill
    let choice: Int
    let showTitle: Bool
    let options: [(String, TextOption)]
    let service: Service
    let fontSize: Double
    let choose: (Int) -> Void
    @State private var why = false

    private var fixedOnly: Bool { options.allSatisfy { $0.1.isFixed } }

    var body: some View {
        HStack(alignment: .top, spacing: 10) {
            RoundedRectangle(cornerRadius: 1.5)
                .fill(fixedOnly ? AnyShapeStyle(.secondary.opacity(0.3)) : AnyShapeStyle(.tint))
                .frame(width: 3)
            VStack(alignment: .leading, spacing: 10) {
                caption
                ForEach(Array(options.enumerated()), id: \.offset) { _, o in option(o.0, o.1) }
                if why { explanation }
                controls
            }
        }
    }

    private var caption: some View {
        VStack(alignment: .leading, spacing: 2) {
            if showTitle, let info {
                Text(info.gr).font(.system(.subheadline, design: .serif).weight(.semibold))
            }
            HStack(spacing: 6) {
                Text(fixedOnly ? "Usual form" : "Today").font(.caption2.weight(.bold)).textCase(.uppercase)
                    .foregroundStyle(fixedOnly ? AnyShapeStyle(.secondary) : AnyShapeStyle(.tint))
                Text(sources).font(.caption2).foregroundStyle(.secondary).lineLimit(2)
            }
            if choice == 0 && fill.sure != "certain" {
                Text(fill.sure == "likely" ? "Usually: parishes vary" : "Possible: parishes vary")
                    .font(.caption2).foregroundStyle(.secondary)
            }
        }
    }

    private var sources: String {
        var seen: [String] = []
        for (_, o) in options { if let s = o.src, !seen.contains(s) { seen.append(s) } }
        return seen.joined(separator: " · ")
    }

    @ViewBuilder
    private func option(_ key: String, _ o: TextOption) -> some View {
        VStack(alignment: .leading, spacing: 6) {
            if options.count > 1 || o.blocks?.first?.r != .rubric {
                HStack(alignment: .firstTextBaseline, spacing: 6) {
                    if let gr = o.gr { Text(gr).font(.system(.footnote, design: .serif).weight(.semibold)) }
                    if let en = o.en, en != o.gr { Text(en).font(.caption2).foregroundStyle(.secondary).lineLimit(1) }
                    if let m = o.mode { Text(m).font(.caption2.italic()).foregroundStyle(.secondary) }
                }
            }
            if let ids = o.sections {
                ForEach(ids, id: \.self) { id in
                    if let sec = service.sections.first(where: { $0.id == id }) {
                        ForEach(Array(sec.blocks.enumerated()), id: \.offset) { k, b in
                            BlockView(block: b, key: "\(service.id).\(id).b\(k)", fontSize: fontSize)
                        }
                    }
                }
            } else {
                ForEach(Array((o.blocks ?? []).enumerated()), id: \.offset) { k, b in
                    BlockView(block: b, key: "\(key).b\(k)", fontSize: fontSize)
                }
            }
        }
    }

    private var explanation: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(fill.choices[choice].why).font(.callout)
            if let about = info?.about { Text(about).font(.footnote).foregroundStyle(.secondary) }
            ForEach(options.compactMap { $0.1.ref }, id: \.self) { ref in
                Text(ref).font(.caption2.monospaced()).foregroundStyle(.tertiary)
            }
        }
        .padding(10)
        .background(.quaternary.opacity(0.5), in: RoundedRectangle(cornerRadius: 8))
    }

    private var controls: some View {
        HStack(spacing: 10) {
            Button { withAnimation(.snappy) { why.toggle() } } label: {
                Label(why ? "Hide" : "Why?", systemImage: "info.circle")
            }
            if fill.choices.count > 1 {
                Menu {
                    Section("Forms of the \(info?.en ?? slot)") {
                        ForEach(Array(fill.choices.enumerated()), id: \.offset) { k, c in
                            Button { choose(k) } label: {
                                if k == choice { Label(c.why, systemImage: "checkmark") } else { Text(c.why) }
                            }
                        }
                    }
                } label: {
                    Label("\(fill.choices.count - 1) other form\(fill.choices.count == 2 ? "" : "s")",
                          systemImage: "arrow.left.arrow.right")
                }
            }
        }
        .font(.caption.weight(.medium))
        .buttonStyle(.bordered)
        .controlSize(.small)
    }
}
