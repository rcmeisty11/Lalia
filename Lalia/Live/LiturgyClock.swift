import Foundation

/// "The Liturgy started at…": which parts are likely so many minutes in (Data/live/timeline.json, made and
/// tested by tools/live_timeline.py; the sums here are the same as its `chances` and `span`).
///
/// Services differ a lot (the Cherubic Hymn began 23 to 60 minutes in), so the answer is a range of parts.
/// On services it hadn't seen, the range held the right part 89% of the time; its likeliest part alone
/// was right only 30%. So show the range first, and never move the place by it without a tap.
struct LiturgyClock: Decodable {
    let parts: [String]             // sections of the Liturgy, in order
    let shifts: [Double]
    let speeds: [Double]
    let range: Double
    let services: [[Double?]]       // the minute each part began, one row per tagged service

    struct Estimate: Equatable {
        let minutes: Int
        let best: Int               // index into `parts`
        let span: ClosedRange<Int>
        let chances: [Double]
    }

    /// Past this the Liturgy is usually over (the longest tagged one ran a little over two hours).
    static let longest = 150

    static let shared: LiturgyClock? = Bundle.main.url(forResource: "Data/live/timeline", withExtension: "json")
        .flatMap { try? Data(contentsOf: $0) }
        .flatMap { try? JSONDecoder().decode(LiturgyClock.self, from: $0) }

    func estimate(minutes: Double) -> Estimate? {
        guard minutes >= 0, minutes <= Double(Self.longest), !services.isEmpty, !parts.isEmpty else { return nil }
        var c = Array(repeating: 0.0, count: parts.count)
        for row in services {
            for d in shifts {
                for s in speeds {
                    let m = max(0, minutes * s + d)
                    var k = 0
                    for (i, t) in row.enumerated() { if let t, t <= m { k = i } }
                    c[k] += 1
                }
            }
        }
        let n = c.reduce(0, +)
        c = c.map { $0 / n }
        let best = c.indices.max { c[$0] < c[$1] || (c[$0] == c[$1] && $0 > $1) } ?? 0
        let tail = (1 - range) / 2
        var lo = 0, hi = c.count - 1
        var total = c[0]
        while total <= tail { lo += 1; total += c[lo] }
        total = c[hi]
        while total <= tail { hi -= 1; total += c[hi] }
        return Estimate(minutes: Int(minutes), best: best, span: min(lo, best)...max(hi, best), chances: c)
    }

    /// Forms of a part that count as one in the table (tools/live_timeline.py SAME).
    static func matches(_ section: String, _ part: String) -> Bool {
        switch part {
        case "antiphons": ["antiphons", "typika-1", "typika-2", "beatitudes"].contains(section)
        case "koinonikon": section.hasPrefix("koinonikon")
        default: section == part
        }
    }

    /// The start meant by a time of day picked at `now`: today, or late yesterday (a midnight Liturgy).
    /// nil: later than now.
    static func start(picked: Date, now: Date) -> Date? {
        let cal = Calendar.current
        let c = cal.dateComponents([.hour, .minute], from: picked)
        guard let t = cal.date(bySettingHour: c.hour ?? 0, minute: c.minute ?? 0, second: 0, of: now) else { return nil }
        if t <= now { return t }
        guard let y = cal.date(byAdding: .day, value: -1, to: t), now.timeIntervalSince(y) < 5 * 3600 else { return nil }
        return y
    }
}
