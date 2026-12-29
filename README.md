# Lalia — Hear the Greek New Testament and Liturgy

An iPhone/iPad app (SwiftUI, iOS 17+) where every Greek word is tappable. Tapping a word:

1. reads the **whole sentence** aloud with the on-device Greek voice,
2. highlights the tapped word, plus each word as it is spoken,
3. shows the word's lemma, English gloss and parsing (for the NT).

It also includes **five Orthodox services** (St. John Chrysostom, St. Basil, Presanctified Gifts, Great Vespers, Orthros) and lets you attach **chant recordings** to any liturgy section or NT chapter.

- **Show English:** in the Liturgy tab, each Greek line can have its English in a pale box under it. See *English* below.
- **Texts of the day:** Today's Liturgy puts the day's hymns and readings in their places (2026 and 2027 calendars).
- **Live tab:** listens to a service in Greek, or in Greek and English, and follows along in the text, on the phone itself. See *Live* below.

**Status (29 Dec 2026):** version 1.0, build 6 is uploaded to App Store Connect for TestFlight. It is not on the App Store. New in build 6: services in both Greek and English, captions for English talks, Show English, and more texts of the day. **To pick the work up, start with `PICK_UP_HERE.md`**. Everything tried and measured on the speech model is in `tools/MODEL_NOTES.md`.

## Setting up a fresh copy

The speech model (615 MB) is not in git, and the project won't build without it:

```sh
mkdir -p Lalia/Resources/WhisperModel
cp -R ~/Lalia/LaliaData/models/small-2/coreml/small-2/ Lalia/Resources/WhisperModel/
cp Config/Secrets.example.xcconfig Config/Secrets.xcconfig   # then fill it in, or leave the values empty
xcodegen generate
```

Also kept out of git: `Config/Secrets.xcconfig`, the recordings in `liturgyaudio/`, and everything in `~/Lalia/LaliaData/` (models, tagged services, backups). Back those up separately.

## Project layout

```
project.yml                 XcodeGen spec: run `xcodegen generate` after editing
Lalia/
  App/ Model/ Audio/ Views/ Swift sources
  Live/                     listening and following (Live tab)
  Resources/Data/           generated JSON (NT, lexicon, liturgy). Don't hand-edit
  Resources/Data/days/      hymns and readings of the day, by calendar
  Resources/Data/live/      usual lengths and order of the parts, learned from tagged services
  Resources/WhisperModel/   the speech model (not in git)
  Resources/Chants/         bundled chant recordings (see README.txt inside)
  Resources/Assets.xcassets app icon (placeholder) + accent color
  Info.plist, PrivacyInfo.xcprivacy
tools/
  build_nt.py               MorphGNT + Dodson → Resources/Data/nt/*.json, lexicon.json
  build_liturgy.py          tools/liturgy/*.lit → Resources/Data/liturgy.json
  liturgy/*.lit             the liturgical texts (plain text; edit these)
  texts/                    builds the texts of the day
  MODEL_NOTES.md            speech model and Live tab: results, decisions, next steps
  upload-worker/            Cloudflare server that receives testers' recordings
  parish-relay/             Cloudflare server for parish mode (not deployed)
data-raw/                   downloaded sources (SBLGNT/MorphGNT, Dodson, LXX psalms)
```

## Live: following a service

The Live tab listens through the microphone and marks the place in the text. Audio is processed on the phone and nothing is downloaded. It combines:

1. **Words** (`LiveListener`, `LiveTracker`): a Whisper small model trained on tagged services writes down what it hears, and the tracker matches that to the text.
2. **Line fitting** (`LineFitter`): every 6 seconds it asks which of up to 48 likely lines best fits the last 10 seconds of sound. A clear winner sets the place, even when the words came out garbled.
3. **Timing** (`LiveSession`, `LiveTiming`): the usual order and length of the parts keep the text moving through long chant.

After each install or update, the first start takes about a minute on an iPhone 16 while iOS prepares the model; later starts take a second or two.

- **Languages sung** (Settings, or the Live start screen): *Mostly Greek* is the default. *Both* also listens for English, and allows for lines being said in both languages or only once.
- **Caption English talks** (iOS 26): when someone speaks at length in English, as in a homily, Live shows captions made on the phone.
- **Keep Live listening for training** (Settings, off by default) saves what was heard as a recording on the phone. Only record where that's welcome.
- **Parish mode** lets one phone lead and others follow (`tools/parish-relay/README.md`). It stays hidden until `LALIA_PARISH_URL` is set.

**To change the model:** train (`tools/train_lora.py`), convert (`tools/to_coreml.py`), make its line-fitting part (`tools/fit_coreml.py`), replace the contents of `Lalia/Resources/WhisperModel/`, and make a new build. Test with `tools/swift_replay.py` first.

## English

`Lalia/Resources/Data/translations/en.json` holds the English, one entry for each Greek line. The Live tab and Show English (`Lalia/Views/EnglishLines.swift`) both use it. `Translations` in `Lalia/Live/LiveText.swift` explains the keys.

| Text | Lines with English |
|---|---|
| The five services | all |
| Psalm verses of the day | all |
| Epistles and Gospels | about 95%; the English of a blank line is usually with the line beside it |
| Hymns of the day | about 94% |

To rebuild it, in this order:

```sh
tools/.venv/bin/python tools/texts/build_english.py      # AGES: the Archdiocese, Fr. Seraphim Dedes, Holy Cross
tools/.venv/bin/python -I tools/texts/fill_english.py    # fills only the blanks: other translators, Bible, psalms
```

Both need the sources in `~/Lalia/LaliaData/sources/`, which aren't in git (its README lists where each came from). A script matched the English to the Greek, and only samples have been read, so expect a few lines split in odd places. The psalms are in the older English of 1851. A few dozen short lines were written for Lalia and are not an official translation.

## Parts with more than one form

Some parts of the Liturgies are sung differently from parish to parish or day to day. In the `.lit` files, give each form its own section with a fourth field, `slot = label` (e.g. `## typika-1 | … | … | antiphons = Τυπικά · Typika`), after an `@alt slot | Greek | English` line. Sections sharing a slot and label go together, and the first label is the default. In the app the service page shows a ⇄ picker for each slot. The choice is remembered, and the section list, Next/Previous and the recorder's Next button follow it. So far: the antiphons («Ταῖς πρεσβείαις» or the Typika: Psalms 102 and 145 and the Beatitudes) and the Communion Hymn of each weekday («Ποτήριον σωτηρίου» on Wednesdays and feasts of the Theotokos).

## Rebuilding data after editing texts

```sh
python3 -I tools/build_liturgy.py data-raw tools/liturgy Lalia/Resources/Data/liturgy.json
python3 -I tools/build_nt.py data-raw Lalia/Resources/Data
```

## Adding chant

- **For every user (bundled):** put `chrysostom.cherubic-hymn.m4a` etc. in `Lalia/Resources/Chants/` and rebuild. Naming rules are in that folder's README.txt.
- **Record in the app:** open a section, tap the waveform button, then *Record in App…*. The text stays on screen to read or chant from. While recording you can tap **Mark** at each line (or word), so the recording is already synced when you stop. Listen back, then Save or Record Again.
- **From a file:** waveform button, then *Add Recording from Files…* to pick a file from Files/iCloud Drive.

Only bundle recordings you have the rights to distribute.

## Recording services for training (Record tab)

This is for TestFlight testers. The recordings are training data for a model that will follow the service. **Testers don't tag anything**; the tagging happens on the Mac (below).

- **Record:** in the Record tab, tap **Record**, then **Stop** at the end. Recording keeps going with the screen locked, and audio is saved in 5-minute chunks, so a crash loses at most 5 minutes.
- **Add an Audio File…:** for a service already recorded with Voice Memos or another app. It's converted into the same chunks and sent the same way.
- **Optional:** on the recording's page, say which service it was (or leave *Not sure*), add a note, or mark parts. Starting from a service in the Liturgy tab (**Record This Service**) still offers the **Next: …** button for testers who want it.
- **Send** it, or **Export as File…** (.zip) to AirDrop or email.

Sending needs the upload server (`tools/upload-worker/README.md`) and `LALIA_UPLOAD_URL` / `LALIA_UPLOAD_TOKEN` in `Config/Secrets.xcconfig` (git ignores it; copy `Config/Secrets.example.xcconfig` to start). Testers agree to a consent screen the first time they send, and can delete what they've sent from the recording's page.

The older **Record and Sync to Text…** item in each part's waveform menu is still there for attaching your own chant to a section with word-by-word sync.

## Tagging recordings on the Mac

Everything lives in `~/Lalia/LaliaData/`. Setup once:

```sh
/opt/homebrew/bin/python3.11 -m venv tools/.venv
tools/.venv/bin/pip install torch transformers soundfile scipy uroman numba
brew install rclone && rclone config      # an R2 remote named "r2" (only for app uploads)
```

The upload server only receives recordings. It doesn't offer the speech model for download.

Then, whenever recordings come in:

```sh
tools/.venv/bin/python tools/fetch_uploads.py   # download, prepare, and tag automatically
tools/.venv/bin/python tools/review.py          # check and approve in the browser
```

1. **`fetch_uploads.py`** copies what testers sent from R2, and takes anything you drop into `~/Lalia/LaliaData/inbox/` (any audio file, or an app export .zip). Each recording becomes `~/Lalia/LaliaData/work/<id>/`.
2. **`tag_service.py`** (run by fetch, or by hand on any audio file) works out which service it is, where each part starts and ends, and when each word is sung. It allows for parts that were left out, sermons and hymns of the day that aren't in the app's text, and recordings that start or stop partway.
3. **`review.py`** opens a page on this Mac. Parts it's unsure of are flagged. Listen with the words highlighting, fix starts and ends, name stretches outside the text (sermon, hymn of the day, tone), re-align a part, then **Approve & Export**.
4. **`export_dataset.py`** (run by Approve) writes to `~/Lalia/LaliaData/dataset/`: one training clip per sentence plus `all.jsonl`, the labeled stretches outside the text, and for each part an `.m4a` + `.timing.json` ready for `Lalia/Resources/Chants/` (bundle these only with the chanters' permission).

**Recordings that are each one known part** (e.g. `liturgyaudio/`, one hymn per file): tag them with `tag_service.py --service chrysostom <files>`, then run `tools/.venv/bin/python tools/label_parts.py liturgyaudio/parts.json`. The parts file says which part each file is. Recited parts (`"mode": "aligned"`) keep their word timings. Drawn-out chant (`"mode": "whole"`) is labeled as a whole part with no word timings, because the aligner can't follow melisma: tested, wrong text scored as well as right text. Approve exports every such recording as 30 s windows labeled with the part, in `~/Lalia/LaliaData/dataset/parts.jsonl`.

For NT readings, `tools/align_nt.py <audio> --book 4 --chapter 1` does the same for one chapter. Readers using modern Greek pronunciation are the default; add `--pron classical` for Erasmian.

## Syncing recordings to the text

A synced recording highlights the words as they are sung, and tapping a word jumps the recording there.

1. Attach a recording (above), then tap the waveform button and choose *Sync Text to Recording…*.
2. Press play and tap **Mark** as each word begins. Use *Line* mode to mark only the start of each sentence, which is faster for long chants. Half or three-quarter speed makes marking easier.
3. Tap any word in the text to go back to it. You can nudge a mark by ±0.1 s, undo, or start marking again from the middle; later marks that no longer fit are replaced.
4. Tap **Save**. The sync is stored on the device as `<key>.timing.json`.

**To ship a sync to every user:** choose *Export Sync File* from the waveform menu, AirDrop it to the Mac, and put it in `Lalia/Resources/Chants/` next to the matching bundled recording (for example `chrysostom.cherubic-hymn.m4a` and `chrysostom.cherubic-hymn.timing.json`).

Each mark stores the word's text as well as its number, so a sync still lines up after small corrections to the liturgy text. A bundled sync is ignored if a user has attached their own recording for that passage.

## Shipping to the App Store

1. **Sign in:** Xcode › Settings › Accounts › add your Apple ID (the one with the developer membership).
2. **Raise the build number:** `CURRENT_PROJECT_VERSION` in `project.yml` (every upload needs a new one; the last was 6), then run `xcodegen generate`. The team and the bundle ID (`com.randallmeister.lalia`) are already set there.
3. **Check** that `Lalia/Resources/WhisperModel/` is there, and try a Release build on a phone.
4. **Archive and upload:** in Xcode, choose *Any iOS Device*, then Product › Archive › Distribute App › App Store Connect. The app is about 640 MB installed.
5. **In App Store Connect, before review:**
   - Screenshots (6.9" iPhone, plus 13" iPad since the app supports iPad).
   - Privacy policy URL. App Privacy: **Audio Data, collected, not linked to the user, not used for tracking, purpose App Functionality**. It applies only to recordings testers choose to send. If the App Store build ships without an upload URL, nothing leaves the device and you can answer **Data Not Collected** (then remove the AudioData entry from `PrivacyInfo.xcprivacy`).
   - Age rating questionnaire, category (Reference or Education), price.
   - Export compliance is already answered in Info.plist (no non-exempt encryption).
6. **TestFlight first,** then Submit for Review. Testers outside the team need Apple's beta review.

**Before releasing:** check that the permissions cover the English translations as well as AGES's Greek, consider the rights in the recordings the model was trained on, proofread the service texts, and try older iPhones (only an iPhone 16 has been tested).

## Licensing (for the credits screen and store listing)

| Content | Source | License |
|---|---|---|
| NT text | SBL Greek New Testament | CC BY 4.0 (attribution required, done in-app) |
| Lemmas/parsing | MorphGNT | CC BY-SA 3.0 (attribution; share-alike applies to the data) |
| Glosses | Dodson Greek Lexicon | CC0 |
| English of the Liturgy | Greek Orthodox Archdiocese of America (2016), via AGES | CC BY-NC-SA 4.0: free app only, credit, and our divided text (`translations/en.json`) under the same licence |
| English hymns, other translators | OCA, Kallistos Ware, Andronache, Duvall, Houpos, Barrett ; Carroll, Monastery of the Life-giving Spring (via AGES) | CC BY-NC-SA 4.0; the last two CC0 |
| English Epistles and Gospels | World English Bible, eBible.org | Public domain; the name is a trademark |
| English psalms | Brenton's Septuagint (1851), eBible.org | Public domain |
| English of the hymns | Fr. Seraphim Dedes, via AGES (`en_US_dedes`, `en_US_goadedes`) | CC BY-NC-SA 4.0; CC0 |
| Other English prayers and psalms | Holy Cross Orthodox Press, via AGES | CC BY-NC-SA 4.0 |
| Psalms | Rahlfs LXX via Greek Wikisource | public domain |
| Liturgical texts | traditional texts, transcribed for this project | public domain text |
| Texts of the day | AGES Initiatives Greek library (`gr_GR_cog`) | no license stated; used with AGES's permission (credited in-app) |

## Known limitations

- **Proofread the liturgical texts against a printed Ἱερατικόν/Ὡρολόγιον before release.** They were transcribed for this project, not copied from a licensed edition. They cover the fixed, audible parts of each service; the hymns that change daily are marked with red rubrics there, and filled in by Today's Liturgy.
- The weekday Communion Hymns (`koinonika` in `common.lit`) were typed in, not copied from a licensed Ἱερατικόν. Check them especially.
- In *Both*, Live can take 20 seconds or so to catch up when a prayer is repeated in the other language, and it may not find its place in a reading in English.
- Three texts of the day say only "For media only." (11 January, and Vespers around 22 and 29 March 2026).
- Live still loses its place at times, most often in long chant and in echoing churches. Battery use hasn't been measured.
- Psalms use Rahlfs' Septuagint text, which differs slightly from the Psalter used in church.
- About 6% of NT lemmas, mostly proper names, have no English gloss.
- Liturgy words get a gloss only when the same form occurs in the NT.
- Text-to-speech uses modern Greek pronunciation. The default voice is robotic; downloading the *Enhanced* Greek voice (iOS Settings › Accessibility › Spoken Content › Voices) helps a lot.
