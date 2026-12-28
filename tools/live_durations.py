#!/usr/bin/env python3
"""How long each part of the service lasts, learned from your tagged services, for the Live tab.

  python3 tools/live_durations.py            # writes Lalia/Resources/Data/live/durations.json
  python3 tools/live_durations.py --exclude dc4SWAuP0tk 9CiA4NqtVI4 --out FILE   # for testing on those two

The app ships the table made from every service. A test must not be timed by the service it replays, so
score the held-out services with a table made without them.

While a long chant gives Lalia few words, it keeps its place by time: "Cherubic Hymn, about 3 of
6 minutes", then expects the part that comes next. This table is what it times by.

- **parts:** for each tagged part (`chrysostom.cherubic-hymn`, a day text's id), the median seconds it
  lasted and how many services that is from. Parts tagged in fewer than 3 services are left out.
- **whole:** for the parts in WHOLE, the median seconds from the part's first line to the start of the part
  that comes next. Only sung words are tagged, so in the long chants the tagged time leaves most of the part
  out (one Cherubic Hymn: 140 s tagged of 830 s). Used as the part's length where there is one. The other
  parts are followed by things that aren't theirs (a sermon, communion), so they keep the tagged time.
- **perWord:** seconds per word for each role (choir, priest, deacon, people, reader), fitted over every
  tagged part. Used for parts with no timing of their own (Vespers, Orthros, the day's hymns):
  expected seconds = Σ words × the role's seconds per word. Quiet prayers don't count. A part the choir
  sings alone (a hymn) uses `hymn` instead: chant is far slower than the choir's responses.

Only whole services count (at least 8 different parts tagged); the single-hymn videos would make chant
look shorter than it is in church.
"""
import argparse
import json
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "Lalia" / "Resources" / "Data"
WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"
ROLES = ["choir", "priest", "deacon", "people", "reader"]
MIN_SERVICES = 3
# The parts of the Liturgy in order, and those timed until the next one begins.
ORDER = ["opening", "great-litany", "antiphons", "entrance", "trisagion", "readings", "fervent-litany", "cherubic-hymn",
         "supplication", "creed", "anaphora", "lords-prayer", "holy-things", "communion", "thanksgiving", "dismissal"]
WHOLE = {"great-litany", "antiphons", "trisagion", "cherubic-hymn", "supplication", "creed", "anaphora", "lords-prayer"}


def words_by_role(blocks):
    n = defaultdict(int)
    for b in blocks:
        if b["r"] == "rubric" or b.get("q"):
            continue
        n[b["r"]] += len(b["t"].split())
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exclude", nargs="*", default=[], help="recordings (part of the folder name) to leave out")
    ap.add_argument("--out", type=Path, default=DATA / "live" / "durations.json")
    args = ap.parse_args()
    if args.exclude and args.out == DATA / "live" / "durations.json":
        ap.error("--exclude needs --out: the app ships the table made from every service")
    lit = json.loads((DATA / "liturgy.json").read_text())
    texts = json.loads((DATA / "days" / "texts.json").read_text())
    words = {}
    for s in lit["services"]:
        for sec in s["sections"]:
            words[f"{s['id']}.{sec['id']}"] = words_by_role(sec["blocks"])
    for tid, t in texts.items():
        if t.get("blocks"):
            words[f"day.{tid}"] = words_by_role(t["blocks"])

    seen = defaultdict(list)
    whole = defaultdict(list)
    services = 0
    for f in sorted(WORK.glob("*/tags.json")):
        if any(x in f.parent.name for x in args.exclude):
            continue
        tags = json.loads(f.read_text())
        segs = sorted((s["start"], s["end"], s["key"]) for s in tags["segments"] if s["kind"] == "section")
        if len({k for _, _, k in segs}) < 8:
            continue
        services += 1
        first = {}
        for a0, _, k in segs:
            first.setdefault(k.split(".")[-1], a0)
        for k, nxt in zip(ORDER, ORDER[1:]):
            if k in WHOLE and k in first and first.get(nxt, 0) > first[k]:
                whole[k].append(first[nxt] - first[k])
        merged = []
        for a, b, k in segs:
            if merged and merged[-1][2] == k and a - merged[-1][1] < 30:
                merged[-1][1] = max(b, merged[-1][1])
            else:
                merged.append([a, b, k])
        per = defaultdict(float)
        for a, b, k in merged:
            per[k] += b - a
        for k, d in per.items():
            if d >= 5:
                seen[k].append(d)

    parts = {}
    for k, ds in sorted(seen.items()):
        if len(ds) >= MIN_SERVICES:
            key = k[4:] if k.startswith("day.") else k
            parts[key] = {"seconds": round(statistics.median(ds)), "services": len(ds)}
            w = whole.get(key.split(".")[-1], [])
            if len(w) >= MIN_SERVICES and key.startswith("chrysostom."):
                parts[key]["whole"] = round(max(statistics.median(w), statistics.median(ds)))

    # seconds per word per role: least squares over every part's median, weighted by how often it was seen
    rows, y, w = [], [], []
    for k, ds in seen.items():
        n = words.get(k)
        if not n or sum(n.values()) < 5:
            continue
        rows.append([n.get(r, 0) for r in ROLES]); y.append(statistics.median(ds)); w.append(len(ds) ** 0.5)
    A, y, w = np.array(rows, float), np.array(y), np.array(w)
    fit, *_ = np.linalg.lstsq(A * w[:, None], y * w, rcond=None)
    used = A.sum(axis=0) > 0
    floor = 0.35                       # nothing is sung or said faster than this
    per_word = {r: round(max(floor, float(x)), 2) if u else None for r, x, u in zip(ROLES, fit, used)}
    known = [v for v in per_word.values() if v]
    per_word = {r: v if v else round(statistics.median(known), 2) for r, v in per_word.items()}

    # A hymn (a part the choir sings alone) is far slower than responses: its own seconds per word, the
    # median over the tagged hymns.
    hymn = []
    for k, ds in seen.items():
        n = words.get(k)
        if n and sum(n.values()) >= 15 and n.get("choir", 0) >= 0.8 * sum(n.values()):
            hymn.append(statistics.median(ds) / sum(n.values()))
    per_word["hymn"] = round(statistics.median(hymn), 2) if hymn else 2.0
    print(f"hymn seconds per word: {per_word['hymn']} from {len(hymn)} hymns")

    out = {"about": "tools/live_durations.py: median seconds per tagged part; seconds per word by role for the rest",
           "services": services, "perWord": per_word, "parts": parts}
    dest = args.out
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"{services} whole services, {len(parts)} parts timed → {dest}")
    print("seconds per word:", per_word)
    for k in ["chrysostom.cherubic-hymn", "chrysostom.communion", "chrysostom.trisagion", "chrysostom.antiphons",
              "chrysostom.anaphora", "chrysostom.great-litany", "chrysostom.readings"]:
        if k in parts:
            est = sum(words[k].get(r, 0) * per_word[r] for r in ROLES)
            print(f"  {k}: {parts[k]['seconds']} s over {parts[k]['services']} services (by words: {est:.0f} s)")


if __name__ == "__main__":
    main()
