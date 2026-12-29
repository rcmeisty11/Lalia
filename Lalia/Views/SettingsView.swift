import AVFoundation
import SwiftUI

struct SettingsView: View {
    @AppStorage(SpeechController.voiceKey) private var voiceID = ""
    @AppStorage(SpeechController.rateKey) private var rate = 0.42
    @AppStorage("fontSize") private var fontSize = 22.0
    @AppStorage("showRoles") private var showRoles = true
    @AppStorage(EnglishLines.key) private var showEnglish = false
    @AppStorage("parish") private var parish = ""
    @AppStorage(Contribute.consentKey) private var consent = false
    @AppStorage(LiveCapture.enabledKey) private var keepLive = false
    @AppStorage(LiveListener.englishKey) private var alsoEnglish = false
    @AppStorage(LiveListener.captionsKey) private var captionTalks = true
    @AppStorage(ParishLink.codeKey) private var parishCode = ""
    @AppStorage(ParishLink.leaderKeyKey) private var leaderKey = ""
    @AppStorage(ParishLink.serverKey) private var parishServer = ""
    @State private var making = false
    @State private var makeError: String?
    @State private var voices = SpeechController.greekVoices

    var body: some View {
        Form {
            Section {
                if voices.isEmpty {
                    Text("No Greek voice is installed. Add one in Settings › Accessibility › Spoken Content › Voices › Greek.")
                        .font(.callout)
                } else {
                    Picker("Voice", selection: $voiceID) {
                        Text("Automatic (best available)").tag("")
                        ForEach(voices, id: \.identifier) { v in
                            Text("\(v.name) · \(quality(v))").tag(v.identifier)
                        }
                    }
                }
                VStack(alignment: .leading) {
                    Text("Speed")
                    Slider(value: $rate, in: 0.2...0.6) { Text("Speed") } minimumValueLabel: {
                        Image(systemName: "tortoise")
                    } maximumValueLabel: { Image(systemName: "hare") }
                }
                Button("Hear a Sample") {
                    let text = "Ἐν ἀρχῇ ἦν ὁ λόγος, καὶ ὁ λόγος ἦν πρὸς τὸν θεόν, καὶ θεὸς ἦν ὁ λόγος."
                    let words = text.split(separator: " ").enumerated().map { ($0.offset, String($0.element)) }
                    SpeechController.shared.speak(context: "sample", words: words)
                }
            } header: { Text("Greek Voice") } footer: {
                Text("For a more natural voice, download an Enhanced or Premium Greek voice in iOS Settings › Accessibility › Spoken Content › Voices › Greek. The voice uses modern Greek pronunciation, as in the Greek Orthodox Church.")
            }

            Section("Reading") {
                VStack(alignment: .leading) {
                    Text("Text size")
                    Slider(value: $fontSize, in: 16...36, step: 1)
                    Text("Ἐν ἀρχῇ ἦν ὁ λόγος").font(.system(size: fontSize, design: .serif))
                }
                Toggle("Show who says each part", isOn: $showRoles)
                Toggle("Show English in the Liturgy tab", isOn: $showEnglish)
            }

            Section {
                Picker("Languages sung", selection: $alsoEnglish) {
                    Text("Mostly Greek").tag(false)
                    Text("Both").tag(true)
                }
                if #available(iOS 26, *) { Toggle("Caption English talks", isOn: $captionTalks) }
            } header: { Text("Live") } footer: {
                Text("Both is for services in Greek and English: Lalia listens for either, whether a text is said in both or only once, and shows the same place in the Greek. Choose Mostly Greek for an all-Greek service. Lalia knows the English of the Greek Orthodox Archdiocese of America best; other translations may not be recognized. Both is new, and uses more battery. The choice takes effect the next time you start listening.\n\nCaption English talks: when someone speaks at length in English, as in a homily or a reading, Lalia shows what they say until the service goes on. The captions are made on your phone and can contain mistakes. The first time, iOS downloads its English.")
            }

            Section {
                NavigationLink { FieldRecordingsView() } label: { Label("Field Recordings", systemImage: "mic") }
                Toggle("Keep Live listening for training", isOn: $keepLive)
                TextField("Parish or city (optional)", text: $parish)
                if Contribute.isConfigured {
                    Toggle("Send recordings I choose", isOn: $consent)
                }
                LabeledContent("Tester number", value: Contribute.shortTesterID)
            } header: { Text("Recording") } footer: {
                Text("Your parish helps the model learn different churches and chanters. It is sent only with recordings you choose to send. Your tester number isn’t linked to your name.\n\nKeep Live listening: while the Live tab listens, the service is saved here as a Field Recording, with where Lalia could and couldn’t follow. Only record where that’s welcome, and send only what you choose.")
            }

            if ParishLink.isAvailable {
                Section {
                    TextField("Parish code", text: $parishCode)
                        .textInputAutocapitalization(.characters).autocorrectionDisabled()
                    SecureField("Leader key (leaders only)", text: $leaderKey)
                    #if DEBUG
                    Button(making ? "Making…" : "Make a test parish") {
                        making = true; makeError = nil
                        Task {
                            do {
                                let m = try await ParishLink.create(name: "Test parish")
                                parishCode = m.code; leaderKey = m.key
                            } catch { makeError = error.localizedDescription }
                            making = false
                        }
                    }
                    .disabled(making)
                    if let makeError { Text(makeError).font(.footnote).foregroundStyle(.orange) }
                    #endif
                } header: { Text("Parish") } footer: {
                    Text("Followers only need the code: in the Live tab, tap Follow my parish’s leader. The leader also enters the key, then taps the broadcast button at the top right while following the service; tapping a line corrects everyone’s place.")
                }
            }

            Section {
                NavigationLink("Sources and Licenses") { CreditsView() }
            }
            #if DEBUG
            Section("Developer") {
                NavigationLink("Whisper Test") { WhisperBenchView() }
                TextField("Parish server (blank: built in)", text: $parishServer)
                    .textInputAutocapitalization(.never).autocorrectionDisabled().keyboardType(.URL)
            }
            #endif
        }
        .navigationTitle("Settings")
        .onAppear { voices = SpeechController.greekVoices }
    }

    private func quality(_ v: AVSpeechSynthesisVoice) -> String {
        switch v.quality {
        case .premium: "Premium"
        case .enhanced: "Enhanced"
        default: "Default"
        }
    }
}

struct CreditsView: View {
    var body: some View {
        List {
            credit("New Testament text",
                   "SBL Greek New Testament. Copyright © 2010 Society of Biblical Literature and Logos Bible Software. Licensed under CC BY 4.0.",
                   "https://sblgnt.com/license/")
            credit("Morphology and lemmas",
                   "MorphGNT: SBLGNT Edition, ed. James K. Tauber. Licensed under CC BY-SA 3.0.",
                   "https://github.com/morphgnt/sblgnt")
            credit("English glosses",
                   "Dodson Greek Lexicon, John Jeffrey Dodson. Public domain (CC0).",
                   "https://github.com/biblicalhumanities/Dodson-Greek-Lexicon")
            credit("Psalms",
                   "Septuagint, ed. Alfred Rahlfs (1935), as transcribed on Greek Wikisource. Public domain.",
                   "https://el.wikisource.org/")
            credit("Liturgical texts",
                   "The traditional Greek texts of the Divine Liturgies of St. John Chrysostom and St. Basil the Great, the Liturgy of the Presanctified Gifts, Vespers and Orthros. Public domain.",
                   nil)
            credit("Texts of the day",
                   "Hymns, readings and their schedule in Today’s Liturgy (Menaion, Octoechos, Triodion, Pentecostarion, Horologion, Euchologion and the lectionary) are from the Greek library of AGES Initiatives (gr_GR_cog). Lalia arranges them by its own calendar rules; any errors in that arrangement are Lalia’s.",
                   "https://github.com/AGES-Initiatives/ages-alwb-library-gr-gr-cog")
            credit("English of the Liturgy",
                   "The Divine Liturgy of St. John Chrysostom, © 2016 Greek Orthodox Archdiocese of America, from the library of AGES Initiatives. Licensed under CC BY-NC-SA 4.0. Lalia divides it to match the Greek sentence by sentence and leaves out notes to the clergy; the divided text is offered under the same license. The psalm verses, the Beatitudes and a few other lines are Lalia’s own translation.",
                   "https://github.com/AGES-Initiatives/ages-alwb-library-en-us-goa")
            credit("English of the hymns",
                   "Translations by Fr. Seraphim Dedes, © Fr. Seraphim Dedes, CC BY-NC-SA 4.0, and for the Greek Orthodox Archdiocese of America, CC0; divided to match the Greek, under the same licenses.",
                   "https://github.com/AGES-Initiatives/ages-alwb-library-en-us-dedes")
            credit("Other English texts",
                   "Some prayers and psalms: © Holy Cross Orthodox Press, CC BY-NC-SA 4.0; divided to match the Greek, under the same license.",
                   "https://github.com/AGES-Initiatives/ages-alwb-library-en-us-holycross")
            credit("English of the hymns, other translators",
                   "© Orthodox Church in America; © Kallistos Ware; © Virgil Fr. Peter Andronache; © George K. Duvall; © Fr. Andreas Houpos; © Richard Barrett, each CC BY-NC-SA 4.0; and Thomas Carroll and the Monastery of the Life-giving Spring, Dunlap, California, CC0. Divided to match the Greek, under the same licenses. Published by AGES Initiatives.",
                   "https://github.com/AGES-Initiatives")
            credit("English of the Epistles and Gospels",
                   "World English Bible, public domain, divided to match the Greek. “World English Bible” is a trademark of eBible.org.",
                   "https://ebible.org/web/")
            credit("English of the psalms",
                   "The Septuagint, translated by Sir Lancelot Charles Lee Brenton (1851), public domain, from eBible.org; divided to match the Greek, without the psalms’ titles. Verses from the New Testament are from the World English Bible.",
                   "https://ebible.org/find/details.php?id=eng-Brenton")
            credit("Lalia’s own English",
                   "A few short lines that none of these sources has, such as the openings of the readings, were written for Lalia. They are not an official translation.",
                   nil)
            credit("License of the English texts",
                   "Where CC BY-NC-SA 4.0 is named: Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International.",
                   "https://creativecommons.org/licenses/by-nc-sa/4.0/")
            credit("Audio",
                   "Spoken Greek is produced on your device by the iOS speech synthesizer. Chant recordings belong to their performers.",
                   nil)
        }
        .navigationTitle("Sources and Licenses")
    }

    private func credit(_ title: String, _ body: String, _ link: String?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(title).font(.headline)
            Text(body).font(.callout)
            if let link, let url = URL(string: link) { Link(link, destination: url).font(.caption) }
        }
        .padding(.vertical, 4)
    }
}
