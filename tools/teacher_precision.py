#!/usr/bin/env python3
"""How often the teacher pool's confident sentences are right: the teacher run, scored on the test services.

  tools/.venv/bin/python tools/teacher_precision.py

For each test service (train_lora.TEST_ONLY), it does what teacher_pretag.py does to a pool service:
lora-4's first transcript (reused from ~/Lalia/LaliaData/eval/lora-4), two listen-again passes, then
matching, all in ~/Lalia/LaliaData/eval/teacher/ so your work folders are never touched. It does not use
your "outside the service" marks, because the pool doesn't have them.

Each sentence it places is then checked against your tags:
  right     you tagged the same sentence within 3 s
  wrong     you tagged it more than 3 s away
  untagged  you didn't tag it (unheard, outside the service, or a wrong placement: can't tell)
Precision = right / (right + wrong), at several score cutoffs, so the export can pick its cutoff.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import learn  # noqa: E402
import match_text as MT  # noqa: E402
import pretag  # noqa: E402
import review  # noqa: E402
from eval_model import group_of  # noqa: E402
from train_lora import TEST_ONLY  # noqa: E402

HOME = Path(__file__).resolve().parents[2] / "LaliaData"
OUT = HOME / "eval" / "teacher"
CUTS = (0.0, 0.8, 0.85, 0.9, 0.95)


def prepare(wd):
    ed = OUT / wd.name
    ed.mkdir(parents=True, exist_ok=True)
    for f in ("audio.wav", "info.json"):
        if not (ed / f).exists():
            os.symlink(wd / f, ed / f)
    if not (ed / "tags.json").exists():
        tags = json.loads((wd / "tags.json").read_text())
        tags.update(status="auto", segments=[])
        (ed / "tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    if not (ed / "transcript.json").exists():
        src = HOME / "eval" / "lora-4" / wd.name / "transcript.json"
        doc = json.loads(src.read_text())
        doc["lines"] = [l for l in doc["lines"] if l.get("source") not in ("relisten", "added")]
        for k in ("anchors", "ends", "parts", "unlinked", "relistened", "outside"):
            doc.pop(k, None)
        (ed / "transcript.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        learn.learn()
        learn._spell = None
        for k in range(2):
            if not pretag.relisten_pass(ed, f"round {k + 1}"):
                break
    return ed


def ident(x):
    return x["key"], x["w0"], x.get("occ", 0)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    review.EDITS = OUT / "edits.jsonl"
    tests = [wd for wd in sorted((HOME / "work").iterdir()) if any(t in wd.name for t in TEST_ONLY)]
    total = {c: [0, 0, 0] for c in CUTS}
    groups = {}
    wrong_list = []
    for wd in tests:
        ed = prepare(wd)
        truth = {ident(x): x["start"] for x in MT.run(wd, write=False)["text"] if x["start"] is not None}
        found = [x for x in MT.run(ed, write=False)["text"] if x["start"] is not None]
        print(f"\n{wd.name}: {len(truth)} sentences tagged by you, {len(found)} placed by the teacher run")
        print(f"  {'cutoff':>7s} {'placed':>7s} {'right':>6s} {'wrong':>6s} {'untagged':>9s} {'precision':>10s}")
        for c in CUTS:
            r = w = u = 0
            for x in found:
                if x["score"] < c:
                    continue
                t = truth.get(ident(x))
                if t is None:
                    u += 1
                elif abs(t - x["start"]) <= 3:
                    r += 1
                else:
                    w += 1
                    if c == 0.8:
                        wrong_list.append((wd.name[-14:-1], x["title"], round(x["start"]), round(t), x["score"]))
                if c == 0.8:
                    g = groups.setdefault(group_of(x["key"], x.get("q")), [0, 0])
                    g[0] += t is not None and abs(t - x["start"]) <= 3
                    g[1] += t is not None
            total[c][0] += r
            total[c][1] += w
            total[c][2] += u
            print(f"  {c:7.2f} {r + w + u:7d} {r:6d} {w:6d} {u:9d} {100 * r / max(1, r + w):9.1f}%")
    print("\nBoth test services together:")
    for c, (r, w, u) in total.items():
        print(f"  score ≥ {c:.2f}: {r} right, {w} wrong, {u} untagged → precision {100 * r / max(1, r + w):.1f}%")
    print("\nAt ≥ 0.80, by kind of text (right of those you tagged):")
    for g, (r, n) in sorted(groups.items()):
        print(f"  {g:18s} {r} of {n} ({100 * r / max(1, n):.0f}%)")
    print("\nWrong at ≥ 0.80 (recording, sentence, teacher time, your time, score):")
    for x in wrong_list:
        print("  ", x)


if __name__ == "__main__":
    main()
