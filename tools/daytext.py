"""The day's own texts for a recording: the service's fixed text with that date's changing parts put in
their places (readings, apolytikia, kontakia, prokeimena, festal antiphons, Communion Hymns), so the
matcher can find them and tag them with their AGES IDs.

The fixed text keeps its keys and word numbers exactly, so tags you made before stay valid. Each day
text gets the key "day.<AGES ID>", e.g. day.le.go.lu.d063~leluLI.Gospel, the same for every recording
that has it.

The date comes from info.json ("date": "2026-11-22" if you set one) or else from the recording's title
(22⧸11⧸26, 23-9-2026, 14.11.2026, 26 ΝΟΕΜΒΡΙΟΥ 2026…). The candidates come from the app's day files
(tools/texts/build_days.py): what the rules chose, the alternatives, and the general readings for a
Theotokos feast, a hierarch, a martyr… because so many recorded Liturgies are a parish's own feast.
"""
import json
import re
import unicodedata
from datetime import date
from pathlib import Path

import lalia_align as LA

DAYS = Path(__file__).resolve().parents[1] / "Lalia" / "Resources" / "Data" / "days"
EXTRA = Path(__file__).resolve().parents[2] / "LaliaData" / "days"
GENERAL = [("le.ep.ge.theotokos", "legeLI.Epistle", "Epistle for a feast of the Theotokos", "epistle"),
           ("le.go.ge.theotokos", "legeLI.Gospel", "Gospel for a feast of the Theotokos", "gospel"),
           ("le.ep.ge.hierarch", "legeLI.Epistle", "Epistle for a hierarch", "epistle"),
           ("le.go.ge.hierarch", "legeLI.Gospel", "Gospel for a hierarch", "gospel"),
           ("le.ep.ge.martyr", "legeLI.Epistle", "Epistle for a martyr", "epistle"),
           ("le.go.ge.martyr", "legeLI.Gospel", "Gospel for a martyr", "gospel"),
           ("le.ep.ge.monastic", "legeLI.Epistle", "Epistle for a monastic saint", "epistle"),
           ("le.go.ge.apostle", "legeLI.Gospel", "Gospel for an apostle", "gospel"),
           ("le.go.ge.unmercenary", "legeLI.Gospel", "Gospel for unmercenary saints", "gospel")]
MONTHS_GR = ["ιανουαρ", "φεβρουαρ", "μαρτ", "απριλ", "μαι", "ιουν", "ιουλ", "αυγουστ", "σεπτεμβρ", "οκτωβρ",
             "νοεμβρ", "δεκεμβρ"]
MONTHS_GR_ABBR = ["ιαν", "φεβ", "μαρ", "απρ", "μαι", "ιουν", "ιουλ", "αυγ", "σεπ", "οκτ", "νοε", "δεκ"]   # "05 ΑΠΡ 2021"
MONTHS_EN = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
             "november", "december"]
TITLES = {}                     # day key → {"en", "gr"}, for the review page and tags
_cache = {}


def _bare(s):
    return "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c))


def date_from_title(title):
    t = title.replace("⧸", "/").replace("_", " ")
    for m in re.finditer(r"(?<!\d)(\d{1,2})\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{4}|\d{2})(?!\d)", t):
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
        y += 2000 if y < 100 else 0
        try:
            return date(y, mo, d)
        except ValueError:
            pass
    m = re.search(r"(?<!\d)(\d{1,2})\s+(\d{1,2})\s+(\d{4})(?!\d)", t)        # "27  09  2026"
    if m:
        try:
            return date(int(m[3]), int(m[2]), int(m[1]))
        except ValueError:
            pass
    m = re.search(r"(?<!\d)(20\d\d|19\d\d)\s*[\s.\-]\s*(\d{1,2})\s*[\s.\-]\s*(\d{1,2})(?!\d)", t)   # "2026 05 19"
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            pass
    b = _bare(t)
    years = re.findall(r"(?<!\d)((?:19|20)\d\d)(?!\d)", b)
    if not years:
        return None

    def month(word):
        word = word.rstrip(".")
        for k in range(12):
            if word.startswith(MONTHS_GR[k]) or word == MONTHS_GR_ABBR[k]:
                return k + 1
            if word == MONTHS_EN[k] or (len(word) >= 3 and MONTHS_EN[k].startswith(word)):
                return k + 1
        return None

    pats = [r"(?<!\d)(\d{1,2})\s+([α-ωa-z]+\.?)",                    # "26 νοεμβριου", "05 απρ", "29 november"
            r"([a-z]+\.?)\s+(\d{1,2})(?:st|nd|rd|th)?\b,?"]             # "november 29, 2026"
    for k, pat in enumerate(pats):
        for m in re.finditer(pat, b):
            d, w = (m[1], m[2]) if k == 0 else (m[2], m[1])
            mo = month(w)
            if mo:
                try:
                    return date(int(years[0]), mo, int(d))
                except ValueError:
                    pass
    return None


def recording_date(wd):
    info = json.loads((Path(wd) / "info.json").read_text()) if (Path(wd) / "info.json").exists() else {}
    if info.get("date"):
        return date.fromisoformat(info["date"])
    return date_from_title(info.get("title") or info.get("original") or Path(wd).name)


def _dir(year):
    """The app's day files for the years it ships, else the tools' own (past years, for dating
    recordings): tools/texts/build_days.py --from … --to … --out ~/Lalia/LaliaData/days"""
    for d in (DAYS, EXTRA):
        if (d / f"{year}.json").exists():
            return d
    return None


def _load(year):
    d = _dir(year)
    if year not in _cache:
        _cache[year] = json.loads((d / f"{year}.json").read_text()) if d else {}
    if d and _cache.get("dir") != d:
        _cache["texts"] = json.loads((d / "texts.json").read_text())
        _cache["maps"] = json.loads((d / "maps.json").read_text())
        _cache["dir"] = d
    return _cache[year]


def _general(ages_lib, topic, key, label):
    text = ages_lib.text(f"{topic}~{key}.text")
    if not text:
        return None
    cv = ages_lib.text(f"{topic}~{key}.chapverse")
    role = "reader" if ".ep." in topic else "priest"
    return {"gr": ages_lib.text(f"{topic}~{key}.title") or label, "en": f"{label} ({cv})", "src": "Lectionary · general",
            "blocks": [{"r": role, "t": text}]}


def candidates(service, day):
    """[(slot, option id, option)] for the day: the rules' choice first, then the alternatives, then
    general readings for a parish feast. Fixed-text options (already in the service) are left out."""
    rec = _load(day.year).get(day.isoformat())
    if not rec or rec.get("service") != service:
        return []
    texts = _cache["texts"]
    out, seen = [], set()
    for slot, f in (rec.get("fills") or {}).items():
        for choice in [f] + f.get("alts", []):
            for oid in choice["pick"]:
                o = texts.get(oid)
                if not o or "blocks" not in o or (o.get("src") or "").startswith("Liturgy (fixed") or oid == "patron":
                    continue
                if oid not in seen:
                    seen.add(oid)
                    out.append((slot, oid, o))
    try:
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent / "texts"))
        if "ages" not in _cache:
            import ages
            _cache["ages"] = ages.load()
        L = _cache["ages"]
        for topic, key, label, slot in GENERAL:
            oid = f"{topic}~{key}"
            o = _general(L, topic, key, label)
            if o and oid not in seen:
                seen.add(oid)
                out.append((slot, oid, o))
    except Exception:
        pass
    return out


def _lines_of(key, blocks):
    lines, wi = [], 0
    for b, blk in enumerate(blocks):
        if blk["r"] == "rubric":
            continue
        cur = []
        for w in blk["t"].split():
            cur.append((wi, w))
            wi += 1
            if LA.ends_sentence(w):
                lines.append(LA.Line(key, cur, blk["r"], b)); cur = []
        if cur:
            lines.append(LA.Line(key, cur, blk["r"], b))
    return lines


def service_lines(service, day):
    """The service's text in order with the day's candidate texts inserted at their slots.
    Returns (lines, variants) where variants maps a day key in a slot with several forms (Antiphons,
    Communion Hymn) to (slot, form name) as match_text.variants_of does."""
    base = LA.service_lines(service)
    cands = candidates(service, day) if day else []
    if not cands:
        return base, {}
    smap = _cache["maps"]["services"].get(service)
    slot_info = _cache["maps"]["slots"]
    if not smap:
        return base, {}
    by_slot = {}
    for slot, oid, o in cands:
        key = f"day.{oid}"
        name = slot_info.get(slot, {}).get("en", slot)
        TITLES[key] = {"en": f"{name}: {o.get('en') or o.get('gr')}", "gr": o.get("gr") or "",
                       "service": service, "src": o.get("src", "")}
        by_slot.setdefault(slot, []).extend(_lines_of(key, o["blocks"]))
    # where each slot goes: before the first fixed line of (section, from block on)
    where = {}
    for part in smap["parts"]:
        if part.get("slot"):
            first = {"antiphons": "antiphons", "koinonikon": "koinonikon", "trisagion": "trisagion",
                     "communion-prayers": "communion"}[part["slot"]]
            where[part["slot"]] = (f"{service}.{first}", 0)
        for k, it in enumerate(part.get("items") or []):
            if it.get("slot"):
                nxt = next((x["blocks"][0] for x in part["items"][k + 1:] if x.get("blocks")), 10 ** 6)
                where[it["slot"]] = (f"{service}.{part['section']}", nxt)
    out, done = [], set()
    for ln in base:
        for slot, (key, blk) in where.items():
            if slot not in done and ln.key == key and ln.block >= blk:
                out += by_slot.get(slot, []); done.add(slot)
        out.append(ln)
    for slot, (key, blk) in where.items():      # a slot at the very end of its section
        if slot not in done:
            idx = max((i for i, ln in enumerate(out) if ln.key == key), default=len(out) - 1) + 1
            out[idx:idx] = by_slot.get(slot, []); done.add(slot)
    variants = {}
    for slot, oid, o in cands:
        if slot in ("antiphons", "koinonikon") and oid.split("~")[0] in ("menaion.verses", "movable.verses"):
            variants[f"day.{oid}"] = (slot, f"Festal · {o.get('src', '')}")
    return out, variants


def titles():
    return dict(TITLES)
