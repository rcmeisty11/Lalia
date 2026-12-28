"""Walk-in test: replay each test service from start points every 4 min; report, per start, the seconds from
the first hearable part (litany, reading, short hymn) to the right part showing, and seconds a wrong part
was on screen in the first five minutes."""
import sys, json, glob, os, statistics
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import live_replay as R
model = sys.argv[1] if len(sys.argv) > 1 else "small-2"
knobs = json.loads(sys.argv[2]) if len(sys.argv) > 2 else None
H, W, F5 = [], [], []
for rec in ["dc4SWAuP0tk", "9CiA4NqtVI4"]:
    wd = R.find(rec)
    tr = glob.glob((f"{R.WORK.parent}/eval/{model}/*{rec}*/transcript.json"))[0]
    tags = json.loads((wd / "tags.json").read_text())
    wt = json.loads((wd / "transcript.json").read_text())
    parts, _ = R.truth_of(tags, [(o["t0"], o["t1"]) for o in wt.get("outside", [])])
    start = parts[1][0] if parts[1][0] - parts[0][1] > 1800 else parts[0][0]
    t = start
    hs, ws = [], []
    while t < parts[-1][1] - 300:
        r = R.replay(rec, tr, t_from=t, compare=False, knobs=knobs)
        hs.append(r["hearable_to_right_s"]); ws.append(r["wrong_first_5min_s"]); F5.append(int(r["right_first_5min"][:-1]))
        t += 240
    print(rec, "hearable→right s:", hs)
    print("   wrong on screen in first 5 min, s:", ws)
    H += [x if x is not None else 999 for x in hs]; W += ws
print(f"ALL {len(H)} walk-ins: hearable→right median {statistics.median(H)} s, mean {statistics.mean(H):.0f} s, "
      f">20 s: {sum(1 for x in H if x > 20)}; wrong on screen first 5 min mean {statistics.mean(W):.0f} s; "
      f"right in first 5 min {statistics.mean(F5):.0f}%")
