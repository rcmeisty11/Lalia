#!/usr/bin/env python3
"""Learn from the recordings you tagged, to pre-tag new ones.

  tools/.venv/bin/python tools/learn.py          # rebuild what's learned from every approved recording

From each approved recording tagged on the transcript page it learns:
  template.json   how the service unfolds: each part's place and length (from your tags and the
                  confident matches). Used to suggest where parts are in a new recording that the
                  transcript can't place (sung parts Whisper doesn't hear, like the Cherubic Hymn).
  spellings.json  how Whisper writes the service's words («Ελεήιστον» for «ἐλέησον»…), from every
                  word it matched. Used so those spellings count as the right word when matching.
Both go in ~/Lalia/LaliaData/learned/.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_text as MT  # noqa: E402

WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"
LEARNED = Path(__file__).resolve().parents[2] / "LaliaData" / "learned"
CLUSTER_GAP = 180.0      # sentences of one part further apart than this are separate clusters


def part_spans(view):
    """{part key: (start, end)} in one tagged recording: each part's main cluster of sentences
    (stray single matches far away are left out), and your part marks."""
    times = {}
    for x in view["text"]:
        if x["start"] is not None:
            times.setdefault(x["key"], []).append((x["start"], x["end"]))
    out = {}
    for key, ts in times.items():
        ts.sort()
        clusters, cur = [], [ts[0]]
        for a, b in ts[1:]:
            if a - cur[-1][1] > CLUSTER_GAP:
                clusters.append(cur)
                cur = []
            cur.append((a, b))
        clusters.append(cur)
        main = max(clusters, key=lambda c: (len(c), -c[0][0]))
        out[key] = (main[0][0], max(b for _, b in main))
    for m in view.get("parts", []):
        a, b = out.get(m["key"], (m["t"], m["end"]))
        out[m["key"]] = (min(a, m["t"]), max(b, m["end"]))
    return out


def learn():
    LEARNED.mkdir(parents=True, exist_ok=True)
    recs, spell = [], {}
    for wd in sorted(WORK.glob("*")):
        t, f = wd / "tags.json", wd / "transcript.json"
        if not (t.exists() and f.exists()):
            continue
        tags = json.loads(t.read_text())
        if tags.get("status") != "approved" or tags.get("method") != "transcript":
            continue
        view = MT.run(wd, write=False)
        for h, x in MT.LAST_PAIRS:           # how Whisper wrote each word it matched
            if h != x:
                spell.setdefault(h, {}).setdefault(x, 0)
                spell[h][x] += 1
        spans = part_spans(view)
        recs.append({"recording": wd.name, "service": tags["service"], "duration": tags["duration"],
                     "parts": [{"key": k, "start": round(a, 2), "end": round(b, 2)}
                               for k, (a, b) in sorted(spans.items(), key=lambda kv: kv[1][0])]})
    (LEARNED / "template.json").write_text(json.dumps({"recordings": recs}, ensure_ascii=False, indent=1),
                                           encoding="utf-8")
    # Keep spellings seen at least twice, of four letters or more, that aren't themselves words of
    # the service (Whisper splits «Μετὰ» as «Με τα»: "τα" must not become «μετά» everywhere).
    import lalia_align as LA
    vocab = {MT.sound(w) for svc in {r["service"] for r in recs} for ln in LA.service_lines(svc) for _, w in ln.words}
    keep = {h: xs for h, xs in spell.items() if max(xs.values()) >= 2 and len(h) >= 4 and h not in vocab}
    (LEARNED / "spellings.json").write_text(json.dumps(keep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Learned from {len(recs)} recording{'s' if len(recs) != 1 else ''}: "
          f"{sum(len(r['parts']) for r in recs)} part places, {len(keep)} Whisper spellings "
          f"→ {LEARNED}", file=sys.stderr)
    return recs, keep


def template(service):
    f = LEARNED / "template.json"
    if not f.exists():
        return []
    return [r for r in json.loads(f.read_text())["recordings"] if r["service"] == service]


def suggest(view, service):
    """Where the parts not yet found in this recording probably are: your tagged recordings give
    each part's place relative to its neighbours; the parts found here pin those places to this
    recording's clock (it may be slower or faster, or have more before or between). Returns
    [{key, t, end, why}] for parts with nothing found or tagged."""
    recs = template(service)
    if not recs:
        return []
    found = part_spans(view)
    titles = {x["key"]: x["title"] for x in view["text"]}
    sung = {x["key"] for x in view["text"] if x.get("sung") is not False}
    out = {}
    for rec in recs:
        tp = {p["key"]: (p["start"], p["end"]) for p in rec["parts"]}
        # parts found in both, in an order that agrees (stray matches out of order are left out)
        common = sorted((tp[k][0], found[k][0], k) for k in tp if k in found)
        chain = longest_increasing(common)
        if len(chain) < 2:
            continue
        xs = np.array([c[0] for c in chain])
        ys = np.array([c[1] for c in chain])
        for k, (a, b) in tp.items():
            if k in found or k not in sung:
                continue
            t = float(np.interp(a, xs, ys, left=np.nan, right=np.nan))
            if np.isnan(t):          # before the first or after the last part found: same distance
                j = 0 if a < xs[0] else -1
                t = ys[j] + (a - xs[j])
            i = np.searchsorted(xs, a)
            lo, hi = max(0, i - 1), min(len(xs) - 1, i)
            scale = (ys[hi] - ys[lo]) / (xs[hi] - xs[lo]) if hi > lo and xs[hi] > xs[lo] else 1.0
            scale = float(min(max(scale, 0.5), 2.5))
            prev = chain[lo][2] if xs[lo] <= a else None
            why = (f"in your tagged Liturgy it comes {fmt(a - xs[lo])} after {titles.get(prev, prev)}"
                   if prev else "from your tagged Liturgy")
            out.setdefault(k, []).append((t, t + (b - a) * scale, why))
    # A part must come after the parts found here that precede it in the service, and before those
    # that follow it (a hierarchical Liturgy is longer and paced differently from your tagged one).
    first = {}
    for x in view["text"]:
        if x["start"] is not None:
            first[x["key"]] = min(first.get(x["key"], x["start"]), x["start"])
    for m in view.get("parts", []):
        first[m["key"]] = min(first.get(m["key"], m["t"]), m["t"])
    order = []
    for x in view["text"]:
        if x["key"] not in order:
            order.append(x["key"])
    sugg = []
    for k, cands in out.items():
        t = float(np.median([c[0] for c in cands]))
        e = float(np.median([c[1] for c in cands]))
        i = order.index(k) if k in order else -1
        lo = max([first[q] for q in order[:i] if q in first], default=0.0)
        hi = min([first[q] for q in order[i + 1:] if q in first], default=view["duration"])
        if hi - lo < 10:
            continue                          # no room for it between the parts found
        d = e - t
        if not lo <= t <= hi - 5:
            t = lo + 1.0                      # right after the part before it starts
        e = min(t + d, hi)
        sugg.append({"key": k, "title": titles.get(k, k), "t": round(t, 1), "end": round(e, 1),
                     "why": cands[0][2] + (f"; it must come between {fmt(lo)} and {fmt(hi)} here" if t == lo + 1.0 else "")})
    return sorted(sugg, key=lambda s: s["t"])


def longest_increasing(pairs):
    """The longest run of (template time, this recording's time, key) rising in both."""
    n = len(pairs)
    if not n:
        return []
    best, prev = [1] * n, [-1] * n
    for i in range(n):
        for j in range(i):
            if pairs[j][1] < pairs[i][1] and best[j] + 1 > best[i]:
                best[i], prev[i] = best[j] + 1, j
    i = int(np.argmax(best))
    out = []
    while i >= 0:
        out.append(pairs[i])
        i = prev[i]
    return out[::-1]


def fmt(s):
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}" if s < 3600 else f"{s // 3600}:{s // 60 % 60:02d}:{s % 60:02d}"


_spell = None


def spellings():
    """{Whisper's spelling (as sound): {text word (as sound): count}}, learned; {} if none yet."""
    global _spell
    if _spell is None:
        f = LEARNED / "spellings.json"
        _spell = json.loads(f.read_text()) if f.exists() else {}
    return _spell


if __name__ == "__main__":
    learn()
