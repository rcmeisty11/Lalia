import Foundation

// "What is sung today": a service map (fixed parts and slots), the texts a slot can hold, and for
// each date which text fills each slot, where it comes from and why. Built by tools/texts/build_days.py
// into Resources/Data/days/. The same format will carry Orthros and Vespers.

/// One place in a service: a whole fixed section, a fixed section with slots inside it, or a slot.
struct MapPart: Codable, Hashable {
    var section: String? = nil
    var slot: String? = nil
    var items: [MapItem]? = nil
}

/// Inside a section: a run of its fixed blocks [from, to), or a slot.
struct MapItem: Codable, Hashable {
    var blocks: [Int]? = nil
    var slot: String? = nil
}

struct ServiceMap: Codable { let service: String; let parts: [MapPart] }

struct SlotInfo: Codable { let gr: String; let en: String; let about: String }

struct ServiceMaps: Codable {
    let slots: [String: SlotInfo]
    let services: [String: ServiceMap]
}

/// A text a slot can hold: either its own blocks (a hymn, a reading) or sections of liturgy.json.
struct TextOption: Codable {
    let gr: String?
    let en: String?
    let src: String?        // "Menaion · 21 November", "Octoechos · Tone 8 · Sunday", "Lectionary · …"
    let ref: String?        // the AGES ID, e.g. me.m11.d21~meVE.Apolytikion1.text
    let mode: String?       // "Ἦχος δʹ"
    let cite: String?       // "Luke 12:16 – 21"
    let sections: [String]?
    let blocks: [LiturgyBlock]?
}

struct SlotChoice: Codable, Hashable { let pick: [String]; let why: String }

struct SlotFill: Codable {
    let pick: [String]
    let why: String
    let sure: String        // certain / likely / possible
    let alts: [SlotChoice]?

    var choices: [SlotChoice] { [SlotChoice(pick: pick, why: why)] + (alts ?? []) }
}

struct DayRecord: Codable {
    let wd: String
    let day: String?        // the commemoration of the Menaion
    let week: String?       // e.g. «Κυριακῇ Ἐνάτῃ τοῦ Λουκᾶ»
    let tone: Int?
    let eothinon: Int?
    let feast: String?
    let service: String?
    let note: String?
    let fills: [String: SlotFill]?
    /// Vespers sung the evening before this day (a liturgical day begins at Vespers), and this
    /// morning's Orthros (tools/texts/hours.py).
    let vespers: [String: SlotFill]?
    let orthros: [String: SlotFill]?

    /// The day's texts for a service: "vespers", "orthros", or the Liturgy.
    func fills(for service: String) -> [String: SlotFill]? {
        switch service {
        case "vespers": vespers
        case "orthros": orthros
        default: service == self.service ? fills : nil
        }
    }

    /// The services this day has a page for, in the order they are sung.
    var services: [String] {
        ["vespers", "orthros"] + (service.map { [$0] } ?? [])
    }
}

extension TextOption {
    /// Text the service always has (shown as "usual form"), as opposed to the day's own.
    var isFixed: Bool { (src ?? "").localizedCaseInsensitiveContains("fixed") }
}

@MainActor
final class DayLibrary {
    static let shared = DayLibrary()
    private(set) var maps: ServiceMaps?
    private(set) var texts: [String: TextOption] = [:]
    private var years: [Int: [String: DayRecord]] = [:]

    var isLoaded: Bool { maps != nil }

    /// The maps and texts are a few MB; decode them off the main thread the first time.
    func load() async {
        guard maps == nil else { return }
        let (m, t) = await Task.detached(priority: .userInitiated) {
            (Self.decode(ServiceMaps.self, "days/maps"), Self.decode([String: TextOption].self, "days/texts"))
        }.value
        maps = m
        texts = t ?? [:]
    }

    func record(for date: Date) -> DayRecord? {
        let c = Calendar(identifier: .gregorian).dateComponents([.year, .month, .day], from: date)
        guard let y = c.year, let m = c.month, let d = c.day else { return nil }
        if years[y] == nil { years[y] = Self.decode([String: DayRecord].self, "days/\(y)") ?? [:] }
        return years[y]?[String(format: "%04d-%02d-%02d", y, m, d)]
    }

    /// The years the app has data for, so the date picker stays inside them.
    var range: ClosedRange<Date> {
        let cal = Calendar(identifier: .gregorian)
        let ys = (2020...2100).filter { Bundle.main.url(forResource: "Data/days/\($0)", withExtension: "json") != nil }
        let lo = cal.date(from: DateComponents(year: ys.first ?? 2026, month: 1, day: 1)) ?? .now
        let hi = cal.date(from: DateComponents(year: ys.last ?? 2027, month: 12, day: 31)) ?? .now
        return lo...hi
    }

    nonisolated private static func decode<T: Decodable>(_ type: T.Type, _ name: String) -> T? {
        guard let url = Bundle.main.url(forResource: "Data/\(name)", withExtension: "json"),
              let data = try? Data(contentsOf: url) else { return nil }
        return try? JSONDecoder().decode(T.self, from: data)
    }
}
