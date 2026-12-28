import SwiftUI

/// The Live tab: "Find where I'm at" listens to the service, offers the services it might be as small
/// chips at the side, and then flows along in the Greek text, lighting each word as it's heard.
struct LiveView: View {
    @State private var session = LiveSession()
    @State private var choice = "auto"
    @State private var joining = false
    @State private var goingTo = false
    @State private var settingStart = false
    @AppStorage("liveTranslation") private var language = Translations.Language.english.rawValue

    private var lang: Translations.Language { Translations.Language(rawValue: language) ?? .english }

    var body: some View {
        ZStack {
            LiveBackground()
            switch session.phase {
            case .idle, .starting:
                StartView(session: session, starting: session.phase == .starting, error: session.error, choice: $choice,
                          setStart: { settingStart = true },
                          join: { joining = true },
                          byHand: {
                              Task {
                                  await session.startManual(choice)
                                  if ParishLink.canLead { session.parish.lead() }
                              }
                          }) {
                    Task { await session.start(choice) }
                }
            case .searching:
                if session.remote {
                    WaitingForLeader(code: session.parish.code, status: session.parish.status)
                } else {
                    SearchingView(session: session, hint: session.hint) { settingStart = true }
                }
            case .following:
                if session.place == nil, session.liturgyStart != nil, session.choice == "liturgy", !session.remote {
                    // The service is known but not the place yet: the likely parts, by the clock.
                    SearchingView(session: session, hint: nil) { settingStart = true }
                } else if let text = session.text {
                    FlowView(text: text, form: min(session.form, text.shown.count - 1), place: session.place, jumps: session.jumps, unsure: session.unsure,
                             drift: session.drift, chant: session.chant, tap: session.remote ? nil : { session.tap(line: $0) })
                }
            }
            if session.phase == .searching || session.phase == .following {
                overlays
            }
        }
        .sheet(isPresented: $goingTo) {
            if let text = session.text {
                GoToSheet(text: text, current: session.place?.line) { line in
                    goingTo = false
                    session.tap(line: line)
                }
            }
        }
        .sheet(isPresented: $settingStart) {
            LiturgyStartSheet(session: session) { settingStart = false }
                .presentationDetents([.large])
                .presentationBackground(LivePalette.ink)      // the tab is always dark; the sheet must be too
                .environment(\.colorScheme, .dark)
        }
        .sheet(isPresented: $joining) {
            JoinParishSheet { code in
                joining = false
                Task { await session.join(code) }
            }
            .presentationDetents([.medium])
        }
        .environment(\.colorScheme, .dark)
        .toolbarBackground(Color.black.opacity(0.9), for: .tabBar)
        .toolbarBackground(.visible, for: .tabBar)
        .toolbarColorScheme(.dark, for: .tabBar)
        .task { session.findTodaysLiturgy() }
        .onAppear { session.listener.prepare() }
        #if DEBUG
        .task {
            let d = UserDefaults.standard
            if let m = d.string(forKey: "startedAgo").flatMap(Double.init) {   // `-startedAgo 35`
                session.setLiturgyStart(m < 0 ? nil : Date().addingTimeInterval(-m * 60))
            }
            if d.bool(forKey: "startSheet") { settingStart = true }            // `-startSheet YES`
            if let code = d.string(forKey: "parishJoin") {                     // `-parishJoin K7QM4P`
                await session.join(code)
            } else if d.string(forKey: "liveDemo") != nil || d.string(forKey: "liveFile") != nil || d.bool(forKey: "liveStart") {
                await session.start(d.string(forKey: "liveChoice") ?? "auto")   // `-liveChoice vespers`
                if d.bool(forKey: "parishLead") { session.parish.lead() }       // `-parishLead YES`
            } else if d.bool(forKey: "liveByHand") {                             // `-liveByHand YES`
                await session.startManual(d.string(forKey: "liveChoice") ?? "auto")
            }
        }
        #endif
    }

    private var overlays: some View {
        VStack(spacing: 0) {
            HStack(alignment: .top) {
                Button { session.stop() } label: {
                    Image(systemName: "xmark").font(.footnote.weight(.bold)).foregroundStyle(.white.opacity(0.8))
                        .frame(width: 34, height: 34).background(.white.opacity(0.08), in: Circle())
                }
                .accessibilityLabel("Stop listening")
                Spacer()
                if session.phase == .following, let text = session.text, let p = session.place {
                    PartHeader(service: text.service, part: text.part(of: p.line))
                    Spacer()
                }
                if session.phase == .following && !session.remote && ParishLink.canLead {
                    LeadButton(link: session.parish)
                } else {
                    Color.clear.frame(width: 34, height: 34)
                }
            }
            .padding(.horizontal, 16).padding(.top, 8)
            .background(alignment: .top) {
                LinearGradient(colors: [LivePalette.deep, LivePalette.deep.opacity(0)], startPoint: .top, endPoint: .bottom)
                    .frame(height: 150).ignoresSafeArea(edges: .top).allowsHitTesting(false)
            }

            if session.remote {
                FollowingParish(code: session.parish.code, status: session.parish.status)
                    .padding(.top, 6)
            } else if session.phase == .following {
                ServiceMenu(name: CandidateChips.name(session.followed, session.text?.service.en),
                            choice: session.choice, liturgy: CandidateChips.name(session.liturgyID, nil)) {
                    session.choose($0)
                }
                .padding(.top, 6)
                .transition(.opacity)
            } else {
                HStack {
                    Spacer()
                    CandidateChips(candidates: session.candidates, followed: session.followed, locked: session.locked) {
                        session.lock($0)
                    }
                }
                .padding(.trailing, 12).padding(.top, 6)
                .transition(.move(edge: .trailing).combined(with: .opacity))
            }

            Spacer()

            VStack(spacing: 10) {
                HStack(spacing: 10) {
                    if session.manual {
                        Label(session.hearing ? "Chanter leads · listening: tap the line we’re at" : "Leading by hand: tap the line we’re at",
                          systemImage: session.hearing ? "ear.and.waveform" : "hand.tap")
                            .font(.caption.weight(.medium)).foregroundStyle(.white.opacity(0.7))
                            .padding(.horizontal, 12).padding(.vertical, 6)
                            .background(.white.opacity(0.06), in: Capsule())
                    } else {
                        ListeningStatus(unsure: session.phase == .searching ? 1 : session.unsure,
                                        level: session.listener.level, keepingTime: session.keepingTime)
                    }
                    if session.phase == .following && !session.remote {
                        Button { goingTo = true } label: {
                            Label("Go to", systemImage: "list.bullet")
                                .font(.caption.weight(.semibold)).foregroundStyle(LivePalette.glow)
                                .padding(.horizontal, 12).padding(.vertical, 6)
                                .background(LivePalette.glow.opacity(0.12), in: Capsule())
                        }
                        .accessibilityLabel("Go to a part of the service")
                    }
                }
                if session.phase == .following, !session.remote {
                    HeardStrip(recent: session.hearsWords ? session.recent : [], tentative: session.listener.tentative)
                }
                if session.phase == .following, let c = session.chant, let text = session.text {
                    ChantCard(chant: c, part: text.parts[c.part])
                } else if session.phase == .following, session.lostAWhile, let h = session.hint {
                    HintText(hint: h, waitingIn: session.waitingIn)
                }
                if session.phase == .following, lang != .off, let text = session.text, let p = session.place {
                    TranslationStrip(line: text.lines[p.line], language: $language)
                }
            }
            .padding(.horizontal, 16).padding(.bottom, 10)
        }
        .background(alignment: .bottom) {
            ListeningGlow(unsure: session.phase == .searching ? 1 : session.unsure, level: session.listener.level)
        }
    }
}

// MARK: - Look

enum LivePalette {
    static let deep = Color(red: 0.02, green: 0.03, blue: 0.08)
    static let ink = Color(red: 0.05, green: 0.07, blue: 0.17)
    static let glow = Color(red: 0.45, green: 0.85, blue: 1.0)
    static let gold = Color(red: 0.98, green: 0.80, blue: 0.42)
}

private struct LiveBackground: View {
    var body: some View {
        ZStack {
            LinearGradient(colors: [LivePalette.deep, LivePalette.ink, LivePalette.deep], startPoint: .top, endPoint: .bottom)
            RadialGradient(colors: [Color(red: 0.25, green: 0.2, blue: 0.55).opacity(0.35), .clear],
                           center: .init(x: 0.2, y: 0.05), startRadius: 10, endRadius: 420)
            RadialGradient(colors: [LivePalette.glow.opacity(0.10), .clear],
                           center: .init(x: 0.9, y: 0.6), startRadius: 10, endRadius: 360)
        }
        .ignoresSafeArea()
    }
}

// MARK: - Before and while searching

private struct StartView: View {
    let session: LiveSession
    let starting: Bool
    let error: String?
    @Binding var choice: String
    let setStart: () -> Void
    let join: () -> Void
    let byHand: () -> Void
    let start: () -> Void
    @State private var breathe = false

    var body: some View {
        VStack(spacing: 26) {
            Spacer()
            Button(action: start) {
                ZStack {
                    ForEach(0..<3) { k in
                        Circle().stroke(LivePalette.glow.opacity(0.25 - Double(k) * 0.07), lineWidth: 1)
                            .frame(width: 170 + CGFloat(k) * 46, height: 170 + CGFloat(k) * 46)
                            .scaleEffect(breathe ? 1.06 : 0.96)
                            .animation(.easeInOut(duration: 2.4).repeatForever().delay(Double(k) * 0.3), value: breathe)
                    }
                    Circle()
                        .fill(RadialGradient(colors: [LivePalette.glow.opacity(0.35), LivePalette.ink],
                                             center: .center, startRadius: 4, endRadius: 90))
                        .overlay(Circle().stroke(LivePalette.glow.opacity(0.6), lineWidth: 1.2))
                        .frame(width: 160, height: 160)
                        .shadow(color: LivePalette.glow.opacity(0.4), radius: 24)
                    Image(systemName: "ear").font(.system(size: 58, weight: .light)).foregroundStyle(.white)
                }
            }
            .buttonStyle(.plain)
            .disabled(starting)
            .accessibilityLabel("Find where I'm at")

            VStack(spacing: 8) {
                Text("Find where I’m at").font(.title2.weight(.semibold)).foregroundStyle(.white)
                Text("Lalia listens to the service and follows along in the Greek text.")
                    .font(.subheadline).foregroundStyle(.white.opacity(0.6)).multilineTextAlignment(.center)
                    .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 40)

            VStack(spacing: 6) {
                Picker("Service", selection: $choice) {
                    Text("Auto").tag("auto")
                    Text("Vespers").tag("vespers")
                    Text("Orthros").tag("orthros")
                    Text("Liturgy").tag("liturgy")
                }
                .pickerStyle(.segmented)
                Text(choice != "auto" || session.liturgyStart != nil
                     ? "Lalia follows only \(choice == "auto" ? "the Liturgy" : "this service")." : "Lalia works out which service it is.")
                    .font(.caption).foregroundStyle(.white.opacity(0.45))
            }
            .padding(.horizontal, 32)
            .disabled(starting)

            if choice == "auto" || choice == "liturgy" {
                LiturgyStartButton(session: session, showRange: true, edit: setStart).disabled(starting)
            }

            Button(action: byHand) {
                Label("Lead as chanter", systemImage: "hand.tap")
                    .font(.footnote.weight(.medium))
                    .foregroundStyle(.white.opacity(0.8))
                    .padding(.horizontal, 14).padding(.vertical, 7)
                    .background(.white.opacity(0.08), in: Capsule())
            }
            .disabled(starting)
            if ParishLink.isAvailable {
                Button(action: join) {
                    Label("Follow my parish’s leader", systemImage: "person.2.wave.2")
                        .font(.footnote.weight(.medium))
                        .foregroundStyle(LivePalette.glow.opacity(0.9))
                        .padding(.horizontal, 14).padding(.vertical, 7)
                        .background(LivePalette.glow.opacity(0.10), in: Capsule())
                }
                .disabled(starting)
            }

            if starting {
                VStack(spacing: 6) {
                    ProgressView().tint(LivePalette.glow)
                    Text("Getting ready to listen… This can take about half a minute the first time after an update. Nothing is downloaded.")
                        .font(.footnote).foregroundStyle(.white.opacity(0.55)).multilineTextAlignment(.center)
                }
                .padding(.horizontal, 40)
            } else if let error {
                Text(error).font(.footnote).foregroundStyle(.orange).multilineTextAlignment(.center).padding(.horizontal, 40)
            } else if !LiveListener.hasModel {
                Text("The listening model isn’t on this device yet.")
                    .font(.footnote).foregroundStyle(.white.opacity(0.45))
            }
            Spacer()
            Spacer()
        }
        .onAppear { breathe = true }
    }
}

private struct SearchingView: View {
    let session: LiveSession
    let hint: LiveSession.Hint?
    let setStart: () -> Void
    @State private var breathe = false

    private var recent: [String] { session.recent }
    private var tentative: String { session.listener.tentative }
    /// Room for the likely parts: a smaller ear.
    private var small: Bool { session.liturgyStart != nil && asksStart }
    private var asksStart: Bool { session.choice == "auto" || session.choice == "liturgy" }

    var body: some View {
        VStack(spacing: small ? 16 : 30) {
            Spacer()
            ZStack {
                ForEach(0..<4) { k in
                    Circle().stroke(LivePalette.glow.opacity(0.3), lineWidth: 1)
                        .frame(width: 120, height: 120)
                        .scaleEffect(breathe ? 2.4 : 1)
                        .opacity(breathe ? 0 : 0.9)
                        .animation(.easeOut(duration: 3).repeatForever(autoreverses: false).delay(Double(k) * 0.75),
                                   value: breathe)
                }
                Image(systemName: "ear").font(.system(size: 44, weight: .light)).foregroundStyle(.white.opacity(0.9))
            }
            .scaleEffect(small ? 0.55 : 1)
            .frame(height: small ? 110 : 220)
            VStack(spacing: 8) {
                Text("Listening for the service…").font(.headline).foregroundStyle(.white.opacity(0.85))
                if let hint { HintText(hint: hint, waitingIn: nil).padding(.horizontal, 24) }
            }
            (Text(recent.joined(separator: " ")).foregroundStyle(.white.opacity(0.5))
             + Text(tentative.isEmpty ? "" : " " + tentative).foregroundStyle(.white.opacity(0.25)))
                .font(.system(.body, design: .serif))
                .multilineTextAlignment(.center).lineLimit(3)
                .padding(.horizontal, 32)
                .animation(.easeInOut, value: recent)
            if asksStart {
                LiturgyStartButton(session: session, showRange: false, edit: setStart)
                LikelyParts(session: session).padding(.horizontal, 24)
            }
            Spacer()
            Spacer()
        }
        .onAppear { breathe = true }
    }
}

/// What Lalia is waiting for, in plain words (long chant, a sermon, quiet).
private struct HintText: View {
    let hint: LiveSession.Hint
    let waitingIn: String?

    var body: some View {
        Text((waitingIn.map { "Probably still in \($0). " } ?? "") + message)
            .font(.footnote).foregroundStyle(.white.opacity(0.65))
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .padding(.horizontal, 14).padding(.vertical, 10)
            .background(LivePalette.deep.opacity(0.85), in: RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).stroke(LivePalette.glow.opacity(0.15)))
            .transition(.opacity)
            .id(hint)
            .animation(.easeInOut(duration: 0.6), value: hint)
    }

    private var message: String {
        switch hint {
        case .chant: "There’s a long chant right now. Keep listening — I’ll find our place when the words are clearer."
        case .unclear: "I can’t make out enough words right now. Moving the phone closer to the sound may help."
        case .speech: "I’m hearing words that don’t match the text here. Tap a line if we’re elsewhere."
        case .quiet: "It’s quiet right now. Keep the phone where it can hear the service."
        }
    }
}

/// While a long chant gives few words: the part, a progress bar by time, and what comes next once it
/// has run its usual length.
private struct ChantCard: View {
    let chant: ChantProgress
    let part: LivePart

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 6) {
                Image(systemName: "waveform").font(.caption.weight(.semibold)).foregroundStyle(LivePalette.glow)
                Text("Sung slowly").font(.caption.weight(.semibold)).foregroundStyle(.white.opacity(0.85))
                Spacer()
                Text(timing).font(.caption2.monospacedDigit()).foregroundStyle(.white.opacity(0.5))
            }
            GeometryReader { g in
                Capsule().fill(.white.opacity(0.1))
                    .overlay(alignment: .leading) {
                        Capsule().fill(LinearGradient(colors: [LivePalette.glow.opacity(0.5), LivePalette.glow],
                                                      startPoint: .leading, endPoint: .trailing))
                            .frame(width: g.size.width * chant.fraction)
                    }
            }
            .frame(height: 3)
            .animation(.linear(duration: 1), value: chant.fraction)
            Text(message).font(.footnote).foregroundStyle(.white.opacity(0.6))
                .fixedSize(horizontal: false, vertical: true)
        }
        .padding(.horizontal, 14).padding(.vertical, 11)
        .background(LivePalette.deep.opacity(0.85), in: RoundedRectangle(cornerRadius: 14))
        .overlay(RoundedRectangle(cornerRadius: 14).stroke(LivePalette.glow.opacity(0.15)))
        .transition(.opacity)
    }

    private var timing: String {
        func m(_ s: Double) -> String { s < 90 ? "\(Int(s)) s" : "\(Int((s / 60).rounded())) min" }
        return "about \(m(min(chant.elapsed, chant.expected))) of \(m(chant.expected))"
    }

    private var message: String {
        if let next = chant.next {
            return "\(part.en) usually ends about now. Next: \(next). Tap a line if we’re elsewhere."
        }
        return "\(part.en): long chants have few clear words, so I’m moving at the usual pace and still listening. Tap a line if we’re elsewhere."
    }
}

/// "We're here": every part of the service, then its lines; picking one moves the place there.
private struct GoToSheet: View {
    let text: LiveText
    let current: Int?
    let pick: (Int) -> Void

    var body: some View {
        NavigationStack {
            List(Array(text.parts.enumerated()), id: \.offset) { p, part in
                NavigationLink {
                    List(text.lines[part.lines]) { line in
                        Button { pick(line.id) } label: {
                            HStack(alignment: .firstTextBaseline) {
                                Text(line.words.joined(separator: " "))
                                    .font(.system(.body, design: .serif)).foregroundStyle(.primary)
                                    .lineLimit(3)
                                Spacer()
                                if line.id == current { Image(systemName: "ear").foregroundStyle(.tint) }
                            }
                        }
                    }
                    .navigationTitle(part.en)
                    .navigationBarTitleDisplayMode(.inline)
                } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) {
                            Text(part.gr).font(.system(.body, design: .serif))
                            Text(part.en).font(.caption).foregroundStyle(.secondary)
                        }
                        Spacer()
                        if let current, part.lines.contains(current) {
                            Text("Now").font(.caption2.weight(.bold)).foregroundStyle(.tint)
                        }
                    }
                }
                .id(p)
            }
            .navigationTitle("We’re here")
            .navigationBarTitleDisplayMode(.inline)
        }
    }
}

// MARK: - Parish

/// Tap to send this phone's place to everyone following the parish (Settings › Parish).
private struct LeadButton: View {
    let link: ParishLink

    var body: some View {
        let on = link.mode == .leading
        Button { on ? link.stop() : link.lead() } label: {
            ZStack(alignment: .topTrailing) {
                Image(systemName: "dot.radiowaves.up.forward").font(.footnote.weight(.bold))
                    .foregroundStyle(on ? LivePalette.deep : .white.opacity(0.8))
                    .frame(width: 34, height: 34)
                    .background(on ? AnyShapeStyle(LivePalette.glow) : AnyShapeStyle(.white.opacity(0.08)), in: Circle())
                if on && link.followers > 0 {
                    Text("\(link.followers)").font(.system(size: 9, weight: .bold)).foregroundStyle(.white)
                        .padding(.horizontal, 4).padding(.vertical, 1)
                        .background(Color.red.opacity(0.85), in: Capsule())
                        .offset(x: 6, y: -4)
                }
            }
        }
        .accessibilityLabel(on ? "Stop leading the parish (\(link.followers) following)" : "Lead the parish")
    }
}

private struct FollowingParish: View {
    let code: String
    let status: ParishLink.Status

    var body: some View {
        HStack(spacing: 5) {
            Circle().fill(status == .connected ? Color.green : Color.orange).frame(width: 6, height: 6)
            Text(status == .connected ? "Following parish \(code)" : "Reconnecting to \(code)…")
                .font(.caption2.weight(.semibold))
        }
        .foregroundStyle(LivePalette.glow.opacity(0.9))
        .padding(.horizontal, 10).padding(.vertical, 4)
        .background(LivePalette.glow.opacity(0.10), in: Capsule())
    }
}

private struct WaitingForLeader: View {
    let code: String
    let status: ParishLink.Status

    var body: some View {
        VStack(spacing: 14) {
            Spacer()
            Image(systemName: "person.2.wave.2").font(.system(size: 44, weight: .light)).foregroundStyle(.white.opacity(0.85))
            Text("Waiting for parish \(code)").font(.headline).foregroundStyle(.white.opacity(0.85))
            Group {
                if case .failed(let why) = status {
                    Text(why).foregroundStyle(.orange)
                } else {
                    Text(status == .connected
                         ? "Connected. The text appears as soon as the leader’s phone is following the service."
                         : "Connecting…")
                        .foregroundStyle(.white.opacity(0.55))
                }
            }
            .font(.footnote).multilineTextAlignment(.center).padding(.horizontal, 40)
            Spacer()
            Spacer()
        }
    }
}

private struct JoinParishSheet: View {
    @AppStorage(ParishLink.codeKey) private var saved = ""
    @State private var code = ""
    let join: (String) -> Void

    var body: some View {
        VStack(spacing: 18) {
            Text("Follow your parish").font(.title3.weight(.semibold))
            Text("Someone at your church leads with Lalia; your phone follows their place. No listening on your phone, and nothing is sent from it.")
                .font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center)
            TextField("Parish code", text: $code)
                .font(.system(.title2, design: .monospaced).weight(.semibold))
                .multilineTextAlignment(.center)
                .textInputAutocapitalization(.characters).autocorrectionDisabled()
                .padding(.vertical, 10)
                .background(.white.opacity(0.08), in: RoundedRectangle(cornerRadius: 12))
            Button {
                let c = ParishLink.clean(code)
                saved = c
                join(c)
            } label: {
                Text("Follow").frame(maxWidth: .infinity).padding(.vertical, 4)
            }
            .buttonStyle(.borderedProminent)
            .disabled(ParishLink.clean(code).count < 4)
        }
        .padding(24)
        .onAppear { code = saved }
    }
}

// MARK: - Following

private struct FlowView: View {
    let text: LiveText
    /// The form of the antiphons being sung: the other's lines are left out.
    let form: Int
    let place: (line: Int, word: Int)?
    let jumps: Int
    let unsure: Double
    /// Where the text is heading, and when it should get there: it scrolls steadily rather than line by line.
    let drift: LiveSession.Drift?
    /// During a long chant: the part's place by time; the whole part is shown, lit to about where it's got.
    let chant: ChantProgress?
    /// Tapping a line: "we're here".
    let tap: ((Int) -> Void)?
    @State private var veil = 0.0
    @State private var shownJumps = 0
    /// Scrolled away by hand: the view stops following until "Back to live" (or a tapped line).
    @State private var browsing = false
    @State private var drifting: Task<Void, Never>?
    @State private var headingFor: Int?
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    /// Scroll steadily to the next line, to arrive as it begins. If the text wasn't already heading for the line
    /// it is on now (a word moved the place), it slides to that line first.
    private func follow(_ d: LiveSession.Drift?, _ proxy: ScrollViewProxy) {
        guard !browsing, !reduceMotion, let d else { return }
        let slide = headingFor == d.from || headingFor == d.to ? 0 : 0.9
        drifting?.cancel()
        headingFor = d.to
        drifting = Task { @MainActor in
            if slide > 0 {
                withAnimation(.smooth(duration: slide)) { proxy.scrollTo(d.from, anchor: Self.anchor) }
                try? await Task.sleep(for: .seconds(slide))
                guard !Task.isCancelled, !browsing else { return }
            }
            withAnimation(.linear(duration: max(0.6, d.seconds - slide))) { proxy.scrollTo(d.to, anchor: Self.anchor) }
        }
    }

    private struct Mark: Equatable { let line: Int; let jumps: Int }

    var body: some View {
        let current = focus
        let row = text.rowOf[form]
        let chantLines = chant.map { text.parts[$0.part].lines }
        ScrollViewReader { proxy in
            ScrollView(showsIndicators: false) {
                LazyVStack(alignment: .leading, spacing: 22) {
                    Color.clear.frame(height: 260)
                    ForEach(text.shown[form]) { line in
                        let distance = row[line.id] - row[current]
                        if text.parts[line.part].lines.lowerBound == line.id {
                            PartDivider(part: text.parts[line.part])
                                .opacity(browsing ? 0.9 : lineOpacity(distance) * 0.9)
                        }
                        FlowLine(line: line, distance: distance,
                                 word: line.id == current ? place?.word : nil, unsure: unsure,
                                 showRole: line.id == 0 || text.lines[line.id - 1].role != line.role,
                                 inChant: chantLines?.contains(line.id) == true, browsing: browsing)
                            .id(line.id)
                            .contentShape(Rectangle())
                            .onTapGesture {
                                if let tap {
                                    browsing = false
                                    tap(line.id)
                                }
                            }
                    }
                    Color.clear.frame(height: 480)
                }
                .padding(.horizontal, 26)
            }
            .simultaneousGesture(DragGesture(minimumDistance: 12).onChanged { _ in
                if !browsing { withAnimation(.easeInOut(duration: 0.4)) { browsing = true } }
            })
            .mask(LinearGradient(stops: [.init(color: .clear, location: 0.08), .init(color: .black, location: 0.26),
                                         .init(color: .black, location: 0.72), .init(color: .clear, location: 0.93)],
                                 startPoint: .top, endPoint: .bottom))
            .opacity(1 - veil)
            .onAppear {
                shownJumps = jumps
                proxy.scrollTo(current, anchor: Self.anchor)
            }
            .onChange(of: Mark(line: current, jumps: jumps)) { _, m in
                if m.jumps != shownJumps {
                    // a jump elsewhere: fade out, move, fade in
                    shownJumps = m.jumps
                    drifting?.cancel(); headingFor = nil
                    withAnimation(.easeOut(duration: 0.35)) { veil = 1 }
                    Task { @MainActor in
                        try? await Task.sleep(for: .milliseconds(380))
                        proxy.scrollTo(m.line, anchor: Self.anchor)
                        withAnimation(.easeIn(duration: 0.7)) { veil = 0 }
                        headingFor = m.line
                        follow(drift, proxy)
                    }
                } else if !browsing, reduceMotion || drift == nil {
                    withAnimation(.smooth(duration: 1.2)) { proxy.scrollTo(m.line, anchor: Self.anchor) }
                }
            }
            .onChange(of: drift) { _, d in
                if jumps == shownJumps, veil == 0 { follow(d, proxy) }
            }
            .onChange(of: browsing) { _, on in
                drifting?.cancel(); headingFor = nil
                if !on { follow(drift, proxy) }
            }
            .overlay(alignment: .top) {
                if browsing {
                    Button {
                        withAnimation(.easeInOut(duration: 0.4)) { browsing = false }
                        withAnimation(.smooth(duration: 0.9)) { proxy.scrollTo(current, anchor: Self.anchor) }
                    } label: {
                        Label("Back to live", systemImage: "arrow.uturn.down")
                            .font(.footnote.weight(.semibold)).foregroundStyle(LivePalette.deep)
                            .padding(.horizontal, 14).padding(.vertical, 8)
                            .background(LivePalette.glow, in: Capsule())
                            .shadow(color: LivePalette.glow.opacity(0.4), radius: 10)
                    }
                    .padding(.top, 118)
                    .transition(.opacity.combined(with: .move(edge: .top)))
                }
            }
        }
    }

    static let anchor = UnitPoint(x: 0, y: 0.36)

    /// The line in the middle: always the one last heard. (During a long chant the view used to move on
    /// through the hymn by time; that looked like following when it was only a clock, so the chant's
    /// progress is shown in the card instead.)
    private var focus: Int { place?.line ?? 0 }
}

/// Past lines fade out as they rise; upcoming ones fade in from below.
private func lineOpacity(_ d: Int) -> Double {
    d == 0 ? 1 : d < 0 ? max(0.05, 0.42 - 0.12 * Double(-d)) : max(0.08, 0.62 - 0.1 * Double(d))
}

private struct FlowLine: View {
    let line: LiveLine
    let distance: Int
    let word: Int?
    let unsure: Double
    let showRole: Bool
    var inChant = false
    var browsing = false

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            if showRole, line.role != .rubric {
                Text(line.role.greekLabel.folding(options: .diacriticInsensitive, locale: nil).uppercased())
                    .font(.caption2.weight(.semibold)).tracking(1.5)
                    .foregroundStyle(LivePalette.glow.opacity(0.65))
            }
            Text(styled)
                .font(.system(size: line.quiet ? 21 : 24, design: .serif))
                .lineSpacing(7)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .scaleEffect(distance == 0 ? 1 : 0.965, anchor: .leading)
        .opacity(browsing ? max(0.8, lineOpacity(distance)) : inChant ? max(0.5, lineOpacity(distance)) : lineOpacity(distance))
        .blur(radius: !browsing && !inChant && abs(distance) >= 3 ? min(2.5, Double(abs(distance) - 2) * 0.7) : 0)
        .animation(.easeInOut(duration: 1.1), value: distance)
        .animation(.easeOut(duration: 0.35), value: word)
    }

    /// The current line: heard words bright, the word now gold, the rest waiting. While Lalia is unsure
    /// (long chant), the whole line is softly lit instead.
    private var styled: AttributedString {
        var out = AttributedString()
        for (k, w) in line.words.enumerated() {
            var a = AttributedString(k == 0 ? w : " " + w)
            if distance == 0, let word {
                if unsure > 0.5 {
                    a.foregroundColor = .white.opacity(0.85)
                } else if k < word {
                    a.foregroundColor = .white.opacity(0.95)
                } else if k == word {
                    a.foregroundColor = LivePalette.gold
                } else {
                    a.foregroundColor = .white.opacity(0.45)
                }
            } else {
                a.foregroundColor = .white
            }
            out += a
        }
        return out
    }
}

private struct PartDivider: View {
    let part: LivePart
    var body: some View {
        HStack(spacing: 10) {
            Rectangle().fill(LivePalette.glow.opacity(0.3)).frame(width: 18, height: 1)
            Text(part.gr).font(.system(.footnote, design: .serif).weight(.semibold)).foregroundStyle(LivePalette.glow.opacity(0.8))
            Rectangle().fill(LivePalette.glow.opacity(0.15)).frame(height: 1)
        }
        .padding(.top, 18)
    }
}

private struct PartHeader: View {
    let service: Service
    let part: LivePart?

    var body: some View {
        VStack(spacing: 3) {
            if let part {
                VStack(spacing: 2) {
                    Text(part.gr).font(.system(.title3, design: .serif).weight(.semibold)).foregroundStyle(.white)
                    Text(part.en).font(.footnote).foregroundStyle(.white.opacity(0.55))
                }
                .multilineTextAlignment(.center).lineLimit(2)
                .id(part.key)
                .transition(.asymmetric(insertion: .opacity.combined(with: .offset(y: 8)), removal: .opacity))
            }
        }
        .animation(.easeInOut(duration: 0.6), value: part?.key)
    }
}

// MARK: - Around the edges

/// While following: the service, small, under the title. A menu: tell Lalia which service it is, or let
/// it decide (Auto).
private struct ServiceMenu: View {
    let name: String
    let choice: String
    let liturgy: String
    let pick: (String) -> Void

    var body: some View {
        Menu {
            Picker("Service", selection: Binding(get: { choice }, set: pick)) {
                Label("Auto: Lalia decides", systemImage: "dot.radiowaves.left.and.right").tag("auto")
                Text("Vespers").tag("vespers")
                Text("Orthros").tag("orthros")
                Text("Liturgy (\(liturgy))").tag("liturgy")
            }
        } label: {
            HStack(spacing: 5) {
                Image(systemName: choice == "auto" ? "dot.radiowaves.left.and.right" : "lock.fill").font(.system(size: 9))
                Text(name).font(.caption2.weight(.semibold))
                Image(systemName: "chevron.down").font(.system(size: 8, weight: .bold))
            }
            .foregroundStyle(LivePalette.glow.opacity(0.9))
            .padding(.horizontal, 10).padding(.vertical, 4)
            .background(LivePalette.glow.opacity(0.10), in: Capsule())
        }
        .accessibilityLabel("Following \(name). Choose the service")
    }
}

/// The services Lalia thinks it might be hearing; tap one to follow only it (tap again to let go).
private struct CandidateChips: View {
    let candidates: [LiveSession.Candidate]
    let followed: String?
    let locked: Bool
    let pick: (String) -> Void

    var body: some View {
        VStack(alignment: .trailing, spacing: 8) {
            ForEach(candidates) { c in
                let on = c.id == followed
                Button { pick(c.id) } label: {
                    VStack(alignment: .trailing, spacing: 2) {
                        HStack(spacing: 4) {
                            if on && locked { Image(systemName: "lock.fill").font(.system(size: 8)) }
                            Text(Self.name(c.id, c.name)).font(.caption2.weight(.semibold)).lineLimit(1)
                        }
                        if !c.part.isEmpty {
                            Text(c.part).font(.system(size: 10)).foregroundStyle(.white.opacity(0.5)).lineLimit(1)
                        }
                        Capsule().fill(.white.opacity(0.12)).frame(width: 44, height: 2)
                            .overlay(alignment: .leading) {
                                Capsule().fill(on ? LivePalette.glow : .white.opacity(0.5))
                                    .frame(width: 44 * c.strength, height: 2)
                            }
                    }
                    .foregroundStyle(.white)
                    .padding(.horizontal, 8).padding(.vertical, 5)
                    .frame(maxWidth: 130, alignment: .trailing)
                    .background(LivePalette.deep.opacity(0.75), in: RoundedRectangle(cornerRadius: 9))
                    .overlay(RoundedRectangle(cornerRadius: 9).stroke(on ? LivePalette.glow.opacity(0.7) : .white.opacity(0.1)))
                }
                .buttonStyle(.plain)
                .transition(.move(edge: .trailing).combined(with: .opacity))
            }
        }
        .animation(.spring(duration: 0.5), value: candidates.map(\.id))
        .opacity(followed != nil && locked ? 0.7 : 1)
    }

    static func name(_ id: String?, _ fallback: String?) -> String { id.flatMap { short[$0] } ?? fallback ?? "" }

    static let short = ["chrysostom": "Chrysostom", "basil": "St Basil", "presanctified": "Presanctified",
                        "vespers": "Vespers", "orthros": "Orthros"]
}

/// What the model thinks it hears, very small, under the status: its last few words, the ones it hasn't
/// settled on yet fainter. A guess, with its misspellings, so people can see what the place is based on.
private struct HeardStrip: View {
    let recent: [String]
    let tentative: String
    private static let count = 9

    var body: some View {
        let new = tentative.split(separator: " ").suffix(Self.count).joined(separator: " ")
        let old = recent.suffix(max(0, Self.count - new.split(separator: " ").count)).joined(separator: " ")
        if !old.isEmpty || !new.isEmpty {
            (Text("Hearing: ").foregroundStyle(.white.opacity(0.4))
             + Text(old + (old.isEmpty || new.isEmpty ? "" : " ")).foregroundStyle(.white.opacity(0.6))
             + Text(new).foregroundStyle(.white.opacity(0.4)))
                .font(.system(size: 10, design: .serif))
                .lineLimit(1).truncationMode(.head)
                .padding(.horizontal, 10).padding(.vertical, 3)
                .background(LivePalette.deep.opacity(0.75), in: Capsule())
                .accessibilityLabel("Lalia hears: \(old) \(new)")
        }
    }
}

private struct ListeningStatus: View {
    let unsure: Double
    let level: Float
    var keepingTime = false

    private var words: String { unsure <= 0.5 ? "Following" : keepingTime ? "Keeping time, listening…" : "Listening…" }

    var body: some View {
        HStack(spacing: 8) {
            HStack(spacing: 2.5) {
                ForEach(0..<5) { k in
                    Capsule().fill(LivePalette.glow.opacity(0.8))
                        .frame(width: 2.5, height: 4 + CGFloat(level) * CGFloat([8, 14, 18, 12, 7][k]))
                }
            }
            .frame(height: 20)
            .animation(.easeOut(duration: 0.12), value: level)
            Text(words)
                .font(.caption.weight(.medium)).foregroundStyle(.white.opacity(0.7))
                .contentTransition(.opacity)
        }
        .padding(.horizontal, 12).padding(.vertical, 6)
        .background(.white.opacity(0.06), in: Capsule())
        .animation(.easeInOut(duration: 0.6), value: unsure > 0.5)
    }
}

/// A soft glow along the bottom edge that breathes while Lalia is unsure where the service is.
private struct ListeningGlow: View {
    let unsure: Double
    let level: Float

    var body: some View {
        TimelineView(.animation) { ctx in
            let t = ctx.date.timeIntervalSinceReferenceDate
            let pulse = (sin(t * 1.8) + 1) / 2
            Ellipse()
                .fill(RadialGradient(colors: [LivePalette.glow.opacity(0.55), LivePalette.glow.opacity(0)],
                                     center: .center, startRadius: 0, endRadius: 220))
                .frame(height: 260)
                .scaleEffect(x: 1.3 + 0.1 * pulse * unsure, y: 1)
                .offset(y: 170)
                .blur(radius: 30)
                .opacity(0.12 + 0.45 * unsure * (0.55 + 0.45 * pulse) + 0.25 * Double(level))
        }
        .allowsHitTesting(false)
        .ignoresSafeArea()
    }
}

/// The current line in English or modern Greek (Data/translations; see `Translations`).
private struct TranslationStrip: View {
    let line: LiveLine
    @Binding var language: String

    private var lang: Translations.Language { Translations.Language(rawValue: language) ?? .english }

    var body: some View {
        HStack(alignment: .center, spacing: 10) {
            Group {
                if let t = Translations.shared.text(for: line.key, in: lang) {
                    Text(t).foregroundStyle(.white.opacity(0.9))
                } else {
                    Text(lang == .english ? "English translation coming soon" : "Η μετάφραση έρχεται σύντομα")
                        .italic().foregroundStyle(.white.opacity(0.35))
                }
            }
            .font(.callout)
            .lineLimit(3)
            .frame(maxWidth: .infinity, alignment: .leading)
            .id(line.key)
            .transition(.opacity)

            Menu {
                Picker("Translation", selection: $language) {
                    ForEach(Translations.Language.allCases) { Text($0.name).tag($0.rawValue) }
                }
            } label: {
                Text(lang == .english ? "EN" : "ΝΕ").font(.caption2.weight(.bold))
                    .foregroundStyle(LivePalette.glow)
                    .frame(width: 34, height: 26)
                    .background(LivePalette.glow.opacity(0.12), in: Capsule())
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 10)
        .background(.ultraThinMaterial.opacity(0.7), in: RoundedRectangle(cornerRadius: 14))
        .animation(.easeInOut(duration: 0.5), value: line.key)
    }
}
