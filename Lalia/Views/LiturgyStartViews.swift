import SwiftUI

// "The Liturgy started at…" / "… minutes ago", and where that probably puts us (LiturgyClock).

extension LiturgyClock {
    /// Titles that need "the" in the middle of a sentence.
    private static let takesThe: Set<String> = ["opening", "entrance", "supplication", "koinonikon", "dismissal"]

    /// A part's English title, from the Liturgy's own sections.
    @MainActor
    static func title(_ part: String) -> String {
        if part == "koinonikon" { return "Communion Hymn" }        // the section's own title names a day
        return Library.shared.services.first { $0.id == "chrysostom" }?.sections.first { $0.id == part }?.en ?? part
    }

    /// "Probably between the Trisagion and the Cherubic Hymn."
    @MainActor
    func sentence(_ e: Estimate) -> String {
        func name(_ i: Int) -> String {
            let t = Self.title(parts[i])
            return t.hasPrefix("The ") ? "the " + t.dropFirst(4) : Self.takesThe.contains(parts[i]) ? "the " + t : t
        }
        let a = name(e.span.lowerBound), b = name(e.span.upperBound)
        return a == b ? "Probably in \(a)." : "Probably somewhere from \(a) to \(b)."
    }
}

/// The small button that asks for, or shows, when the Liturgy started.
struct LiturgyStartButton: View {
    let session: LiveSession
    /// Also say the likely range underneath.
    let showRange: Bool
    let edit: () -> Void

    var body: some View {
        TimelineView(.periodic(from: .now, by: 15)) { ctx in
            VStack(spacing: 6) {
                Button(action: edit) {
                    Label(label(ctx.date), systemImage: "clock")
                        .font(.footnote.weight(.medium)).foregroundStyle(LivePalette.gold)
                        .padding(.horizontal, 14).padding(.vertical, 7)
                        .background(LivePalette.gold.opacity(0.12), in: Capsule())
                }
                .accessibilityHint("Sets when the Liturgy started")
                if showRange, session.liturgyStart != nil {
                    Text(LiturgyStartSheet.message(session, start: session.liturgyStart, now: ctx.date))
                        .font(.caption).foregroundStyle(.white.opacity(0.6)).multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true).padding(.horizontal, 32)
                }
            }
        }
    }

    private func label(_ now: Date) -> String {
        guard let s = session.liturgyStart else { return "When did the Liturgy start?" }
        let m = max(0, Int(now.timeIntervalSince(s) / 60))
        return "Liturgy started \(s.formatted(date: .omitted, time: .shortened)) · \(m) min ago"
    }
}

/// While Lalia is still looking: the parts it probably is by the clock. Tapping one starts there.
struct LikelyParts: View {
    let session: LiveSession

    var body: some View {
        TimelineView(.periodic(from: .now, by: 15)) { ctx in
            if let clock = LiturgyClock.shared, let e = session.estimate(start: session.liturgyStart, at: ctx.date) {
                VStack(alignment: .leading, spacing: 8) {
                    Text("Probably one of these. If you know which, tap it.")
                        .font(.footnote).foregroundStyle(.white.opacity(0.65))
                    ScrollView {
                        VStack(spacing: 6) {
                            ForEach(Array(e.span), id: \.self) { row(clock.parts[$0], e.chances[$0], best: $0 == e.best, top: e.chances[e.best]) }
                        }
                    }
                    .scrollBounceBehavior(.basedOnSize)
                    .frame(maxHeight: CGFloat(min(e.span.count, 5)) * 42)
                }
            } else if session.liturgyStart != nil {
                Text(LiturgyStartSheet.message(session, start: session.liturgyStart, now: ctx.date))
                    .font(.footnote).foregroundStyle(.white.opacity(0.6)).multilineTextAlignment(.center)
            }
        }
    }

    private func row(_ part: String, _ chance: Double, best: Bool, top: Double) -> some View {
        Button { session.goTo(likely: part) } label: {
            HStack(spacing: 10) {
                Text(LiturgyClock.title(part)).font(.subheadline.weight(best ? .semibold : .regular)).lineLimit(1)
                Spacer()
                Capsule().fill(.white.opacity(0.12)).frame(width: 54, height: 3)
                    .overlay(alignment: .leading) {
                        Capsule().fill(LivePalette.gold).frame(width: 54 * chance / max(top, 0.001), height: 3)
                    }
            }
            .foregroundStyle(.white.opacity(best ? 1 : 0.8))
            .padding(.horizontal, 12).frame(height: 36)
            .background(.white.opacity(best ? 0.12 : 0.05), in: RoundedRectangle(cornerRadius: 10))
        }
        .buttonStyle(.plain)
        .accessibilityLabel(LiturgyClock.title(part) + (best ? ", most likely" : ""))
    }
}

/// Setting the start: by the clock, or by how long ago.
struct LiturgyStartSheet: View {
    let session: LiveSession
    let done: () -> Void

    private enum Way: String { case at, ago }
    @AppStorage("liturgyStartWay") private var way = Way.ago.rawValue
    @State private var time = Date()
    @State private var minutes = 15

    var body: some View {
        NavigationStack {
            TimelineView(.periodic(from: .now, by: 15)) { ctx in
                let start = chosen(ctx.date)
                VStack(spacing: 18) {
                    Picker("How", selection: $way) {
                        Text("Minutes ago").tag(Way.ago.rawValue)
                        Text("Started at").tag(Way.at.rawValue)
                    }
                    .pickerStyle(.segmented)

                    if way == Way.at.rawValue {
                        DatePicker("The Liturgy started at", selection: $time, displayedComponents: .hourAndMinute)
                            .datePickerStyle(.wheel).labelsHidden()
                    } else {
                        Picker("Minutes ago", selection: $minutes) {
                            ForEach(0...LiturgyClock.longest, id: \.self) { Text("\($0) min ago").tag($0) }
                        }
                        .pickerStyle(.wheel)
                        HStack(spacing: 8) {
                            ForEach([5, 10, 20, 30, 45, 60], id: \.self) { m in
                                Button("\(m)") { withAnimation { minutes = m } }
                                    .font(.footnote.weight(.semibold)).buttonStyle(.bordered).buttonBorderShape(.capsule)
                                    .accessibilityLabel("\(m) minutes ago")
                            }
                        }
                    }

                    Text(Self.message(session, start: start, now: ctx.date))
                        .font(.callout.weight(.medium)).multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true).frame(minHeight: 66, alignment: .top)
                    Text("Services differ, so this is a range. Count from the opening blessing, “Blessed is the Kingdom”; a rough time is fine.")
                        .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
                        .fixedSize(horizontal: false, vertical: true)
                    Spacer(minLength: 0)
                    Button {
                        session.setLiturgyStart(chosen(Date()))
                        done()
                    } label: { Text("Use this").frame(maxWidth: .infinity).padding(.vertical, 4) }
                        .buttonStyle(.borderedProminent)
                        .disabled(start == nil)
                }
                .padding(20)
            }
            .navigationTitle("Start time")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel", action: done) }
                if session.liturgyStart != nil {
                    ToolbarItem(placement: .destructiveAction) {
                        Button("Not sure") { session.setLiturgyStart(nil); done() }
                    }
                }
            }
        }
        .onAppear {
            if let s = session.liturgyStart {
                time = s
                minutes = min(LiturgyClock.longest, max(0, Int(Date().timeIntervalSince(s) / 60)))
            } else {
                time = Date().addingTimeInterval(-15 * 60)
            }
        }
    }

    private func chosen(_ now: Date) -> Date? {
        way == Way.at.rawValue ? LiturgyClock.start(picked: time, now: now) : now.addingTimeInterval(-Double(minutes) * 60)
    }

    /// Where a start puts us now, in words.
    @MainActor
    static func message(_ session: LiveSession, start: Date?, now: Date) -> String {
        guard let start else { return "That time hasn’t come yet." }
        guard session.hasLiturgyTimes else { return "Today is the Presanctified Liturgy. There are no timings for it yet, so Lalia will go by listening." }
        guard let e = session.estimate(start: start, at: now), let clock = LiturgyClock.shared else {
            return "By now the Liturgy is usually over."
        }
        return clock.sentence(e)
    }
}
