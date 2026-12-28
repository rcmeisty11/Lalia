#!/usr/bin/env python3
"""Turn approved recordings into training data and app sync files.

The review page runs this when you press Approve. You can also run it by hand:
  tools/.venv/bin/python tools/export_dataset.py              # every approved recording
  tools/.venv/bin/python tools/export_dataset.py <work dir>   # one recording

Writes into ~/Lalia/LaliaData/dataset/:
  clips/<recording>/NNNN.wav       one 16 kHz clip per sentence (long sentences split at words), and
                                   one per stretch whose words you marked by hand ("manual": true)
  manifests/<recording>.jsonl      text + labels for each clip (for training)
  other/<recording>/NNN.wav        stretches outside the text you labeled (sermon, hymn of the day…)
  manifests/<recording>.other.jsonl
  app/<recording>/<key>.m4a        each part of the service, full quality, with
  app/<recording>/<key>.timing.json   its Lalia sync file (only use these with the chanters' permission)
  asr/<recording>/NNN.wav          heard lines you corrected or added on the transcript page, with
  manifests/<recording>.asr.jsonl     your words and what Whisper heard (to teach a model to hear chant)
  edits/<recording>.jsonl          every change you made on the transcript page, in order
  all.jsonl                        every manifest combined (rebuilt on each export)
  asr.jsonl                        every .asr manifest combined

The teacher pool (~/Lalia/LaliaData/teacher, pre-tagged by lora-4, never checked by hand) exports apart:
  tools/.venv/bin/python tools/export_dataset.py --teacher [--min-score 0.8] [--day]
  teacher.jsonl                    30-s training windows in train_lora.py's format, "teacher": true,
                                   holding only sentences scored ≥ --min-score. The audio of every
                                   other sentence is kept out of the windows. The day's own texts
                                   (readings, hymns) are left out unless --day. Services marked
                                   "exclude" in tags.json, or not finished, are skipped.
"""
import json
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402

HOME = Path(__file__).resolve().parents[2] / "LaliaData"
WORK = HOME / "work"
DATASET = HOME / "dataset"
MIN_SCORE = 0.5      # sentences below this confidence are left out of training
MAX_CLIP = 25.0      # seconds; longer sentences are split at word boundaries
PAD = 0.15
PART_WINDOW = 30.0   # seconds per window of a whole-part recording
MIN_WINDOW = 5.0     # a shorter last piece is dropped


def clean(text):
    return re.sub(r"[⸀-⹿()\[\]]", "", text).strip()


def split_words(words, max_len=MAX_CLIP):
    """Split a sentence's timed words into pieces no longer than max_len seconds."""
    pieces, cur = [], []
    for w in words:
        if cur and w["end"] - cur[0]["start"] > max_len:
            pieces.append(cur)
            cur = []
        cur.append(w)
    if cur:
        pieces.append(cur)
    return pieces


def export(wd, quiet=False):
    wd = Path(wd)
    tags = json.loads((wd / "tags.json").read_text())
    rec = wd.name
    info = tags.get("info", {})
    audio, _ = sf.read(wd / "audio.wav", dtype="float32")
    dur = len(audio) / LA.SR

    for sub in ("clips", "other", "app"):
        shutil.rmtree(DATASET / sub / rec, ignore_errors=True)
        (DATASET / sub / rec).mkdir(parents=True, exist_ok=True)
    (DATASET / "manifests").mkdir(parents=True, exist_ok=True)

    common = {"recording": rec, "service": tags.get("service"), "tester": info.get("tester"),
              "parish": info.get("parish")}
    n_clip = n_other = 0
    seconds = 0.0
    with open(DATASET / "manifests" / f"{rec}.jsonl", "w", encoding="utf-8") as mf:
        for seg in tags["segments"]:
            if seg["kind"] != "section":
                continue
            for ln in seg["lines"]:
                timed = [w for w in ln["words"] if w["start"] is not None]
                if not timed or ln["score"] < MIN_SCORE:
                    continue
                for piece in split_words(timed):
                    a = max(0.0, piece[0]["start"] - PAD)
                    b = min(dur, piece[-1]["end"] + PAD)
                    n_clip += 1
                    name = f"{n_clip:04d}.wav"
                    sf.write(DATASET / "clips" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR,
                             subtype="PCM_16")
                    seconds += b - a
                    mf.write(json.dumps({
                        "audio": f"clips/{rec}/{name}",
                        "text": clean(" ".join(w["text"] for w in piece)),
                        "key": seg["key"], "role": ln.get("role"), "tone": seg.get("tone"),
                        "start": round(a, 2), "duration": round(b - a, 2),
                        "score": round(float(np.mean([w["score"] for w in piece])), 3),
                        **common,
                    }, ensure_ascii=False) + "\n")
        # Stretches whose words the reviewer marked by hand (sung responses, sentences the aligner
        # missed): the whole stretch is one clip with exactly those words.
        for seg in tags["segments"]:
            if seg["kind"] != "gap" or not (seg.get("text") or "").strip():
                continue
            a, b = max(0.0, seg["start"]), min(dur, seg["end"])
            if b - a < 0.3:
                continue
            n_clip += 1
            name = f"{n_clip:04d}.wav"
            sf.write(DATASET / "clips" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR, subtype="PCM_16")
            seconds += b - a
            mf.write(json.dumps({
                "audio": f"clips/{rec}/{name}", "text": clean(seg["text"]), "key": seg.get("part"),
                "role": None, "tone": seg.get("tone"), "start": round(a, 2), "duration": round(b - a, 2),
                "score": 1.0, "manual": True, **common,
            }, ensure_ascii=False) + "\n")

    with open(DATASET / "manifests" / f"{rec}.other.jsonl", "w", encoding="utf-8") as mf:
        for seg in tags["segments"]:
            if seg["kind"] != "gap" or not seg.get("label"):
                continue
            if seg.get("part") or (seg.get("text") or "").strip():
                continue      # a part of the service, or words marked by hand: exported above / below
            n_other += 1
            name = f"{n_other:03d}.wav"
            a, b = seg["start"], seg["end"]
            sf.write(DATASET / "other" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR, subtype="PCM_16")
            mf.write(json.dumps({
                "audio": f"other/{rec}/{name}", "label": seg["label"], "tone": seg.get("tone"),
                "note": seg.get("note"), "start": a, "duration": round(b - a, 2), **common,
            }, ensure_ascii=False) + "\n")

    n_win = export_part(wd, tags, audio, common)
    n_asr = export_asr(wd, audio, common)
    n_app = export_app(wd, tags) if (tags.get("part") or {}).get("mode") != "whole" else 0
    rebuild_all()
    tags["exported"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (wd / "tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {"clips": n_clip, "minutes": round(seconds / 60, 1), "other": n_other, "app_parts": n_app,
               "part_windows": n_win, "corrections": n_asr, "folder": str(DATASET)}
    if not quiet:
        print(f"{rec}: {n_clip} training clips ({seconds / 60:.1f} min), {n_other} labeled other, "
              f"{n_win} part windows, {n_app} app parts → {DATASET}", file=sys.stderr)
    return summary


def part_spans(tags, dur):
    """(start, end, part id, title) for every stretch whose part is known. A recording that is one
    part (tags["part"], e.g. a single hymn) is that part from start to end. Otherwise (a whole
    service) it's each aligned section plus each stretch the reviewer labeled as a part; touching
    stretches of the same part are joined."""
    part = tags.get("part")
    if part:
        return [(0.0, dur, part["id"], part["title"])]
    spans = []
    for seg in sorted(tags["segments"], key=lambda s: s["start"]):
        if seg["kind"] == "section":
            pid, title = seg["key"], seg.get("title") or seg["key"]
        elif seg.get("part"):
            pid, title = seg["part"], seg.get("label") or seg["part"]
        else:
            continue
        if spans and spans[-1][2] == pid and seg["start"] - spans[-1][1] < 2.0:
            spans[-1] = (spans[-1][0], max(spans[-1][1], seg["end"]), pid, title)
        else:
            spans.append((seg["start"], seg["end"], pid, title))
    return spans


def export_part(wd, tags, audio, common):
    """Cut every stretch of known part into windows (≤ PART_WINDOW s), each labeled with its part,
    for a model that follows the service. A window's own words aren't known, so windows carry the
    part label only; a single-part recording's fixed text is in its first row and part.json."""
    rec = wd.name
    shutil.rmtree(DATASET / "parts" / rec, ignore_errors=True)
    mpath = DATASET / "manifests" / f"{rec}.parts.jsonl"
    dur = len(audio) / LA.SR
    spans = part_spans(tags, dur)
    if not spans:
        mpath.unlink(missing_ok=True)
        return 0
    part = tags.get("part")
    (DATASET / "parts" / rec).mkdir(parents=True, exist_ok=True)
    if part:
        (DATASET / "parts" / rec / "part.json").write_text(json.dumps(part, ensure_ascii=False, indent=1),
                                                           encoding="utf-8")
    n = 0
    with open(mpath, "w", encoding="utf-8") as mf:
        for s0, s1, pid, title in spans:
            for a in np.arange(s0, s1, PART_WINDOW):
                b = min(s1, a + PART_WINDOW)
                if b - a < MIN_WINDOW:
                    break
                n += 1
                name = f"{n:03d}.wav"
                sf.write(DATASET / "parts" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR,
                         subtype="PCM_16")
                mf.write(json.dumps({
                    "audio": f"parts/{rec}/{name}", "part": pid, "title": title,
                    "mode": part["mode"] if part else "service", "start": round(float(a), 2),
                    "duration": round(float(b - a), 2), "position": round(float(a / dur), 3),
                    **({"part_text": part["text"]} if part and n == 1 and part.get("text") else {}),
                    **common,
                }, ensure_ascii=False) + "\n")
    return n


def export_asr(wd, audio, common):
    """Transcript lines whose words you wrote (corrected or added): the audio and the right words,
    next to what Whisper heard. Also a copy of your edit log."""
    rec = wd.name
    shutil.rmtree(DATASET / "asr" / rec, ignore_errors=True)
    mpath = DATASET / "manifests" / f"{rec}.asr.jsonl"
    if (wd / "edits.jsonl").exists():
        (DATASET / "edits").mkdir(parents=True, exist_ok=True)
        shutil.copy(wd / "edits.jsonl", DATASET / "edits" / f"{rec}.jsonl")
    f = wd / "transcript.json"
    lines = [l for l in json.loads(f.read_text())["lines"] if l["text"].strip() and l["text"] != l.get("heard")] \
        if f.exists() else []
    if not lines:
        mpath.unlink(missing_ok=True)
        return 0
    (DATASET / "asr" / rec).mkdir(parents=True, exist_ok=True)
    dur = len(audio) / LA.SR
    n = 0
    with open(mpath, "w", encoding="utf-8") as mf:
        for l in lines:
            a, b = max(0.0, l["start"]), min(dur, l["end"])
            if b - a < 0.3:
                continue
            n += 1
            name = f"{n:03d}.wav"
            sf.write(DATASET / "asr" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR, subtype="PCM_16")
            mf.write(json.dumps({"audio": f"asr/{rec}/{name}", "text": l["text"], "heard": l.get("heard") or None,
                                 "start": round(a, 2), "duration": round(b - a, 2),
                                 "source": "added" if not l.get("heard") else "corrected", **common},
                                ensure_ascii=False) + "\n")
    return n


def export_app(wd, tags):
    """One full-quality audio file + Lalia timing file per part of the service."""
    parts = {}
    for seg in tags["segments"]:
        if seg["kind"] == "section":
            parts.setdefault(seg["key"], []).append(seg)
    if not parts:
        return 0
    src = wd / "listen.m4a"
    with tempfile.TemporaryDirectory() as d:
        full = Path(d) / "full.wav"
        LA.to_wav(src, full)
        hi, sr = sf.read(full, dtype="float32")
        for key, segs in parts.items():
            a = max(0.0, min(s["start"] for s in segs) - 0.5)
            b = min(len(hi) / sr, max(s["end"] for s in segs) + 1.0)
            piece = Path(d) / f"{key}.wav"
            sf.write(piece, hi[int(a * sr):int(b * sr)], sr, subtype="PCM_16")
            LA.to_m4a(piece, DATASET / "app" / wd.name / f"{key}.m4a")
            marks = []
            for s in segs:
                for ln in s["lines"]:
                    for w in ln["words"]:
                        if w["start"] is not None:
                            marks.append({"word": w["w"], "t": round(w["start"] - a, 2), "text": w["text"],
                                          "end": round(w["end"] - a, 2), "score": w["score"]})
            marks.sort(key=lambda m: m["word"])
            # Lalia requires times to rise with word order; drop any mark that breaks that.
            clean_marks, last = [], -1.0
            for m in marks:
                if m["t"] > last:
                    clean_marks.append(m)
                    last = m["t"]
            (DATASET / "app" / wd.name / f"{key}.timing.json").write_text(
                json.dumps({"version": 1, "key": key, "marks": clean_marks}, ensure_ascii=False), encoding="utf-8")
    return len(parts)


def rebuild_all():
    with open(DATASET / "all.jsonl", "w", encoding="utf-8") as out:
        for f in sorted((DATASET / "manifests").glob("*.jsonl")):
            if f.name.endswith((".other.jsonl", ".parts.jsonl", ".asr.jsonl")):
                continue
            out.write(f.read_text(encoding="utf-8"))
    with open(DATASET / "parts.jsonl", "w", encoding="utf-8") as out:
        for f in sorted((DATASET / "manifests").glob("*.parts.jsonl")):
            out.write(f.read_text(encoding="utf-8"))
    with open(DATASET / "asr.jsonl", "w", encoding="utf-8") as out:
        for f in sorted((DATASET / "manifests").glob("*.asr.jsonl")):
            out.write(f.read_text(encoding="utf-8"))


TEACHER = HOME / "teacher"
TEACHER_MIN_SCORE = 0.8   # see tools/teacher_precision.py for how often sentences at each score are right


def export_teacher(min_score=TEACHER_MIN_SCORE, day=False):
    from train_lora import TEST_ONLY, windows_of
    keep = lambda x: x["score"] >= min_score and (day or not x["key"].startswith("day."))
    rows, skipped = [], []
    for wd in sorted(TEACHER.iterdir()):
        t = wd / "tags.json"
        if not t.is_file():
            continue
        tags = json.loads(t.read_text())
        if tags.get("exclude") or not tags.get("teacher_done") or any(x in wd.name for x in TEST_ONLY):
            skipped.append((wd.name, tags.get("exclude") or "not finished"))
            continue
        wins = windows_of(wd, keep=keep, use_day=True)
        rows += [dict(w, teacher=True, min_score=min_score) for w in wins]
        print(f"  {len(wins):4d} windows, {sum(w['duration'] for w in wins) / 60:5.1f} min  {wd.name[:70]}",
              file=sys.stderr)
    DATASET.mkdir(parents=True, exist_ok=True)
    with open(DATASET / "teacher.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    for name, why in skipped:
        print(f"  skipped ({why}): {name[:70]}", file=sys.stderr)
    print(f"teacher pool: {len(rows)} windows, {sum(r['duration'] for r in rows) / 3600:.1f} h of audio, "
          f"from {len({r['recording'] for r in rows})} services, score ≥ {min_score}"
          f"{', with day texts' if day else ''} → {DATASET / 'teacher.jsonl'}", file=sys.stderr)
    return rows


def main():
    if "--teacher" in sys.argv:
        a = sys.argv
        cut = float(a[a.index("--min-score") + 1]) if "--min-score" in a else TEACHER_MIN_SCORE
        export_teacher(cut, day="--day" in a)
        return
    targets = [Path(a).expanduser() for a in sys.argv[1:]]
    if not targets:
        targets = [d for d in sorted(WORK.glob("*"))
                   if (d / "tags.json").exists() and json.loads((d / "tags.json").read_text()).get("status") == "approved"]
    if not targets:
        print("Nothing approved yet. Approve recordings on the review page first.", file=sys.stderr)
    for wd in targets:
        export(wd)


if __name__ == "__main__":
    main()
