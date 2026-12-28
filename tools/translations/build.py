#!/usr/bin/env python3
"""Build the Live tab's English translations (Data/translations/en.json) from the translations here.

  python3 tools/translations/build.py chrysostom

For each service: <service>-greek.tsv lists each distinct Greek sentence once (number, first key, Greek;
made by this script with --dump), and <service>-en.tsv has the English for each number. Every key whose
Greek is that sentence gets the English, so a repeated "Κύριε, ἐλέησον" is translated once.

The English is Lalia's own translation, made from the Greek for this app (no published translation
was used), so it carries no outside copyright.
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DEST = ROOT / "Lalia" / "Resources" / "Data" / "translations" / "en.json"


def keys(service):
    out = subprocess.run([sys.executable, str(ROOT / "tools" / "live_keys.py"), service],
                         capture_output=True, text=True, check=True).stdout
    return [l.split("\t", 1) for l in out.splitlines()]


def main():
    service = sys.argv[1]
    ks = keys(service)
    if "--dump" in sys.argv:
        seen = {}
        for k, g in ks:
            seen.setdefault(g, (len(seen), k))
        (HERE / f"{service}-greek.tsv").write_text("".join(f"{i}\t{k}\t{g}\n" for g, (i, k) in seen.items()))
        print(f"{len(seen)} distinct sentences → {service}-greek.tsv")
        return
    greek = [l.rstrip("\n").split("\t") for l in open(HERE / f"{service}-greek.tsv")]
    en = dict(l.rstrip("\n").split("\t", 1) for l in open(HERE / f"{service}-en.tsv"))
    by_greek = {g: en.get(i) for i, _, g in greek}
    cur = json.loads(DEST.read_text() or "{}") if DEST.exists() else {}
    n = missing = 0
    for k, g in ks:
        if by_greek.get(g):
            cur[k] = by_greek[g]; n += 1
        else:
            missing += 1
    DEST.write_text(json.dumps(cur, ensure_ascii=False, indent=1, sort_keys=True))
    print(f"{n} sentences translated, {missing} without English → {DEST.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
