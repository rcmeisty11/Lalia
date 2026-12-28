import CoreML
import WhisperKit

/// Asks the listening model which of the lines it might be hearing best fits the last seconds of sound, instead of
/// writing down what it hears and comparing that: garbled words lose much of what the sound still tells.
///
/// `LineFit.mlmodelc` (tools/fit_coreml.py) is the listening model's decoder, scoring eight lines at once. A line's
/// score is how much likelier its words are with this sound than with silence, added up to the word where that is
/// greatest: that word is where the voice is now. Tested in LaliaData/live-tests/exp/loopfit.py.
@MainActor
final class LineFitter {
    /// Words of the text from tracked word `start` on.
    struct Line: Sendable { let start: Int; let words: [String] }
    /// How well a line fits, and the tracked word the voice has reached if it is this one.
    struct Fit: Sendable { let score: Double; let end: Int }

    static let seconds = 10.0           // of sound to judge by
    static let every = 6.0              // s between looks
    nonisolated static let rows = 8, length = 36

    private let model: MLModel
    private let whisper: WhisperKit
    private var silence: MLMultiArray?
    /// Each line's tokens, where its words end among them, and its score in silence. By service and start.
    private var known: [String: (tokens: [Int], ends: [Int], quiet: [Float]?)] = [:]
    /// Seconds the last look took (debug log).
    private(set) var took = 0.0

    init?(folder: URL, whisper: WhisperKit) async {
        let url = folder.appendingPathComponent("LineFit.mlmodelc")
        guard FileManager.default.fileExists(atPath: url.path), whisper.tokenizer != nil else { return nil }
        let c = MLModelConfiguration()
        c.computeUnits = .cpuAndNeuralEngine     // on the graphics chip its scores are nonsense
        guard let m = try? await MLModel.load(contentsOf: url, configuration: c) else { return nil }
        model = m
        self.whisper = whisper
    }

    func fit(_ audio: [Float], _ lines: [Line], in service: String) async -> [Fit] {
        let began = Date()
        if silence == nil { silence = await encode([Float](repeating: 0, count: 16_000)) }
        guard let silence, let sound = await encode(audio) else { return [] }
        let keys = lines.map { "\(service) \($0.start)" }
        for (k, l) in zip(keys, lines) where known[k] == nil { known[k] = tokens(l.words) }
        let new = keys.filter { known[$0]!.quiet == nil }
        if !new.isEmpty {
            guard let q = await scores(new.map { known[$0]!.tokens }, silence) else { return [] }
            for (k, s) in zip(new, q) { known[k]!.quiet = s }
        }
        guard let heard = await scores(keys.map { known[$0]!.tokens }, sound) else { return [] }
        took = Date().timeIntervalSince(began)
        return zip(lines, zip(keys, heard)).compactMap { line, kh in
            let k = known[kh.0]!
            var sum = 0.0, best = -Double.infinity, word = 0, i = 0
            for (w, end) in k.ends.enumerated() {
                while i < end { sum += Double(kh.1[i] - k.quiet![i]); i += 1 }
                if sum > best { best = sum; word = w }
            }
            return best.isFinite ? Fit(score: best, end: line.start + word) : nil
        }
    }

    private func encode(_ audio: [Float]) async -> MLMultiArray? {
        guard let a = AudioProcessor.padOrTrimAudio(fromArray: audio),
              let mel = try? await whisper.featureExtractor.logMelSpectrogram(fromAudio: a),
              let e = try? await whisper.audioEncoder.encodeFeatures(mel) else { return nil }
        return e as? MLMultiArray
    }

    private func tokens(_ words: [String]) -> (tokens: [Int], ends: [Int], quiet: [Float]?) {
        guard let t = whisper.tokenizer else { return ([], [], nil) }
        var out: [Int] = [], ends: [Int] = []
        for w in words {
            let q = t.encode(text: " " + w).filter { $0 < t.specialTokens.specialTokenBegin }
            guard out.count + q.count <= Self.length - 4 else { break }
            out += q; ends.append(out.count)
        }
        return (out, ends, nil)
    }

    /// Each token's log-probability after the ones before it, given the sound.
    private func scores(_ lists: [[Int]], _ sound: MLMultiArray) async -> [[Float]]? {
        guard let t = whisper.tokenizer else { return nil }
        let s = t.specialTokens
        let start = [s.startOfTranscriptToken, t.convertTokenToId("<|el|>") ?? 0, s.transcribeToken, s.noTimestampsToken]
        var out: [[Float]] = []
        for b in stride(from: 0, to: lists.count, by: Self.rows) {
            let batch = Array(lists[b..<min(b + Self.rows, lists.count)])
            guard !Task.isCancelled,
                  let x = try? MLMultiArray(shape: [NSNumber(value: Self.rows), NSNumber(value: Self.length)], dataType: .int32) else { return nil }
            x.withUnsafeMutableBufferPointer(ofType: Int32.self) { p, _ in
                for r in 0..<Self.rows {
                    let row = start + (r < batch.count ? batch[r] : [])
                    for i in 0..<Self.length { p[r * Self.length + i] = Int32(i < row.count ? row[i] : s.endToken) }
                }
            }
            guard let input = try? MLDictionaryFeatureProvider(dictionary: ["tokens": x, "encoder_output_embeds": sound]),
                  let y = try? await model.prediction(from: input).featureValue(for: "scores")?.multiArrayValue else { return nil }
            for (r, l) in batch.enumerated() {
                out.append(l.indices.map { y[[NSNumber(value: r), NSNumber(value: $0 + 3)]].floatValue })
            }
        }
        return out
    }
}
