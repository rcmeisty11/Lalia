#!/usr/bin/env python3
"""Live replay test: play a tagged recording's transcript to the live tracker as if it were live, and
measure how often Lalia would show the right place.

  tools/.venv/bin/python tools/live_replay.py <work dir or recording id> [--transcript F] [--delay 2]
        [--from SEC] [--no-template] [--timeline]

- **Truth** is the recording's tags.json: each part of the service and when it was sung.
- **The tracker** gets each heard word `--delay` seconds after it ends. That allows for live
  Whisper working in short chunks.
- **Whisper's own words are used** (a line's "heard"), not your corrections, and none of your tags.
- **It starts at `--from`.** The default is the end of the stretches you marked as outside the
  service, as if someone opened Lalia at the Opening Blessing. `--from 0` makes it hear the Orthros too.

Scores, once a second, over the time a tagged part is being sung:
- **right part:** the part shown is the part being sung.
- **right or guessed:** counts the template's guess of the next part as shown, when there is one.
- **catch-up:** how long after a part starts Lalia shows it. Parts of 15 s or more; the median, and
  how many it never showed.
- **after a break:** how long after a stretch of 60 s or more outside the text (a sermon, an
  unknown hymn) Lalia is right again.

Caveat: the transcript was made with Whisper over the whole file, which hears a little better than live
chunks will.
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import daytext  # noqa: E402
import lalia_align as LA  # noqa: E402
import live_track  # noqa: E402
import match_text as MT  # noqa: E402

WORK = MT.WORK


def find(arg):
    p = Path(arg).expanduser()
    if p.is_dir():
        return p
    hits = [d for d in WORK.iterdir() if arg in d.name]
    if len(hits) != 1:
        sys.exit(f"{arg!r}: {len(hits)} recordings match")
    return hits[0]


def heard(transcript):
    """Whisper's words as it heard them (not your corrections), in time order."""
    out = []
    for ln in sorted(transcript["lines"], key=lambda l: l["start"]):
        text = ln.get("heard", ln["text"])
        toks = MT.words_of(text)
        old = ln.get("words") or []
        if [w["text"] for w in old] == toks:
            out += [{"text": w["text"], "start": w["start"], "end": w["end"]} for w in old]
        elif toks:
            total = sum(len(t) + 1 for t in toks)
            t = ln["start"]
            for tok in toks:
                d = (ln["end"] - ln["start"]) * (len(tok) + 1) / total
                out.append({"text": tok, "start": t, "end": t + d}); t += d
    return out


def truth_of(tags, outside):
    """[(start, end, key)] of the tagged parts, consecutive ones of the same part merged, and the
    breaks [(start, end)] between them."""
    segs = sorted((s["start"], s["end"], s["key"]) for s in tags["segments"] if s["kind"] == "section")
    segs = [s for s in segs if not any(a <= s[0] < b for a, b in outside)]
    parts = []
    for a, b, k in segs:
        if parts and parts[-1][2] == k and a - parts[-1][1] < 30:
            parts[-1] = (parts[-1][0], max(b, parts[-1][1]), k)
        else:
            parts.append((a, b, k))
    breaks = [(parts[i][1], parts[i + 1][0]) for i in range(len(parts) - 1) if parts[i + 1][0] - parts[i][1] >= 60]
    return parts, breaks


def hosts(lines):
    """{day key: the fixed part it's sung in} (the day's Epistle → Epistle and Gospel…): parts are
    scored at that level, as tags made before the day texts existed name only the fixed part."""
    out, keys = {}, [ln.key for ln in lines]
    for k in keys:      # tags made before these litanies were in the text named them the Fervent Litany
        if k.split(".")[-1] in live_track.OFTEN_OMITTED:
            out[k] = k.rsplit(".", 1)[0] + ".fervent-litany"
    for i, k in enumerate(keys):
        if k.startswith("day.") and k not in out:
            out[k] = next((x for x in keys[i:] if not x.startswith("day.")),
                          next((x for x in reversed(keys[:i]) if not x.startswith("day.")), k))
    return out


def offline(transcript, service, day, t_from, end, H):
    """The whole-recording matcher on the same words, without your tags, as a ceiling: at each
    second, the part of the last sentence that began. {second: key}"""
    bare = {"lines": [dict(l, text=l.get("heard", l["text"])) for l in transcript["lines"]
                      if l["start"] >= t_from]}
    every, timed, _, _ = MT.match(bare, service, None, day)
    # a prayer the priest reads over the choir doesn't move the place shown: the hymn is what people follow
    quiet = {(ln.key, ln.words[0][0]) for ln in every if getattr(ln, "quiet", False)}
    starts = sorted((x["start"], x["key"]) for x in timed if x["start"] is not None
                    and (x["key"], x["words"][0]["w"]) not in quiet)
    out, k, cur = {}, 0, None
    for t in range(int(t_from), int(end) + 1):
        while k < len(starts) and starts[k][0] <= t:
            cur = H.get(starts[k][1], starts[k][1]); k += 1
        out[t] = cur
    return out


def template_for(service, exclude):
    """A tagged recording's parts (learn.py's template), not the one being tested."""
    import learn
    recs = [r for r in learn.template(service) if exclude not in r.get("recording", "")]
    return max(recs, key=lambda r: len(r["parts"]))["parts"] if recs else None


def replay(wd, transcript_file=None, delay=2.0, t_from=None, use_template=True, timeline=False, knobs=None, compare=True):
    wd = find(wd)
    tags = json.loads((wd / "tags.json").read_text())
    work_tr = json.loads((wd / "transcript.json").read_text())
    transcript = json.loads(Path(transcript_file).read_text()) if transcript_file else work_tr
    outside = [(o["t0"], o["t1"]) for o in work_tr.get("outside", [])]
    day = daytext.recording_date(wd)
    lines = daytext.service_lines(tags["service"], day)[0] if day else LA.service_lines(tags["service"])
    H = hosts(lines)
    for sg in tags["segments"]:
        if sg["kind"] == "section":
            sg["key"] = H.get(sg["key"], sg["key"])
    parts, breaks = truth_of(tags, outside)
    tpl = template_for(tags["service"], wd.name) if use_template else None
    H = hosts(lines)
    if tpl:
        tpl = [dict(p, key=H.get(p["key"], p["key"])) for p in tpl]
    T = live_track.Tracker(lines, tpl, optional=MT.variants_of(tags["service"]), **(knobs or {}))
    if t_from is None:
        t_from = max((b for a, b in outside), default=0.0)
    words = [w for w in heard(transcript) if w["start"] >= t_from]
    end = parts[-1][1] if parts else tags["duration"]

    off = offline(transcript, tags["service"], day, t_from, end, H) if compare else None
    shown, k, t0 = [], 0, time.time()
    for t in np.arange(t_from, end, 1.0):
        while k < len(words) and words[k]["end"] + delay <= t:
            T.hear(words[k]); k += 1
        now = T.now(float(t))
        now["day"] = now["key"]
        now["key"] = H.get(now["key"], now["key"])
        now["guess"] = H.get(now["guess"], now["guess"])
        shown.append((float(t), now))
    took = time.time() - t0

    def truth_at(t):
        for a, b, key in parts:
            if a <= t < b:
                return key
        return None

    sung = [(t, truth_at(t), s) for t, s in shown if truth_at(t)]
    right = sum(1 for t, k_, s in sung if s["key"] == k_)
    right_g = sum(1 for t, k_, s in sung if (s["guess"] or s["key"]) == k_ or s["key"] == k_)
    catch, missed = [], []
    for a, b, key in parts:
        if b - a < 15 or b <= t_from:
            continue
        hit = next((t for t, s in shown if max(a, t_from) <= t < b and (s["key"] == key)), None)
        (catch.append(hit - a) if hit is not None else missed.append(key))
    rec = []
    for a, b in breaks:
        if a < t_from:
            continue
        hit = next((t for t, s in shown if t >= b and s["key"] == truth_at(t)), None)
        rec.append(hit - b if hit is not None else None)
    titles = MT.all_titles()
    by = {}
    for t, k_, sh in sung:
        b = by.setdefault(k_, [0, 0, 0])
        b[0] += 1; b[1] += sh["key"] == k_; b[2] += off.get(int(t)) == k_ if off is not None else 0
    # Walking in mid-service: how long until the right part is first shown, and how often it is right in
    # the first five minutes after t_from (sung time only).
    first = next((t for t, k_, sh in sung if sh["key"] == k_), None)
    early = [(t, k_, sh) for t, k_, sh in sung if t < t_from + 300]
    # …and fairly: from the first moment after t_from that words can be heard (a litany, reading or short
    # hymn, not long chant), until the right part shows.
    from eval_model import group_of
    hearable = next((t for t, k_, sh in sung if group_of(k_) in ("Litanies", "Readings", "Short hymns")), None)
    after = next((t for t, k_, sh in sung if hearable is not None and t >= hearable and sh["key"] == k_), None)
    # Seconds in the first five minutes a wrong part was on screen (worse than "Listening…").
    wrong5 = sum(1 for t, sh in shown if t < t_from + 300 and sh["key"] and truth_at(t) and sh["key"] != truth_at(t))
    res = {
        "first_right_s": round(first - t_from) if first is not None else None,
        "hearable_to_right_s": round(after - hearable) if after is not None else None,
        "wrong_first_5min_s": wrong5,
        "right_first_5min": f"{100 * sum(1 for t, k_, sh in early if sh['key'] == k_) / max(1, len(early)):.0f}%",
        "recording": wd.name, "transcript": transcript.get("model", "?"), "from": t_from, "delay": delay,
        "template": bool(tpl), "words": len(words), "text_words": len(T.keys), "replay_s": round(took, 1),
        "sung_s": len(sung),
        "right_part": f"{100 * right / max(1, len(sung)):.0f}%",
        "right_or_guessed": f"{100 * right_g / max(1, len(sung)):.0f}%",
        "parts_scored": len(catch) + len(missed),
        "catch_up_median_s": round(float(np.median(catch)), 1) if catch else None,
        "catch_up_within_10s": f"{sum(1 for c in catch if c <= 10)} of {len(catch) + len(missed)}",
        "never_shown": [titles.get(m, {}).get("en", m) for m in missed],
        "after_breaks_s": [round(x) if x is not None else None for x in rec],
        "offline_right_part": f"{100 * sum(v[2] for v in by.values()) / max(1, len(sung)):.0f}%" if off is not None else None,
        "by_part": {titles.get(k_, {}).get("en", k_): f"{v[0]}s live {100 * v[1] / v[0]:.0f}%"
                    + (f" offline {100 * v[2] / v[0]:.0f}%" if off is not None else "")
                    for k_, v in sorted(by.items(), key=lambda kv: next(a for a, b, k in parts if k == kv[0]))},
    }
    if timeline:
        prev = None
        for t, s in shown:
            tk = truth_at(t)
            row = (s["key"], s["guess"], tk)
            if row != prev:
                mark = "ok " if s["key"] == tk else "gs " if s["guess"] == tk and tk else "   " if tk is None else "XX "
                print(f"{mark}{int(t) // 60:4d}:{int(t) % 60:02d}  "
                      f"shown {titles.get(s['key'], {}).get('en', s['key'])!s:40.40}  "
                      f"guess {titles.get(s['guess'], {}).get('en', s['guess']) if s['guess'] else '-'!s:28.28}  "
                      f"sung {titles.get(tk, {}).get('en', tk) if tk else '-'}")
                prev = row
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("recordings", nargs="+")
    ap.add_argument("--transcript", help="a transcript.json from another model (eval/<model>/<recording>/)")
    ap.add_argument("--delay", type=float, default=2.0)
    ap.add_argument("--from", dest="t_from", type=float)
    ap.add_argument("--no-template", action="store_true")
    ap.add_argument("--timeline", action="store_true")
    ap.add_argument("--skip-fixed", type=float, default=live_track.SKIP_FIXED)
    ap.add_argument("--margin", type=float, default=live_track.MARGIN)
    ap.add_argument("--pace", type=float, default=live_track.PACE)
    ap.add_argument("--pace-cost", type=float, default=live_track.PACE_COST)
    ap.add_argument("--jump", type=float, default=live_track.JUMP)
    a = ap.parse_args()
    for r in a.recordings:
        res = replay(r, a.transcript, a.delay, a.t_from, not a.no_template, a.timeline,
                     {"skip_fixed": a.skip_fixed, "margin": a.margin,
                      "pace": a.pace, "pace_cost": a.pace_cost, "jump": a.jump})
        print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
