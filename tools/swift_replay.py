#!/usr/bin/env python3
"""Test the app's own Live logic (LiveSession + LiveTracker in Swift, with its long-chant rules,
smoothing and service choice) on tagged recordings, in the simulator, much faster than real time.

  tools/.venv/bin/python tools/swift_replay.py                       # both test services, as is
  tools/.venv/bin/python tools/swift_replay.py --args -liveChantRules NO   # with launch arguments
  tools/.venv/bin/python tools/swift_replay.py --from 1800           # walk in 30 min after the start

1. Writes the phone model's heard words (eval/<model>/…/transcript.json) for each test recording.
2. Runs the Debug app in the simulator with `-liveReplay` and the recording's date (`-liveDate`).
3. Scores what the app showed each second against the tags: right part overall, how long each part
   takes to show (catch-up), and the same just for the parts that follow a long chant.
Needs a Debug build installed in the simulator (SIM below).
"""
import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import daytext  # noqa: E402
import lalia_align as LA  # noqa: E402
import live_replay as R  # noqa: E402

SIM = "2574AA64-525B-42EF-91C0-9D8CA202176B"
APP = "com.randallmeister.lalia"
RECS = {"dc4SWAuP0tk": "2026-10-09 09:00", "9CiA4NqtVI4": "2026-11-22 09:00"}
CHANT = {"cherubic-hymn", "trisagion", "communion", "koinonikon", "antiphons", "typika-1", "typika-2",
         "beatitudes", "lords-prayer", "creed", "holy-things", "thanksgiving"}
ENV = dict(os.environ, DEVELOPER_DIR="/Applications/Xcode.app/Contents/Developer")


def sh(*a):
    return subprocess.run(a, capture_output=True, text=True, env=ENV)


def prepare(rec, model, t_from):
    wd = R.find(rec)
    tags = json.loads((wd / "tags.json").read_text())
    work_tr = json.loads((wd / "transcript.json").read_text())
    tr = json.loads(Path(glob.glob((f"{R.WORK.parent}/eval/{model}/*{rec}*/transcript.json"))[0]).read_text())
    outside = [(o["t0"], o["t1"]) for o in work_tr.get("outside", [])]
    day = daytext.recording_date(wd)
    lines = daytext.service_lines(tags["service"], day)[0] if day else LA.service_lines(tags["service"])
    H = R.hosts(lines)
    for sg in tags["segments"]:
        if sg["kind"] == "section":
            sg["key"] = H.get(sg["key"], sg["key"])
    parts, _ = R.truth_of(tags, outside)
    start = t_from if t_from is not None else max((b for a, b in outside), default=0.0)
    words = [{"w": w["text"], "e": round(w["end"], 2)} for w in R.heard(tr) if w["start"] >= start]
    return {"from": start, "end": parts[-1][1], "words": words}, parts, H, tags["service"]


def run(name, payload, date, extra):
    docs = Path(sh("xcrun", "simctl", "get_app_container", SIM, APP, "data").stdout.strip()) / "Documents"
    (docs / name).write_text(json.dumps(payload, ensure_ascii=False))
    log = docs / (name + ".log.jsonl")
    log.unlink(missing_ok=True)
    sh("xcrun", "simctl", "terminate", SIM, APP)
    sh("xcrun", "simctl", "launch", SIM, APP, "-demoTab", "2", "-liveStart", "YES", "-liveReplay", name, "-liveDate", date, *extra)
    t0 = time.time()
    while not log.exists():
        if time.time() - t0 > 1800:
            sys.exit("replay timed out")
        time.sleep(2)
    return [json.loads(l) for l in log.read_text().splitlines() if l.strip()]


def score(rows, parts, H, service):
    def key(r):
        k = r["key"]
        if k is None:
            return None
        if r["svc"] != service:
            return "other:" + k                  # another service shown: wrong
        if not k.startswith(service + "."):
            k = "day." + k
        return H.get(k, k)

    def truth(t):
        return next((k for a, b, k in parts if a <= t < b), None)

    shown = {r["t"]: key(r) for r in rows}
    t_from = rows[0]["t"] if rows else 0
    sung = [(t, truth(t), s) for t, s in shown.items() if truth(t)]
    right = sum(1 for _, k, s in sung if s == k)
    catch, after_chant, missed = [], [], []
    for i, (a, b, k) in enumerate(parts):
        if b - a < 15 or b <= t_from:
            continue
        hit = next((t for t in range(int(max(a, t_from)), int(b)) if shown.get(t) == k), None)
        c = hit - a if hit is not None else None
        (catch.append(c) if c is not None else missed.append(k))
        prev = parts[i - 1][2] if i else ""
        if prev.split(".")[-1] in CHANT and a >= t_from:
            after_chant.append((prev.split(".")[-1], k.split(".")[-1], c))
    chant_s = sum(1 for r in rows if r.get("c"))
    return {"right_part": f"{100 * right / max(1, len(sung)):.0f}%",
            "catch_up_median_s": float(np.median(catch)) if catch else None,
            "never_shown": len(missed),
            "after_chant": after_chant,
            "chant_card_s": chant_s}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="small-2")
    ap.add_argument("--from", dest="t_from", type=float)
    ap.add_argument("--args", nargs=argparse.REMAINDER, default=[])
    a = ap.parse_args()
    for rec, date in RECS.items():
        payload, parts, H, service = prepare(rec, a.model, a.t_from)
        rows = run(f"replay-{rec}.json", payload, date, a.args)
        res = score(rows, parts, H, service)
        print(rec, json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
