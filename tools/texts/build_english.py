#!/usr/bin/env python3
"""Build Data/translations/en.json: the English of each Greek sentence in Lalia, from the AGES libraries.

    tools/.venv/bin/python tools/texts/build_english.py            # write en.json and a report
    tools/.venv/bin/python tools/texts/build_english.py --dry      # the report only

- The services' fixed text (liturgy.json): each block is looked up among AGES's Greek texts by its words, and the
  English with the same ID is cut to match the block's sentences.
- The day's hymns (days/texts.json) have AGES's own IDs, so their English is looked up directly.
- Where AGES has no English, the earlier translation made for Lalia (LaliaData/translations/en.claude-…) stays.

Report: LaliaData/translations/report.tsv (key, source, confidence, Greek, English), least certain first.
"""
import collections
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1])]
import ages                                                                                       # noqa: E402
import ages_english                                                                               # noqa: E402
from live_keys import ends_sentence                                                               # noqa: E402

APP = HERE.parents[2] / "Lalia" / "Resources" / "Data"
WORK = HERE.parents[3] / "LaliaData" / "translations"
FIXED = ("eu.", "ho.", "da.", "ps", "prayers", "misc", "oc.", "pe.d001", "tr.d", "eo.", "hi.", "liturgical")
STOP = set("the a an and of to in for with that this you your our us is are be he his him who o all by on from as it we".split())


def plain(w):
    w = unicodedata.normalize("NFD", w.lower().replace("ς", "σ"))
    return "".join(c for c in w if c.isalpha())


def gwords(t):
    return [p for p in map(plain, t.split()) if p]


def ewords(t):
    return {re.sub(r"(ing|ed|es|s|eth)$", "", w) for w in re.findall(r"[a-z]+", t.lower().replace("’s", ""))} - STOP


def sentences(t):
    out, cur = [], []
    for w in t.split():
        cur.append(w)
        if ends_sentence(w):
            out.append(" ".join(cur)); cur = []
    return out + ([" ".join(cur)] if cur else [])


def clauses(t):
    """English cut after punctuation: the places a sentence of the Greek may end. (text, how strong the stop is)"""
    bits = re.findall(r"\S+", t)
    out, cur = [], []
    for w in bits:
        cur.append(w)
        e = w.rstrip("”’\")]")
        s = 0 if not e else 3 if e[-1] in ".!?" else 2 if e[-1] in ";:" else 1 if e[-1] in ",—–" else 0
        if s:
            out.append((" ".join(cur), s)); cur = []
    return out + ([(" ".join(cur), 3)] if cur else [])


def split(greek, english, guides):
    """Cut `english` into one piece per Greek sentence, in order: by length, the strength of the stops and, where
    there is an earlier translation (`guides`), its words. Returns (pieces, confidence 0–1); a piece may be ''."""
    n = len(greek)
    if n == 1:
        return [english], 1.0
    cl = clauses(english)
    m = len(cl)
    gl = [len("".join(gwords(g))) for g in greek]
    k = sum(len(c) for c, _ in cl) / max(1, sum(gl))
    bags = [ewords(c) for c, _ in cl]
    gb = [ewords(g) if g else None for g in guides]
    clen = [0]
    for c, _ in cl:
        clen.append(clen[-1] + len(c))
    best = [[(1e9, -1)] * (m + 1) for _ in range(n + 1)]
    best[0][0] = (0.0, -1)
    for i in range(1, n + 1):
        for j in range(m + 1):
            for a in range(j + 1):
                p = best[i - 1][a][0]
                if p >= 1e9:
                    continue
                if a == j:
                    cost = 3.0
                else:
                    want, got = gl[i - 1] * k, clen[j] - clen[a]
                    cost = abs(got - want) / (want + got + 12) * 3
                    cost += {3: 0, 2: 0.15, 1: 0.6}[cl[j - 1][1]] if j < m else 0
                    if gb[i - 1]:
                        bag = set().union(*bags[a:j])
                        cost += 3 * (1 - 2 * len(bag & gb[i - 1]) / max(1, len(bag) + len(gb[i - 1])))
                if p + cost < best[i][j][0]:
                    best[i][j] = (p + cost, a)
    cuts, j = [], m
    for i in range(n, 0, -1):
        a = best[i][j][1]
        cuts.append((a, j)); j = a
    out = [" ".join(c for c, _ in cl[a:b]) for a, b in reversed(cuts)]
    conf = max(0.0, 1 - best[n][m][0] / n / 3)
    return out, conf


class Pairs:
    """AGES texts with both Greek and English, searchable by the Greek."""

    def __init__(self, L, E):
        self.items, self.index = [], collections.defaultdict(set)
        seen = set()
        for id_ in L.raw:
            if not id_.endswith(".text") or not id_.startswith(FIXED):
                continue
            g = L.text(id_)
            if not g:
                continue
            e, lib = E.text(id_)
            e = tidy(e)
            if not e or (g, e) in seen:
                continue
            seen.add((g, e))
            w = gwords(g)
            if not w:
                continue
            # The Liturgy's own file and the GOA's text first, when several fit equally.
            rank = (id_.startswith("eu.lichrysbasil") and ".basil" not in id_, lib == "en_US_goa", id_.startswith("eu."))
            self.items.append((id_, g, w, e, lib, rank))
            for x in set(w):
                self.index[x].add(len(self.items) - 1)

    def find(self, words, basil=False):
        """The text that has most of `words` in order and least besides: (item, matched blocks, share) or None."""
        votes = collections.Counter()
        for x in set(words):
            hits = self.index.get(x, ())
            if len(hits) < 4000:
                for i in hits:
                    votes[i] += 1
        if len(words) <= 4:                       # «Κύριε, ἐλέησον»: common words, exact match wanted
            c = set.intersection(*(self.index.get(x, set()) for x in set(words))) if words else set()
            cand = [i for i in c if self.items[i][2] == list(words)] or [i for i, _ in votes.most_common(40)]
        else:
            top = sorted(votes, key=lambda i: -votes[i] / len(set(words)) + 0.15 * len(self.items[i][2]) / (len(words) + len(self.items[i][2])))
            cand = top[:25]
        best = None
        for i in cand:
            it = self.items[i]
            sm = difflib.SequenceMatcher(None, words, it[2], autojunk=False)
            bl = [b for b in sm.get_matching_blocks() if b.size]
            hit = sum(b.size for b in bl) / len(words)
            fill = sum(b.size for b in bl) / len(it[2])
            rank = it[5]
            if basil:
                rank = (".basil" in it[0], it[0].startswith("eu.lichrysbasil"), rank[1])
            s = hit + 0.25 * fill + 0.05 * sum(r * x for r, x in zip(rank, (1, .6, .3)))
            if best is None or s > best[0]:
                best = (s, it, bl, hit, fill)
        return best and best[1:]


# AGES's English says something else than our Greek here: the earlier translation is right.
KEEP = {"chrysostom.fervent-litany.b7.s0", "chrysostom.trisagion.b5.s0"}


def tidy(t):
    """Without what isn't said aloud: notes to the priest, [optional] marks."""
    t = re.sub(r"\((?:here|the |name|names|if |on |or )[^)]*\)", "", t, flags=re.I)
    t = re.sub(r"\s*\*\s*", " ", t)                # where the melody's phrases end
    t = t.replace("Saint(s)", "Saint").replace("[", "").replace("]", "").replace("…", ".")
    return "" if t.strip().lower().startswith("for media") else re.sub(r"\s+([,.;:!?])", r"\1", " ".join(t.split()))


def alike(a, b):
    """How far two English versions share their words, 0–1."""
    x, y = ewords(a), ewords(b)
    return 2 * len(x & y) / max(1, len(x) + len(y)) if x or y else 1.0


def match(block, guides, pairs, basil=False):
    """English for each sentence of a block: [(english, id, library, confidence)] with None where there is none."""
    sents = sentences(block)
    out = [None] * len(sents)
    lens = [len(gwords(s)) for s in sents]

    def attempt(i0, i1, least):
        words = [w for s in sents[i0:i1] for w in gwords(s)]
        if not words:
            return False
        f = pairs.find(words, basil)
        if not f or f[2] < least or (i1 - i0 < len(sents) and f[3] < 0.4 and not any(guides[i0:i1])):
            return False
        (id_, g, gw, e, lib, _), bl, hit, fill = f
        # Common words can match far from the rest: keep the matches that line up with the longest.
        big = max(bl, key=lambda b: b.size)
        slack = max(6, len(words) // 3)
        bl = [b for b in bl if abs((b.b - b.a) - (big.b - big.a)) <= slack]
        # Where each of our sentences ends in AGES's Greek; what AGES has before and after are pieces of their own.
        to = {}
        for b in bl:
            for x in range(b.size):
                to[b.a + x] = b.b + x
        ends, at = [], 0
        for n in lens[i0:i1]:
            at += n
            back = next((to[x] + 1 for x in range(at - 1, at - n - 1, -1) if x in to), None)
            ends.append(back)
        first = min(to.values())
        pieces, owner, prev = [], [], 0
        if first > 2 and first - min(to) > 2:
            pieces.append(" ".join(gw[:first])); owner.append(None); prev = first
        for k, en in enumerate(ends):
            if en is None or en <= prev:
                continue
            pieces.append(" ".join(gw[prev:en])); owner.append(i0 + k); prev = en
        if len(gw) - prev > 2:
            pieces.append(" ".join(gw[prev:])); owner.append(None)
        elif pieces:
            pieces[-1] += " " + " ".join(gw[prev:])
        got, conf = split(pieces, e, [guides[o] if o is not None else "" for o in owner])
        for o, t in zip(owner, got):
            if o is not None and t and out[o] is None:
                least_alike = 0.2 if lib == "en_US_goa" else 0.6
                if guides[o] and alike(t, guides[o]) < least_alike and len(ewords(guides[o])) > 1:
                    continue                      # not this sentence's English at all
                out[o] = (t, id_, lib, conf * min(1, hit + 0.05))
        return True

    attempt(0, len(sents), 0.8)
    for i in range(len(sents)):                   # what is left, a sentence at a time
        if out[i] is None:
            attempt(i, i + 1, 0.8 if lens[i] > 3 else 0.99)
    return sents, out


def main():
    L, E = ages.load(), ages_english.load()
    pairs = Pairs(L, E)
    print(len(pairs.items), "AGES texts with Greek and English")
    old = json.loads((WORK / "en.claude-2026-12-01.json").read_text())
    guide = {}                                    # Greek sentence → earlier English, for the services that share it
    en, rows, tally = {}, [], collections.defaultdict(collections.Counter)
    lit = json.loads((APP / "liturgy.json").read_text())
    for svc in lit["services"]:
        for sec in svc["sections"]:
            for b, blk in enumerate(sec["blocks"]):
                for i, g in enumerate(sentences(blk["t"])):
                    if old.get(f"{svc['id']}.{sec['id']}.b{b}.s{i}"):
                        guide.setdefault(" ".join(gwords(g)), old[f"{svc['id']}.{sec['id']}.b{b}.s{i}"])
    for svc in lit["services"]:
        for sec in svc["sections"]:
            for b, blk in enumerate(sec["blocks"]):
                if blk["r"] == "rubric":
                    continue
                base = f"{svc['id']}.{sec['id']}.b{b}"
                guides = [old.get(f"{base}.s{i}") or guide.get(" ".join(gwords(g)), "")
                          for i, g in enumerate(sentences(blk["t"]))]
                sents, got = match(blk["t"], guides, pairs, svc["id"] == "basil")
                for i, (g, x) in enumerate(zip(sents, got)):
                    key = f"{base}.s{i}"
                    if key.split(".", 1)[1] in {k.split(".", 1)[1] for k in KEEP} and guides[i]:
                        x = None
                    if x is None and guides[i]:
                        x = (guides[i], "", "lalia", 1.0)
                    tally[svc["id"]][x[2] if x else "none"] += 1
                    if x:
                        en[key] = x[0]
                    rows.append((x[3] if x else -1, key, x[2] if x else "-", x[1] if x else "", g, x[0] if x else "", guides[i]))
    days = json.loads((APP / "days" / "texts.json").read_text())
    fixed = {}                                    # the services' own sentences, for day texts that repeat them
    for r in rows:
        if r[5]:
            fixed.setdefault(" ".join(gwords(r[4])), (r[5], r[3], r[2], 1.0))
    for id_, t in days.get("texts", days).items():
        blocks, ref = t.get("blocks"), t.get("ref")
        if not blocks:
            continue
        for b, blk in enumerate(blocks):
            if blk["r"] == "rubric":
                continue
            kind = "day " + re.split(r"[.~]", id_)[0]
            sents = sentences(blk["t"])
            if blk.get("en"):                         # Lalia's own (build_days.REFRAINS)
                for i, x in enumerate(split(sents, blk["en"], [""] * len(sents))[0]):
                    en[f"{id_}.b{b}.s{i}"] = x
                continue
            src = blk.get("ref") or ref
            e, lib = E.text(src) if src and src.endswith(".text") else ("", "")
            e = tidy(e)
            if not e:
                sents, got = match(blk["t"], [""] * len(sents), pairs) if ref and not ref.endswith(".text") and not id_.startswith("le.") else (sents, [None] * len(sents))
            else:
                p, conf = split(sents, e, [""] * len(sents))
                got = [(x, src, lib, conf) if x else None for x in p]
            if id_.startswith(("lit.", "lalia.")):
                got = [x or fixed.get(" ".join(gwords(g))) for x, g in zip(got, sents)]
            for i, x in enumerate(got):
                tally[kind][x[2] if x else "none"] += 1
                if x:
                    en[f"{id_}.b{b}.s{i}"] = x[0]
                    rows.append((x[3], f"{id_}.b{b}.s{i}", x[2], x[1], sents[i], x[0], ""))
    for k, c in tally.items():
        print(f"{k:16}", dict(c))
    rows.sort(key=lambda r: r[0])
    WORK.mkdir(exist_ok=True)
    (WORK / "report.tsv").write_text("".join("\t".join([f"{r[0]:.2f}", *r[1:]]) + "\n" for r in rows))
    if "--dry" not in sys.argv:
        (APP / "translations" / "en.json").write_text(json.dumps(en, ensure_ascii=False, indent=0) + "\n")
        print(len(en), "sentences written,", (APP / "translations" / "en.json").stat().st_size // 1000, "kB")


if __name__ == "__main__":
    main()
