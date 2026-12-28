#!/usr/bin/env python3
"""Renumber tags after the service text changes: every (section key, word index) in each recording's
transcript.json (anchors, ends, unlinked) and tags.json / tags.aligned.json is moved to the same word
in the new text. Old and new words of each section are lined up by sound (difflib), so inserted text
and punctuation changes are handled. Backs up every file it changes to ~/Lalia/LaliaData/backups.

  tools/.venv/bin/python tools/migrate_words.py <old liturgy.json> [--dry-run]
"""
import difflib
import json
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402
import match_text as MT  # noqa: E402

BACKUPS = Path(__file__).resolve().parents[2] / "LaliaData" / "backups"


def words_by_key(liturgy):
    out = {}
    for s in liturgy["services"]:
        for ln in LA.service_lines(s["id"], liturgy):
            out.setdefault(ln.key, []).extend(t for _, t in ln.words)
    return out


def maps(old, new):
    """{key: {old index: new index}} for sections whose words changed."""
    o, n = words_by_key(old), words_by_key(new)
    out = {}
    for k in o:
        if k not in n or o[k] == n[k]:
            continue
        a, b = [MT.sound(w) for w in o[k]], [MT.sound(w) for w in n[k]]
        m = {}
        for blk in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
            for i in range(blk.size):
                m[blk.a + i] = blk.b + i
        out[k] = m
    return out


def main():
    old = json.loads(Path(sys.argv[1]).read_text())
    new = json.loads((LA.DATA / "liturgy.json").read_text())
    dry = "--dry-run" in sys.argv
    M = maps(old, new)
    stamp = time.strftime("%Y%m%d-%H%M")
    lost = []

    def mv(key, w, where):
        if key not in M or w is None:
            return w
        if w not in M[key]:
            lost.append((where, key, w))
            return w
        return M[key][w]

    for wd in sorted(MT.WORK.iterdir()):
        for fn in ("transcript.json", "tags.json", "tags.aligned.json"):
            f = wd / fn
            if not f.exists():
                continue
            d = json.loads(f.read_text())
            before = json.dumps(d, ensure_ascii=False)
            if fn == "transcript.json":
                for kind in ("anchors", "ends"):
                    for a in d.get(kind, []):
                        a["w"] = mv(a["key"], a["w"], wd.name)
                for u in d.get("unlinked", []):
                    u["w0"], u["w1"] = mv(u["key"], u["w0"], wd.name), mv(u["key"], u["w1"], wd.name)
            else:
                for s in d.get("segments", []):
                    for ln in s.get("lines") or []:
                        if isinstance(ln, dict):
                            for w in ln.get("words", []):
                                w["w"] = mv(ln.get("key"), w.get("w"), wd.name)
            if json.dumps(d, ensure_ascii=False) != before:
                print(f"{wd.name[-14:]} {fn}: renumbered")
                if not dry:
                    BACKUPS.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, BACKUPS / f"{wd.name[-13:]}-{stamp}-pre-text-{fn}")
                    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(lost)} tags on words that no longer exist", lost[:10])


if __name__ == "__main__":
    main()
