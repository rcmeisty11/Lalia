# Lalia: following services in Greek and English

*Notes from 28–29 December 2026: what we built, how it works, how we tested it, and where to pick up.*

For the app as a whole, see `README.md`. For the speech model's full history, see `tools/MODEL_NOTES.md`.

## Where things stand

- Lalia listens to an Orthodox service on the iPhone and marks the place in the text. It can now follow services in Greek, or in a mix of Greek and English.
- This version was put on an iPhone 16 on 29 December. First word from using it: "This is working really well!"
- One problem reported: when the Our Father was repeated in English after the Greek, Lalia took about 20 seconds to catch up.
- A second version went on the phone at midday on 29 December, with the bigger English box and the added texts (below). No report on it yet.
- **Next idea, not started:** choose the church's saint and the service's date before starting Live.
- **Show English in the Liturgy tab** (29 December, built): each Greek line has its English under it, on the service pages and in Today's Liturgy. It sits in a pale blue-gray box. The code is in `Lalia/Views/EnglishLines.swift`. It is off until turned on. Every line of the five services has English; so do the day's psalm verses, 95% of the lines of the readings (the rest are short lines whose English is in the line beside them) and 94% of the lines of the hymns.
- **Where the English comes from:** `tools/texts/build_english.py` first (the Archdiocese, Fr. Seraphim Dedes, Holy Cross), then `tools/texts/fill_english.py`, which only fills blanks: other AGES translators for hymns, the World English Bible for the readings, Brenton's Septuagint for the psalms, and a few lines written for Lalia. Run them in that order. Credits are in Settings, Sources and Licenses; licences are in `LaliaData/sources/README.md`. The RSV, the Orthodox Study Bible and the Eastern Orthodox Bible are on AGES's GitHub too, but without a licence, so they are not used.
- **Known glitch:** three AGES texts say only "For media only." (11 January, and Vespers around 22 and 29 March 2026).
- **All of this is in build 6**, uploaded to App Store Connect for TestFlight on 29 December 2026, and in git on the branch `build-6`.

## What we built

**English text.** The English of the services and hymns comes from the AGES Initiatives libraries (the Greek Orthodox Archdiocese's Liturgy, Fr. Seraphim Dedes' hymns). An earlier machine translation fills some gaps, and other translators and public domain Bibles fill the rest (see above).

**Two listening modes**, on the Live tab's start screen and in Settings:

| Mode | For | What it does |
|---|---|---|
| Mostly Greek | Services in Greek | Follows exactly as build 5 did. This is the default. |
| Both | Mixed services | Also listens for English, and allows for lines being repeated or not |

**Captions for English talks.** When Lalia hears English speech that isn't singing, such as a homily, it shows live captions using Apple's speech recognition on the phone. It needs iOS 26 and can be turned off in Settings.

**Smaller things.** The English box on the Live screen shows about five lines. It can be scrolled by hand, and it scrolls through a long line by itself as the line is sung.

## Texts of the day: what was missing (29 December, later)

A recording of that day's Liturgy, made by Live on the phone, showed texts that were sung but not in the app. Added:

- **Entrance verse and second antiphon refrain after a great feast.** Until the feast's leave-taking they keep the feast's ending («ὁ ἐκ Παρθένου τεχθείς» after Christmas). The app used the weekday one. Also fixed for Pascha to Pentecost. The endings are AGES's; the choice of days is Lalia's reading of parish usage, so each day is marked "likely".
- **A third hymn for the saints of the day**, when AGES has one.
- **Five prayers before Communion** that a reader may say aloud (`communion-prayers`).
- **Holy Thursday's Gospel**, which AGES files under Vespers.
- **English** for «Ἄξιόν ἐστιν», the entrance verses and the refrains. The English of the refrains is Lalia's own.

Still missing:
- **The church's own patron.** Its hymn is only a placeholder. St Nicholas's was sung that day and couldn't be followed.
- **The date of a recording.** Live always uses today's hymns and readings, so an older service played from YouTube won't match.
- **Readings** on some weekdays (8 Gospels and 6 Epistles in 2026, 16 and 13 in 2027): not in the AGES files we have.
- **English** for about 460 of the 7,100 hymns: not in the AGES files we have.
- **Megalynaria** (about 240 short hymns to the saints), the hymns between the Beatitudes, and local saints' alternative hymns are in AGES but not in the app.

The rules are in `tools/texts/build_days.py`. Run it, then `build_english.py`, then `fill_english.py`. The Archdiocese's website (dcs.goarch.org) has each day's full service, but its rules ask AI tools not to fetch it, so check against it by hand.

## How it works

1. **Line fitting.** Every few seconds, Lalia takes the last 10 seconds of sound and scores how well nearby lines fit it. This works even when the words are too garbled to write down. In Both, it scores lines in both languages.
2. **Which language.** It switches to English only if an English line fits well (25 or more), beats the best Greek line by 12 or more, *and* the model itself thinks it hears English. The model's guess alone was wrong too often: it took up to 10% of some Greek stretches for English.
3. **Repeated or carrying on?** When the language changes, Lalia considers both: back to the start of the part, the same line again, or the next line. The clock waits up to 20 seconds until a line settles it. Lines that come up all the time, such as "Lord, have mercy", don't count.
4. **When unsure.** If the model suspects a change but no line fits yet, Lalia stops trusting the words it hears and looks around where it was before the doubt began. Without this, one litany pulled it to the wrong petition.

| File in `Lalia/Live/` | What it does |
|---|---|
| `LiveListener.swift` | Listens, decides the language (`turn`), notices doubt, turns captions on and off |
| `LiveSession.swift` | Keeps the place; handles repeats (`Fork`, `repeats`) and picks the lines to score (`linesToFit`) |
| `LineFitter.swift` | Scores lines against the sound |
| `LiveTracker.swift` | Matches heard words to the text |
| `TalkCaptions.swift` | Tells speech from singing, and makes the captions |

The screens are `Lalia/Views/LiveView.swift` and `SettingsView.swift`. The English text is built by `build_english.py` and `fill_english.py` in `tools/texts/`.

## How we tested it

We used recordings of real services: four mixed ones from YouTube (Merrick, Babylon and Newburgh in New York, and Charlotte), a New York cathedral service, and Greek ones. Passages of about 100 seconds were played to the app in the iPhone simulator, at quarter speed so the Mac could keep up.

| Test | Result |
|---|---|
| Mostly Greek, two full Greek services | Same scores as build 5 (right part 80–81% of the time) |
| Creed in Greek, then again in English (4 churches) | Went back to the start in all four |
| Litany carries on in English (Babylon, two in Merrick) | Followed all three. One was used to tune the rules. |
| Back from English to Greek (Merrick, twice) | Followed both |
| Greek only, in Both (two passages) | Never switched to English |
| Greek stretches of three services, 618 checks | No false switches. The rule was chosen after seeing these. |

It noticed a change of language roughly 6–29 seconds after it happened.

**Not measured:** a whole mixed service, battery, heat, speed in Both on the phone, and how well captions work in the app.

**Known weak spots**
- When you start listening partway through, it can hold a wrong place until a line fits.
- In Charlotte, "Let us love one another" started in the wrong place and didn't recover.
- In Babylon, it ran ahead from "It is truly right" into the petitions that follow.
- Captions came on by mistake for about 36 seconds during a spoken prayer, before it had found its place.

## What to do next

**1. Catch up faster on the Our Father** (suggested, not started)
- *Likely cause:* the last 10 seconds are still mostly Greek when the English begins, and Lalia then waits for a clear match. The prayer is short, so this uses up much of it.
- *Idea:* when the Greek ends, expect a repeat. Have the first English lines ready, use only the sound since the Greek ended, check more often, and accept a smaller lead. If the service carries on, follow it as now. Both mode only.
- *Aim:* about 10 seconds. This is a guess until tested.
- *First step:* read the phone's log of that service, if it was kept, to see where the 20 seconds went.

**2. Modern Greek, written down and translated to English** (looked into, not started)
- *Writing it down:* Apple's `DictationTranscriber` lists Greek. `SpeechTranscriber`, used for the English captions, doesn't. Still to check: accuracy, and whether it works offline on the phone.
- *Translating:* Apple's translator doesn't support Greek (checked on a Mac, 29 December). The choices are a second model on the phone (offline, likely rougher, a large download, more battery) or an online service (likely better, but needs signal, may cost money, and sends the text off the phone).
- *Knowing when:* priests also speak liturgical Greek, so hearing speech isn't enough. Start with a "Caption this" button.
- *Open question:* is the modern Greek mostly homilies and announcements, or readings and prayers? Set texts could be followed like the rest of the service, if we can find them.

**3. Other ideas**
- Show Greek, English or both side by side, separately from what Lalia listens for.
- A "Mostly English" mode.
- Learn which parts a church usually repeats.
- After a homily, search for the place afresh.

## Picking the work back up

**Rules we agreed**
- Repeat handling belongs in Both only. Mostly Greek must keep scoring the same as build 5.
- Lalia won't be sold. The AGES English is licensed for non-commercial use only.
- Back up the app's data before installing on a phone, and never use `devicectl`'s `--remove-existing-content` option: it once wiped Lalia's data.

**Setting up:** see "Setting up a fresh copy" in `README.md`. The speech model isn't in git.

**Testing:** build for the simulator first, then run these from this folder. The test data is in `~/Lalia/LaliaData/`, outside this folder.

```sh
export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
xcodebuild -project Lalia.xcodeproj -scheme Lalia -configuration Debug \
  -destination "generic/platform=iOS Simulator" -derivedDataPath build/sim build

# Mostly Greek against build 5 (about 10 minutes)
export S=~/Lalia/LaliaData/live-tests
zsh $S/run9.sh $PWD/build/sim/Build/Products/Debug-iphonesimulator/Lalia.app mytest
# then compare $S/exp/r9-mytest-*.txt with $S/exp/r8-cmp-build5-*.txt

# Mixed passages: 1–9 are pairs of clips, listed in the script
TG=mytest PAIRS="5 6" zsh ~/Lalia/LaliaData/mixed-tests/scripts/mixplay.sh
```

`run9.sh` replaces `run8.sh`, which marks lines wrong once texts have been added. Run one test at a time: several at once overload the Mac. The clips and results are described in `~/Lalia/LaliaData/mixed-tests/README.md`.

## If you share this

- This file is safe to send by itself.
- If you share the whole folder, first take out `Config/Secrets.xcconfig` (private keys), `liturgyaudio/` (recordings) and `build/` (large, and can be rebuilt).
- Don't pass on the YouTube recordings. None of them states a licence; they are for private testing.
- AGES states no licence for its Greek texts of the day, but Randall has AGES's permission (29 December 2026). Check that it covers the English translations too.
