#if DEBUG
import CoreML
import SwiftUI
import WhisperKit

/// Debug-only test of an on-device Whisper model (WhisperKit, Core ML): how fast it transcribes the
/// test clips and how much memory it takes. Not in release builds.
///
/// Files go in the app's Documents folder, copied over USB from the Mac (nothing is bundled):
///   Documents/whisper/models/<name>/   AudioEncoder.mlmodelc, TextDecoder.mlmodelc, MelSpectrogram.mlmodelc,
///                                       config.json, tokenizer.json … (tools/to_coreml.py makes this folder)
///   Documents/whisper/clips/*.wav      16 kHz test clips
/// Results are written to Documents/whisper/bench-<model>.json.
/// Launch argument `-whisperBench <model>` runs it at launch without any taps (`-whisperBench all`: every model).
enum WhisperBench {
    struct Clip: Codable {
        var name: String
        var audioSeconds: Double
        var seconds: Double            // wall time to transcribe
        var realTime: Double           // seconds of processing per second of audio (below 1 = faster than live)
        var text: String
    }

    struct Report: Codable {
        var model: String
        var device: String
        var system: String
        var loadSeconds: Double        // load + Core ML specialisation (slow only the first time on a device)
        var memoryAfterLoadMB: Double
        var peakMemoryMB: Double
        var clips: [Clip]
        var error: String?
        var compute: String?           // "<encoder>-<decoder>": ane, gpu or cpu
        var date: Date
    }

    static var root: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0].appendingPathComponent("whisper")
    }

    static var models: [String] {
        let d = root.appendingPathComponent("models")
        return ((try? FileManager.default.contentsOfDirectory(atPath: d.path)) ?? []).filter { !$0.hasPrefix(".") }.sorted()
    }

    static var clips: [URL] {
        let d = root.appendingPathComponent("clips")
        return ((try? FileManager.default.contentsOfDirectory(at: d, includingPropertiesForKeys: nil)) ?? [])
            .filter { ["wav", "m4a", "mp3"].contains($0.pathExtension.lowercased()) }
            .sorted { $0.lastPathComponent < $1.lastPathComponent }
    }

    /// This process's memory footprint in MB (what iOS counts against the app's limit).
    static func memoryMB() -> Double {
        var info = task_vm_info_data_t()
        var count = mach_msg_type_number_t(MemoryLayout<task_vm_info_data_t>.size / MemoryLayout<integer_t>.size)
        let kr = withUnsafeMutablePointer(to: &info) {
            $0.withMemoryRebound(to: integer_t.self, capacity: Int(count)) {
                task_info(mach_task_self_, task_flavor_t(TASK_VM_INFO), $0, &count)
            }
        }
        return kr == KERN_SUCCESS ? Double(info.phys_footprint) / 1_048_576 : 0
    }

    static func deviceName() -> String {
        var s = utsname()
        uname(&s)
        return withUnsafeBytes(of: &s.machine) { String(decoding: $0.prefix(while: { $0 != 0 }), as: UTF8.self) }
    }

    /// Where each part runs: launch arguments `-whisperEncoder ane|gpu|cpu` and `-whisperDecoder ane|gpu|cpu`
    /// (WhisperKit's defaults: both on the Neural Engine).
    static func units(_ key: String) -> (String, MLComputeUnits) {
        switch UserDefaults.standard.string(forKey: key) {
        case "gpu": return ("gpu", .cpuAndGPU)
        case "cpu": return ("cpu", .cpuOnly)
        default: return ("ane", .cpuAndNeuralEngine)
        }
    }

    @MainActor
    static func run(model: String, progress: @escaping (String) -> Void) async -> Report {
        let (encName, encUnits) = units("whisperEncoder")
        let (decName, decUnits) = units("whisperDecoder")
        var report = Report(model: model, device: deviceName(), system: UIDevice.current.systemVersion,
                            loadSeconds: 0, memoryAfterLoadMB: 0, peakMemoryMB: memoryMB(), clips: [],
                            compute: "\(encName)-\(decName)", date: Date())
        let folder = root.appendingPathComponent("models").appendingPathComponent(model)
        do {
            progress("Loading \(model)…")
            let t0 = Date()
            let compute = ModelComputeOptions(audioEncoderCompute: encUnits, textDecoderCompute: decUnits)
            let config = WhisperKitConfig(modelFolder: folder.path, tokenizerFolder: folder, computeOptions: compute,
                                          verbose: false,
                                          logLevel: .error, prewarm: true, load: true, download: false)
            let wk = try await WhisperKit(config)
            report.loadSeconds = Date().timeIntervalSince(t0)
            report.memoryAfterLoadMB = memoryMB()
            report.peakMemoryMB = max(report.peakMemoryMB, report.memoryAfterLoadMB)
            // `-whisperFallback N`: retries at higher temperature when a window fails the quality checks
            // (default 0: they turn repetitive chant like "Κύριε, ἐλέησον" into noise).
            let fallback = UserDefaults.standard.object(forKey: "whisperFallback") as? Int
                ?? Int(UserDefaults.standard.string(forKey: "whisperFallback") ?? "") ?? 0
            let options = DecodingOptions(task: .transcribe, language: "el", temperatureFallbackCount: fallback,
                                          usePrefillPrompt: true, withoutTimestamps: false)
            for url in clips {
                progress("\(model): \(url.lastPathComponent)…")
                let t = Date()
                let results = try await wk.transcribe(audioPath: url.path, decodeOptions: options)
                let secs = Date().timeIntervalSince(t)
                let audio = results.first?.timings.inputAudioSeconds ?? 0
                report.peakMemoryMB = max(report.peakMemoryMB, memoryMB())
                report.clips.append(Clip(name: url.lastPathComponent, audioSeconds: audio, seconds: secs,
                                         realTime: audio > 0 ? secs / audio : 0,
                                         text: results.map(\.text).joined(separator: " ")))
            }
        } catch {
            report.error = String(describing: error)
        }
        let out = root.appendingPathComponent("bench-\(model)-\(encName)-\(decName).json")
        let enc = JSONEncoder()
        enc.outputFormatting = [.prettyPrinted, .sortedKeys]
        enc.dateEncodingStrategy = .iso8601
        try? enc.encode(report).write(to: out)
        progress("Done: \(out.lastPathComponent)")
        return report
    }

    /// `-whisperBench <model|all>` at launch.
    @MainActor
    static func runFromLaunchArgument() {
        guard let arg = UserDefaults.standard.string(forKey: "whisperBench") else { return }
        let which = arg == "all" ? models : [arg]
        Task { @MainActor in
            for m in which { _ = await run(model: m) { print("[WhisperBench] \($0)") } }
            print("[WhisperBench] finished")
        }
    }
}

struct WhisperBenchView: View {
    @State private var model = WhisperBench.models.first ?? ""
    @State private var status = ""
    @State private var running = false
    @State private var report: WhisperBench.Report?

    var body: some View {
        Form {
            Section {
                if WhisperBench.models.isEmpty {
                    Text("No models in Documents/whisper/models. Copy one over from the Mac (tools/to_coreml.py makes it).")
                        .font(.callout)
                } else {
                    Picker("Model", selection: $model) {
                        ForEach(WhisperBench.models, id: \.self) { Text($0).tag($0) }
                    }
                }
                LabeledContent("Test clips", value: "\(WhisperBench.clips.count)")
                Button(running ? "Running…" : "Run") {
                    running = true
                    Task {
                        report = await WhisperBench.run(model: model) { status = $0 }
                        running = false
                    }
                }
                .disabled(running || model.isEmpty || WhisperBench.clips.isEmpty)
                if !status.isEmpty { Text(status).font(.footnote).foregroundStyle(.secondary) }
            } footer: {
                Text("Debug builds only. Results are also saved as Documents/whisper/bench-<model>.json.")
            }
            if let r = report {
                Section("Result") {
                    if let e = r.error { Text(e).foregroundStyle(.red).font(.footnote) }
                    LabeledContent("Load", value: String(format: "%.1f s", r.loadSeconds))
                    LabeledContent("Memory after load", value: String(format: "%.0f MB", r.memoryAfterLoadMB))
                    LabeledContent("Peak memory", value: String(format: "%.0f MB", r.peakMemoryMB))
                }
                ForEach(r.clips, id: \.name) { c in
                    Section(c.name) {
                        LabeledContent("Time", value: String(format: "%.1f s for %.0f s (%.2f× real time)",
                                                             c.seconds, c.audioSeconds, c.realTime))
                        Text(c.text).font(.footnote)
                    }
                }
            }
        }
        .navigationTitle("Whisper Test")
    }
}
#endif
