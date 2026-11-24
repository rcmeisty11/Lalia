#!/usr/bin/env python3
"""Turn approved recordings into training data and app sync files.

The review page runs this when you press Approve. You can also run it by hand:
  tools/.venv/bin/python tools/export_dataset.py              # every approved recording
  tools/.venv/bin/python tools/export_dataset.py <work dir>   # one recording

Writes into ~/LaliaData/dataset/:
  clips/<recording>/NNNN.wav       one 16 kHz clip per sentence (long sentences split at words)
  manifests/<recording>.jsonl      text + labels for each clip (for training)
  other/<recording>/NNN.wav        stretches outside the text you labeled (sermon, hymn of the day…)
  manifests/<recording>.other.jsonl
  app/<recording>/<key>.m4a        each part of the service, full quality, with
  app/<recording>/<key>.timing.json   its Lalia sync file (only use these with the chanters' permission)
  all.jsonl                        every manifest combined (rebuilt on each export)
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

HOME = Path.home() / "LaliaData"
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

    with open(DATASET / "manifests" / f"{rec}.other.jsonl", "w", encoding="utf-8") as mf:
        for seg in tags["segments"]:
            if seg["kind"] != "gap" or not seg.get("label"):
                continue
            if seg.get("part") and tags.get("part"):
                continue      # the whole-file part stretch: exported as part windows below instead
            n_other += 1
            name = f"{n_other:03d}.wav"
            a, b = seg["start"], seg["end"]
            sf.write(DATASET / "other" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR, subtype="PCM_16")
            mf.write(json.dumps({
                "audio": f"other/{rec}/{name}", "label": seg["label"], "tone": seg.get("tone"),
                "note": seg.get("note"), "start": a, "duration": round(b - a, 2), **common,
            }, ensure_ascii=False) + "\n")

    n_win = export_part(wd, tags, audio, common)
    n_app = export_app(wd, tags) if (tags.get("part") or {}).get("mode") != "whole" else 0
    rebuild_all()
    tags["exported"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    (wd / "tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    summary = {"clips": n_clip, "minutes": round(seconds / 60, 1), "other": n_other, "app_parts": n_app,
               "part_windows": n_win, "folder": str(DATASET)}
    if not quiet:
        print(f"{rec}: {n_clip} training clips ({seconds / 60:.1f} min), {n_other} labeled other, "
              f"{n_win} part windows, {n_app} app parts → {DATASET}", file=sys.stderr)
    return summary


def export_part(wd, tags, audio, common):
    """A recording that is one known part: cut it into windows, each labeled with the part.
    The part's text (when fixed) is in the manifest's first row and parts/<rec>/part.json; a
    window's own words aren't known, so windows carry the part label only."""
    rec = wd.name
    shutil.rmtree(DATASET / "parts" / rec, ignore_errors=True)
    mpath = DATASET / "manifests" / f"{rec}.parts.jsonl"
    part = tags.get("part")
    if not part:
        mpath.unlink(missing_ok=True)
        return 0
    (DATASET / "parts" / rec).mkdir(parents=True, exist_ok=True)
    (DATASET / "parts" / rec / "part.json").write_text(json.dumps(part, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
    dur = len(audio) / LA.SR
    starts = np.arange(0.0, dur, PART_WINDOW)
    n = 0
    with open(mpath, "w", encoding="utf-8") as mf:
        for i, a in enumerate(starts):
            b = min(dur, a + PART_WINDOW)
            if b - a < MIN_WINDOW:
                break
            n += 1
            name = f"{n:03d}.wav"
            sf.write(DATASET / "parts" / rec / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR, subtype="PCM_16")
            mf.write(json.dumps({
                "audio": f"parts/{rec}/{name}", "part": part["id"], "title": part["title"],
                "mode": part["mode"], "start": round(float(a), 2), "duration": round(float(b - a), 2),
                "position": round(float(a / dur), 3), **({"part_text": part["text"]} if i == 0 and part.get("text") else {}),
                **common,
            }, ensure_ascii=False) + "\n")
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
            if f.name.endswith((".other.jsonl", ".parts.jsonl")):
                continue
            out.write(f.read_text(encoding="utf-8"))
    with open(DATASET / "parts.jsonl", "w", encoding="utf-8") as out:
        for f in sorted((DATASET / "manifests").glob("*.parts.jsonl")):
            out.write(f.read_text(encoding="utf-8"))


def main():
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
