#!/usr/bin/env python3
"""Label recordings that are each one known part of a service (e.g. a folder of hymn videos).

Usage:
  tools/.venv/bin/python tools/label_parts.py liturgyaudio/parts.json
  tools/.venv/bin/python tools/label_parts.py liturgyaudio/parts.json --force   # relabel, even if reviewed

Run tag_service.py on the files first. The parts file says, for each recording (matched by the start
of its file name), which part it is and whether to keep word timings:

  mode "aligned"  keep the word-by-word tags from tag_service.py (recited parts: litanies, Creed…)
  mode "part-aligned"  word timings from aligning the file to its own part's text only. For chant
                  syllabic enough to follow (the Typika psalms); the rest stays labeled as the part.
  mode "whole"    the whole file is the part, without word timings. Use it for drawn-out chant: the
                  aligner is a speech model and can't follow a syllable held for seconds, so its word
                  timings there are noise. The file becomes one labeled stretch on the review page.

Either way tags.json gets a "part" field, and Approve exports the recording as 30-second windows
labeled with the part (~/Lalia/LaliaData/dataset/parts.jsonl) for a model that follows the service.
Approved recordings are left alone unless --force is given.
"""
import argparse
import json
import shutil
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402

WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"


def nfc(s):
    return unicodedata.normalize("NFC", s)


def part_text(spec, lines):
    """The part's fixed words, or None. spec: str | {app: key or [keys], from: [first words]} | None."""
    if spec is None or isinstance(spec, str):
        return spec
    keys = spec["app"] if isinstance(spec["app"], list) else [spec["app"]]
    starts = [nfc(s) for s in spec.get("from", [])]
    out = []
    for ln in lines:
        if ln.key not in keys:
            continue
        t = nfc(" ".join(w for _, w in ln.words))
        if starts and not any(t.startswith(s) for s in starts):
            continue
        if t not in out:
            out.append(t)
    if not out:
        sys.exit(f"No text found for {spec}")
    return " ".join(out)


_voc = None


def align_to_part(wd, p, service, lines, duration):
    """Word timings for one part's own text only (mode "part-aligned"): for chant syllabic enough to
    follow, like the Typika psalms. Stretches it can't place stay labeled as the part."""
    global _voc
    import numpy as np
    from tag_service import segments_from
    spec = p["spec"]
    keys = spec["app"] if isinstance(spec["app"], list) else [spec["app"]]
    mine = [ln for ln in lines if ln.key in keys]
    if _voc is None:
        _voc = LA.vocab()
    em = np.load(wd / "emissions.npy").astype(np.float32)
    _, timed, gaps = LA.align_lines(mine, em, _voc)
    titles = LA.section_titles()
    segs = segments_from(timed, gaps)
    for s in segs:
        if s["kind"] == "section":
            s["title"] = titles.get(s["key"], {}).get("en", s["key"])
        else:
            s.update(label=p["title"], part=p["id"])
    # Fill what's left (short pauses, the first and last seconds) so the whole file is the part.
    out, t = [], 0.0
    for s in sorted(segs, key=lambda s: s["start"]):
        if s["start"] - t > 1.0:
            out.append({"kind": "gap", "start": round(t, 2), "end": s["start"], "label": p["title"], "part": p["id"]})
        out.append(s)
        t = max(t, s["end"])
    if duration - t > 1.0:
        out.append({"kind": "gap", "start": round(t, 2), "end": duration, "label": p["title"], "part": p["id"]})
    found = [s for s in out if s["kind"] == "section"]
    print(f"    {sum(len(s['lines']) for s in found)} sentences placed in {len(found)} stretches, "
          f"{sum(s['end'] - s['start'] for s in found) / 60:.1f} of {duration / 60:.1f} min", file=sys.stderr)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts", help="parts .json file")
    ap.add_argument("--force", action="store_true", help="also relabel approved recordings")
    args = ap.parse_args()
    cfg = json.loads(Path(args.parts).read_text())
    lines = LA.service_lines(cfg["service"])
    parts = [dict(p, spec=p.get("text"), text=part_text(p.get("text"), lines)) for p in cfg["parts"]]
    used = set()
    for wd in sorted(WORK.glob("*")):
        f, fi = wd / "tags.json", wd / "info.json"
        if not f.exists() or not fi.exists():
            continue
        original = nfc(json.loads(fi.read_text()).get("original", ""))
        hits = [p for p in parts if original.startswith(nfc(p["match"]))]
        if not hits:
            continue
        p = max(hits, key=lambda p: len(p["match"]))
        used.add(p["id"])
        tags = json.loads(f.read_text())
        if tags.get("status") == "approved" and not args.force:
            print(f"  approved, skipped: {wd.name}", file=sys.stderr)
            continue
        tags["part"] = {k: p.get(k) for k in ("id", "title", "mode", "text")}
        if p["mode"] == "part-aligned":
            if not (wd / "tags.aligned.json").exists():
                shutil.copy(f, wd / "tags.aligned.json")
            tags["segments"] = align_to_part(wd, p, cfg["service"], lines, tags["duration"])
            tags.pop("warning", None)
        elif p["mode"] == "whole":
            if not (wd / "tags.aligned.json").exists():
                shutil.copy(f, wd / "tags.aligned.json")      # keep the aligner's attempt, for reference
            tags["segments"] = [{"kind": "gap", "start": 0.0, "end": tags["duration"], "label": p["title"],
                                 "part": p["id"]}]
            tags.pop("warning", None)
            if tags.get("status") == "approved":
                tags["status"] = "reviewing"
        f.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  {p['mode']:7s} {p['id']:40s} {'text' if p['text'] else 'no text':7s} {wd.name[:50]}",
              file=sys.stderr)
    for p in parts:
        if p["id"] not in used:
            print(f"  ! no tagged recording matches {p['match']!r}", file=sys.stderr)


if __name__ == "__main__":
    main()
