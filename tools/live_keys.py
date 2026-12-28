#!/usr/bin/env python3
"""List the Live tab's translation keys for a service, with the Greek of each, so translations can be
filled in (Lalia/Resources/Data/translations/en.json and el.json; see Translations in LiveText.swift).

    python3 tools/live_keys.py chrysostom                 # key <tab> Greek, one sentence a line
    python3 tools/live_keys.py chrysostom --template en   # merge empty entries into translations/en.json

Keys (as LiveText makes them): `<service>.<section>.b<block>.s<sentence>`; block = index of the block in
the section (rubrics count), sentence = index of the sentence in the block. A translation may also be given
for a whole block (`….b<block>`) or a whole section (`<service>.<section>`). The day's own texts (readings,
hymns) use their id from days/texts.json in place of `<service>.<section>`.
"""
import argparse
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "Lalia" / "Resources" / "Data"
ENDERS = {".", ";", "\u037e", "\u0387", "\u00b7"}   # as GreekText.endsSentence


def ends_sentence(w):
    w = w.rstrip("\u2019'\u201d\"\u00bb)]")
    return bool(w) and w[-1] in ENDERS


def keys(service):
    lit = json.loads((DATA / "liturgy.json").read_text())
    svc = next(s for s in lit["services"] if s["id"] == service)
    for sec in svc["sections"]:
        part = f"{service}.{sec['id']}"
        for b, blk in enumerate(sec["blocks"]):
            if blk["r"] == "rubric":
                continue
            cur, s = [], 0
            for w in blk["t"].split():
                cur.append(w)
                if ends_sentence(w):
                    yield f"{part}.b{b}.s{s}", " ".join(cur)
                    cur, s = [], s + 1
            if cur:
                yield f"{part}.b{b}.s{s}", " ".join(cur)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("service")
    ap.add_argument("--template", metavar="LANG", help="add missing keys (empty) to translations/LANG.json")
    a = ap.parse_args()
    if a.template:
        f = DATA / "translations" / f"{a.template}.json"
        t = json.loads(f.read_text()) if f.exists() else {}
        n = 0
        for k, _ in keys(a.service):
            if k not in t:
                t[k] = ""
                n += 1
        f.write_text(json.dumps(t, ensure_ascii=False, indent=1) + "\n")
        print(f"{n} keys added to {f}")
    else:
        for k, g in keys(a.service):
            print(f"{k}\t{g}")


if __name__ == "__main__":
    main()
