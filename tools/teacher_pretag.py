#!/usr/bin/env python3
"""Pre-tag the teacher pool: untagged services for lora-4 to label, kept apart from your review page.

  tools/.venv/bin/python tools/teacher_pretag.py [liturgyaudio/teacher] [--only ID]

Each audio file gets a work folder in ~/Lalia/LaliaData/teacher/ (not ~/Lalia/LaliaData/work, so it never shows on
the review page and never trains as if hand-checked). The steps are pretag.py's:
1. Convert and transcribe the file with the default model (lora-4).
2. Date it: from the title, or else guessed from the readings heard (guess_date.py).
3. Choose the Liturgy: St Basil when the day calls for it or the title says so, else St John Chrysostom.
   Presanctified services are skipped and marked "exclude": "presanctified" (no text for them yet).
4. Listen again where text is missing, then match.

Files already done are skipped, so the run can be restarted. Progress goes to ~/Lalia/LaliaData/teacher/log.txt.
"""
import argparse
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "texts"))
import daytext  # noqa: E402
import learn  # noqa: E402
import match_text as MT  # noqa: E402
import pretag  # noqa: E402
import review  # noqa: E402
import tag_service as TS  # noqa: E402
import transcribe  # noqa: E402

TEACHER = Path(__file__).resolve().parents[2] / "LaliaData" / "teacher"
SKIP = ("Psalm 134",)          # not Liturgy text: nothing to match
AUDIO = {".mp3", ".m4a", ".webm", ".wav", ".mp4", ".opus", ".ogg"}


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    print(line, file=sys.stderr, flush=True)
    with open(TEACHER / "log.txt", "a") as f:
        f.write(line + "\n")


def date_it(wd):
    d = daytext.recording_date(wd)
    if d:
        return d, "title"
    import guess_date as G
    found, tones, ranked = G.guess(wd)
    if not ranked:
        return None, "no reading heard clearly"
    top = ranked[0]
    other = next((r for r in ranked if r[0] < top[0]), None)
    if top[2] >= 0.3 and (other is None or top[0] - other[0] >= 0.1):
        f = wd / "info.json"
        info = json.loads(f.read_text())
        info.update(date=top[1].isoformat(), date_source="guessed from the readings heard")
        f.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        return top[1], "guessed"
    return None, f"no clear date (best {top[1]})"


def service_of(wd, day):
    name = wd.name.lower()
    if "βασιλείου" in name or "basil" in name:
        return "basil"
    if day:
        rec = daytext._load(day.year).get(day.isoformat()) or {}
        if rec.get("service") in ("chrysostom", "basil"):
            return rec["service"]
    return "chrysostom"


def one(src):
    t0 = time.time()
    wd = pretag.setup(src, "chrysostom")
    tags_f = wd / "tags.json"
    if "προηγιασμ" in daytext._bare(wd.name):
        # The Presanctified Liturgy has neither Liturgy's text: matching it to Chrysostom's places wrong lines.
        tags = json.loads(tags_f.read_text())
        if tags.get("exclude") != "presanctified":
            tags.update(exclude="presanctified", teacher_done=True)
            tags_f.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
        log(f"skip (Presanctified: no text for it yet) {wd.name}")
        return
    if json.loads(tags_f.read_text()).get("teacher_done"):
        log(f"skip (done) {wd.name}")
        return
    log(f"start {wd.name}")
    transcribe.transcribe(wd)
    day, how = date_it(wd)
    svc = service_of(wd, day)
    tags = json.loads(tags_f.read_text())
    tags["service"] = svc
    tags_f.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  date {day} ({how}), {svc}")
    learn.learn()
    learn._spell = None
    for k in range(2):
        if not pretag.relisten_pass(wd, f"round {k + 1}"):
            break
    view = pretag.summary(wd)
    found = [x for x in view["text"] if x["start"] is not None]
    tags = json.loads(tags_f.read_text())
    tags.update(teacher_done=True, status="auto")
    tags_f.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    log(f"  done: {len(found)} sentences placed, {sum(1 for x in found if x['score'] >= 0.8)} confident, "
        f"{(time.time() - t0) / 60:.0f} min")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folder", nargs="?", default=str(Path(__file__).resolve().parent.parent / "liturgyaudio" / "teacher"))
    ap.add_argument("--only")
    args = ap.parse_args()
    TEACHER.mkdir(parents=True, exist_ok=True)
    # Work folders go to the teacher pool; listen-again edits are logged there too, not with your edits.
    TS.WORK = TEACHER
    transcribe.WORK = TEACHER
    review.EDITS = TEACHER / "edits.jsonl"
    files = sorted(p for p in Path(args.folder).iterdir() if p.suffix.lower() in AUDIO
                   and not any(s in p.name for s in SKIP) and (not args.only or args.only in p.name))
    log(f"teacher run: {len(files)} files, model {transcribe.MODEL}")
    for p in files:
        try:
            one(p)
        except Exception:
            log(f"  FAILED {p.name}\n{traceback.format_exc()}")
    log("teacher run finished")


if __name__ == "__main__":
    main()
