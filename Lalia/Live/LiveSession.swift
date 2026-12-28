import Foundation
import Observation

/// The Live tab's brain: listens, follows every service the sound might be at once until one is clearly
/// ahead ("Find where I'm at"), then keeps a smooth place in it for the flow view.
///
/// The tracker learns words in bursts, 2–4 s behind the voice. So the place shown (`position`) glides ahead
/// at the recent pace between bursts, ignores small backward corrections, and jumps only on a clear change.
@MainActor
@Observable
final class LiveSession {
    enum Phase: Equatable { case idle, starting, searching, following }

    struct Candidate: Identifiable, Equatable {
        let id: String              // service id
        let name: String
        let part: String            // the part it thinks is being sung (English)
        let strength: Double        // 0…1 relative to the leader
        let score: Double
    }

    let listener = LiveListener()
    /// Parish mode: leading (sending this phone's place) or following another phone's.
    let parish = ParishLink()
    @ObservationIgnored let capture = LiveCapture()
    private(set) var phase = Phase.idle
    private(set) var candidates: [Candidate] = []
    private(set) var followed: String?
    private(set) var locked = false
    private(set) var text: LiveText?
    /// The place shown, in tracked words of `text` (fractional while gliding).
    private(set) var position: Double = 0 { didSet { noteForm() } }
    /// Which form of the antiphons this service sings (`LivePart.form`): the day's own until the other is heard.
    private(set) var form = 0
    /// Bumped on each clear jump elsewhere in the text; the view cross-fades.
    private(set) var jumps = 0
    /// 0: following words as they come; 1: hasn't heard the text for a while (chant, sermon, silence).
    private(set) var unsure: Double = 1
    /// The last few confirmed words (shown faintly while searching).
    private(set) var recent: [String] = []
    /// Words came through in the last 15 s (so `recent` is worth showing as what Lalia hears now).
    private(set) var hearsWords = false
    private(set) var error: String?

    /// Why Lalia can't tell the place right now, judged from the sound and the words coming through:
    /// sound but few words (long chant), many words that match no service text (a sermon, announcements),
    /// or quiet. nil while it is following, or finding its place.
    /// `chant` only in one of the slow chants; elsewhere, few words means they're `unclear`.
    enum Hint: String, Equatable { case chant, unclear, speech, quiet }
    private(set) var hint: Hint?
    /// Nothing recognised for 20 s or more: worth a message. Shorter gaps come and go all the time.
    private(set) var lostAWhile = false
    /// During a long chant: how far through the part Lalia thinks it is, by time (LiveTiming).
    private(set) var chant: ChantProgress?
    /// Following a parish leader's phone instead of listening.
    private(set) var remote = false
    /// Leading by hand: no listening; the place moves only when someone picks a line (a chanter).
    private(set) var manual = false
    /// While waiting during a part already found: that part ("Probably still in …").
    var waitingIn: String? {
        guard phase == .following, unsure > 0.5, let p = place else { return nil }
        return text?.part(of: p.line)?.en
    }
    @ObservationIgnored private var heardTimes: [Double] = []
    @ObservationIgnored private var scores: [(t: Double, best: Double)] = []
    @ObservationIgnored private var loudness = 0.0

    /// Followed only after this score (about six well-heard words)…
    static let followAt = 3.0
    /// …and another service replaces it only when ahead by this much.
    static let switchMargin = 2.0
    /// The service expected now gets this head start (Chrysostom and Basil share most of their text; Vespers
    /// in the afternoon and evening).
    static let todayBonus = 0.5
    /// Services are ranked by the score they gained over this many heard words (a few minutes of speech).
    static let rankWords = UserDefaults.standard.integer(forKey: "liveRankWords").nonZeroOr(150)
    @ObservationIgnored private var scoreLog: [String: [Double]] = [:]

    @ObservationIgnored private var trackers: [String: LiveTracker] = [:]
    @ObservationIgnored private var today: String?
    /// The services Auto considers at this hour: Orthros and the day's Liturgy in the morning; Vespers, the
    /// Liturgy (some parishes serve it in the evening) and the Presanctified (on its days) later. St Basil's
    /// and the Presanctified share most of their words with others, so they're heard for only on their days.
    @ObservationIgnored private var plausible: Set<String> = []
    /// Today's Liturgy: Chrysostom, Basil or the Presanctified.
    @ObservationIgnored private(set) var liturgyID = "chrysostom"
    @ObservationIgnored private var history: [(t: Double, j: Int)] = []
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private var demo: Task<Void, Never>?
    @ObservationIgnored private var demoClock: Double?
    /// How the place shown moves. One marker runs along the text at the usual pace; recognised words correct it.
    /// Everything that must be forgotten when the place is set some other way (a tap, another service, stopping)
    /// is in here, so starting again is `marker = Marker()`.
    private struct Marker {
        /// Usual seconds gone since the marker reached the word it is on.
        var saved = 0.0
        /// How far recognised words say it is behind (+) or ahead (−), in usual seconds: worked off by speed.
        var behind = 0.0
        /// The clock alone has already taken it into another part.
        var crossed = false
        /// The part it is in, and how long the service has been there, in usual seconds.
        var part: Int?
        var age = 0.0
        /// When it was first put somewhere by the tracker or a tap. Until then the first place found is shown at once:
        /// with the service chosen beforehand, the text is on screen (at its start) before anything is recognised.
        var placedAt: Double?
        var lastTick: Double?
        /// Parts it has gone on from by time alone since the last recognised word, after the first.
        var unheard = 0
        /// Recognised words in a row that agree on where we are (each close to the one before). Counted word by
        /// word: on a phone they come in bursts, and a whole burst may arrive between two ticks.
        var agreeing = 0
        /// It has followed well from `goodSince` to `goodUntil`: words of the text kept coming, close to the marker.
        var goodSince: Double?
        var goodUntil = 0.0
    }
    @ObservationIgnored private var marker = Marker()
    @ObservationIgnored private var sounds: [String] = []      // the last words heard, as they sound
    /// The view scrolls towards line `to`, to arrive in `seconds`: when the marker should reach it.
    struct Drift: Equatable { let from: Int, to: Int, seconds: Double, at: Double }
    private(set) var drift: Drift?
    /// The last 30 s of heard words: when, and whether each was recognised in the text followed.
    @ObservationIgnored private var recognised: [(t: Double, ok: Bool)] = []
    /// This service's pace against the usual one, for each who speaks or sings.
    @ObservationIgnored private var tempo: [Role: Double] = [:]
    /// Where a line may be fitted from (tracked words), and when one last fitted clearly.
    @ObservationIgnored private var starts: [Int] = []
    @ObservationIgnored private var fittedAt = 0.0
    @ObservationIgnored private var fitTurn = 0
    @ObservationIgnored private var fittedTo = 0.0
    /// Keeping time: Lalia hasn't recognised a word for a few seconds, so only the clock moves the place.
    private(set) var keepingTime = false
    /// The share of the usual pace the clock moves at: better a little behind than ahead.
    static let clockSpeed = 0.8
    /// Having followed well for `earnedAfter` seconds, it keeps scrolling by time for `coastFor` seconds after the last
    /// recognised word, even in silence or when what is heard isn't this text.
    static let earnedAfter = 30.0, coastFor = 60.0
    /// Extra seconds to wait at a part that may be left out before going on to the next that all do.
    static let skipOptionalAfter = 10.0
    /// How many further parts it may go on through by time alone, each after its full usual length.
    static let unheardParts = 2
    /// Recognised words correct the marker by speed (up to this share faster or slower) when they put it between
    /// `aheadBy` seconds ahead and `behindBy` seconds behind; further behind, it goes there.
    static let correction = 0.6, aheadBy = 6.0, behindBy = 2.0
    /// Testing: `-liveKeepTime NO` waits for words, as before 26 Dec.
    static let keepsTime = UserDefaults.standard.object(forKey: "liveKeepTime") == nil || UserDefaults.standard.bool(forKey: "liveKeepTime")
    @ObservationIgnored private var paces: [Double] = []
    /// Seconds to read each word of a silent prayer, 0 elsewhere: the clock otherwise skips these prayers, but if
    /// the place is put in one it reads on through it rather than stopping there.
    @ObservationIgnored private var reading: [Double] = []
    @ObservationIgnored private var lastMatched = 0
    @ObservationIgnored private var partShown: Int?
    /// The last tap: when, and in which part.
    @ObservationIgnored private var tapped: (t: Double, part: Int)?
    static let tapTrust = 120.0
    @ObservationIgnored private var partStart = 0.0
    /// The day each service's text is for (yyyy-MM-dd), so a parish follower builds the same text.
    @ObservationIgnored private var dates: [String: String] = [:]
    /// Recognised words that must agree with a new place before the view jumps there.
    static let confirmWords = 3
    static let leaveChantWords = 10
    /// Testing: `-liveOrder NO` ignores the order of parts and the time gone, as before.
    static let usesOrder = UserDefaults.standard.object(forKey: "liveOrder") == nil || UserDefaults.standard.bool(forKey: "liveOrder")

    var tracker: LiveTracker? { followed.flatMap { trackers[$0] } }

    /// The line and word shown (word: index in the line, nil while the line is only "probably" here).
    var place: (line: Int, word: Int)? {
        guard let tr = tracker, tr.count > 0, tr.shown != nil else { return nil }
        let j = min(max(0, Int(position.rounded(.down))), tr.count - 1)
        return (tr.lineOf[j], tr.wordOf[j])
    }

    private var now: Double { demoClock ?? listener.clock }

    private func noteForm() {
        guard let tr = tracker, tr.count > 0 else { return }
        let line = tr.lineOf[min(max(0, Int(position)), tr.count - 1)]
        if let f = tr.text.parts[tr.text.lines[line].part].form, f != form { form = f }
    }

    // MARK: when the Liturgy started

    /// When the Liturgy began, if someone said ("started at…", "started … minutes ago"). Kept for a few
    /// hours, so closing the app during the service doesn't lose it.
    private(set) var liturgyStart: Date? = {
        let t = UserDefaults.standard.double(forKey: "liturgyStart")
        let d = Date(timeIntervalSince1970: t)
        return t > 0 && (0...4 * 3600).contains(Date().timeIntervalSince(d)) ? d : nil
    }()

    /// Saying when the Liturgy started also says that it is the Liturgy (its litanies are easily taken
    /// for the Orthros's), so Auto follows only the Liturgy from then on.
    func setLiturgyStart(_ d: Date?) {
        liturgyStart = d
        UserDefaults.standard.set(d?.timeIntervalSince1970 ?? 0, forKey: "liturgyStart")
        if d != nil, !remote, phase == .searching || phase == .following, choice == "auto" { choose("liturgy") }
    }

    /// Which Liturgy today is, before listening starts (there are no timings for the Presanctified).
    func findTodaysLiturgy() {
        guard phase == .idle else { return }
        liturgyID = DayLibrary.shared.record(for: Self.debugNow ?? Date())?.service ?? "chrysostom"
    }

    var hasLiturgyTimes: Bool { liturgyID != "presanctified" && LiturgyClock.shared != nil }

    /// Where the Liturgy probably is, by the clock alone.
    func estimate(start: Date?, at now: Date) -> LiturgyClock.Estimate? {
        guard let start, hasLiturgyTimes else { return nil }
        return LiturgyClock.shared?.estimate(minutes: now.timeIntervalSince(start) / 60)
    }

    /// Someone picked one of the likely parts: "we're here".
    func goTo(likely part: String) {
        guard !remote, trackers[liturgyID] != nil else { return }
        if followed != liturgyID || !locked { choose("liturgy") }
        guard let text, let p = text.parts.first(where: { p in
            guard let dot = p.key.firstIndex(of: "."), p.key[..<dot] == liturgyID else { return false }
            return LiturgyClock.matches(String(p.key[p.key.index(after: dot)...]), part)
        }), let line = p.lines.first(where: { tracker?.first(ofLine: $0) != nil }) else { return }
        tap(line: line)
    }

    // MARK: start / stop

    /// The services the listener can be told it is hearing, in the order they're sung ("liturgy" is
    /// the day's Liturgy).
    static let choices = ["vespers", "orthros", "liturgy"]

    /// `choice`: "auto" (Lalia decides from what it hears), or "vespers", "orthros", "liturgy".
    func start(_ choice: String = "auto") async {
        guard phase == .idle else { return }
        phase = .starting
        error = nil
        await DayLibrary.shared.load()
        buildTrackers()
        let choice = choice == "auto" && liturgyStart != nil ? "liturgy" : choice
        if choice != "auto" { choose(choice) }
        listener.onWords = { [weak self] in self?.hear($0) }
        listener.linesToFit = { [weak self] in self?.linesToFit() }
        listener.onFits = { [weak self] in self?.fitted($0, at: $1, in: $2) }
        #if DEBUG
        let d = UserDefaults.standard
        if let spec = d.string(forKey: "liveDemo") {          // `-liveDemo chrysostom.great-litany`: no model
            startDemo(spec)
            return
        }
        if let name = d.string(forKey: "liveReplay") {        // `-liveReplay x.json` (tools/swift_replay.py)
            startReplay(name)
            return
        }
        if let f = d.string(forKey: "liveFile") {             // `-liveFile x.wav` from Documents/whisper/clips
            let url = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
                .appendingPathComponent("whisper/clips").appendingPathComponent(f)
            await listener.start(.file(url))
            afterStart()
            return
        }
        #endif
        listener.recordTo = capture.begin()
        await listener.start(.microphone)
        afterStart()
    }

    /// The chanter leads: follow `choice` (one service, never another), listening to keep up between taps;
    /// each tap ("we're here") is trusted over what is heard (see `confirmations`). If this phone leads a
    /// parish, everyone follows. Without a listening model or the microphone, taps alone move the place.
    func startManual(_ choice: String) async {
        guard phase == .idle else { return }
        let pick = choice == "auto" ? (Calendar.current.component(.hour, from: Date()) >= 14 ? "vespers" : "liturgy") : choice
        manual = true
        if LiveListener.hasModel {
            await start(pick)
            if phase != .idle {
                placeAtStartIfLost()
                return
            }
            error = nil              // no microphone: lead by taps alone
        }
        phase = .starting
        await DayLibrary.shared.load()
        buildTrackers()
        choose(pick)
        manual = true
        guard tracker != nil else { phase = .idle; manual = false; return }
        placeAtStartIfLost()
        phase = .following
        startTimer()
    }

    /// Show the start of the service until the chanter taps or the listener finds the place.
    private func placeAtStartIfLost() {
        guard let tr = tracker, tr.count > 0, tr.shown == nil else { return }
        tr.place(at: 0, t: now)
        position = 0
    }

    /// Whether the microphone is listening (the chanter's phone keeps up by ear between taps).
    var hearing: Bool { listener.state == .listening }

    /// Follow a parish leader's phone (no listening here).
    func join(_ code: String) async {
        guard phase == .idle else { return }
        phase = .starting
        error = nil
        await DayLibrary.shared.load()
        remote = true
        phase = .searching
        parish.follow(code: code) { [weak self] in self?.apply($0) }
        startTimer()
    }

    private func afterStart() {
        if case .failed(let msg) = listener.state {
            error = msg
            phase = .idle
            capture.finish()
            return
        }
        phase = locked ? .following : .searching
        startTimer()
    }

    func stop() {
        listener.stop()
        listener.recordTo = nil
        capture.finish()
        parish.stop()
        remote = false; manual = false; chant = nil; partShown = nil; tapped = nil
        demo?.cancel(); demo = nil; demoClock = nil
        timer?.invalidate(); timer = nil
        phase = .idle
        candidates = []; followed = nil; locked = false; text = nil; form = 0
        position = 0; unsure = 1; recent = []; history = []; recognised = []; tempo = [:]; hearsWords = false; lostAWhile = false; traced = -1
        hint = nil; heardTimes = []; scores = []; loudness = 0; scoreLog = [:]
        paces = []; reading = []; keepingTime = false; marker = Marker(); drift = nil; sounds = []; lastMatched = 0
        trackers = [:]
    }

    /// Follow this service only (tapping a candidate), or let the best one win again.
    func lock(_ id: String) {
        guard trackers[id] != nil else { return }
        if locked && followed == id { locked = false; return }
        locked = true
        if followed != id { follow(id) }
    }

    /// The listener's choice: "auto" lets the best service win; "vespers", "orthros" or "liturgy" fixes it.
    func choose(_ choice: String) {
        if choice == "auto" { locked = false; rank(); return }
        let id = choice == "liturgy" ? liturgyID : choice
        guard trackers[id] != nil else { return }
        locked = true
        if followed != id { follow(id) }
    }

    /// The current choice, as `choose` takes it.
    var choice: String {
        guard locked, let f = followed else { return "auto" }
        return f == liturgyID ? "liturgy" : f
    }

    // MARK: hearing

    private func buildTrackers() {
        let cal = Calendar.current, now = Self.debugNow ?? Date()
        let day = DayLibrary.shared.record(for: now)
        // A liturgical day begins at Vespers: this evening's Vespers is filed under tomorrow.
        let evening = cal.component(.hour, from: now) >= 12
        let eve = evening ? cal.date(byAdding: .day, value: 1, to: now).flatMap { DayLibrary.shared.record(for: $0) } : day
        let afternoon = cal.component(.hour, from: now) >= 14
        today = afternoon ? "vespers" : day?.service
        liturgyID = day?.service ?? "chrysostom"
        plausible = afternoon ? ["vespers", liturgyID] : ["orthros", liturgyID]
        if afternoon, eve?.service == "presanctified" { plausible.insert("presanctified") }
        if liturgyID == "basil" || liturgyID == "presanctified" { plausible.insert("vespers") }   // vesperal Liturgies
        trackers = [:]
        let fmt = DateFormatter()
        fmt.calendar = Calendar(identifier: .gregorian); fmt.dateFormat = "yyyy-MM-dd"
        dates = [:]
        for svc in Library.shared.services {
            let d = svc.id == "vespers" && evening ? cal.date(byAdding: .day, value: 1, to: now) ?? now : now
            dates[svc.id] = fmt.string(from: d)
            // The Presanctified begins as Vespers does: listen for it only on the days it is served.
            if svc.id == "presanctified" && day?.service != "presanctified" && eve?.service != "presanctified" { continue }
            let t = LiveText(service: svc, day: svc.id == "vespers" ? eve : day)
            if !t.lines.isEmpty { trackers[svc.id] = LiveTracker(t) }
        }
    }

    /// Whisper sometimes gets stuck and writes the same few words over and over («Ἀμήν. Ἀμήν. Ἀμήν…»). Said more
    /// than `maxRepeats` times running they are dropped, so they can't pull the place about. (Three is as often as
    /// the service repeats anything, «Κύριε, ἐλέησον» sung many times apart: the place loses nothing by waiting.)
    private func withoutLoops(_ words: [HeardWord]) -> [HeardWord] {
        words.filter { w in
            sounds.append(LiveTracker.sound(w.text))
            if sounds.count > 60 { sounds.removeFirst(sounds.count - 60) }
            let n = sounds.count
            return !(1...6).contains { period in
                let run = period * Self.maxRepeats             // this many words equal to the ones `period` earlier
                return n >= run + period && (0..<run).allSatisfy { sounds[n - 1 - $0] == sounds[n - 1 - $0 - period] }
            }
        }
    }
    static let maxRepeats = 3

    // MARK: fitting lines to the sound

    /// A line counts only if it fits this well, and this much better than any other place's.
    /// Looser rules (a lead of 3, 6 or 10) followed worse; see tools/MODEL_NOTES.md, "Fitting lines".
    static let fitLeast = 15.0, fitLead = 15.0
    /// After this long without a clear fit, look further afield.
    static let fitLostAfter = 40.0
    static let fitLines = 48

    /// The lines the voice may be on: those around the marker, every fifth word of them, and the beginnings of the next
    /// parts; when nothing has fitted for a while, a wider stretch.
    private func linesToFit() -> (service: String, lines: [LineFitter.Line])? {
        guard !remote, phase == .following, let id = followed, let tr = tracker, tr.count > 0, tr.shown != nil, paces.count == tr.count else { return nil }
        if starts.isEmpty {
            var from = 0
            for j in 0..<tr.count {
                if j == 0 || tr.lineOf[j] != tr.lineOf[j - 1] { from = j }
                if (j - from) % 5 == 0 { starts.append(j) }
            }
        }
        let here = tr.lineOf[min(max(0, Int(position)), tr.count - 1)], lost = now - fittedAt > Self.fitLostAfter
        var next: [ClosedRange<Int>] = [], p = tr.text.lines[here].part + 1
        while p < tr.text.parts.count, next.count < 4 {
            let a = tr.text.parts[p].lines.lowerBound
            if let j = tr.first(ofLine: a), paces[j] > 0 { next.append(a...(a + 1)) }
            p += 1
        }
        // Nearest first, no more than `fitLines` in all; when lost, the far ones take turns.
        func line(_ j: Int) -> Int { tr.lineOf[j] }
        let near = starts.filter { (here - 3...here + 9).contains(line($0)) }.sorted { abs(line($0) - here - 2) < abs(line($1) - here - 2) }
        let begins = starts.filter { j in !(here - 3...here + 9).contains(line(j)) && next.contains { $0.contains(line(j)) } }
        var picked = Array((near.prefix(Self.fitLines) + begins).prefix(Self.fitLines))
        if lost {
            fitTurn += 1
            let far = starts.filter { j in
                (here - 30...here + 45).contains(line(j)) && (j == 0 || line(j - 1) != line(j)) && !picked.contains(j)
            }.enumerated().filter { ($0.offset + fitTurn) % 2 == 0 }.map(\.element)
            picked += far.prefix(max(16, Self.fitLines - picked.count))
        }
        return (id, picked.map { j in
            LineFitter.Line(start: j, words: (j..<min(j + 20, tr.count)).map { tr.text.lines[tr.lineOf[$0]].words[tr.wordOf[$0]] })
        })
    }

    private func fitted(_ fits: [LineFitter.Fit], at t: Double, in service: String) {
        guard service == followed, let tr = tracker, let best = fits.max(by: { $0.score < $1.score }), best.score >= Self.fitLeast else { return }
        // The same words elsewhere (a refrain, a litany's response) are no rival: take the nearest of them.
        func words(_ j: Int) -> [String] { (max(0, j - 3)...j).map { LiveTracker.sound(tr.text.lines[tr.lineOf[$0]].words[tr.wordOf[$0]]) } }
        let said = words(best.end)
        let rival = fits.filter { abs(tr.lineOf[$0.end] - tr.lineOf[best.end]) > 2 && words($0.end) != said }.map(\.score).max() ?? 0
        #if DEBUG
        if UserDefaults.standard.bool(forKey: "liveLog") { print("[Fit] \(Int(t)) s, score \(Int(best.score)), rival \(Int(rival)): \(said.joined(separator: " "))") }
        #endif
        guard best.score - rival >= Self.fitLead else { return }
        let j = fits.filter { words($0.end) == said }.min { abs(Double($0.end) - position) < abs(Double($1.end) - position) }?.end ?? best.end
        let follows = tr.shown.map { (-5..<25).contains(j - $0.j) } ?? false
        tr.fitted(at: j, t: t - 1)
        marker.agreeing = (follows ? marker.agreeing : 0) + Self.confirmWords
        fittedAt = now; fittedTo = t - 1
        recognised = [(now, true)]
    }

    private func hear(_ all: [HeardWord]) {
        let words = withoutLoops(all)
        guard !words.isEmpty else { return }
        // Every service keeps listening, even when one is chosen, so going back to Auto is instant.
        for w in words {
            let before = tracker.map { ($0.matched, $0.shown?.j) }
            for (id, tr) in trackers {
                // (words that come late, from before the last clear fit, would only pull it back)
                if id == followed, w.end < fittedTo { continue }
                tr.hear(w.text, at: w.end)
                scoreLog[id, default: [0]].append(tr.score)
            }
            if let tr = tracker, let before, w.end >= fittedTo {
                let ok = tr.matched != before.0
                recognised.append((now, ok))
                if ok, let s = tr.shown {
                    marker.agreeing = before.1.map { abs(s.j - $0) < 12 } == true ? marker.agreeing + 1 : 1
                    history.append((s.t, s.j))
                }
            }
        }
        recognised.removeAll { $0.t < now - 30 }
        for id in scoreLog.keys where scoreLog[id]!.count > Self.rankWords * 2 {
            scoreLog[id]!.removeFirst(scoreLog[id]!.count - Self.rankWords - 1)
        }
        recent = Array((recent + words.map(\.text)).suffix(14))
        capture.heard(words)
        heardTimes += words.map { _ in now }
        scores.append((now, trackers.values.map(\.score).max() ?? 0))
        rank()
        #if DEBUG
        if UserDefaults.standard.bool(forKey: "liveLog"), let tr = tracker, let s = tr.shown {
            print("[Live] \(words.map(\.text).joined(separator: " ")) → \(tr.text.parts[tr.text.lines[tr.lineOf[s.j]].part].key) j=\(s.j) t=\(s.t) score=\(String(format: "%.1f", s.score)) pos=\(String(format: "%.1f", position)) now=\(String(format: "%.1f", now))")
        }
        #endif
        updateTempo()
    }

    /// Compare how long the lines just heard took with their usual time, separately for priest, deacon, choir…
    /// (from the last ten minutes, and starting from the usual pace until there's a minute or so to go by).
    private func updateTempo() {
        guard let tr = tracker, paces.count == tr.count else { return }
        func role(_ j: Int) -> Role { tr.text.lines[tr.lineOf[j]].role }
        history.removeAll { $0.t < now - 600 }
        var usual: [Role: Double] = [:], took: [Role: Double] = [:]
        for (a, b) in zip(history, history.dropFirst()) {
            guard (1..<12).contains(b.j - a.j), b.t > a.t, b.t - a.t < 15, role(a.j) == role(b.j) else { continue }
            usual[role(a.j), default: 0] += paces[a.j..<b.j].reduce(0, +)
            took[role(a.j), default: 0] += b.t - a.t
        }
        tempo = usual.reduce(into: [:]) { $0[$1.key] = min(1.6, max(0.6, ($1.value + 60) / (took[$1.key]! + 60))) }
    }

    private func tempo(at j: Int, _ tr: LiveTracker) -> Double { tempo[tr.text.lines[tr.lineOf[j]].role] ?? 1 }

    /// How much a service's score has grown over the last `rankWords` heard words: which service is being
    /// sung *now*. (Each tracker's own score only ever grows, so ranking by it, a service that led early,
    /// e.g. Orthros sharing the Liturgy's litanies, would stay ahead all morning.)
    private func recent(_ id: String) -> Double {
        guard let log = scoreLog[id], let last = log.last else { return 0 }
        return last - log[max(0, log.count - 1 - Self.rankWords)]
    }

    private func rank() {
        let order = Library.shared.services.map(\.id)
        let scored = trackers.filter { plausible.contains($0.key) || $0.key == followed }
            .map { id, tr in (id, recent(id) + (id == today ? Self.todayBonus : 0), tr) }
            .sorted { $0.1 != $1.1 ? $0.1 > $1.1 : (order.firstIndex(of: $0.0) ?? 0) < (order.firstIndex(of: $1.0) ?? 0) }
        let top = max(scored.first?.1 ?? 0, 0.001)
        candidates = scored.prefix(3).filter { $0.1 > 0.5 }.map { id, s, tr in
            let part = tr.shown.flatMap { tr.text.part(of: tr.lineOf[$0.j]) }
            return Candidate(id: id, name: tr.text.service.en, part: part?.en ?? "", strength: min(1, s / top), score: s)
        }
        guard !locked, let best = scored.first else { return }
        if let f = followed {
            let mine = scored.first { $0.0 == f }?.1 ?? 0
            if best.0 != f && best.1 - mine >= Self.switchMargin { follow(best.0) }
        } else if best.1 >= Self.followAt {
            follow(best.0)
        }
    }

    private func follow(_ id: String) {
        guard let tr = trackers[id] else { return }
        followed = id; form = 0; starts = []; fittedAt = now; fittedTo = 0
        text = tr.text
        history = []
        recognised = []; tempo = [:]
        paces = LiveTiming.shared.paces(tr)
        reading = LiveTiming.shared.reading(tr)
        marker = Marker(); drift = nil; lastMatched = tr.matched
        position = Double(tr.shown?.j ?? 0)
        jumps += 1
        phase = .following
    }

    // MARK: the smooth place

    private func startTimer() {
        timer?.invalidate()
        timer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { _ in
            MainActor.assumeIsolated { self.tick() }
        }
    }

    /// Lalia hears something that isn't this text, or nothing at all: the clock waits. Judged by whether the
    /// words are recognised, not by how many there are, and by real silence, not a faint microphone.
    private func elsewhere(_ lag: Double) -> Bool {
        guard lag > 20 else { return false }
        // Only the last half minute counts: in quiet chant no new words come, and the old ones must not stop the clock for good.
        let lately = recognised.filter { $0.t > now - 30 }
        if lately.count >= 12, Double(lately.filter(\.ok).count) < 0.25 * Double(lately.count) { return true }
        return demoClock == nil && loudness < 0.004 && heardTimes.isEmpty && listener.tentative.isEmpty
    }

    /// Usual seconds from the start of its part to word `j`.
    private func secondsInto(_ j: Int, _ tr: LiveTracker) -> Double {
        guard paces.count == tr.count else { return 0 }
        let p = tr.text.lines[tr.lineOf[j]].part
        var k = j - 1, sum = 0.0
        while k >= 0, tr.text.lines[tr.lineOf[k]].part == p { sum += paces[k]; k -= 1 }
        return sum
    }

    /// Tell the view when the marker should reach the next line, so that it scrolls there steadily; again only when
    /// that has changed by enough to see. Nothing while the marker waits, or at the end of a part.
    private func updateDrift(_ tr: LiveTracker, running: Bool) {
        let j = min(max(0, Int(position)), tr.count - 1), line = tr.lineOf[j]
        var k = j, left = -marker.saved
        while k < tr.count, tr.lineOf[k] == line { left += paces.indices.contains(k) ? paces[k] + reading[k] : 0; k += 1 }
        if paces.indices.contains(j), paces[j] > 0 {       // (from a silent prayer, the next line may be silent too)
            while k < tr.count, paces[k] == 0 { k += 1 }
        }
        guard running, k < tr.count, tr.text.lines[tr.lineOf[k]].part == tr.text.lines[line].part else {
            if drift != nil { drift = nil }
            return
        }
        left = max(0.3, left - marker.behind) / (Self.clockSpeed * tempo(at: j, tr))
        if let d = drift, d.from == line, d.to == tr.lineOf[k] {
            let was = d.at + d.seconds - now
            if abs(was - left) < max(1.5, 0.25 * left) { return }
        }
        drift = Drift(from: line, to: tr.lineOf[k], seconds: left, at: now)
    }

    /// The place `seconds` of the usual pace on from word `from` (what isn't used up stays in `seconds`). The clock
    /// runs all the time and recognised words steer it, so the text keeps scrolling between them.
    /// - It goes on into the next part, once this one has had a little more than its time, and into the one
    ///   after without hearing anything only once that has had its full time (`crossed`, `unheardParts`). Parts that may be left out are waited at, then passed over.
    /// - Silent prayers are passed over; if the place was put in one, it reads on through it.
    /// Tested on nine tagged services and the two held-out ones: see tools/MODEL_NOTES.md, "Following along".
    private func advance(_ tr: LiveTracker, _ from: Int, _ seconds: inout Double, _ crossed: inout Bool) -> Int {
        guard paces.count == tr.count else { return from }
        func part(_ j: Int) -> Int { tr.text.lines[tr.lineOf[j]].part }
        let singing = tr.text.parts[part(from)].form ?? form
        func isOther(_ p: Int) -> Bool { tr.text.parts[p].form.map { $0 != singing } ?? false }
        var j = from
        while j + 1 < tr.count, seconds >= paces[j] + reading[j] {
            var next = j + 1
            if paces[j] > 0 || part(next) != part(j) {
                while next < tr.count, paces[next] == 0 || isOther(part(next)) { next += 1 }
            }
            guard next < tr.count else { break }
            var used = paces[j] + reading[j]
            if part(next) != part(j) {
                let wait = paces[j] > 0 ? min(30, paces[j] * 1.3 + 5) : 5
                guard !crossed, seconds >= wait else { break }
                if tr.text.canSkip(part(next), form: singing) {
                    // Not every parish does this part: after a little longer, go on to the next that all do.
                    guard paces[j] > 0, seconds >= wait + Self.skipOptionalAfter else { break }
                    while next < tr.count, paces[next] == 0 || tr.text.canSkip(part(next), form: singing) { next += 1 }
                    guard next < tr.count else { break }
                    used = seconds
                }
                crossed = true
            }
            seconds -= used
            j = next
        }
        return j
    }

    /// The place shown is in one of the slow chants. (Named, not judged by pace: the Cherubic Hymn's part also
    /// has the priest's commemorations, so its average pace looks like speech.)
    private var inLongChant: Bool {
        guard let p = place, let key = text?.part(of: p.line)?.key.split(separator: ".").last else { return false }
        return key == "cherubic-hymn" || key == "trisagion" || key.hasPrefix("koinonikon")
    }

    private func updateHint() {
        let t = now
        heardTimes.removeAll { $0 < t - 15 }
        scores.removeAll { $0.t < t - 12 }
        if hearsWords == heardTimes.isEmpty { hearsWords = !heardTimes.isEmpty }
        loudness += (Double(listener.level) - loudness) * 0.05
        let waiting = phase == .searching || unsure > 0.5
        // still finding its place: the best service's evidence is growing
        let gaining = (scores.last?.best ?? 0) - (scores.first?.best ?? 0) > 1.5
        guard waiting, !(phase == .searching && gaining), t > 6 else { hint = nil; return }
        let perSecond = Double(heardTimes.count) / min(15, t)
        let new: Hint = demoClock == nil && loudness < 0.004 && heardTimes.isEmpty ? .quiet : perSecond < 0.6 ? (inLongChant ? .chant : .unclear) : .speech
        if hint != new { hint = new }
    }

    private func tick() {
        if remote { return }        // a parish follower's place comes from the leader (apply)
        updateHint()
        defer { report(); trace() }
        guard let tr = tracker, let s = tr.shown else {
            unsure = min(1, unsure + 0.05)
            return
        }
        let lag = max(0, now - s.t)
        if lostAWhile != (lag >= 20) { lostAWhile = lag >= 20 }
        let shownJ = min(max(0, Int(position)), tr.count - 1)
        func part(_ j: Int) -> Int { tr.text.lines[tr.lineOf[j]].part }
        let dt = min(1, max(0, now - (marker.lastTick ?? now)))
        marker.lastTick = now
        if marker.part == part(shownJ) {
            marker.age += dt
        } else {
            marker.part = part(shownJ)
            marker.age = secondsInto(shownJ, tr)
        }
        let clock = Self.keepsTime && (hearing || demoClock != nil)
        let pace = Self.clockSpeed * tempo(at: shownJ, tr)
        var moved = false
        func go(to j: Int, crossed: Bool, saved: Double) {
            if abs(j - shownJ) > 15 || part(j) != part(shownJ) { jumps += 1 }
            position = Double(j)
            marker.saved = saved; marker.behind = 0; marker.crossed = crossed
            moved = true
        }
        if tr.matched != lastMatched || marker.placedAt == nil {
            lastMatched = tr.matched
            marker.unheard = 0
            let from = shownJ, heardAt = now - lag
            defer {
                if marker.goodSince == nil || heardAt - marker.goodUntil > 15 || abs(Int(position) - from) > 25 { marker.goodSince = heardAt }
                marker.goodUntil = heardAt
            }
            // Words reach us seconds after they were sung: go by where the service has got to since.
            var free = clock ? min(lag, 20) * pace : 0, over = false
            let there = advance(tr, s.j, &free, &over)
            if marker.placedAt == nil {
                go(to: there, crossed: over, saved: free)
                marker.placedAt = now
            } else if part(there) == part(shownJ) {
                marker.crossed = false
                let gap = secondsInto(there, tr) + free - secondsInto(shownJ, tr) - marker.saved
                if clock, paces.count == tr.count, paces[there] == 0 || paces[shownJ] == 0 {
                    // Silent prayers take no usual time, so there is no gap to work off: go by words.
                    if there != shownJ, (1...15).contains(there - shownJ) || marker.agreeing >= Self.confirmWords {
                        go(to: there, crossed: false, saved: free)
                    }
                } else if clock, (-Self.aheadBy...Self.behindBy).contains(gap) {
                    marker.behind = gap
                } else if (1...15).contains(there - shownJ) || (!clock && there == shownJ) || marker.agreeing >= Self.confirmWords {
                    go(to: there, crossed: false, saved: free)
                }
            } else if marker.agreeing >= confirmations(from: part(shownJ), to: part(there), in: tr.text) {
                go(to: there, crossed: over, saved: free)
            }
        }
        if keepingTime != (clock && lag > 4) { keepingTime = clock && lag > 4 }
        let earned = lag <= Self.coastFor && marker.goodSince.map { marker.goodUntil - $0 >= Self.earnedAfter } ?? false
        let running = clock && (earned || !elsewhere(lag))
        if running, !moved {
            // Quiet chant can last for several parts without one word getting through (the Entrance, then the
            // Trisagion): once a part has had all its usual time, go on again.
            if marker.crossed, lag > 60, marker.unheard < Self.unheardParts, marker.age >= usualLength(part(shownJ)) {
                marker.crossed = false; marker.unheard += 1
            }
            let extra = pace * dt * max(-Self.correction, min(Self.correction, marker.behind / 4))
            var saved = min(45, marker.saved + pace * dt + extra), crossed = marker.crossed
            let j = advance(tr, shownJ, &saved, &crossed)
            marker.behind -= extra; marker.saved = saved; marker.crossed = crossed
            if j != shownJ { position = Double(j) }
        }
        updateDrift(tr, running: running)
        let target = lag < 6 ? 0.0 : min(1, 0.4 + (lag - 6) / 15)
        unsure += (target - unsure) * 0.15
        updateChant(tr)
    }

    /// Testing: `-liveDate "2024-02-04 10:00"` listens as if it were then (which day's texts, Vespers or not).
    static let debugNow: Date? = UserDefaults.standard.string(forKey: "liveDate").flatMap {
        let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd HH:mm"; return f.date(from: $0)
    }

    /// The slow chants, whose garbled words are easily taken for a later part.
    private static func slow(_ key: String) -> Bool {
        let k = key.split(separator: ".").last ?? ""
        return k == "cherubic-hymn" || k == "trisagion" || k == "communion" || k.hasPrefix("koinonikon")
    }

    /// Words that must agree before the view moves from part `a` to part `b`: the order of the service and how
    /// long this part usually lasts. Tested in tools/MODEL_NOTES.md, "Part order and elapsed time".
    /// - Most moves are to the next part: once this one has had 80% of its usual time, one word will do.
    /// - Leaving a slow chant before half its usual time takes ten (not in the first minute, when the place
    ///   itself may be wrong).
    private func usualLength(_ part: Int) -> Double {
        guard let tr = tracker, paces.count == tr.count else { return 0 }
        return tr.lineOf.indices.reduce(0) { tr.text.lines[tr.lineOf[$1]].part == part ? $0 + paces[$1] : $0 }
    }

    private func confirmations(from a: Int, to b: Int, in text: LiveText) -> Int {
        var need = Self.confirmWords
        if b > a, marker.part == a, Self.usesOrder {
            let usual = usualLength(a)
            let passed = ((a + 1)..<b).filter { !text.canSkip($0, form: form) }.count + (text.canSkip(b, form: form) ? 1 : 0)
            if passed <= 1, marker.age >= 0.8 * usual { need = 1 }
            if Self.slow(text.parts[a].key), marker.age < 0.5 * usual, now - (marker.placedAt ?? now) > 60 { need = Self.leaveChantWords }
        }
        // A tap is the surest place there is: for two minutes after one, don't go back before the tapped
        // part, and leave its neighbourhood only on twice the evidence. (Stricter rules during long chant
        // were tried on 12-01 and made no difference in tools/swift_replay.py, so there are none.)
        if let tp = tapped, now - tp.t < Self.tapTrust {
            if b < tp.part { return .max }
            if (tp.part..<b).filter({ text.parts[$0].form.map { $0 == form } ?? true }).count > 3 { return max(need, Self.confirmWords * 2) }
        }
        return need
    }

    // MARK: long chant, by time

    /// When the part shown began, and (while a chant gives few words) how far through it Lalia thinks it is.
    private func updateChant(_ tr: LiveTracker) {
        let j = min(max(0, Int(position)), tr.count - 1)
        let p = tr.text.lines[tr.lineOf[j]].part
        let expected = LiveTiming.shared.expected(p, in: tr.text)
        if p != partShown {
            // Joined part-way through (walking in): count the words already passed as time already gone.
            partShown = p
            let words = tr.lineOf.indices.filter { tr.text.lines[tr.lineOf[$0]].part == p }
            let into = words.first.map { Double(j - $0) / Double(max(1, words.count)) } ?? 0
            partStart = now - into * expected
        }
        guard hint == .chant, unsure > 0.5 else {
            if chant != nil { chant = nil }
            return
        }
        let parts = tr.text.parts
        var c = ChantProgress(part: p, elapsed: (now - partStart).rounded(), expected: expected.rounded(), next: nil)
        if c.overdue, p + 1 < parts.count { c.next = parts[p + 1].en }
        if c != chant { chant = c }
    }

    // MARK: corrections, recording, parish

    /// Someone tapped a line: "we're here". The tracker carries on from it.
    func tap(line: Int) {
        guard !remote, let tr = tracker, let j = tr.first(ofLine: line) else { return }
        tapped = (now, tr.text.lines[line].part)
        tr.place(at: j, t: now)
        let jump = abs(Double(j) - position) > 15
        position = Double(j)
        recognised = []
        marker = Marker(); marker.placedAt = now
        if jump { jumps += 1 }
        partShown = nil
        unsure = 0
        capture.tapped(t: now, line: tr.text.lines[line].key)
        rank()
    }

    /// Debug builds: what Live did each second of the last session, in Documents/whisper/trace.jsonl (on this
    /// device only), to see on the Mac why it moved or didn't.
    private func trace() {
        #if DEBUG
        guard listener.state == .listening, now >= traced + 1 else { return }
        if traced < 0 { try? FileManager.default.removeItem(at: Self.traceURL) }
        traced = now
        let s = tracker?.shown
        let row: [String: Any] = ["t": (now * 10).rounded() / 10, "p": place.map { text?.lines[$0.line].key ?? "" } ?? "", "j": Int(position),
                                  "tj": s?.j ?? -1, "lag": s.map { ((now - $0.t) * 10).rounded() / 10 } ?? -1, "m": tracker?.matched ?? 0,
                                  "clock": keepingTime, "hint": hint?.rawValue ?? "", "loud": (loudness * 1000).rounded() / 1000,
                                  "rate": (Double(heardTimes.count) / 1.5).rounded() / 10, "words": recent.suffix(6).joined(separator: " "),
                                  "tent": listener.tentative.split(separator: " ").count]
        guard let d = try? JSONSerialization.data(withJSONObject: row, options: [.sortedKeys, .withoutEscapingSlashes]) else { return }
        if let h = try? FileHandle(forWritingTo: Self.traceURL) {
            h.seekToEndOfFile(); h.write(d + Data("\n".utf8)); try? h.close()
        } else { try? (d + Data("\n".utf8)).write(to: Self.traceURL) }
        #endif
    }
    @ObservationIgnored private var traced = -1.0
    private static let traceURL = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("whisper/trace.jsonl")

    /// Each tick: the place to the training recording and, if leading a parish, to its followers.
    private func report() {
        guard let f = followed, let text, let p = place else { return }
        let sure = unsure < 0.5
        capture.place(t: listener.clock, service: f, date: dates[f], text: text, line: p.line, sure: sure,
                      hint: hint?.rawValue)
        if parish.mode == .leading {
            parish.publish(ParishSnapshot(service: f, date: dates[f], line: text.lines[p.line].key, word: p.word,
                                          unsure: (unsure * 20).rounded() / 20, hint: hint?.rawValue, chant: chant))
        }
    }

    /// A parish leader's place.
    private func apply(_ s: ParishSnapshot) {
        if followed != s.service || dates[s.service] != s.date {
            guard let svc = Library.shared.services.first(where: { $0.id == s.service }) else { return }
            let fmt = DateFormatter()
            fmt.calendar = Calendar(identifier: .gregorian); fmt.dateFormat = "yyyy-MM-dd"
            let day = s.date.flatMap { fmt.date(from: $0) }.flatMap { DayLibrary.shared.record(for: $0) }
            let t = LiveText(service: svc, day: day)
            guard !t.lines.isEmpty else { return }
            trackers = [s.service: LiveTracker(t)]
            dates = [s.service: s.date ?? ""]
            followed = s.service; form = 0
            text = t
            jumps += 1
        }
        guard let tr = tracker, let line = tr.text.lineByKey[s.line], let first = tr.first(ofLine: line) else { return }
        var j = first
        while j + 1 < tr.count, tr.lineOf[j + 1] == line, tr.wordOf[j] < s.word { j += 1 }
        let a = tr.shown.map { tr.text.lines[tr.lineOf[$0.j]].part }
        tr.place(at: j, t: 0)
        if a != tr.text.lines[line].part || abs(Double(j) - position) > 15 { jumps += 1 }
        position = Double(j)
        unsure = s.unsure
        hint = s.hint.flatMap(Hint.init(rawValue:))
        chant = s.chant.map { var c = $0; c.part = tr.text.lines[line].part; return c }
        phase = .following
    }

    // MARK: demo (simulator, no model)

    #if DEBUG
    /// Feeds the text itself as "heard" at a speaking pace, with some words misheard.
    /// `-liveDemo chrysostom.great-litany`: from that section on; `chrysostom.great-litany,creed`:     /// 120 words of
    /// each section in turn, a quarter of an hour apart (to see jumps).
    private func startDemo(_ spec: String) {
        if spec == "silence" {          // nothing heard: the screen while Lalia is still looking
            phase = locked ? .following : .searching
            demoClock = 0
            startTimer()
            if let part = UserDefaults.standard.string(forKey: "likelyTap") { goTo(likely: part) }   // `-likelyTap creed`
            return
        }
        let p = spec.split(separator: ".", maxSplits: 1).map(String.init)
        guard let tr = trackers[p[0]] else { phase = .idle; return }
        let sections = p.count > 1 ? p[1].split(separator: ",").map(String.init) : []
        let lines = tr.text.lines
        func start(_ sec: String) -> Int {
            (tr.text.parts.firstIndex { $0.key == "\(p[0]).\(sec)" }).map { tr.text.parts[$0].lines.lowerBound } ?? 0
        }
        var runs: [(Int, Int)] = sections.count > 1 ? sections.map { (start($0), 120) } : [(sections.first.map(start) ?? 0, .max)]
        if runs.isEmpty { runs = [(0, .max)] }
        phase = locked ? .following : .searching
        demoClock = 0
        startTimer()
        demo = Task { @MainActor in
            var t = 0.0
            for (from, n) in runs {
                let words = lines[from...].lazy.flatMap(\.words).prefix(n)
                for w in words {
                    if Task.isCancelled { return }
                    try? await Task.sleep(for: .milliseconds(420))
                    t += 0.42
                    demoClock = t + 2
                    let heard = Int.random(in: 0..<10) == 0 ? String(w.reversed()) : w
                    hear([HeardWord(text: heard, start: t - 0.4, end: t)])
                }
                // 25 s with no words (as in a long chant), then a quarter of an hour passes
                for _ in 0..<50 {
                    if Task.isCancelled { return }
                    try? await Task.sleep(for: .milliseconds(500))
                    t += 0.5
                    demoClock = t + 2
                }
                t += 900
            }
        }
    }

    /// Replays a recording's heard words (Whisper's, with times) through this session as fast as it can,
    /// 0.1 s of service time per step, each word reaching the tracker 2 s after it ends (as live), and
    /// writes what was shown each second to Documents/<name>.log.jsonl. tools/swift_replay.py makes the
    /// input and scores the log against the recording's tags.
    private func startReplay(_ name: String) {
        struct W: Decodable { let w: String; let e: Double }
        struct R: Decodable { let from: Double; let end: Double; let words: [W] }
        let docs = FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
        guard let data = try? Data(contentsOf: docs.appendingPathComponent(name)),
              let r = try? JSONDecoder().decode(R.self, from: data) else { print("[Replay] can't read \(name)"); phase = .idle; return }
        phase = locked ? .following : .searching
        demoClock = r.from
        let settings = "rankWords=\(Self.rankWords)"
        print("[Replay] \(settings)")
        demo = Task { @MainActor in
            let burst = UserDefaults.standard.double(forKey: "liveBurst")    // `-liveBurst 5`: words in bursts, as on a phone
            var k = 0, t = r.from, nextLog = r.from, steps = 0
            var log = ""
            let started = Date()
            while t < r.end, !Task.isCancelled {
                demoClock = t
                var batch: [HeardWord] = []
                while k < r.words.count, (burst > 0 ? (r.words[k].e / burst).rounded(.up) * burst + 1 : r.words[k].e + 2) <= t {
                    batch.append(HeardWord(text: r.words[k].w, start: r.words[k].e - 0.3, end: r.words[k].e)); k += 1
                }
                if !batch.isEmpty { hear(batch) }
                tick()
                if t >= nextLog {
                    nextLog += 1
                    let key = place.flatMap { p in text?.part(of: p.line)?.key }
                    let row: [String: Any] = ["t": Int(t), "svc": followed ?? NSNull(), "key": key ?? NSNull(),
                                              "j": Int(position), "l": place.map { text?.lines[$0.line].key ?? "" } ?? "", "n": tracker?.count ?? 0, "k": keepingTime ? 1 : 0,
                                              "u": (unsure * 100).rounded() / 100, "h": hint?.rawValue ?? NSNull(),
                                              "c": chant == nil ? 0 : 1]
                    if let j = try? JSONSerialization.data(withJSONObject: row) { log += String(decoding: j, as: UTF8.self) + "\n" }
                }
                t += 0.1; steps += 1
                if steps % 200 == 0 { await Task.yield() }
            }
            try? settings.write(to: docs.appendingPathComponent(name + ".settings.txt"), atomically: true, encoding: .utf8)
            try? log.write(to: docs.appendingPathComponent(name + ".log.jsonl"), atomically: true, encoding: .utf8)
            print("[Replay] done \(name) in \(Int(Date().timeIntervalSince(started))) s")
        }
    }
    #else
    private func startDemo(_ spec: String) {}
    private func startReplay(_ name: String) {}
    #endif
}

private extension Int {
    func nonZeroOr(_ d: Int) -> Int { self == 0 ? d : self }
}
