#!/usr/bin/env python3
"""Tag a liturgy recording automatically: which service, where each part is, word timings.

Usage:
  tools/.venv/bin/python tools/tag_service.py ~/Lalia/LaliaData/work/<recording>      # a fetched submission
  tools/.venv/bin/python tools/tag_service.py ~/Downloads/liturgy.mp3            # any audio file
  tools/.venv/bin/python tools/tag_service.py --all                              # everything not yet tagged

Options:
  --service chrysostom      skip detection (also: basil, presanctified, vespers, orthros,
                            or orthros+chrysostom for Orthros followed by the Liturgy)
  --force                   re-tag even if tags.json exists (overwrites unapproved work only)

Writes into the recording's work folder:
  listen.m4a       full-quality copy for the review page and app exports
  emissions.npy    what the model heard (cached, so re-tagging is fast)
  tags.json        the parts found, with times and confidence. Open the review page to check it:
                   tools/.venv/bin/python tools/review.py
"""
import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402

HOME = Path(__file__).resolve().parents[2] / "LaliaData"
WORK = HOME / "work"
SERVICES = ["chrysostom", "basil", "presanctified", "vespers", "orthros"]
COMBOS = ["orthros+chrysostom", "orthros+basil"]
AUDIO_EXT = {".mp3", ".m4a", ".wav", ".aif", ".aiff", ".caf", ".aac", ".mp4", ".flac"}


def lines_for(candidate, liturgy):
    out = []
    for s in candidate.split("+"):
        out += LA.service_lines(s, liturgy)
    return out


def known_service(info):
    """What the tester said, if anything: new `service` field, or services of tagged parts."""
    if info.get("service"):
        return info["service"]
    svcs = [p.get("service") for p in info.get("parts", []) if p.get("kind") == "section" and p.get("service")]
    if svcs:
        seen = list(dict.fromkeys(svcs))
        return "+".join(seen) if len(seen) > 1 else seen[0]
    return None


def prepare(target):
    """Return the work folder for a submission folder or a loose audio file."""
    target = Path(target).expanduser()
    if target.is_file():
        if target.suffix.lower() not in AUDIO_EXT:
            sys.exit(f"Not an audio file: {target}")
        wd = WORK / target.stem.replace(" ", "_")
        wd.mkdir(parents=True, exist_ok=True)
        if not (wd / "audio.wav").exists():
            print(f"Converting {target.name}…", file=sys.stderr)
            LA.to_wav16k(target, wd / "audio.wav")
        if not (wd / "listen.m4a").exists():
            LA.to_m4a(target, wd / "listen.m4a")
        info = wd / "info.json"
        if not info.exists():
            info.write_text(json.dumps({"recording": wd.name, "source": "file", "original": target.name},
                                       ensure_ascii=False, indent=1))
        return wd
    if not (target / "audio.wav").exists():
        sys.exit(f"{target} has no audio.wav. Run fetch_uploads.py first, or pass an audio file.")
    return target


def segments_from(timed, gaps):
    """Merge consecutive aligned sentences of the same part into segments; gaps split them."""
    events = [("line", ln["start"], ln) for ln in timed if ln["start"] is not None]
    events += [("gap", a, (a, b)) for a, b in gaps]
    events.sort(key=lambda e: e[1])
    segs, cur = [], None
    for kind, _, x in events:
        if kind == "gap":
            cur = None
            segs.append({"kind": "gap", "start": x[0], "end": x[1], "label": ""})
            continue
        if cur is None or cur["key"] != x["key"]:
            cur = {"kind": "section", "key": x["key"], "start": x["start"], "end": x["end"], "lines": []}
            segs.append(cur)
        cur["lines"].append(x)
        cur["end"] = x["end"]
    # A word or two matched weakly on its own is noise, not a part of the service.
    segs = [s for s in segs if s["kind"] == "gap" or
            sum(len(ln["words"]) for ln in s["lines"]) > 3 or
            np.mean([w["score"] for ln in s["lines"] for w in ln["words"] if w["start"] is not None]) >= 0.5]
    # Sentences the recording skipped: attach them to their part's segment, so the reviewer sees them.
    by_key = {}
    for s in segs:
        if s["kind"] == "section":
            by_key.setdefault(s["key"], []).append(s)
    for ln in timed:
        if ln["start"] is None and ln["key"] in by_key:
            by_key[ln["key"]][0].setdefault("skipped", []).append(ln["text"])
    for s in segs:
        if s["kind"] == "section":
            words = [w for ln in s["lines"] for w in ln["words"] if w["start"] is not None]
            s["score"] = round(float(np.mean([w["score"] for w in words])), 3) if words else 0.0
            s["review"] = s["score"] < 0.6 or len(s.get("skipped", [])) > len(s["lines"])
    return segs


def tag(wd, service=None, device=None, force=False, quiet=False):
    wd = Path(wd)
    out = wd / "tags.json"
    if out.exists() and not force:
        print(f"{wd.name}: already tagged (use --force to redo)", file=sys.stderr)
        return
    if out.exists():
        old = json.loads(out.read_text())
        if old.get("status") == "approved":
            print(f"{wd.name}: approved already; not overwriting", file=sys.stderr)
            return
    info = json.loads((wd / "info.json").read_text()) if (wd / "info.json").exists() else {}
    t0 = time.time()
    audio = LA.load_audio(wd / "audio.wav")
    duration = round(len(audio) / LA.SR, 2)
    if not (wd / "listen.m4a").exists():
        LA.to_m4a(wd / "audio.wav", wd / "listen.m4a")
    print(f"{wd.name}: {duration / 60:.1f} min of audio", file=sys.stderr)
    em = LA.emissions(audio, device, cache=wd / "emissions.npy", progress=not quiet)
    del audio
    voc = LA.vocab()
    liturgy = json.loads((LA.DATA / "liturgy.json").read_text())

    service = service or known_service(info)
    scores = {}
    if not service:
        for cand in SERVICES + COMBOS:
            g, E = LA.build(lines_for(cand, liturgy), em, voc)
            scores[cand], _ = LA.viterbi(g, E, path_needed=False)
            print(f"  {cand:22s} {scores[cand]:12.1f}", file=sys.stderr)
        best = max(scores, key=scores.get)
        # A combination must beat its single services clearly to be believed.
        if "+" in best and scores[best] - max(scores[s] for s in best.split("+")) < 50:
            best = max((s for s in SERVICES), key=scores.get)
        service = best
        print(f"  → {service}", file=sys.stderr)

    g, E = LA.build(lines_for(service, liturgy), em, voc)
    _, path = LA.viterbi(g, E)
    timed = LA.read_path(g, E, path)
    gaps = LA.filler_spans(g, path)
    segs = segments_from(timed, gaps)
    titles = LA.section_titles(liturgy)
    for s in segs:
        if s["kind"] == "section":
            s["title"] = titles.get(s["key"], {}).get("en", s["key"])

    found = [s for s in segs if s["kind"] == "section"]
    tags = {
        "recording": info.get("recording", wd.name),
        "service": service,
        "detected": {k: round(v, 1) for k, v in scores.items()},
        "duration": duration,
        "status": "auto",
        "tagged": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "model": LA.MODEL,
        "info": {k: info.get(k) for k in ("tester", "parish", "note", "created", "original", "source") if info.get(k)},
        "segments": segs,
    }
    covered = sum(s["end"] - s["start"] for s in found)
    if covered < 0.15 * duration:
        tags["warning"] = ("Very little of this matches the app's service texts. It may be another service, "
                           "mostly in English, or a recording too far from the chanters.")
        print(f"  ! {tags['warning']}", file=sys.stderr)
    out.write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  {len(found)} parts found, covering {covered / 60:.1f} of {duration / 60:.1f} min; "
          f"{sum(1 for s in segs if s['kind'] == 'gap')} stretches outside the text; "
          f"{sum(1 for s in found if s['review'])} parts flagged. ({time.time() - t0:.0f} s)", file=sys.stderr)
    for s in segs:
        label = s.get("title") or "— outside the text —"
        flag = "  ← check" if s.get("review") else ""
        sc = f"{s['score']:.2f}" if "score" in s else "    "
        print(f"    {fmt(s['start'])}–{fmt(s['end'])}  {sc}  {label}{flag}", file=sys.stderr)
    return tags


def fmt(t):
    t = int(t)
    return f"{t // 3600}:{t // 60 % 60:02d}:{t % 60:02d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help="work folders or audio files")
    ap.add_argument("--all", action="store_true", help=f"every folder in {WORK} without tags.json")
    ap.add_argument("--service", help="skip detection")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--device")
    args = ap.parse_args()
    targets = [prepare(t) for t in args.targets]
    if args.all:
        targets += [d for d in sorted(WORK.glob("*")) if (d / "audio.wav").exists() and not (d / "tags.json").exists()]
    if not targets:
        ap.print_help()
        return
    for wd in targets:
        tag(wd, args.service, args.device, args.force)


if __name__ == "__main__":
    main()
