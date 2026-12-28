import Foundation
import Observation

/// Parish mode: one phone leads (it listens, and whoever holds it taps to correct it), and everyone who
/// joins with the parish's code follows its place. Followers need no listening model, no microphone, and
/// send nothing; only the leader's place goes through the server (tools/parish-relay).
///
/// A parish has a lasting code (e.g. `K7QM4P`) and a leader key. Followers type the code once; the leader
/// enters the code and the key in Settings › Parish.
struct ParishSnapshot: Codable, Equatable {
    var v = 1
    var service: String             // Service.id
    var date: String?               // the day's record used for the text (yyyy-MM-dd)
    var line: String                // LiveLine.key
    var word: Int
    var unsure: Double
    var hint: String?               // LiveSession.Hint
    var chant: ChantProgress?
}

@MainActor
@Observable
final class ParishLink {
    enum Mode: Equatable { case off, leading, following }
    enum Status: Equatable { case idle, connecting, connected, failed(String) }

    static let codeKey = "parishCode"           // the parish followed or led
    static let leaderKeyKey = "parishLeaderKey" // set only on the leader's phone
    static let serverKey = "parishServer"       // a server other than the built-in one (testing)

    private(set) var mode = Mode.off
    private(set) var status = Status.idle
    /// While leading: how many phones are following.
    private(set) var followers = 0
    private(set) var code = ""

    @ObservationIgnored private var socket: URLSessionWebSocketTask?
    @ObservationIgnored private var task: Task<Void, Never>?
    @ObservationIgnored private var onSnapshot: ((ParishSnapshot) -> Void)?
    @ObservationIgnored private var last: Data?
    @ObservationIgnored private var lastSent = Date.distantPast

    /// The relay server: Settings (testing), else `LALIA_PARISH_URL` in Config/Secrets.xcconfig.
    static var server: URL? {
        let s = UserDefaults.standard.string(forKey: serverKey).flatMap { $0.isEmpty ? nil : $0 }
            ?? (Bundle.main.object(forInfoDictionaryKey: "LaliaParishURL") as? String)
        guard let s, s.hasPrefix("http"), let url = URL(string: s) else { return nil }
        return url
    }
    static var isAvailable: Bool { server != nil }
    static var canLead: Bool {
        let d = UserDefaults.standard
        return isAvailable && !(d.string(forKey: codeKey) ?? "").isEmpty && !(d.string(forKey: leaderKeyKey) ?? "").isEmpty
    }

    // MARK: following and leading

    func follow(code: String, onSnapshot: @escaping (ParishSnapshot) -> Void) {
        stop()
        self.code = Self.clean(code)
        self.onSnapshot = onSnapshot
        mode = .following
        connect()
    }

    func lead() {
        stop()
        code = Self.clean(UserDefaults.standard.string(forKey: Self.codeKey) ?? "")
        mode = .leading
        connect()
    }

    func stop() {
        mode = .off
        task?.cancel(); task = nil
        socket?.cancel(with: .goingAway, reason: nil); socket = nil
        status = .idle
        followers = 0
        last = nil
        onSnapshot = nil
    }

    /// The leader's place; sent when it changes (at most twice a second), and every 10 s regardless so
    /// late joiners and reconnects catch up.
    func publish(_ s: ParishSnapshot) {
        guard mode == .leading, status == .connected, let data = try? JSONEncoder().encode(s) else { return }
        let now = Date()
        guard (data != last && now.timeIntervalSince(lastSent) > 0.5) || now.timeIntervalSince(lastSent) > 10 else { return }
        last = data; lastSent = now
        socket?.send(.string(String(decoding: data, as: UTF8.self))) { _ in }
    }

    static func clean(_ code: String) -> String {
        code.uppercased().filter { $0.isLetter || $0.isNumber }
    }

    // MARK: the connection

    private func connect() {
        task = Task { [weak self] in
            var wait = 1.0
            while !Task.isCancelled {
                guard let self, self.mode != .off else { return }
                if await self.session() { wait = 1 }
                if Task.isCancelled { return }
                try? await Task.sleep(for: .seconds(wait))
                wait = min(wait * 2, 15)
            }
        }
    }

    /// One connection, until it drops. Returns whether it got connected.
    private func session() async -> Bool {
        guard let base = Self.server else { status = .failed("No parish server is set up."); return false }
        var c = URLComponents(url: base.appending(path: "parish/\(code)/ws"), resolvingAgainstBaseURL: false)!
        c.scheme = base.scheme == "https" ? "wss" : "ws"
        var req = URLRequest(url: c.url!)
        if mode == .leading {
            req.setValue("lead", forHTTPHeaderField: "X-Parish-Role")
            req.setValue(UserDefaults.standard.string(forKey: Self.leaderKeyKey) ?? "", forHTTPHeaderField: "X-Parish-Key")
        }
        status = .connecting
        let ws = URLSession.shared.webSocketTask(with: req)
        socket = ws
        ws.resume()
        var connected = false
        while !Task.isCancelled {
            guard let msg = try? await ws.receive() else { break }
            if !connected { connected = true; status = .connected; last = nil }
            guard case .string(let s) = msg, let data = s.data(using: .utf8) else { continue }
            if let n = try? JSONDecoder().decode(Count.self, from: data), n.type == "count" {
                followers = n.followers
            } else if let e = try? JSONDecoder().decode(Failure.self, from: data), e.type == "error" {
                status = .failed(e.message)
                mode = mode == .leading ? .off : mode
                ws.cancel()
                return false
            } else if mode == .following, let snap = try? JSONDecoder().decode(ParishSnapshot.self, from: data) {
                onSnapshot?(snap)
            }
        }
        if mode != .off { status = .connecting }
        return connected
    }

    private struct Count: Decodable { let type: String; let followers: Int }
    private struct Failure: Decodable { let type: String; let message: String }

    // MARK: setting up a parish

    /// Make a new parish code and leader key (the server may require `createKey`, the admin key in its
    /// `CREATE_KEY` secret, so only you can make parishes; e.g. for subscribers).
    static func create(name: String, createKey: String = "") async throws -> (code: String, key: String) {
        guard let base = server else { throw URLError(.badURL) }
        var req = URLRequest(url: base.appending(path: "parish"))
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        if !createKey.isEmpty { req.setValue(createKey, forHTTPHeaderField: "X-Create-Key") }
        req.httpBody = try JSONEncoder().encode(["name": name])
        let (data, resp) = try await URLSession.shared.data(for: req)
        guard (resp as? HTTPURLResponse)?.statusCode == 200 else { throw URLError(.userAuthenticationRequired) }
        struct Made: Decodable { let code: String; let key: String }
        let m = try JSONDecoder().decode(Made.self, from: data)
        return (m.code, m.key)
    }
}
