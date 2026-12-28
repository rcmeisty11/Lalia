#!/usr/bin/env python3
"""Where the Liturgy usually is, so many minutes after it began: the table behind "Liturgy started at…"
in the Live tab.

  tools/.venv/bin/python tools/live_timeline.py            # writes Lalia/Resources/Data/live/timeline.json
  tools/.venv/bin/python tools/live_timeline.py --check    # only tests it, each service against the others

The table is, for each whole tagged Liturgy, the minute each part began (nothing that names the service).
The app (Lalia/Live/LiturgyClock.swift, the same sums as `chances` here; keep the two in step) asks what each
of those services was singing about then, a little earlier and later and a little faster and slower, and
counts. That gives each part a chance; the range shown is the middle RANGE of them.

- The Liturgy begins at «Εὐλογημένη ἡ βασιλεία», 20 s before the Great Litany (some recordings miss the
  blessing, and an Orthros in the same recording has one of its own).
- Forms of one part count as one: the Antiphons, Typika and Beatitudes; the Communion Hymns of each day; the
  Litanies of the Catechumens and the Faithful with the Fervent Litany.
- St Basil's uses the same table: there are no whole tagged services of it yet.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

DATA = Path(__file__).resolve().parent.parent / "Lalia" / "Resources" / "Data" / "live" / "timeline.json"
WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"
PARTS = ["opening", "great-litany", "antiphons", "entrance", "trisagion", "readings", "fervent-litany",
         "cherubic-hymn", "supplication", "creed", "anaphora", "lords-prayer", "holy-things", "koinonikon",
         "communion", "thanksgiving", "dismissal"]
SAME = {"typika-1": "antiphons", "typika-2": "antiphons", "beatitudes": "antiphons",
        "catechumens": "fervent-litany", "faithful": "fervent-litany"}
SHIFTS = [-6, -3, 0, 3, 6]            # minutes the start may be off, or the service early or late
SPEEDS = [0.8, 0.9, 1.0, 1.1, 1.2]    # …and how much faster or slower it may go
RANGE = 0.7   # tested with --check: holds the right part 89% of the time (83-88% with the start 5 min off)


def canonical(key):
    s = key.split(".")[-1]
    return "koinonikon" if s.startswith("koinonikon") else SAME.get(s, s)


def starts():
    """{recording: [minute each part of PARTS began, None if not tagged]}, never going backwards."""
    out = {}
    for f in sorted(WORK.glob("*/tags.json")):
        tags = json.loads(f.read_text())
        segs = [s for s in tags["segments"] if s["kind"] == "section" and not s["key"].startswith("day.")]
        if len({s["key"] for s in segs}) < 10 or tags["service"] not in ("chrysostom", "basil"):
            continue
        outside = json.loads((f.parent / "transcript.json").read_text()).get("outside", [])
        segs = [s for s in segs if not any(o["t0"] <= s["start"] < o["t1"] for o in outside)]
        litany = min(s["start"] for s in segs if canonical(s["key"]) == "great-litany")
        first = {}
        for s in segs:
            if s["start"] >= litany:
                k = canonical(s["key"])
                first[k] = min(first.get(k, 1e9), (s["start"] - litany + 20) / 60)
        first["opening"] = 0.0
        row, last = [], 0.0
        for p in PARTS:
            t = first.get(p)
            if t is not None:
                last = max(last, t)
            row.append(round(last, 1) if t is not None else None)
        out[f.parent.name] = row
    return out


def at(row, minute):
    """The part (index) one service was in at that minute."""
    k = 0
    for i, t in enumerate(row):
        if t is not None and t <= minute:
            k = i
    return k


def chances(rows, minute):
    c = [0.0] * len(PARTS)
    for row in rows:
        for d in SHIFTS:
            for s in SPEEDS:
                c[at(row, max(0.0, minute * s + d))] += 1
    n = sum(c)
    return [x / n for x in c]


def span(c):
    """(likeliest, first, last): the middle RANGE of the chances, always with the likeliest in it."""
    best = max(range(len(c)), key=lambda i: c[i])
    tail, lo, hi = (1 - RANGE) / 2, 0, len(c) - 1
    total = c[0]
    while total <= tail:
        lo += 1; total += c[lo]
    total = c[-1]
    while total <= tail:
        hi -= 1; total += c[hi]
    return best, min(lo, best), max(hi, best)


def check(rows):
    names = list(rows)
    for err in (0, -10, -5, 5, 10):
        n = top = inside = 0
        width = 0.0
        by = {}
        for name in names:
            others = [rows[m] for m in names if m != name]
            end = max(t for t in rows[name] if t is not None)
            t = 1.0
            while t < end:
                truth = at(rows[name], t)
                b, lo, hi = span(chances(others, max(0.0, t + err)))
                n += 1; top += b == truth; inside += lo <= truth <= hi; width += hi - lo + 1
                q = by.setdefault(int(t // 30) * 30, [0, 0, 0])
                q[0] += 1; q[1] += lo <= truth <= hi; q[2] += hi - lo + 1
                t += 1
        print(f"start off by {err:+3d} min: likeliest part right {100 * top / n:.0f}%, in the range {100 * inside / n:.0f}%, "
              f"range {width / n:.1f} of {len(PARTS)} parts", end="")
        print("  by half hour:", {k: f"{100 * v[1] / v[0]:.0f}% of {v[2] / v[0]:.1f}" for k, v in by.items()} if err == 0 else "")


if __name__ == "__main__":
    rows = starts()
    print(len(rows), "whole Liturgies")
    check(rows)
    if "--check" not in sys.argv:
        DATA.write_text(json.dumps({"about": "tools/live_timeline.py: the minute each part began, one row per whole tagged Liturgy",
                                    "parts": PARTS, "shifts": SHIFTS, "speeds": SPEEDS, "range": RANGE,
                                    "services": list(rows.values())}, indent=None) + "\n")
        print("→", DATA.name)
        for m in (5, 20, 35, 50, 65, 90):
            b, lo, hi = span(chances(list(rows.values()), m))
            print(f"  {m} min: {PARTS[b]}  ({PARTS[lo]} … {PARTS[hi]})")
