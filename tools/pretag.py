#!/usr/bin/env python3
"""Pre-tag a new service recording, so on the transcript page you mostly confirm and correct.

  tools/.venv/bin/python tools/pretag.py <audio file or work folder> [--service chrysostom]

  1. makes its work folder (audio for the page) and transcribes it with Whisper (transcribe.py)
  2. learns from the recordings you've tagged and approved (learn.py): how Whisper spells the
     service's words, and where each part comes
  3. matches the transcript to the service text, then listens again to every stretch where text is
     missing (each with the text expected there), and to each part your tagged Liturgy places
     where nothing was found yet; then matches again
  4. writes tags.json; the page shows what's left to check, and suggests where the parts it still
     couldn't hear probably start (a ✓ Accept on each)

Your own tags are never changed. Stretches already listened to again are remembered and skipped
if you run it a second time.
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learn  # noqa: E402
import match_text as MT  # noqa: E402
import review  # noqa: E402
import tag_service as TS  # noqa: E402
import transcribe  # noqa: E402

MAX_SPAN = 600.0      # longest stretch listened to again at once (seconds)


def fmt(t):
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}"


def setup(target, service):
    wd = TS.prepare(target)
    if not (wd / "tags.json").exists():
        import soundfile as sf
        info = json.loads((wd / "info.json").read_text())
        (wd / "tags.json").write_text(json.dumps({
            "recording": wd.name, "service": service, "duration": round(sf.info(wd / "audio.wav").duration, 2),
            "status": "auto", "tagged": datetime.now(timezone.utc).isoformat(timespec="seconds"), "method": "transcript",
            "info": {k: info.get(k) for k in ("original", "source") if info.get(k)}, "segments": []},
            ensure_ascii=False, indent=1), encoding="utf-8")
    return wd


def relisten_pass(wd, label):
    """Listen again to each stretch with text missing, and each suggested part not found yet."""
    f = wd / "transcript.json"
    tried = [tuple(x) for x in json.loads(f.read_text()).get("relistened", [])]
    view = MT.run(wd, write=False)
    todo = [(fl["t0"], fl["t1"], fl.get("key"), "missing") for fl in view["flags"] if fl["kind"] == "hole"]
    todo += [(s["t"], s["end"], s["key"], "suggested") for s in view.get("suggestions", [])]
    todo = [(a, min(b, a + MAX_SPAN), k, why) for a, b, k, why in todo if b - a >= 10]
    todo = [t for t in todo if not any(abs(t[0] - a) < 5 and abs(t[1] - b) < 5 for a, b in tried)]
    print(f"  {label}: {len(todo)} stretches to listen to again", file=sys.stderr)
    added = 0
    for a, b, key, why in sorted(todo):
        t0 = time.time()
        out = review.relisten(wd, round(a, 2), round(b, 2), key)
        r = out["relistened"]
        added += r["lines"]
        doc = json.loads(f.read_text())
        doc.setdefault("relistened", []).append([round(a, 2), round(b, 2)])
        f.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        title = next((x["title"] for x in out["text"] if x["key"] == key), key or "")
        print(f"    {fmt(a)}–{fmt(b)} {why:9s} {title[:38]:38s} heard {r['lines']:2d} lines "
              f"({r['words_heard']} expected words), {time.time() - t0:.0f} s", file=sys.stderr)
    return added


def summary(wd):
    view = MT.run(wd, write=True)
    found = [x for x in view["text"] if x["start"] is not None]
    keys = []
    for x in sorted(found, key=lambda x: x["start"]):
        if not keys or keys[-1] != x["title"]:
            keys.append(x["title"])
    print(f"\n{wd.name}: {len(view['results'])} of {len(view['lines'])} heard lines matched, "
          f"{len(found)} sentences placed, in {len({x['key'] for x in found})} parts.", file=sys.stderr)
    for s in view.get("suggestions", []):
        print(f"  suggested: {s['title']} at about {fmt(s['t'])} ({s['why']})", file=sys.stderr)
    kinds = {}
    for fl in view["flags"]:
        kinds[fl["kind"]] = kinds.get(fl["kind"], 0) + 1
    print(f"  to check on the page: {kinds}", file=sys.stderr)
    return view


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("target", help="audio file or work folder")
    ap.add_argument("--service", default="chrysostom")
    ap.add_argument("--rounds", type=int, default=2, help="listen-again passes (default 2)")
    args = ap.parse_args()
    t0 = time.time()
    wd = setup(args.target, args.service)
    print(f"{wd.name}", file=sys.stderr)
    transcribe.transcribe(wd)
    learn.learn()
    learn._spell = None
    for k in range(args.rounds):
        if not relisten_pass(wd, f"round {k + 1}"):
            break
    summary(wd)
    print(f"\nDone in {(time.time() - t0) / 60:.0f} min. Open it on the transcript page "
          f"(tools/.venv/bin/python tools/review.py).", file=sys.stderr)


if __name__ == "__main__":
    main()
