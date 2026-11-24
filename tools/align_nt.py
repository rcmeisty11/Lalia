#!/usr/bin/env python3
"""Align a Greek NT reading to the SBLGNT text, word by word.

One run writes, for key nt.<book>.<chapter>:
  <key>.align.json   master file: every word with start, end, confidence
  <key>.timing.json  Lalia sync file (drop next to the recording in Resources/Chants/)
  <key>.TextGrid     open in Praat with the audio to check / fix words
  clips/ + <key>.manifest.jsonl   (with --clips) one 16 kHz WAV per verse, for ASR training

The alignment is lenient: talk before/after the chapter and skipped sentences are allowed.

Setup (once):
  /opt/homebrew/bin/python3.11 -m venv tools/.venv
  tools/.venv/bin/pip install torch transformers soundfile scipy uroman numba

Example:
  tools/.venv/bin/python tools/align_nt.py ~/Downloads/john1.mp3 --book 4 --chapter 1 \
      --verses 1-38 --out build/align --clips
"""
import argparse
import json
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402


def write_textgrid(path, words, verses, duration):
    def tier(name, items):
        ivs, t = [], 0.0
        for a, b, label in items:
            if a > t + 1e-6:
                ivs.append((t, a, ""))
            ivs.append((a, b, label))
            t = b
        if duration > t:
            ivs.append((t, duration, ""))
        lines = ['        class = "IntervalTier"', f'        name = "{name}"',
                 "        xmin = 0", f"        xmax = {duration}",
                 f"        intervals: size = {len(ivs)}"]
        for n, (a, b, lab) in enumerate(ivs, 1):
            lab = lab.replace('"', '""')
            lines += [f"        intervals [{n}]:", f"            xmin = {a}",
                      f"            xmax = {b}", f'            text = "{lab}"']
        return lines

    w_items = [(w["start"], w["end"], w["text"] + ("  ??" if w["score"] < LA.LOW else "")) for w in words]
    tiers = [tier("words", w_items), tier("verses", verses)]
    body = ['File type = "ooTextFile"', 'Object class = "TextGrid"', "",
            "xmin = 0", f"xmax = {duration}", "tiers? <exists>", f"size = {len(tiers)}", "item []:"]
    for n, t in enumerate(tiers, 1):
        body += [f"    item [{n}]:"] + t
    path.write_text("\n".join(body) + "\n", encoding="utf-8")


def clean(text):
    """Drop SBLGNT editorial signs (⸀ ⸂ ⸃ …) and brackets from a transcript."""
    return re.sub(r"[⸀-⹿()\[\]]", "", text)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio")
    ap.add_argument("--book", type=int, required=True, help="1=Matthew … 4=John … 27=Revelation")
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--verses", help="e.g. 1-38 (default: whole chapter)")
    ap.add_argument("--out", default="build/align")
    ap.add_argument("--clips", action="store_true", help="also write per-verse WAVs + manifest")
    ap.add_argument("--speaker", default="reader1")
    ap.add_argument("--device", default=None, help="cpu or mps (default: mps if available)")
    ap.add_argument("--pron", choices=["modern", "classical"], default="modern",
                    help="reader's pronunciation: modern Greek, or classical/Erasmian spelling")
    args = ap.parse_args()

    verses = None
    if args.verses:
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", args.verses)
        verses = (int(m[1]), int(m[2] or m[1]))
    key = f"nt.{args.book}.{args.chapter}"
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    lines = LA.nt_lines(args.book, args.chapter, verses)
    if not lines:
        sys.exit(f"No text for {key} verses {verses}")
    audio = LA.load_audio(args.audio)
    duration = round(len(audio) / LA.SR, 3)
    print(f"{key}: {sum(len(l.words) for l in lines)} words, {duration:.0f} s of audio", file=sys.stderr)
    em = LA.emissions(audio, args.device)
    _, timed, gaps = LA.align_lines(lines, em, LA.vocab(), args.pron)

    words = []
    for ln in timed:
        for w in ln["words"]:
            words.append({"word": w["w"], "verse": int(ln["label"]), "text": w["text"],
                          "start": w["start"], "end": w["end"], "score": w["score"]})
    missing = [w for w in words if w["start"] is None]
    words = [w for w in words if w["start"] is not None]

    (out / f"{key}.align.json").write_text(json.dumps({
        "key": key, "audio": Path(args.audio).name, "duration": duration, "model": LA.MODEL,
        "words": words, "not_found": [w["word"] for w in missing], "outside_text": gaps,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    # Lalia sync file. `end` and `score` are extra keys the app can use.
    (out / f"{key}.timing.json").write_text(json.dumps({
        "version": 1, "key": key,
        "marks": [{"word": w["word"], "t": w["start"], "text": w["text"],
                   "end": w["end"], "score": w["score"]} for w in words],
    }, ensure_ascii=False), encoding="utf-8")

    by_verse = {}
    for w in words:
        by_verse.setdefault(w["verse"], []).append(w)
    vspans = [(ws[0]["start"], ws[-1]["end"], str(v)) for v, ws in by_verse.items()]
    write_textgrid(out / f"{key}.TextGrid", words, vspans, duration)

    if args.clips:
        import soundfile as sf
        (out / "clips").mkdir(exist_ok=True)
        items = list(by_verse.items())
        with open(out / f"{key}.manifest.jsonl", "w", encoding="utf-8") as mf:
            for n, (v, ws) in enumerate(items):
                prev_end = items[n - 1][1][-1]["end"] if n else 0.0
                next_start = items[n + 1][1][0]["start"] if n + 1 < len(items) else duration
                a, b = max(prev_end, ws[0]["start"] - 0.15), min(next_start, ws[-1]["end"] + 0.15)
                name = f"{key}.{v:03d}.wav"
                sf.write(out / "clips" / name, audio[int(a * LA.SR):int(b * LA.SR)], LA.SR, subtype="PCM_16")
                mf.write(json.dumps({
                    "audio": f"clips/{name}", "text": clean(" ".join(w["text"] for w in ws)),
                    "ref": f"{args.book}.{args.chapter}.{v}", "duration": round(b - a, 2),
                    "mean_score": round(float(np.mean([w["score"] for w in ws])), 3),
                    "min_score": min(w["score"] for w in ws),
                    "speaker": args.speaker, "source": Path(args.audio).name,
                }, ensure_ascii=False) + "\n")

    low = [w for w in words if w["score"] < LA.LOW]
    print(f"Speech from {words[0]['start']:.2f} s to {words[-1]['end']:.2f} s. "
          f"Median confidence {np.median([w['score'] for w in words]):.2f}.", file=sys.stderr)
    if missing:
        print(f"{len(missing)} words not found in the audio (skipped sentences): "
              + " ".join(w["text"] for w in missing[:20]), file=sys.stderr)
    for a, b in gaps:
        print(f"Speech outside the text: {a:.1f}–{b:.1f} s", file=sys.stderr)
    print(f"{len(low)} of {len(words)} words below {LA.LOW}. Wrote {out}/{key}.*", file=sys.stderr)


if __name__ == "__main__":
    main()
