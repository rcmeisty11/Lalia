#!/usr/bin/env python3
"""Guess when a recorded Liturgy was served, from what was heard in it.

  tools/.venv/bin/python tools/texts/guess_date.py <recording id or work folder> [--apply]

Every Epistle and Gospel in the lectionary, and the Resurrection hymn of each tone, is looked for in the
Whisper transcript. The readings heard fix the day in the church year (the 9th Sunday of Luke, a
feast…); the tone fixes the year, since the same Sunday falls in a different tone each year. Dates
from 2015 to today are then ranked by how well they explain what was heard.

With --apply, a clear winner is written into the recording's info.json as "date" (with
"date_source"), after a backup, so pre-tagging uses that day's texts. A date in info.json always wins
over the title; delete it to undo.
"""
import argparse
import json
import re
import shutil
import sys
import unicodedata
from datetime import date, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ages  # noqa: E402
import calendar_gr as C  # noqa: E402

WORK = Path(__file__).resolve().parents[3] / "LaliaData" / "work"
BACKUPS = Path(__file__).resolve().parents[3] / "LaliaData" / "backups"
STOP = None


def bare(s):
    s = unicodedata.normalize("NFD", s.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in s if not unicodedata.combining(c))).replace("ς", "σ")


def words(text):
    global STOP
    if STOP is None:
        STOP = {bare(w) for w in ("και του της των τον την το τα ο η οι αι εν εις επι προς δια μετα απο υπο ημων ημας "
                                  "ημιν σου σοι σε αυτου αυτω αυτον ως οτι γαρ δε μη ου ουκ κυριε κυριος θεος θεου "
                                  "αμην ιησους ιησου ειπεν λεγω υμιν").split()}
    return [b for b in (bare(w) for w in text.split()) if len(b) >= 4 and b not in STOP]


def heard(wd):
    t = json.loads((wd / "transcript.json").read_text())
    out = []
    for ln in t["lines"]:
        for w in ln.get("words") or [{"text": ln["text"], "start": ln["start"]}]:
            b = bare(w["text"])
            if len(b) >= 4 and b not in STOP:
                out.append((w["start"], b))
    return out


def score(text, H):
    """Share of the text's distinct words heard together in one stretch, and where."""
    cw = set(words(text))
    if len(cw) < 6:
        return 0.0, None
    span = min(max(len(cw) * 2.0, 40), 900)
    hits = [(t, w) for t, w in H if w in cw]
    best, at, j = 0, None, 0
    for i in range(len(hits)):
        while hits[i][0] - hits[j][0] > span:
            j += 1
        n = len({w for _, w in hits[j:i + 1]})
        if n > best:
            best, at = n, hits[j][0]
    return best / len(cw), at


def readings(L, kind):
    """{topic: text} for every Liturgy Epistle or Gospel in the lectionary."""
    pre, word = ("ep", "Epistle") if kind == "epistle" else ("go", "Gospel")
    out = {}
    for k in L.raw:
        topic, key = k.split("~", 1)
        if topic.startswith(f"le.{pre}.") and re.fullmatch(rf"le\w\wLI\.{word}\.text", key):
            t = L.text(k)
            if t:
                out[topic] = t
    return out


def day_codes(d):
    """The lectionary topics a date's Liturgy may read: its cycle reading, its Menaion day, its special
    Sunday or Saturday."""
    x = C.day(d)
    go = {f"le.go.me.{x.md}"} | {f"le.go.me.{s}" for s in x.special}
    ep = {f"le.ep.me.{x.md}", f"le.ep.mc.d{x.mc:03d}"} | {f"le.ep.me.{s}" for s in x.special}
    if x.mt:
        go.add(f"le.go.mc.d{C.MT_DAY[x.mt]:03d}")
        ep.add(f"le.ep.mc.d{C.MT_DAY[x.mt]:03d}")
    elif x.mc <= 127 or not x.lu:
        go.add(f"le.go.mc.d{x.mc:03d}")
    if x.lu:
        go.add(f"le.go.lu.d{x.lu:03d}")
    return x, ep, go


def guess(wd, start=date(2015, 1, 1), end=None):
    L = ages.load()
    words("")                     # sets up the stop words
    H = heard(wd)
    found = {}
    for kind in ("epistle", "gospel"):
        sc = sorted(((score(t, H)[0], topic) for topic, t in readings(L, kind).items()), reverse=True)
        found[kind] = sc[:5]
    tones = sorted(((score(L.text(f"oc.m{n}.d1~ocVE.Apolytikion.text"), H)[0], n) for n in range(1, 9)), reverse=True)
    best_go = {t: s for s, t in found["gospel"] if s >= 0.25}
    best_ep = {t: s for s, t in found["epistle"] if s >= 0.20}
    tone_sc = {n: s for s, n in tones}
    end = end or date.today()
    ranked = []
    d = start
    while d <= end:
        x, ep, go = day_codes(d)
        g = max((best_go.get(t, 0) for t in go), default=0)
        e = max((best_ep.get(t, 0) for t in ep), default=0)
        if g or e:
            tn = tone_sc.get(x.tone, 0) if d.weekday() == 6 and x.tone else 0
            s = 2 * g + e + tn + (0.05 if d.weekday() == 6 else 0)
            ranked.append((round(s, 3), d, g, e, x.tone, tn))
        d += timedelta(days=1)
    ranked.sort(key=lambda r: (-r[0], -r[1].toordinal()))
    return found, tones, ranked


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("recording")
    ap.add_argument("--apply", action="store_true", help="write a clear winner into info.json")
    args = ap.parse_args()
    p = Path(args.recording).expanduser()
    wd = p if p.is_dir() else next(WORK.glob(f"*{args.recording}*"))
    found, tones, ranked = guess(wd)
    L = ages.load()
    print(wd.name)
    for kind in ("gospel", "epistle"):
        print(f"  {kind} heard: " + ", ".join(
            f"{L.text(t + '~' + ('le' + t.split('.')[2] + 'LI.' + ('Gospel' if kind == 'gospel' else 'Epistle') + '.chapverse')) or t} "
            f"[{t}] {s:.0%}" for s, t in found[kind][:3]))
    print("  tone: " + ", ".join(f"{n} {s:.0%}" for s, n in tones[:3]))
    if not ranked:
        print("  no reading heard clearly enough to date it")
        return
    print("  most likely dates:")
    for s, d, g, e, tone, tn in ranked[:6]:
        print(f"    {d} {C.WEEKDAYS[d.weekday()]:9s} score {s:.2f}  (Gospel {g:.0%}, Epistle {e:.0%}, tone {tone} {tn:.0%})")
    top = ranked[0]
    # Years whose calendar repeats (same Pascha) explain the readings equally well: take the most recent.
    same = [r for r in ranked if r[0] == top[0]]
    other = next((r for r in ranked if r[0] < top[0]), None)
    if len(same) > 1:
        print(f"  (the same day in {', '.join(str(r[1].year) for r in same[1:])} fits as well; taking the most recent)")
    clear = top[2] >= 0.3 and (other is None or top[0] - other[0] >= 0.1)
    if not clear:
        print("  not a clear winner: set the date by hand in info.json if you know it")
        return
    if args.apply:
        f = wd / "info.json"
        info = json.loads(f.read_text())
        if info.get("date") and info.get("date_source") != "guessed from the readings heard":
            print(f"  info.json already has a date ({info['date']}); left as is")
            return
        BACKUPS.mkdir(exist_ok=True)
        shutil.copy(f, BACKUPS / f"{wd.name[-13:-1]}-info-{datetime.now():%Y%m%d-%H%M%S}.json")
        info.update(date=top[1].isoformat(), date_source="guessed from the readings heard")
        f.write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"  → wrote date {top[1]} into info.json")


if __name__ == "__main__":
    main()
