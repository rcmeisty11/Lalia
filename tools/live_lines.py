#!/usr/bin/env python3
"""How long each line of the service usually takes, learned from your tagged services, for the Live tab.

  tools/.venv/bin/python tools/live_lines.py            # writes Lalia/Resources/Data/live/lines.json
  tools/.venv/bin/python tools/live_lines.py --exclude dc4SWAuP0tk 9CiA4NqtVI4 --out FILE   # to test on those two

A line's time runs from its first word to the next line's first word (or to its own end, before a gap of 4 s or
more). The prediction for a line, all in logs so that a slow service doesn't outweigh a quick one:
1. by its syllables, on a curve for who says it (short lines are slower per syllable),
2. adjusted for the part it is in (the deacon is quicker in a litany than at the Entrance),
3. drawn towards how long this very line took in the tagged services, the more the oftener it was tagged.
Parts with no tagged lines are left out: LiveTiming times those by role, from durations.json. Keys are the
app's (LiveText): `chrysostom.great-litany.b1.s0`, or a day text's id. LiveSession also adjusts for the pace of
the service being heard. Numbers: tools/MODEL_NOTES.md, "Line by line".
"""
import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

import numpy as np

import daytext
import lalia_align as LA
import match_text as MT

DATA = Path(__file__).resolve().parent.parent / "Lalia" / "Resources" / "Data"
WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"


def syllables(word):
    """Vowel sounds: match_text.sound already writes ου, ει, αι… as one letter (LiveTiming does the same)."""
    return max(1, sum(c in "αειοu" for c in MT.sound(word)))


def tagged_lines(folder, tags):
    day = daytext.recording_date(folder)
    lines = daytext.service_lines(tags["service"], day)[0] if day else LA.service_lines(tags["service"])
    text = {(ln.key, wi): (x, ln) for ln in lines for wi, x in ln.words}
    for seg in tags["segments"]:
        if seg["kind"] != "section":
            continue
        rows = []
        for l in seg["lines"]:
            ws = [w for w in l["words"] if w["start"] is not None and (l["key"], w["w"]) in text]
            if ws:
                rows.append((ws[0]["start"], ws[-1]["end"], [text[(l["key"], w["w"])] for w in ws]))
        rows.sort(key=lambda r: r[:2])
        for a, b in zip(rows, rows[1:] + [None]):
            ln = a[2][0][1]
            d = b[0] - a[0] if b and 0 < b[0] - a[1] < 4 else a[1] - a[0]
            if not ln.quiet and 0.3 < d <= 120:
                yield {"id": line_id(ln.key, [x for _, x in ln.words]), "part": ln.key.split(".")[-1], "role": ln.role,
                       "syl": sum(syllables(x) for x, _ in a[2]), "d": d}


def line_id(key, words):
    """The same words in the same section, in whichever Liturgy (St Basil's shares St John's)."""
    return key.split(".")[-1], " ".join(MT.sound(w) for w in words)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exclude", nargs="*", default=[], help="recordings (part of the folder name) to leave out")
    ap.add_argument("--out", type=Path, default=DATA / "live" / "lines.json")
    args = ap.parse_args()
    if args.exclude and args.out == DATA / "live" / "lines.json":
        ap.error("--exclude needs --out: the app ships the table made from every service")

    seen, services = [], 0
    for f in sorted(WORK.glob("*/tags.json")):
        if any(x in f.parent.name for x in args.exclude):
            continue
        tags = json.loads(f.read_text())
        if len({s["key"] for s in tags["segments"] if s["kind"] == "section"}) < 8:
            continue            # whole services only, as in live_durations.py
        services += 1
        seen += tagged_lines(f.parent, tags)

    curve = {}
    for role in {x["role"] for x in seen}:
        v = [x for x in seen if x["role"] == role]
        if len(v) > 30:
            curve[role] = np.polyfit([math.log(x["syl"]) for x in v], [math.log(x["d"]) for x in v], 1)
    by_curve = lambda syl, role: float(np.polyval(curve[role], math.log(syl))) if role in curve else math.log(syl * 0.3)
    part, own = defaultdict(list), defaultdict(list)
    for x in seen:
        part[(x["part"], x["role"])].append(math.log(x["d"]) - by_curve(x["syl"], x["role"]))
        own[x["id"]].append(math.log(x["d"] / x["syl"]))
    known = {x["part"] for x in seen}

    out = {}

    def add(key, blocks):
        if key.split(".")[-1] not in known:
            return
        for b, blk in enumerate(blocks):
            if blk["r"] == "rubric" or blk.get("q"):
                continue
            cur, s = [], 0
            words = blk["t"].split()
            for i, w in enumerate(words):
                cur.append(w)
                if not (LA.ends_sentence(w) or i == len(words) - 1):
                    continue
                syl = sum(syllables(x) for x in cur if MT.sound(x))
                if syl:
                    p, v = by_curve(syl, blk["r"]), part.get((key.split(".")[-1], blk["r"]), [])
                    if len(v) >= 5:
                        p += statistics.median(v)
                    h = own.get(line_id(key, cur), [])
                    p = (sum(h) + len(h) * math.log(syl) + 2 * p) / (len(h) + 2)
                    out[f"{key}.b{b}.s{s}"] = round(math.exp(p), 1)
                cur, s = [], s + 1

    for svc in json.loads((DATA / "liturgy.json").read_text())["services"]:
        for sec in svc["sections"]:
            add(f"{svc['id']}.{sec['id']}", sec["blocks"])
    for tid, t in json.loads((DATA / "days" / "texts.json").read_text()).items():
        add(tid, t.get("blocks") or [])
    args.out.write_text(json.dumps({"about": "tools/live_lines.py: usual seconds for each line", "services": services,
                                    "lines": out}, ensure_ascii=False, separators=(",", ":")))
    print(f"{services} services, {len(seen)} tagged lines → {len(out)} lines timed in {args.out}")


if __name__ == "__main__":
    main()
