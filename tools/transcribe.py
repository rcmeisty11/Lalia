#!/usr/bin/env python3
"""Transcribe a tagged recording with Whisper, as the first step of transcript-based tagging.

  tools/.venv/bin/python tools/transcribe.py <work dir> [<work dir>…]
  tools/.venv/bin/python tools/transcribe.py --force <work dir>     # transcribe again (loses your edits)

Writes transcript.json into the work folder: what Whisper heard, line by line, with word times.
Then match_text.py finds each line in the service's text (the transcript page does this for you each
time you correct a line). Whisper follows chant far better than the forced aligner, because it
doesn't need to know the text in advance; its spelling is off (modern pronunciation), which the
matcher allows for.

Needs: pip install mlx-whisper (Apple Silicon). The model (~1.6 GB) downloads on first use.
"""
import argparse
import json
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"
import os
# Whisper model. Default: lora-2, fine-tuned on your tagged Liturgies (train_lora.py); it placed 81% of
# your tagged sentences on 27/09/2026 against the stock model's 56%. Another one for a single run:
#   LALIA_WHISPER_MODEL=~/Lalia/LaliaData/models/lora-… tools/.venv/bin/python tools/pretag.py …
#   LALIA_WHISPER_MODEL=stock …          (the stock model)
STOCK = "mlx-community/whisper-large-v3-turbo"
DEFAULT = Path(__file__).resolve().parents[2] / "LaliaData" / "models" / "lora-4"
_want = os.environ.get("LALIA_WHISPER_MODEL")
MODEL = (STOCK if _want == "stock" else os.path.expanduser(_want) if _want
         else str(DEFAULT) if (DEFAULT / "weights.safetensors").exists() else STOCK)

# What Whisper writes over music or silence: subtitle credits it learned from YouTube.
JUNK = re.compile(r"υπότιτλοι|authorwave|subtitles|ευχαριστώ (πολύ )?(για την παρακολούθηση|που)|"
                  r"ευχαριστούμε|εγγραφείτε|like|subscribe", re.I)


def greek(text):
    """Mostly Greek letters (not Whisper's garble in other scripts)."""
    letters = [c for c in text if c.isalpha()]
    return letters and sum("\u0370" <= c <= "\u03ff" or "\u1f00" <= c <= "\u1fff" for c in letters) >= 0.7 * len(letters)


def transcribe(wd, force=False):
    wd = Path(wd)
    out = wd / "transcript.json"
    if out.exists() and not force:
        print(f"{wd.name}: already transcribed (use --force to redo; that loses your corrections)", file=sys.stderr)
        return json.loads(out.read_text())
    import mlx_whisper
    t0 = time.time()
    print(f"{wd.name}: transcribing…", file=sys.stderr)
    r = mlx_whisper.transcribe(str(wd / "audio.wav"), path_or_hf_repo=MODEL, language="el",
                               word_timestamps=True, condition_on_previous_text=False, verbose=None,
                               # Whisper skips any 30-s window it thinks has no speech; with chant it's
                               # often wrong, so listen to every window and drop its inventions below.
                               no_speech_threshold=None)
    lines = []
    for s in r["segments"]:
        text = s["text"].strip()
        if not text or JUNK.search(text):
            continue
        if s.get("compression_ratio", 0) > 2.4 or s.get("avg_logprob", 0) < -1.5:
            continue      # a repeating loop, or a wild guess
        words = [{"text": w["word"].strip(), "start": round(w["start"], 2), "end": round(w["end"], 2),
                  "p": round(w.get("probability", 0), 3)} for w in s.get("words", []) if w["word"].strip()]
        lines.append({"id": len(lines), "start": round(s["start"], 2), "end": round(s["end"], 2),
                      "text": text, "heard": text, "words": words})
    doc = {"model": MODEL, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "lines": lines}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  {len(lines)} lines in {time.time() - t0:.0f} s", file=sys.stderr)
    return doc


def transcribe_span(wd, t0, t1, expect="", offsets=(0.0, 2.0, 6.0, 9.0)):
    """Listen again to t0..t1 only, telling Whisper what text to expect there. On chant Whisper is
    erratic: the same stretch started a second later can go from every verse to nothing. So it
    tries a few start points and keeps the one whose words best match the expected text.
    Returns (transcript lines with source "relisten", how many expected words were heard)."""
    import mlx_whisper
    import soundfile as sf
    from rapidfuzz.distance import Levenshtein
    from match_text import sound
    full, sr = sf.read(Path(wd) / "audio.wav", dtype="float32", start=int(t0 * 16000), stop=int(t1 * 16000))
    want = {sound(w) for w in expect.split() if len(sound(w)) > 3}
    best, best_hits = [], -1
    for off in offsets:
        if off >= (t1 - t0) / 2:
            break
        a = full[int(off * sr):]
        start = t0 + off
        r = mlx_whisper.transcribe(a, path_or_hf_repo=MODEL, language="el", word_timestamps=True,
                                   condition_on_previous_text=False, no_speech_threshold=None,
                                   initial_prompt=expect[:400] or None)
        lines = []
        for s in r["segments"]:
            text = s["text"].strip()
            if not text or JUNK.search(text) or s.get("compression_ratio", 0) > 2.4 or not greek(text):
                continue
            words = [{"text": w["word"].strip(), "start": round(start + w["start"], 2), "end": round(start + w["end"], 2),
                      "p": round(w.get("probability", 0), 3)} for w in s.get("words", []) if w["word"].strip()]
            lines.append({"start": round(start + s["start"], 2), "end": round(min(t1, start + s["end"]), 2), "text": text,
                          "heard": text, "words": words, "source": "relisten"})
        heard = [sound(w) for l in lines for w in l["text"].split()]
        hits = sum(1 for h in heard if len(h) > 3 and any(Levenshtein.normalized_similarity(h, e) >= 0.75 for e in want))
        if hits > best_hits:
            best, best_hits = lines, hits
        if want and best_hits >= 0.6 * len(want):
            break                                  # good enough: don't keep trying
    return best, best_hits


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="+", help="work folders")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    for t in args.targets:
        p = Path(t).expanduser()
        transcribe(p if p.is_dir() else WORK / t, args.force)


if __name__ == "__main__":
    main()
