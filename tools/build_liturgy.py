#!/usr/bin/env python3
"""Compile tools/liturgy/*.lit into the app's liturgy.json.

Usage:  python3 -I tools/build_liturgy.py data-raw tools/liturgy Lalia/Resources/Data/liturgy.json

Markup (one item per line):
  = id | Greek title | English title | description      start a service
  ## id | Greek title | English title                   start a section
  ## id | Greek | English | slot = variant label       ...that is one of several forms of a part
                                                       (sections sharing a slot and label go together;
                                                       the first label in the file is the default)
  @alt slot | Greek name | English name                name a slot (inside a service, before its sections)
  D: / P: / C: / L: / R:   Deacon, Priest, Choir, People, Reader
  Q: text                  the priest's prayer, often said silently (shown smaller; "q": 1 in the block)
  D>: text                 petition, followed by  C: Κύριε, ἐλέησον.
  !: text                  rubric (English, not spoken)
  @use name                insert macro defined in common.lit (%% name ... %%end)
  @psalm N [C]             insert Septuagint psalm N (Rahlfs, from Wikisource); C/D/P/L/R sets who sings it
  @nt Lk 1:46-55           insert an SBLGNT passage
"""
import glob, json, os, re, sys, unicodedata

ROLES = {"D": "deacon", "P": "priest", "C": "choir", "L": "people", "R": "reader", "!": "rubric"}
NT_BOOKS = ["Mt", "Mk", "Lk", "Jn", "Ac", "Ro", "1Co", "2Co", "Ga", "Eph", "Php", "Col", "1Th", "2Th",
            "1Ti", "2Ti", "Tit", "Phm", "Heb", "Jas", "1Pe", "2Pe", "1Jn", "2Jn", "3Jn", "Jud", "Re"]
TITLE_START = ("ψαλμὸς", "ψαλμός", "τῷ δαυιδ", "αλληλουια", "εἰς τὸ τέλος", "ᾠδὴ", "ὠιδὴ", "προσευχὴ", "ὑπὲρ τοῦ",
               "συνέσεως")
HEADING_VERSES = {50: 2}   # psalms whose heading takes up whole verses (not read in church)


def nfc(s):
    return unicodedata.normalize("NFC", s)


def cap(s):
    return s[:1].upper() + s[1:] if s else s


def divine_caps(s):
    # Rahlfs prints κύριος/θεός in lower case; liturgical books capitalise them.
    return re.sub(r"\b(κ)(ύρι|υρί|υρι)|\b(θ)(εό|εὸ|εο|εῷ|εῶ|έ|εέ|εὲ)",
                  lambda m: m.group(0)[0].upper() + m.group(0)[1:], s)


# Rahlfs prints Hebrew names without accents; church books accent them.
NAMES = {"Ισραηλ": "Ἰσραήλ", "Ιακωβ": "Ἰακώβ", "Σιων": "Σιών", "Δαυιδ": "Δαυΐδ", "Ιερουσαλημ": "Ἱερουσαλήμ"}


def accent_names(s):
    return re.sub(r"\b(" + "|".join(NAMES) + r")\b", lambda m: NAMES[m.group(1)], s)


def load_psalm(raw, n, role="reader"):
    path = os.path.join(raw, "psalms", f"ps{n}.txt")
    text = open(path, encoding="utf-8").read()
    body = text.split("<poem>", 1)[1].split("</poem>", 1)[0]
    verses = []
    for m in re.finditer(r"\{\{κ\|(\d+)\}\}(.*?)(?=\{\{κ\||\Z)", body, re.S):
        v = re.sub(r"\s*διάψαλμα\.?", "", m.group(2))  # musical note, not read aloud
        v = " ".join(v.split())
        if not verses or v != verses[-1]:      # Wikisource repeats a verse now and then
            verses.append(v)
    if not verses:
        raise SystemExit(f"psalm {n}: no verses parsed from {path}")
    if n in HEADING_VERSES:
        verses = verses[HEADING_VERSES[n]:]
    first = verses[0]
    if n not in HEADING_VERSES and first.lower().startswith(TITLE_START):
        # Drop the superscription (up to the first full stop); drop the verse if that's all it was.
        parts = first.split(". ", 1)
        if len(parts) == 2 and len(parts[1]) > 3:
            verses[0] = parts[1]
        elif len(verses) > 1:
            verses.pop(0)
    out = [{"r": role, "t": cap(divine_caps(accent_names(nfc(v))))} for v in verses if v]
    return [{"r": "rubric", "t": f"Psalm {n}"}] + out


def load_nt(raw, ref):
    m = re.fullmatch(r"(\w+) (\d+):(\d+)-(\d+)", ref)
    book, ch, v1, v2 = m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4))
    idx = NT_BOOKS.index(book) + 1
    fn = os.path.join(raw, "morphgnt", f"{60 + idx}-{book}-morphgnt.txt")
    verses = {}
    for line in open(fn, encoding="utf-8"):
        f = line.split()
        c, v = int(f[0][2:4]), int(f[0][4:6])
        if c == ch and v1 <= v <= v2:
            verses.setdefault(v, []).append(nfc(f[3]))
    return [{"r": "reader", "t": cap(" ".join(verses[v]))} for v in sorted(verses)]


def parse_lines(path):
    with open(path, encoding="utf-8") as f:
        for n, line in enumerate(f, 1):
            line = line.rstrip("\n")
            if line.strip() and not line.startswith("#") or line.startswith("##"):
                yield n, line


def main(raw, src, out):
    macros, name, buf = {}, None, []
    for n, line in parse_lines(os.path.join(src, "common.lit")):
        if line.startswith("%% "):
            name, buf = line[3:].strip(), []
        elif line.strip() == "%%end":
            macros[name], name = buf, None
        elif name:
            buf.append(line)

    def expand(line, depth=0):
        if depth > 10:
            raise SystemExit("macro recursion")
        if line.startswith("@use "):
            key = line[5:].strip()
            if key not in macros:
                raise SystemExit(f"unknown macro {key}")
            return [b for l in macros[key] for b in expand(l, depth + 1)]
        if line.startswith("@psalm "):
            arg = line[7:].split()
            return load_psalm(raw, int(arg[0]), ROLES[arg[1]] if len(arg) > 1 else "reader")
        if line.startswith("@nt "):
            return load_nt(raw, line[4:].strip())
        m = re.match(r"([DPCLRQ!])(>?):\s*(.+)", line)
        if not m:
            raise SystemExit(f"cannot parse: {line!r}")
        if m.group(1) == "Q":
            return [{"r": "priest", "t": nfc(m.group(3).strip()), "q": 1}]
        blocks = [{"r": ROLES[m.group(1)], "t": nfc(m.group(3).strip())}]
        if m.group(2):
            blocks.append({"r": "choir", "t": "Κύριε, ἐλέησον."})
        return blocks

    def headers_first(line, depth=0):
        """Expand a macro whose lines include section headers (## …) at the service level."""
        if depth > 10:
            raise SystemExit("macro recursion")
        key = line[5:].strip() if line.startswith("@use ") else None
        if key in macros and any(l.startswith("## ") for l in macros[key]):
            return [x for l in macros[key] for x in headers_first(l, depth + 1)]
        return [line]

    services = []
    for path in sorted(glob.glob(os.path.join(src, "[0-9]*.lit"))):
        svc, pending = None, []
        for n, line in ((n, l) for n, raw_line in parse_lines(path) for l in headers_first(raw_line)):
            try:
                if line.startswith("= "):
                    sid, gr, en, about = [x.strip() for x in line[2:].split("|")]
                    svc = {"id": sid, "gr": nfc(gr), "en": en, "about": about, "alts": {}, "sections": []}
                    services.append(svc)
                elif line.startswith("@alt "):
                    slot, gr, en = [x.strip() for x in line[5:].split("|")]
                    svc["alts"][slot] = {"gr": nfc(gr), "en": en}
                elif line.startswith("## "):
                    f = [x.strip() for x in line[3:].split("|")]
                    sec = {"id": f[0], "gr": nfc(f[1]), "en": f[2], "blocks": pending}
                    if len(f) > 3:
                        slot, variant = [x.strip() for x in f[3].split("=", 1)]
                        if slot not in svc["alts"]:
                            raise SystemExit(f"slot {slot!r} needs an @alt line first")
                        sec["alt"], sec["variant"] = slot, nfc(variant)
                    svc["sections"].append(sec)
                    pending = []
                else:
                    target = svc["sections"][-1]["blocks"] if svc["sections"] else pending
                    target.extend(expand(line))
            except SystemExit as e:
                raise SystemExit(f"{path}:{n}: {e}")
        for s in svc["sections"]:
            spoken = sum(1 for b in s["blocks"] if b["r"] != "rubric")
            print(f"  {svc['id']}/{s['id']}: {len(s['blocks'])} blocks ({spoken} spoken)")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"services": services}, f, ensure_ascii=False, separators=(",", ":"))
    words = sum(len(b["t"].split()) for s in services for sec in s["sections"] for b in sec["blocks"] if b["r"] != "rubric")
    print(f"{len(services)} services, {words} Greek words -> {out}")


if __name__ == "__main__":
    main(*sys.argv[1:4])
