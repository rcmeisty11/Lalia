#!/usr/bin/env python3
"""Score a Whisper model on a recording it has never seen: how much of the service it finds.

  tools/.venv/bin/python tools/eval_model.py <work folder> --model ~/Lalia/LaliaData/models/<name> [--label lora]
  tools/.venv/bin/python tools/eval_model.py <work folder> --model base

Transcribes the recording with the model (into ~/Lalia/LaliaData/eval/<label>/<recording>/, so the work
folder you tag in is never touched), matches it to the service text the same way pre-tagging does
(without the listen-again passes, so models are compared on their first hearing), and prints a
comparison with every other model scored on the same recording.

For "base" (the stock model) the work folder's own first transcript is reused if it has one.

Until the recording is tagged by hand these are proxies: how much of the audio Whisper wrote
anything for, how many heard lines and words matched the service text, and how confidently. Once you
tag and approve it, run it again: it then also scores each model against your tags.
"""
import argparse
import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_text as MT  # noqa: E402
MT.USE_DAY = True    # the day's readings and hymns count, as in pre-tagging (they're checked on the page)
import transcribe as TR  # noqa: E402

EVAL = Path(__file__).resolve().parents[2] / "LaliaData" / "eval"


def prepare(wd, label):
    ed = EVAL / label / wd.name
    ed.mkdir(parents=True, exist_ok=True)
    for f in ("audio.wav", "info.json"):
        if not (ed / f).exists():
            os.symlink(wd / f, ed / f)
    tags = json.loads((wd / "tags.json").read_text())
    tags.update(status="auto", segments=[])
    (ed / "tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    return ed


def transcribe(wd, ed, model, label):
    if (ed / "transcript.json").exists():
        return
    src = wd / "transcript.json"
    if label == "base" and src.exists() and json.loads(src.read_text()).get("model", TR.STOCK) == TR.STOCK:
        doc = json.loads(src.read_text())
        doc["lines"] = [l for l in doc["lines"] if l.get("source") not in ("relisten", "added")]
        for k in ("anchors", "ends", "parts", "unlinked", "relistened"):
            doc.pop(k, None)
        (ed / "transcript.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        return
    TR.MODEL = model
    TR.transcribe(ed)


GROUPS = ["Litanies", "Readings", "Priest's prayers", "Short hymns", "Long chant", "Other"]


def group_of(key, quiet=False):
    """The kind of text a sentence is, for scoring by part."""
    k = key.split(".", 1)[-1].lower()
    if quiet or k.startswith("anaphora"):
        return "Priest's prayers"
    if key.startswith("day."):
        if any(x in k for x in ("le.ep", "le.go", "prokeimenon", "alleluia")):
            return "Readings"
        if any(x in k for x in ("koinonikon", "communion", "theotokoshymn", "theotokion", "antiphon", "typika",
                                "beatitudes", "makarismoi", "eisodikon")):
            return "Long chant"
        return "Short hymns"
    if any(x in k for x in ("litany", "catechumens", "faithful", "supplication", "thanksgiving", "opening",
                            "dismissal", "holy-things", "communion")):
        return "Litanies"
    if "readings" in k:
        return "Readings"
    if any(x in k for x in ("trisagion", "creed", "lords-prayer", "entrance")):
        return "Short hymns"
    if any(x in k for x in ("cherubic", "koinonikon", "antiphons", "typika", "beatitudes", "theotokion")):
        return "Long chant"
    return "Other"


def quiet_starts(service):
    import lalia_align as LA
    return {(ln.key, str(w)) for ln in LA.service_lines(service) if getattr(ln, "quiet", False) for w, _ in ln.words}


def score(ed, truth=None, window=None, outside=None, quiet=frozenset()):
    if outside is not None:      # the stretches you marked outside the service count for every model
        f = ed / "transcript.json"
        doc = json.loads(f.read_text())
        if doc.get("outside") != outside:
            doc["outside"] = outside
            f.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    view = MT.run(ed, write=False)
    lines = view["lines"]
    if window:
        a, b = window
        inw = lambda t0, t1: t1 > a and t0 < b
    else:
        inw = lambda t0, t1: True
    lines = [l for l in lines if inw(l["start"], l["end"])]
    found = [x for x in view["text"] if x["start"] is not None and inw(x["start"], x["end"])]
    words = [w for x in found for w in x["words"] if w.get("t") is not None and not w.get("est") and not w.get("m")]
    heard = sum(l["end"] - l["start"] for l in lines)
    out = {
        "heard_lines": len(lines),
        "heard_minutes": round(heard / 60, 1),
        "matched_lines": sum(1 for l in lines if l["id"] in {int(k) for k in view["results"]}),
        "sentences_placed": len(found),
        "parts_found": len({x["key"] for x in found}),
        "text_words_heard": len(words),
        "confident_sentences": sum(1 for x in found if x["score"] >= 0.8),
        "mean_score": round(sum(x["score"] for x in found) / max(1, len(found)), 3),
    }
    if truth:                    # your tags on the approved recording: sentences within 3 s of yours
        mine = {(x["key"], x["w0"], x.get("occ", 0)): x["start"] for x in truth}
        got = {(x["key"], x["w0"], x.get("occ", 0)): x["start"] for x in found}
        hit = sum(1 for k, t in got.items() if k in mine and abs(mine[k] - t) <= 3)
        out["agree_with_your_tags"] = f"{hit} of {len(mine)} ({100 * hit / max(1, len(mine)):.0f}%)"
        out["placed_wrongly"] = sum(1 for k, t in got.items() if k in mine and abs(mine[k] - t) > 3)
        by = {}
        for k, t in mine.items():
            g = by.setdefault(group_of(k[0], (k[0], str(k[1])) in quiet), [0, 0])
            g[1] += 1
            g[0] += k in got and abs(got[k] - t) <= 3
        for g in GROUPS:
            if g in by:
                out[f"  {g}"] = f"{by[g][0]} of {by[g][1]} ({100 * by[g][0] / max(1, by[g][1]):.0f}%)"
    return out, found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("workdir")
    ap.add_argument("--model", required=True, help="'base', or a model folder made by train_lora.py")
    ap.add_argument("--label", help="name for this model's results (default: base, or the folder's name)")
    args = ap.parse_args()
    wd = Path(args.workdir).expanduser().resolve()
    base = args.model == "base"
    model = TR.STOCK if base else str(Path(args.model).expanduser())
    label = args.label or ("base" if base else Path(model).name)
    ed = prepare(wd, label)
    transcribe(wd, ed, model, label)

    truth = None
    outside = json.loads((wd / "transcript.json").read_text()).get("outside", [])
    tags = json.loads((wd / "tags.json").read_text())
    from train_lora import TEST_ONLY     # test services stay unapproved: their tags count as they stand
    if tags.get("status") == "approved" or any(x in wd.name for x in TEST_ONLY):
        tv = MT.run(wd, write=False)
        truth = [x for x in tv["text"] if x["start"] is not None]
    # The service's own stretch (not Orthros before it or speeches after): where the stock model
    # placed sentences, so every model is scored on the same minutes.
    bview = EVAL / "base" / wd.name
    window = None
    if bview.exists() and (bview / "transcript.json").exists():
        score(bview, outside=outside)        # (writes the outside stretches into the stock model's copy)
        bf = [x for x in MT.run(bview, write=False)["text"] if x["start"] is not None]
        if bf:
            ts = sorted(x["start"] for x in bf)
            window = (ts[len(ts) // 20] - 120, ts[-len(ts) // 20 - 1] + 300)   # ignore stray outliers
    res, _ = score(ed, truth, window, outside, quiet_starts(tags["service"]))
    res["model"] = model
    f = EVAL / f"{wd.name}.json"
    allres = json.loads(f.read_text()) if f.exists() else {}
    allres[label] = res
    f.write_text(json.dumps(allres, ensure_ascii=False, indent=1), encoding="utf-8")

    labels = list(allres)
    keys = [k for k in res if k != "model"]
    print(f"\n{wd.name}" + (f"  (scored {window[0] / 60:.0f}–{window[1] / 60:.0f} min)" if window else ""))
    print(f"{'':24s}" + "".join(f"{l[:18]:>20s}" for l in labels))
    for k in keys:
        print(f"{k:24s}" + "".join(f"{str(allres[l].get(k, '')):>20s}" for l in labels))


if __name__ == "__main__":
    main()
