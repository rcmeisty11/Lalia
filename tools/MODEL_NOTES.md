# Lalia Whisper model: where things stand and what's next

*Saved 26 Nov 2026.*

## Live tab: pick up here (27 Dec 2026)
**Newest (29 Dec 2026):** the "Both" version is on Randall's iPhone and in build 6. Randall's word: "working really well", but the Our Father repeated in English took
about 20 s to catch up. Summary and next steps: `PICK_UP_HERE.md`; details: the '"Both" mode' section at the end. The paragraphs below are older.

**On Randall's iPhone:** build 5 (28 Dec 2026), with line fitting and the "after the Typika" fix below (follow-along marker, steady scrolling, loops ignored, antiphon refrains, Antiphons and
Typika in one slot). Randall's word on the build before it (26 Dec): "noticeably better but not perfect". On the line-fitting version (28 Dec): "this is working out really well".
**Committed** 28 Dec on the branch `live-build-5`.

| Through the app, held-out services | 9 Oct | Evia |
|---|---|---|
| Right part | 81–82% | 80–81% |
| Exactly the right line / within one | 39% / 56% | 49–50% / 62% |
| Same word for 10 s or more | 7–8% | 4–6% |
| Two or more lines ahead | 13% | 16–18% |

**Reported 27 Dec on the 16:31 build: "after the typika it didn't find my spot for about 5 min."** Reproduced on ZVNmXFdo0Fc (8 min on the
Beatitudes while the Entrance and Trisagion were sung; hardly a word recognised). Fixed in `LiveSession`; installed on the phone 27 Dec, no report on it yet:
- `elsewhere` judged by the last words heard, however old (they were pruned only when a new word came), so in quiet chant the clock stopped for
  good. Now only the last 30 s count. The Python copy always did this, so the simulations never showed it.
- `advance` no longer refuses to pass more than three optional parts (the day's hymns after the Entrance are more).
- With nothing recognised for 60 s, a part that has had its full usual time is left by time alone, up to two parts further (`unheardParts`).
Entrance now shown at +101 s (really +115), Trisagion at +141, then steadily from +247 (really +194). Test: `live-tests/exp/after.py`; it goes on
15 min past the Typika (`typ.py` stopped after three, which hid this). `lost.py` and `eps.py` list the long losses in all tagged services.

**English (28 Dec 2026): text in the app, listening built (on the phone since 28 Dec; replaced by "Both" on 29 Dec).** Lalia will be free (Randall, 28 Dec), so
the non-commercial AGES texts can be used. Randall is not in a parish.
- **Text:** `tools/texts/build_english.py` makes `translations/en.json` (16,614 sentences) from the AGES English libraries (`tools/texts/ages_english.py`):
  the GOA's Liturgy, the Dedes hymns. Its report, least certain first: `LaliaData/translations/report.tsv`. The translation Claude made on 1 Dec is kept
  beside it and fills the gaps (psalm verses, Beatitudes). What was still blank on 28 Dec (readings, most psalms) is filled by `fill_english.py` since 29 Dec: see README, *English*.
- **small-2 still understands English,** no retraining needed. New York cathedral recording (SXfOzEm8e5U: about 27 min of English, and it sings the GOA's
  words): fitting a 10 s piece among about 50 lines in both languages, right line 36 of 43; with a lead of 15 or more, 32 of 35. Stock small: 36, 31 of 34.
  Telling English from Greek: about 90% of 14 s pieces (42 of 48 English; 38 and 35 of 40 Greek).
- **Listening:** Settings › "Also follow English" (`liveEnglish`, off by default). `LineFitter` tries lines in both languages and gives the language
  (`lean`); `LiveListener.english` sets Whisper's language; `LiveSession.inEnglish` has a second tracker per service, whose place is carried to the Greek.
  Off, nothing changes.

**Next, in this order**
1. Hear how the new build did in church. With Settings › "Keep Live listening for training" on, `live.json` shows what was heard, the places and the taps.
2. The first place is slow: in the simulator it took 59 to 82 s, and words arrive 30–60 s late. Measure it on the phone. Listening to 12 s at a
   time instead of 24 looked better from a cold start (part right about 45% against 39%, 14 clips) but hasn't been tried in the app.
3. Load the day's alternatives in the other slots (`fills[slot].alts`: apolytikia, kontakion, epistle, Gospel), as is now done for the antiphons.
4. Feast-day antiphon refrains and Bright Week's antiphons: they need a service book; don't guess the text.
5. Expect the prayers of the faithful aloud: they are marked silent, but many priests read them.
6. "What's next" notes at the forks, for Randall to correct first; shown only when Lalia is sure of the place.

**Hearing the words better (measured 27 Dec, evening; nothing built or trained yet)**
- Words heard right in the tagged lines, 9 Oct / Evia: stock small 27 / 41%, small-2 46 / 62%, lora-4 59 / 71% (`exp/heardwords.py`).
- **Echo:** 20 half-minute pieces, clean → simulated church echo and noise: small-2 44 → 22%, lora-4 50 → 29% (`exp/echo.py`). Training
  has only had speed changes, so add echo and noise (small-3; ask before training).
- **Fit the known lines to the sound** instead of transcribing (`exp/fit.py`): small-2 scores each line's words given the audio, minus their
  score given silence. Right line first out of about 535, no timing or order used: clean 55 → 75%, echo 40 → 80%; in the top five 95% for both.
  Only 20 pieces, each starting exactly at a line; on the phone it must also work mid-line and score only the lines nearby.

**Fitting lines: ON THE PHONE since 27 Dec, 23:11.** No report from a real service yet. `LineFitter.swift`, `LiveSession.linesToFit`/`fitted`, `tools/fit_coreml.py`.
- Whole held-out services, clean sound (`exp/loopfit.py`), words only → fitting up to 48 lines every 6 s, lead of 15: right part 9 Oct 90 → 92%,
  Evia 87 → 92%; right line 54 → 57, 56 → 57; longest in the wrong part 82 → 88 s, 257 → 57 s. With about 80 lines: 96 / 93%, 59 / 58%, 20 / 57 s.
  Leads of 13 to 22 are alike on 9 Oct; on Evia 15 to 22 help and 13 or less doesn't. The rule was chosen on these same two services, so expect less elsewhere.
- Speed: the first companion model took 38 s a look on the iPhone. Rebuilt (encoder's work done once, not eight times; Neural Engine only: 0.025 s for
  eight lines on the Mac). On the iPhone 16: 0.4–0.7 s for 48 lines, every 6 s; first load after installing 71 s + 15 s. So about 80 lines a look
  (`fitLines`), which scored better, should be affordable: next step. Battery not measured. Leaving out the blank audio frames halves the clear fits: don't.
- **Accident:** `devicectl … copy to --remove-existing-content true` wiped the app's whole storage on the phone. Never use it. App and small-2 were put back
  from `LaliaData/backups/before-line-fit-2026-12-27` (the version before fitting, to go back to); Randall had no recordings in it. The version on
  the phone is in `backups/line-fit-on-phone-2026-12-27`.

**Build 5 (28 Dec): the speech model is now inside the app** (`Lalia/Resources/WhisperModel`, 615 MB, ignored by git; copy it from
`LaliaData/models/small-2/coreml/small-2`). It is used before any model in Documents, so a new model means a new build. The app is 640 MB, the .ipa 488 MB.
Tested on the iPhone 16 with the litany clip, Release settings: first load 33 s + 15 s for line fitting, 0.6–0.8 s a look, right part 164 of 182 s.
Older iPhones untested. Archive: `build/Lalia-5.xcarchive`, copy in `LaliaData/backups/build-5-2026-12-28`. Upload with xcodebuild
`-exportArchive` and `destination` = `upload`. Cloudflare (`tools/upload-worker`) only receives recordings; nothing serves the model.

**Questions for Randall about their parish:** a refrain that comes back between verses, or a long psalm straight through? A litany for the catechumens?
Where is the sermon? Are the long prayers read aloud?
**Decided:** no learning from taps for now. No online model, and no voice recognition of priest, deacon and choir.
**Out of date:** the diagram "How Lalia finds your place" (https://claude.ai/artifact/Ra8AW2Ban2LbnELcVNke6u) still shows the rules from before the marker.

## Where things stand

- **Default pre-tagging model: lora-4** (`~/Lalia/LaliaData/models/lora-4`; tied with lora-3 on accuracy, more confident; see Results), set in `tools/transcribe.py` (`DEFAULT`).
  - For one run with another model: `LALIA_WHISPER_MODEL=stock` (or a model folder path) before the command.
  - lora-1 and lora-2 are still in `~/Lalia/LaliaData/models`.
- **Approved recordings used for training:**
  - 27/09 Liturgy (hM2K7jPZGWw)
  - St Stylianos (QmnrQrMwPRE)
  - Prousiotissa 23-8-2026 (DL-kOt3bqJ8)
  - Earlier recordings and the hymn videos
- **Review page:** `tools/.venv/bin/python tools/review.py`, then http://127.0.0.1:8765. If a file was edited directly, reload the page before tagging, or the open page can overwrite the edit.
- **"Outside the service" stretches** (Orthros before the Liturgy) are set by hand for now, as `"outside": [{"t0":…, "t1":…}]` in the recording's `transcript.json`. Words heard there are ignored when matching.
- **Backups and edit log:** `~/Lalia/LaliaData/backups/`, `~/Lalia/LaliaData/edits.jsonl`.

## Results

These count sentences within 3 s of your tags.

**Prousiotissa, which no model trained on.** It was pre-tagged by lora-2, which slightly favours lora-2.

| Model | Agrees with your tags | Placed wrongly | Sentences found |
|---|---|---|---|
| stock | 114 of 247 (46%) | 13 | 131 |
| lora-2 | 164 of 247 (66%) | 21 | 213 |
| lora-3 | 167 of 247 (68%) | 20 | 219 |

**27/09, Liturgy only.** lora-3 can't be scored on it, because it trained on it.

| Model | Agrees with your tags | Placed wrongly |
|---|---|---|
| stock | 56% | 13 |
| lora-1 | 45% | 32 |
| lora-2 | 81% | 17 |

**lora-3 training.** Validation loss went from 1.496 to 0.387 and was still improving at the end, so it isn't memorising. When a LoRA model places a sentence, it's right about 89% of the time, the same as stock. It just finds far more.

**By part, on the two test services (no model trained on them; day texts counted).** `eval_model.py` prints this under each score.

| Part | Evia lora-3 | Evia lora-4 | 9 Oct stock | 9 Oct lora-3 | 9 Oct lora-4 |
|---|---|---|---|---|---|
| Litanies | 87% | 83% | 18% | 71% | 76% |
| Readings | 91% | 91% | 38% | 92% | 96% |
| Priest's prayers | 93% | 95% | 53% | 74% | 78% |
| Short hymns | 92% | 89% | 10% | 40% | 42% |
| Long chant | 18% | 14% | 44% | 56% | 59% |
| **All** | **82%** | **80%** | **29%** | **66%** | **70%** |

lora-3 and lora-4 are tied overall (Evia was pre-tagged with lora-3, 9 Oct with stock). Long chant is the weak spot on Evia; litanies and short hymns on the weekday service.

**Lessons:**
- **Fair test recordings.** Score models on recordings they never trained on, and pre-tag those with the stock model.
- **Better data beats more training.** lora-3's gain came from the two newest tagged recordings.

## Commands

```
# train (ask first: under an hour to several hours)
tools/.venv/bin/python tools/train_lora.py --name lora-N --test <held-out recording id> \
    --batch 8 --epochs 4 --rank 16 --alpha 32 --lr 1.5e-4

# score a model on a held-out recording
tools/.venv/bin/python tools/eval_model.py ~/Lalia/LaliaData/work/<recording folder> --model base
tools/.venv/bin/python tools/eval_model.py ~/Lalia/LaliaData/work/<recording folder> --model ~/Lalia/LaliaData/models/lora-N
```

## Plan for a better model that runs in Lalia

There are two jobs: making the model more accurate, and making it small enough for a phone. Train the accurate model first, then use it to train the small one.

### 1. Your part: tagged recordings

- **A test set of 2–3 Liturgies, never trained on.** Start with the next download. Pre-tag it with stock (`LALIA_WHISPER_MODEL=stock`) so the test is fair to every model.
- **Variety:**
  - Parishes as well as monasteries.
  - Single chanters and polyphonic choirs.
  - Weekday Liturgies, St Basil, feast days.
- **Weak sections first:** the Anaphora, the Cherubic Hymn, Communion Hymns and festal hymns. Litanies are already easy.
- **About 10–15 more Liturgies.** Score each new model on the test set to see whether it's still improving.

### 2. A phone-sized model

The current large-turbo model is too big for the app: about 1.6 GB, or around 0.5 GB compressed. It would run only on recent iPhones and drain the battery.

- **Fine-tune whisper-small,** about 150 MB compressed, which runs on most iPhones in real time.
- **Use lora-3 to teach it.** lora-3 pre-tags many untagged YouTube Liturgies automatically. Keep only the confident, well-matched parts, then train whisper-small on those hours plus your hand tags. Your tags stay the gold standard and the test.
- **Convert it for the iPhone with WhisperKit (Core ML).** Test the conversion early with stock whisper-small.

### 3. The live feature

- **A live tracker.**
  - Today's matcher sees the whole recording at once. Live, it only has what it has heard so far.
  - It also knows the order of the service and what normally comes next.
- **A live replay test.** It plays a test Liturgy as if live and measures:
  - The % of time Lalia shows the right place.
  - How quickly it catches up after a section starts.
  - How fast it recovers after a sermon or an unfamiliar hymn.

### Order

1. You download the next Liturgy (test only). Pre-tag it with stock. Add "test only" and per-section "checked" marks to the review page, so only checked sections train.
2. Build the live replay test and a first live tracker, and test them with lora-3.
3. Test the iPhone conversion with stock whisper-small.
4. You keep tagging. Train whisper-small from lora-3's work, score it with the replay test, and put it in Lalia.

**Small improvements offered but not built yet:**
- An "outside the service" button on the review page.
- Oversampling your hand corrections in training.

**Ask before starting any training run.**

## The day's own texts (added 26 Nov 2026)

- `tools/texts/build_days.py` builds the calendar: for each date, what fills each changing part of the Liturgy. The app's "Today's Liturgy" screen shows it.
- `tools/daytext.py` adds a recording's own day texts to the matcher: readings, apolytikia, kontakia, prokeimena, festal antiphons and Communion Hymns. It also adds the general readings for a Theotokos feast, a hierarch, a martyr and so on.
  - **The date** comes from the title, or from `"date": "YYYY-MM-DD"` in the recording's info.json.
  - **The keys** are `day.<AGES ID>`. The fixed text keeps its keys, so existing tags are unaffected.
- **Training and scoring leave the day texts out for now** (`MT.USE_DAY = False` in train_lora.py and eval_model.py), until they've been checked on the page.
- `tools/texts/check_days.py` writes `~/Lalia/LaliaData/day_evidence.json`: what was sung in each dated recording, against what the calendar predicted.
  - **The first run:** every ordinary Sunday and saint's day matched the calendar.
  - **The exceptions:** all four patronal feasts used the patron's readings instead: Prousiotissa (Theotokos), Thessaloniki (hierarch), and St Stylianos (monastic). The general texts caught them.

### Patronal feasts, guessing dates, day texts in training (26 Nov 2026)

- **Patronal feasts:** the calendar's Epistle and Gospel now include, as alternatives, the general readings for a church's own feast: Theotokos, hierarch, martyr, monastic, apostle, unmercenary.
- **Guessing dates:** `tools/texts/guess_date.py <recording> [--apply]` dates a recording from the readings and tone heard.
  - Years with the same Pascha fit equally well, so it takes the most recent.
  - `--apply` writes `"date"` and `"date_source"` into info.json, after a backup.
  - **NYC (SXfOzEm8e5U) → 30 Oct 2022**, the 6th Sunday of Luke: Gal 1:11–19, Luke 8:27–39, tone 3.
  - **Past years for the tools** are built with `build_days.py --from 2015-01-01 --to 2025-12-31 --out ~/Lalia/LaliaData/days`. daytext reads them; the app ships only 2026–27.
- **Day texts in training:**
  - Approving on the review page now records `"day_texts"` in tags.json when the page showed the day's texts. Only those recordings train on their readings and hymns.
  - Recordings approved before this keep them out. To add them, reopen, check the day sections, and approve again.
- **Test only:** `TEST_ONLY` in train_lora.py lists recordings never trained on. Evia (9CiA4NqtVI4) is there.

## Live tracker and replay test (28 Nov 2026)

- `tools/live_track.py` is the live "where are we" tracker.
  - It's the matcher's forward pass only, so it knows only what it has heard so far.
  - Each heard word updates a score for every text word, in about 0.05 ms per word.
  - The shown part changes only when another part leads by `MARGIN`, and a jump further ahead than
    `PACE` words/s allows needs more evidence.
  - The template (learn.py) guesses the next part during chant Whisper can't hear.
  - It's small enough to port to Swift for the app.
- `tools/live_replay.py <recording> [--transcript F] [--timeline]` replays a tagged recording as if
  live, 2 s behind, using Whisper's words only.
  - It reports the % of sung time it showed the right part, catch-up per part, and recovery after
    breaks.
  - It also reports the offline matcher on the same words, as a ceiling.
  - Day texts are scored as the fixed part they belong to.
- **Results with the defaults** (skip 0.005, margin 1, pace 1, cost 0.05; grid-searched on 7 recordings):

| Recording | Live | Live + guess | Offline |
|---|---|---|---|
| Prousiotissa (lora-3, held out) | 72% | 74% | 90% |
| Thessaloniki (lora-3) | 77% | 78% | (truth = its pre-tag) |
| Athens 30/08 (stock) | 59% | 64% | 64% |
| 27/09 (stock) | 78% | 84% | 88% |
| NYC (stock) | 82% | 92% | 85% |
| Athens 2024 (stock) | 74% | 76% | 64% |
| ZVNm (stock) | 57% | 63% | 67% |

Median catch-up is 1–4 s.

**Weak spots:**
- Sung hymns with few heard words: the Trisagion, the Cherubic Hymn, the Communion Hymn.
- Litanies whose petitions recur in later litanies.
- **Added 28 Nov: the Litany of the Catechumens and the Litanies of the Faithful** (sections
  `catechumens`, `faithful`, in Chrysostom and Basil, from common.lit macros `dl-catechumens`,
  `dl-faithful`). They follow oodegr.com's text, in polytonic spelling. The silent prayers are
  rubrics.
  - The Anaphora gained the deacon's «Καὶ ὧν ἕκαστος κατὰ διάνοιαν ἔχει…». Every Anaphora word
    from 244 on (Basil 264) moved up 10. Every recording's anchors, ends, unlinked marks and tags
    were renumbered: 606 anchors checked, all still on the right word. Backups are in
    ~/Lalia/LaliaData/backups/*-pre-diptychs-*.
  - The tracker treats the new litanies as optional, since many parishes omit them. The replay test
    scores them as the Fervent Litany, as the older tags named them.
- **A jump back** (`JUMP` = 16) lets the tracker escape a wrong early place, such as Orthros
  litanies taken for the Liturgy's.
- **Mean right part across the 7 recordings is now 73%:** Prousiotissa 77%, Thessaloniki 78%,
  Athens 30/08 59%, 27/09 83%, NYC 83%, Athens 2024 77%, ZVNm 57%.

**Next:**
- Better use of the template for the unheard hymns.
- Test with live-chunked transcription, not whole-file Whisper.
- Port to Swift.

## The priest's prayers (29 Nov 2026)

- **New marker: `Q:` in tools/liturgy/*.lit** marks a priest's prayer often said silently. It
  becomes `"q": 1` on the block. The app shows it smaller, labelled "Priest · often said silently".
- **Prayers added, all checked word for word against oodegr.com:**
  - **Both Liturgies:** the three Antiphon prayers, the Entrance and Trisagion prayers, the prayer
    before the Gospel, the Fervent Litany prayer, and «Πρόσχες».
  - **Chrysostom only:** the Prayers of the Catechumens and of the Faithful, the Prothesis prayer,
    the whole Anaphora, the Diptychs, «Σοὶ παρακατατιθέμεθα», the bowing prayer and the Thanksgiving
    prayer.
- **St Basil's own prayers are still rubrics.** They differ from Chrysostom's.
- **Also added:**
  - The daily Antiphons' psalm verses.
  - «Αὕτη ἡ ἡμέρα» and «Εὐλόγησον, δέσποτα, τὴν ἁγίαν εἴσοδον».
  - The bishop's «Κύριε, Κύριε, ἐπίβλεψον».
  - The departed at the Great Entrance.
  - The Church of Greece petition «Ὑπὲρ τοῦ εὐσεβοῦς ἡμῶν ἔθνους…» in every Great Litany.
  - The full Greek Dismissal.
  - «Δόξα… Κύριε, ἐλέησον (γ΄)· Δέσποτα ἅγιε, εὐλόγησον».
- **Renumbering:** `tools/migrate_words.py <old liturgy.json>` renumbers every tag after a text
  change, lining words up by sound. All 2,843 hand tags were checked and are still on their words.
  Backups are in ~/Lalia/LaliaData/backups/*-pre-text-*.
- **Matcher:**
  - **Quiet prayers are matched in a second pass,** against heard words the first pass left, even
    inside your tagged stretches, because the priest reads them over the choir. They need 4 or more
    words, 40% of the sentence, and one compact stretch.
  - **A form (Antiphons or Typika) is chosen only by the sentences it doesn't share** with the
    other form.
- **Athens 30/08:** matched lines rose from 277 to 331 of 531. What's left is mostly the sermon,
  the announcements, the pre-Liturgy «Βασιλεῦ Οὐράνιε», and the hierarchical commemorations by name.
- **Live replay mean: 73%,** unchanged.

## Teacher pool (`liturgyaudio/teacher/`)

Untagged services for lora-4 to pre-tag; only confident stretches will train. About 50 h audio, 2026-11-29.
`liturgyaudio/hold/` holds services from the same church as a test service, kept out of training so the
test stays fair: 7/9, 23/9 and 26/11/2026 from Agios Dimitrios (YouTube @in-ad), the church of the
9 Oct test service (dc4SWAuP0tk). They can train once there's a third test service from another church.

### Teacher pool: first run and export (30 Nov 2026)

- **Pre-tagged:** 33 files with lora-4 overnight (`teacher_pretag.py`), log in `~/Lalia/LaliaData/teacher/log.txt`.
  6,347 sentences placed, 5,403 scored ≥ 0.8.
- **Skipped:** Presanctified services (`"exclude": "presanctified"`); no text for them yet.
- **Dates:** titles now read "2026 05 19", "05 ΑΠΡ 2021" and "November 29, 2026". Set by hand:
  Patras Achaean Saints 2026-11-29, «Δευτέρα του Αγίου Νεκταρίου» 2026-11-09 (year assumed).
- **How good the labels are** (`teacher_precision.py`, the teacher run on the two test services):
  - Lines at score ≥ 0.8 say what you tagged at that time **97%** of the time (0.9: 98%, all: 96%).
  - Placed at the same spot as your tag: 87%, at every cutoff. Most misses are the same words sung
    elsewhere (Orthros litanies and apolytikia, Psalm 102 in the Six Psalms, repeated petitions),
    which is still right for teaching Whisper to hear.
  - Weakest: long chant (13 of 23 right at ≥ 0.8).
- **Export:** `export_dataset.py --teacher [--min-score 0.8] [--day]` → `~/Lalia/LaliaData/dataset/teacher.jsonl`,
  train_lora.py's 30-s window format with `"teacher": true`. Only sentences ≥ 0.8; the audio of
  every other sentence is kept out of the windows; day texts left out unless `--day`.
  First export: 2,114 windows, **9.4 h**, 29 services.
- **Next:** train whisper-small on hand tags + teacher.jsonl (ask first).

## Greek order of the Sundays of Luke (30 Nov 2026)

`calendar_gr.greek_sundays()`; the calendar used to count straight through, so late-November to
February Sundays had the wrong Gospel (e.g. 29/11/2026 showed the 10th of Luke; parishes read the 13th).
- 1st–9th in order; then the 13th (and 14th if room); the 10th is always the Sunday before the
  Forefathers, which is the 11th.
- After the Sunday after Theophany (14 Jan when 7 Jan is a Sunday): the 12th, an unread 14th, the
  15th (Zacchaeus), then Matthew counted back to the 17th (Canaanite) before the Publican. With few
  Sundays: 15th first, then 12th, then 17th Matthew.
- Checked against 34 Sundays in Greek parish listings, 2020–2026. Day files rebuilt (app 2026–27 and
  ~/Lalia/LaliaData/days 2012–25); backups in ~/Lalia/LaliaData/backups/days-pre-luke-*.

## Phone model: setup (30 Nov 2026)

- **iPhone conversion works.** whisperkittools converts whisper-small to Core ML (`~/Lalia/LaliaData/coreml/openai_whisper-small`,
  encoder 170 MB + decoder 293 MB, float16) and `whisperkit-cli` (Homebrew) transcribes with it on this Mac.
  - The converter lives in its own venv, `tools/.venv-coreml` (it pins torch 2.5 / transformers 4.53).
  - Its compile step needs Xcode's `coremlcompiler`; xcode-select points at the Command Line Tools, so
    `to_coreml.py` sets `DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer` itself.
- **Training whisper-small:** `train_lora.py` gained `--base small` (mlx-community/whisper-small-mlx), `--full`
  (every weight trains; alignment heads stay fixed), `--teacher` (adds teacher.jsonl, test recordings kept out) and
  `--speed 0.1` (half the windows played 0.9–1.1× as fast, pitch moving with it). Defaults are unchanged, so
  large-turbo LoRA runs as before.
  - Dry check: 1,139 hand windows (5.7 h) + 2,114 teacher windows (9.4 h); about 14 GB peak at batch 8.
- **To the iPhone:** `tools/.venv-coreml/bin/python tools/to_coreml.py ~/Lalia/LaliaData/models/<name>` writes
  `<name>/hf` (Hugging Face checkpoint) and `<name>/coreml/…` (compiled for WhisperKit).
  `to_coreml.py --check` confirms the MLX → Hugging Face step reproduces OpenAI's whisper-small.
- **Baseline:** `~/Lalia/LaliaData/models/small-stock` is stock whisper-small in MLX form, for `eval_model.py`.
- **Stock whisper-small, scored (eval_model.py, small-stock):** 9 Oct 37% (stock large 29%, lora-4 70%);
  Evia 55% (lora-4 80%). Long chant is its weakest part (28% / 11%).
- **On the iPhone 16 (iOS 27.2.1), stock small through WhisperKit:** 60 s clips in 2.6–13.6 s (0.04–0.23× real
  time); about 600 MB memory; first load 32 s (Core ML specialises once, then it's cached).
  - **Debug-only "Whisper Test" screen:** Settings › Developer. It reads models from the app's Documents/whisper/models/<name>
    and clips from Documents/whisper/clips, and writes Documents/whisper/bench-<name>.json.
  - **Copy files over:** `xcrun devicectl device copy to --device <id> --domain-type appDataContainer
    --domain-identifier com.randallmeister.lalia --source <folder> --destination Documents/whisper`
    (DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer).
  - **Run without taps:** `xcrun devicectl device process launch --device <id> --terminate-existing com.randallmeister.lalia
    -whisperBench <name|all>`.
  - **WhisperKit 1.1.1** is a Swift package in project.yml (XcodeGen).

### Next data step: hand-tagged hymn collections (agreed idea, 1 Dec 2026)

The teacher can't label sustained chant, so the weak parts (Cherubic Hymn, Communion Hymn, Trisagion, «Ἄξιόν ἐστιν»,
«Σὲ ὑμνοῦμεν») can only improve from hand tags. Plan:
- **Many performances, one text:** e.g. 20–30 Cherubic Hymns from different churches, tones and composers, Byzantine and
  polyphonic; standalone YouTube videos are fine.
- **Phrase marks every 10–20 s,** so each ≤ 28 s training window has its own text.
- **Mixed into normal training, repeated 2–3×,** never trained alone. Keep 3–4 performances held out to test.
- **Possible tool:** a "tap along" mode on the review page (the text is known; tap as each phrase begins).
- Also possible: per-section "checked" marks, so only hand-checked sections of a service train.

### Orthros before the Liturgy (1 Dec 2026)

The teacher pool has no "outside" marks, so lines the Orthros shares with the Liturgy (litanies, the apolytikion) can be
placed at Orthros times.
- **For training:** harmless. The audio and text still agree, and lines at ≥ 0.8 are 97% right at that moment.
- **For the live tracker:** it does matter.
- **Proposed fix:** detect «Εὐλογημένη ἡ βασιλεία» and mark everything before it as outside the service, automatically.

## small-2 (1 Dec 2026, overnight)
Teacher pool grown to 3040 windows / 13.8 h from 38 services (9 new services pre-tagged with lora-4; was 9.4 h).
Same recipe as small-1 (`--base small --full --teacher --batch 8 --epochs 3.5 --lr 1e-5 --speed 0.1`), 1876 steps, 1 h 36 min.
Validation loss 1.658 → 0.500.

| model | 9 Oct (dc4SWAuP0tk) | Evia (9CiA4NqtVI4) |
|---|---|---|
| stock small | 37% | 55% |
| small-1 | 64% | 71% |
| **small-2** | **66%** | **72%** |
| lora-3 (turbo) | 66% | 82% |
| lora-4 (turbo) | 70% | 80% |

small-2 by part, 9 Oct / Evia: litanies 75/77, readings 83/83, prayers 72/71, short hymns 33/87, long chant 56/14.
Small gain from 47% more teacher audio: more of the same teacher data has reached diminishing returns.
The remaining gap to lora-4 is mostly Evia prayers and litanies, and long chant is weak for every model.
Next gains are more likely from hand-tagged hymn collections (see above) than from more teacher windows.
Core ML: ~/Lalia/LaliaData/models/small-2/coreml/small-2 (converted, not yet on the phone).
Phone (iPhone 16, Neural Engine): 3.5–6.2 s per 60-s clip, 586 MB after load (618 peak), load 35.5 s. Litanies near-perfect; Cherubic Hymn still garbled.

## Live tab (1 Dec 2026)
Replaces the Record tab; Field Recordings moved to Settings › Recording.
- **Live replay with small-2's transcripts:** right part 77% (9 Oct) and 79% (Evia), against lora-4's 79% and 85%.
- **Code:**
  - `Lalia/Live/LiveTracker.swift` is a Swift port of `live_track.py`, with the same constants. Keep the two in step. The template guess isn't ported yet.
  - `LiveText` is the service as sung on the day, with the day's slot texts, cut into sentences.
  - `LiveListener` is mic → 16 kHz → WhisperKit every 1.5 s over a window of up to 24 s. Words are confirmed when two passes agree.
  - `LiveSession` runs one tracker per service until one leads (score ≥ 3, today's service +0.5, a switch needs a lead of 2). It smooths the place: glides at the recent pace, and jumps only after 3 agreeing words.
- **Translations:** `Resources/Data/translations/en.json` and `el.json`. Keys come from `tools/live_keys.py <service>` (`--template en` adds empty keys).
- **Model:** loaded from the app bundle `WhisperModel/`, or from Documents/whisper/models (small-2 preferred). Shipping it to users still needs a plan: bundle about 470 MB, or download on first use.
- **Debug launch args:**
  - `-liveDemo chrysostom.great-litany[,creed]` simulates hearing the text, with no model needed.
  - `-liveFile litany.wav` plays a clip from Documents/whisper/clips.
  - `-liveLog YES` prints the tracker's decisions.
  - With devicectl, put `--` before app arguments, or `-liveLog` is read as devicectl's `-l`.
- **Phone test, litany clip:** followed word by word, 2–3 s behind.

## Vespers and Orthros texts, and choosing a service in Live (1 Dec 2026)
- **Daily texts:** `tools/texts/hours.py` (called by build_days.py) adds Vespers and Orthros maps and daily fills from AGES. Each date's record carries `vespers` (sung the evening before) and `orthros`. texts.json is now 8.5 MB.
- **Not yet covered:** feast-day Vespers Old Testament readings (AGES links only 7 dates), katavasiae (AGES has titles only), and the Triodion/Pentecostarion's own orders.
- **General apolytikia** («Κανόνα πίστεως» + the saint's name, 50 days) are now assembled. The Liturgy was missing them too, e.g. St Nicholas.
- **Day page:** a Vespers / Orthros / Liturgy picker (`-demoDayService vespers`).
- **Live, service choice:** Auto / Vespers / Orthros / Liturgy on the start screen. While following, the service pill is a menu. `-liveChoice vespers` for tests.
- **Live, which services it listens for:** after noon it uses tomorrow's record for Vespers, with Vespers getting the head start from 2 pm. The Presanctified is only tracked on days it is served.
- **Tracker fix, PERSIST = 12** (live_track.py and LiveTracker.swift): switch parts once elsewhere has led by MARGIN for 12 heard words.
  - Without it, a mid-service start never left the first place: a jump back trails the true place by exactly JUMP.
  - Replay right part with small-2: 77→79% (9 Oct), 79→82% (Evia).
  - With lora-4: 79→81% (9 Oct), 85→80% (Evia).

## Walking in mid-service (1 Dec 2026)
- **Test:** `tools/walkin_test.py [model] ['{"knob": value}']` replays both test services from start points every 4 minutes (41 walk-ins).
  - Metrics: seconds from the first hearable part (litany, reading, short hymn) to the right part (`hearable_to_right_s`), and seconds a wrong part was on screen in the first 5 min.
  - These are new fields in live_replay.py.
- **New rules** (live_track.py and LiveTracker.swift):
  - `SHOW_MIN = 4`: show nothing until about four well-heard words.
  - `COLD_PERSIST = 4` for the first 80 words after that; then `PERSIST = 12`.
- **small-2 results:**
  - Hearable→right: median 9 s, mean 30→25 s; walk-ins over 20 s: 13→10.
  - Wrong part on screen: 39→23 s.
  - Full-service right part unchanged (79% / 82%).
- **What's left is walk-ins during long chant or a sermon:** there are no words to match, so it waits.
- **Listening hints** (`LiveSession.Hint`) tell the user why it's waiting, from loudness and words per second:
  - chant: sound, under 0.6 words/s;
  - speech: words that match no text;
  - quiet.
  - With "Probably still in X" when it was already following.

## Long chant, parish mode, training capture (2026-12-01)

- **Part lengths** (`tools/live_durations.py` → `Data/live/durations.json`): median seconds per tagged
  part from 11 whole services (e.g. the Cherubic Hymn 300 s, Trisagion 204 s, Anaphora 543 s).
  Untimed parts are estimated from their word count and role; a part the choir sings alone is
  estimated at 1.18 s/word. Rerun it as more services are tagged.
- **Long chant** (`LiveTiming`, `LiveSession.updateChant`): while the hint is "chant", the view
  shows the whole part with a progress bar by time. Jumps to other parts need 6 agreeing words instead
  of 3, except to the next part. Once the part runs 10% past its usual length, it names what usually
  comes next, and 1 word is enough to move to any of the next 3 parts. Tapping a line puts the
  tracker there (`LiveTracker.place`); later words carry on from that place.
- **Parish mode** (`ParishLink`, `tools/parish-relay`, a Cloudflare Worker with Durable Objects):
  the leader's phone sends `ParishSnapshot` (the sentence key and word, plus the chant progress), and
  followers rebuild the same text from the service and date. Tested locally with `wrangler dev`; not
  yet deployed.
- **Training capture** (`LiveCapture`, Settings › "Keep Live listening for training", off by default):
  - Live listening is saved as a Field Recording (`source: "live"`), with `live.json` containing the
    heard words, the places it followed (sure or lost), the lost stretches of 20 s or more, and taps.
  - The parts it was sure of become timed tags.
  - `fetch_uploads.py` copies `live.json` into the work folder and lists the lost stretches to tag
    first.

## The app's own Live logic, tested (2026-12-01): tools/swift_replay.py
- `swift_replay.py` runs the phone model's heard words for a tagged service through the real Swift
  `LiveSession` in the simulator (`-liveReplay`, `-liveDate`), as fast as it can (about 1–4 min per
  service), and scores right part per second against the tags. **Use this for Live changes now.**
  `live_replay.py` tests only the Python tracker, which has no service choice or session smoothing.
- Right part on the two test services, Auto, small-2 words (9 Oct / 22 Nov):

  | version | 9 Oct | 22 Nov |
  |---|---|---|
  | before (ranked by total score) | 69% | 33% |
  | ranked by the score gained over the last 150 words | 65% | 63% |
  | + only plausible services (by hour; St Basil and the Presanctified only on their days) | 68% | 77% |
  | + frequent words count less (rejected) | 55% | 74% |
  | + stricter jumps during long chant (no effect; removed) | same | same |

- On 22 Nov, Auto had followed Orthros for 2 h 20 min of the Liturgy: services were ranked by their
  total score, which only grows, so a service that led early (Orthros shares the litanies) stayed ahead.
- The view no longer moves through a chant by time; the chant card only reports the elapsed time.
- In zsh, `--args $a` passes "-x NO" as one word: pass launch options as separate words.

## "The Liturgy started at…" (26 Dec 2026)
- **In the app:** the Live tab asks when the Liturgy started (a time, or minutes ago) and shows the parts it probably is by
  now (`LiturgyClock.swift`, `LiturgyStartViews.swift`). While Lalia is still looking, tapping one starts there. Saying a start
  also makes Auto follow only the Liturgy. Debug: `-startedAgo 35` (`-1` clears it), `-startSheet YES`, `-liveDemo silence`.
- **The table:** `tools/live_timeline.py` → `Data/live/timeline.json`, from the 11 whole tagged services. Rerun it as more are
  tagged; `--check` tests each service against the others.
- **How good it is (each service against the others):** the range holds the right part 89% of the time (88% / 83% with the start
  5 min early / late) and is 5.4 of 17 parts wide. The likeliest part alone is right 30% of the time.
- **Not fed into the tracker.** Tried first in 80 simulated walk-ins (one every 2 min, both test services, small-2): right within
  60 s went from 55% to 56% with an exact start, and down to 50-51% with it 10-15 min off. The clock helps when there are no words.
- **Bigger model for the first 90 s** (lora-4's words, then small-2's): right within 60 s 61%, against 55%.

## Following along (26 Dec 2026)
Replaces the first version of "Keeping time" from the same day, which waited 4 s and could miss a whole burst of words on a phone, so the
place stuck. All in `LiveSession` (`Marker`, `advance`, `confirmations`, `updateDrift`) and `LiveTiming`.
- **One marker** runs along the text all the time, at 0.8 × the usual pace. Recognised words correct it: by speed (up to 60%) from 6 s
  ahead to 2 s behind; further behind in the same part it goes there; anywhere else takes 3 agreeing words, counted one by one. It waits
  only when the words heard aren't this text, or in real silence. Alone it crosses into one more part at most (optional ones: see below).
- **Part order and elapsed time:** one word is enough to move to the next part once this one has had 80% of its usual time. Leaving a slow
  chant (Cherubic Hymn, Trisagion, Communion) before half its time takes ten: garbled chant sounds like later parts.
- **Part lengths:** `live_durations.py` counted only *tagged* seconds (one Cherubic Hymn: 140 of 830 s). `whole` is now the time until the
  next part begins, for eight parts.
- **Line by line** (`live_lines.py` → `lines.json`): each line's usual time from its syllables, who says it, its part and how long that very
  line took before; then this service's own pace for each role. Typical error 1.46× → 1.28×.
- **Loops:** words that repeat the same 1–6 words more than three times running are ignored (`withoutLoops`). The "faint" test clip failed
  because of these, not its volume: it fails the same way at normal volume.
- **Silent prayers and optional parts:** the marker used to stop dead if a word put it in a prayer marked silent (no usual time, so no clock and
  no "gap"): about 9% of the time. It now reads on through at 0.18 s a syllable and goes by words there. At a part that may be left out it
  waits 10 s longer, then goes on to the next that all do. Simulated: stuck ≥10 s 8.8 → 5.6% (nine tuning services), 8.2 → 3.7% (held out).
- **Earned scrolling:** after 30 s of good following it scrolls on by time for up to 60 s, even in silence or when the words don't match. No
  difference in replays (which have no silence), at any setting from 15 to 60 s; it is there for quiet moments in church.
- **The view** scrolls steadily towards the next line (`Drift`) instead of line by line: moving 98% of the time in the demo, was 31%.

**Test fairly:** the app ships tables made from all 11 services, so score the held-out two with `--exclude dc4SWAuP0tk 9CiA4NqtVI4 --out …` tables,
`-liveDurations` and `-liveLines`, and pass `-liveChoice liturgy` (a start time saved in a simulator chooses the Liturgy by itself).
`-liveBurst 5` delivers words in bursts, as a phone does. `spellings.json` is still learned from every service.

**Through the app,** bursts, held-out tables, 9 Oct / Evia: right part 74 / 80% before part order, 82 / 80% with it; exactly the right line
30 / 42% without line times, 35 / 45% with them (before the marker). Now: see the table at the top.

**Tried and left out:** pauses and voice changes to step between lines (help only when no words get through); Whisper's word confidence (+13 to −9
points by service); backing out of recent jumps; waiting for more words before the first place; line times from the teacher pool (no change);
listening every 3–4.5 s (13–42% less work, but 37–41% of the sung words caught instead of 45%, and 2–4 s later).
Never pausing when the words don't match (stuck 5.6 → 4.3%, but far ahead 21 → 24% on the held-out services). **A timer alone:** set exactly right
and left, it is within one line 85% of the time after 10 s, 68% after 30 s, 52% after 1 min, 35% after 2 and 18% after 5.

## Antiphons or Typika, and other forks (27 Dec 2026)
- **One slot, both forms** (`LiveText.addSlot`, `LivePart.form`): Live used to load only the day's first choice, so where the Typika is sung it
  had no text to follow. It now loads both, follows whichever is heard and shows only that one (`LiveSession.form`). App replays of two Typika
  services, that stretch only: right psalm 0 of 34 → 30 of 34 lines (ZVNmXFdo0Fc), 0 of 56 → 48 of 56 (Xenophontos 2019, machine tags).
- **Refrains:** liturgy.json gives each antiphon refrain once; the choir repeats it after every verse. `LiveText.withRefrains` adds the repeats
  for Live only (liturgy.json is unchanged: the tags point at its block numbers), with the weekday refrain on weekdays. Simulated, part right
  during the antiphons: 77 → 83% (tuning), 87 → 99.5% (held out).
- **Tags to distrust:** dc4SWAuP0tk, oIOfxi3Xe54 and lC9hMmE7bNg are tagged `typika-2`, but the second *antiphon* is sung (same psalm, refrain
  after each verse). Score antiphons and Typika as one part.
- **Not done:** refrains for the feast-day antiphons (no tagged service has them), Bright Week's own antiphons, hymns between the Beatitudes.
- **Catechumens' litany,** whole text compared with the transcripts of 41 services: said in 9, not heard in 30, 2 unusable. The prayers of the
  faithful, marked silent, are read aloud in at least 8. `tools/forks.py` makes the guesses and has a page for checking them.
  Randall checked the first 17 on that page (`LaliaData/forks.json`): no catechumens' litany in any, as the comparison says. They found the page
  too hard to answer from, so don't send them back to it; ask about their own parish instead.
- **Tests:** scripts, held-out tables and clips are in `LaliaData/live-tests` (README there).

## "Both" mode: Greek and English, repeated or not (28–29 Dec 2026)
- **Two modes** (Live's start screen, Settings): Mostly Greek (default; nothing below runs) and Both.
- **Which language:** the best line of each language is fitted every look. The sung one scores 40–95, the other usually 5–30. English needs a
  score ≥ 25, a lead ≥ 12 *and* the model's own guess leaning English. The guess alone (the first version) took 0–10% of Greek stretches for
  English; with both, 0 of 618 looks in three Greek services (dc4SWAuP0tk, 9CiA4NqtVI4, hM2K7jPZGWw), chosen after seeing them.
- **Change of language** (`Fork`): the start of the part, the same line and the next are all open, and the clock waits (20 s at most).
  «Κύριε, ἐλέησον» and other lines said three times or more don't settle it.
- **Doubt** (`LiveListener.doubt`): the guess says the other language but no line fits yet. Words are not trusted, the clock waits (30 s at most) and
  lines are tried around where we were at the start of the doubt and 30 s before. Needed in Merrick, whose extra petition had pulled the place on.
- **Test services** in `LaliaData/mixed-tests` (README, scripts there). Through the app in the simulator at quarter speed, about 100 s each:
  Creed repeated from the top (NY, Babylon, Charlotte, Merrick), litanies that carry on in English (Babylon, Merrick ×2), back to Greek (Merrick
  ×2): all found, 6–29 s after the change (reference times are rough). The doubt rule was tuned on one Merrick litany; the other passages were not used to choose anything.
- **Mostly Greek** after all this: identical to build 5 on both held-out services (`run8.sh`, words only).
- **Not tested:** a whole mixed service, a phone (speed, heat, battery), captions inside the app. Newburgh has few matched lines.
- **Known:** walking in, a wrong place can hold until a line fits; captions can start during a long spoken prayer before any place is found.
- **Captions** (`TalkCaptions`): iOS's sound recognition tells speech from singing; SpeechTranscriber (iOS 26, English only) writes it down.
