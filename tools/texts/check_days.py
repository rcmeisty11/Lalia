#!/usr/bin/env python3
"""What was actually sung, against what the calendar rules predicted, for every dated recording.

  tools/.venv/bin/python tools/texts/check_days.py [recording id …]

For each recording whose date is known (daytext.recording_date), the matcher places the day's
candidate texts (daytext.py); this reports, slot by slot, which candidate was heard, and whether it
was the rules' choice, one of their alternatives, or a general text (a parish feast the rules didn't
know). Writes ~/Lalia/LaliaData/day_evidence.json: one record per recording, kept across runs. A placement
is only as sure as the matcher until you tag it ("tagged_by_you").
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import daytext as DT  # noqa: E402
import match_text as MT  # noqa: E402

WORK = Path(__file__).resolve().parents[3] / "LaliaData" / "work"
OUT = Path(__file__).resolve().parents[3] / "LaliaData" / "day_evidence.json"


def fmt(t):
    return f"{int(t) // 3600}:{int(t) // 60 % 60:02d}:{int(t) % 60:02d}"


def check(wd):
    day = DT.recording_date(wd)
    tags = json.loads((wd / "tags.json").read_text())
    if not day or not DT.candidates(tags["service"], day):
        return None
    view = MT.run(wd, write=False)
    rec = DT._load(day.year)[day.isoformat()]
    heard = {}
    for x in view["text"]:
        if x["key"].startswith("day."):
            h = heard.setdefault(x["key"][4:], {"n": 0, "placed": 0, "t": None, "mine": False})
            h["n"] += 1
            if x["start"] is not None:
                h["placed"] += 1
                h["t"] = x["start"] if h["t"] is None else min(h["t"], x["start"])
                h["mine"] |= any(w.get("m") for w in x["words"])
    slots = {}
    for slot, oid, o in DT.candidates(tags["service"], day):
        h = heard.get(oid)
        if not h or h["placed"] < max(1, 0.4 * h["n"]):
            continue
        f = (rec.get("fills") or {}).get(slot, {})
        how = ("rule" if oid in f.get("pick", []) else
               "alternative" if any(oid in a["pick"] for a in f.get("alts", [])) else "general")
        slots.setdefault(slot, []).append({"id": oid, "title": DT.TITLES.get(f"day.{oid}", {}).get("en", oid),
                                           "how": how, "at": round(h["t"], 1), "sentences": f"{h['placed']}/{h['n']}",
                                           "tagged_by_you": h["mine"]})
    missing = [s for s, f in (rec.get("fills") or {}).items()
               if s not in slots and any(oid in {c[1] for c in DT.candidates(tags["service"], day)} for oid in f["pick"])]
    return {"recording": wd.name, "date": day.isoformat(), "service": tags["service"],
            "recording_approved": tags.get("status") == "approved", "heard": slots, "not_heard": missing}


def main():
    ids = sys.argv[1:]
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    for wd in sorted(WORK.iterdir()):
        if ids and not any(i in wd.name for i in ids):
            continue
        if not (wd / "transcript.json").exists():
            continue
        r = check(wd)
        if not r:
            continue
        old[wd.name] = r
        print(f"\n{r['date']}  {wd.name[:70]}{'  (approved)' if r['recording_approved'] else ''}")
        for slot, hs in r["heard"].items():
            for h in hs:
                tag = {"rule": "as predicted", "alternative": "an ALTERNATIVE", "general": "NOT PREDICTED (general text)"}[h["how"]]
                print(f"  {slot:11s} {fmt(h['at'])}  {h['title'][:60]:60s} {h['sentences']:>6s}  {tag}")
        if r["not_heard"]:
            print(f"  not heard: {', '.join(r['not_heard'])}")
    OUT.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n→ {OUT}")


if __name__ == "__main__":
    main()
