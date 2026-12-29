#!/usr/bin/env python3
"""Fill the lines that build_english.py leaves without English. Run it after build_english.py:

    tools/.venv/bin/python -I tools/texts/fill_english.py [--dry]

It only adds lines to Data/translations/en.json; it never changes one that is there.

- Hymns: the other translators in AGES's libraries (MORE), by the text's own ID.
- Epistles and Gospels: the World English Bible, by the verses each reading cites.
- Psalms and psalm verses: Brenton's Septuagint (New Testament songs and verses: the World English Bible), by the words.

A verse's English is cut only where one of our Greek lines ends inside the verse, so a mistake can't spread
past its verse. Report: LaliaData/translations/fill-report.tsv (key, source, reference, Greek, English).
"""
import collections
import difflib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
sys.path[:0] = [str(HERE.parent), str(HERE.parents[1])]
import ages                                                                                       # noqa: E402
import ages_english                                                                               # noqa: E402
from build_english import APP, WORK, gwords, sentences, split, tidy                               # noqa: E402

SRC = ages_english.SOURCES
# Library → its folder. AGES's "unknown" library is left out: a text whose translator isn't known can't be credited.
MORE = {"en_US_oca": "en-us-oca", "en_UK_ware": "en-uk-ware", "en_US_andronache": "en-us-andronache",
        "en_US_duvall": "en-us-duvall", "en_US_houpos": "en-us-houpos", "en_US_carroll": "en-us-carroll",
        "en_US_barrett": "en-us-barrett", "en_US_mlgs": "en-us-mlgs", "en_US_acook": "en-us-acook",
        "en_US_boyer": "en-us-boyer"}
WEB = "MAT MAR LUK JOH ACT ROM 1CO 2CO GAL EPH PHI COL 1TH 2TH 1TI 2TI TIT PHM HEB JAM 1PE 2PE 1JO 2JO 3JO JUD REV".split()
VPL = re.compile(r"^(\w{3}) (\d+):(\d+) (.*)$")
TITLE = re.compile(r"^(?:[^.]*\b(?:Psalm|Song|For the end|of David|Alleluia)\b[^.]*\.\s+)+(?=\S)")

# Lalia's own English: the lectionary's openings, which aren't in the Bible, and short lines that the services
# word differently from the Psalter.
OPENINGS = {
    "Εἶπεν ὁ Κύριος": "The Lord said:",
    "Εἶπεν ὁ Κύριος τοῖς ἑαυτοῦ μαθηταῖς": "The Lord said to His disciples:",
    "Εἶπεν ὁ Κύριος τοῖς μαθηταῖς αὐτοῦ": "The Lord said to His disciples:",
    "Εἶπεν ὁ Κύριος πρὸς τοὺς ἐληλυθότας πρὸς αὐτὸν Ἰουδαίους": "The Lord said to the Judeans who had come to Him:",
    "Εἶπεν ὁ Κύριος τὴν παραβολὴν ταύτην": "The Lord told this parable:",
}
OWN = {
    "Ἀλληλούϊα": "Alleluia.",
    "Τὸν Σταυρόν σου προσκυνοῦμεν, Δέσποτα, καὶ τὴν ἁγίαν σου Ἀνάστασιν δοξάζομεν": "We venerate Your Cross, O Master, and we glorify Your holy Resurrection.",
    "Δόξα Πατρὶ καὶ Υἱῷ καὶ Ἁγίῳ Πνεύματι": "Glory to the Father and the Son and the Holy Spirit.",
    "Καὶ νῦν καὶ ἀεὶ καὶ εἰς τοὺς αἰῶνας τῶν αἰώνων": "Both now and ever and to the ages of ages.",
    "Φῶς Χριστοῦ φαίνει πᾶσι": "The light of Christ shines upon all.",
    "Ἰδοὺ θυσία μυστικὴ τετελειωμένη δορυφορεῖται": "Behold, the mystical sacrifice, fully accomplished, is escorted in.",
    "Ναί, Κύριε Βασιλεῦ, δώρησαί μοι τοῦ ὁρᾶν τὰ ἐμὰ πταίσματα καὶ μὴ κατακρίνειν τὸν ἀδελφόν μου, ὅτι εὐλογητὸς εἶ εἰς τοὺς αἰῶνας τῶν αἰώνων":
        "Yes, O Lord and King, grant me to see my own faults and not to judge my brother, for You are blessed to the ages of ages.",
    "Τίμιος ἐναντίον Κυρίου ὁ θάνατος τοῦ ὁσίου αὐτοῦ": "Precious before the Lord is the death of His holy one.",
    "Μακάριοι οὓς ἐξελέξω καὶ προσελάβου, Κύριε": "Blessed are those whom You have chosen and taken to Yourself, O Lord.",
    "Αἱ ψυχαὶ αὐτῶν ἐν ἀγαθοῖς αὐλισθήσονται": "Their souls shall dwell among good things.",
    "Πεφυτευμένοι ἐν τῷ οἴκῳ Κυρίου": "Planted in the house of the Lord.",
    "Ἐκέκραξαν οἱ δίκαιοι": "The righteous cried out.",
    "Ἐκέκραξαν οἱ δίκαιοι, καὶ ὁ Κύριος εἰσήκουσεν αὐτῶν": "The righteous cried out, and the Lord heard them.",
    "Ὅτι δίκαιος εἶ ἐπὶ πᾶσιν, οἷς ἐποίησας ἡμῖν": "For You are just in all that You have done to us.",
    "Ὅτι δίκαιος εἶ ἐπὶ πᾶσιν, οἷς ἐποίησας ἡμῖν, καὶ ἐπὶ τὴν πόλιν τὴν ἁγίαν τὴν τῶν Πατέρων ἡμῶν Ἱερουσαλήμ":
        "For You are just in all that You have done to us, and to Jerusalem, the holy city of our fathers.",
    "Ὅτι εἶπας": "For You said:",
    "Ὅτι Θεὸς μέγας Κύριος": "For the Lord is a great God.",
    "Συναγάγετε αὐτῷ τοὺς ὁσίους αὐτοῦ": "Gather to Him His holy ones.",
    "λαοὶ ὑποκάτω σου πεσοῦνται": "Peoples shall fall beneath You.",
    "Νῦν ἀναστήσομαι, λέγει Κύριος": "Now I will arise, says the Lord.",
    "Θήσομαι ἐν σωτηρίῳ, παῤῥησιάσομαι ἐν αὐτῷ": "I will set them in safety; I will speak openly in this.",
    "Ἔσται τὸ ὄνομα αὐτοῦ εὐλογημένον εἰς τοὺς αἰῶνας": "His name shall be blessed to the ages.",
    "Λύτρωσιν ἀπέστειλε Κύριος τῷ λαῷ αὐτοῦ": "The Lord has sent redemption to His people.",
    "Ἐν τῷ φωτὶ τῆς δόξης τοῦ προσώπου σου, Κύριε, πορευσόμεθα εἰς τὸν αἰῶνα": "In the light of the glory of Your face, O Lord, we shall walk forever.",
    "τὸ ἔλεός σου προφθάσει με": "Your mercy shall go before me.",
    "Ἀντιλήπτωρ μου εἶ": "You are my protector.",
    "Σοὶ πρέπει ὕμνος τῷ Θεῷ": "To You, O God, a hymn is due.",
    "Εὐαγγελίζεσθε ἡμέραν ἐξ ἡμέρας τὸ σωτήριον τοῦ Θεοῦ ἡμῶν": "Proclaim from day to day the salvation of our God.",
    "Εὔξασθε καὶ ἀπόδοτε Κυρίῳ τῷ Θεῷ ἡμῶν": "Make your vows and pay them to the Lord our God.",
    "Καὶ εἶπεν Μαριάμ": "And Mary said:",
    "Ὅτι ἐγὼ εἰς μάστιγας ἕτοιμος, καὶ ἡ ἀλγηδών μου ἐνώπιόν μου διὰ παντός": "For I am ready for scourges, and my pain is ever before me.",
    "Ἐμάκρυνας ἀπ’ ἐμοῦ φίλον καὶ πλησίον καὶ τοὺς γνωστούς μου ἀπὸ ταλαιπωρίας": "You have put far from me friend and neighbor, and those who know me, because of my misery.",
    "Ὁ ἀναστὰς ἐκ νεκρῶν, Χριστὸς ὁ ἀληθινὸς Θεὸς ἡμῶν, ταῖς πρεσβείαις τῆς παναχράντου καὶ παναμώμου ἁγίας αὐτοῦ Μητρός, καὶ τοῦ ἐν ἁγίοις πατρὸς ἡμῶν Βασιλείου τοῦ Μεγάλου, Ἀρχιεπισκόπου Καισαρείας τῆς Καππαδοκίας, καὶ πάντων τῶν Ἁγίων, ἐλεήσαι καὶ σώσαι ἡμᾶς, ὡς ἀγαθὸς καὶ φιλάνθρωπος":
        "May Christ our true God, who rose from the dead, through the prayers of His most pure and blameless holy Mother, of our father among the saints Basil the Great, Archbishop of Caesarea in Cappadocia, and of all the saints, have mercy on us and save us, as a good and loving God.",
    "Χριστὸς ὁ ἀληθινὸς Θεὸς ἡμῶν, ταῖς πρεσβείαις τῆς παναχράντου καὶ παναμώμου ἁγίας αὐτοῦ Μητρός, καὶ τοῦ ἐν ἁγίοις πατρὸς ἡμῶν Γρηγορίου τοῦ Διαλόγου, καὶ πάντων τῶν Ἁγίων, ἐλεήσαι καὶ σώσαι ἡμᾶς, ὡς ἀγαθὸς καὶ φιλάνθρωπος":
        "May Christ our true God, through the prayers of His most pure and blameless holy Mother, of our father among the saints Gregory the Dialogist, and of all the saints, have mercy on us and save us, as a good and loving God.",
    "ἀλλὰ κραυγάσατε": "But cry aloud:",
}


def more_english(E):
    """The other translators' texts, added to what ages_english has."""
    for lib, folder in MORE.items():
        for f in (SRC / folder).rglob("*.ares"):
            topic = None
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                m = ages_english._LINE.match(line.strip())
                if m and m[1] == "A_Resource_Whose_Name":
                    n = ages_english._NAME.match(m[2].strip())
                    topic = n and (n[2], n[1])
                elif m and topic:
                    E.raw[(topic[0], f"{topic[1]}~{m[1]}")] = ages_english._value(m[2])
    return E


def vpl(path):
    out = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if m := VPL.match(line):
            t = re.sub(r"\bPause\.", "", m[4]).replace("[", "").replace("]", "").replace("¶", "")
            out[m[1], int(m[2]), int(m[3])] = " ".join(t.split())
    return out


class Bible:
    """Verses with their Greek words and English, by part ("ps103", "JOH1") and by book."""

    def __init__(self, L):
        self.parts = collections.defaultdict(list)          # part → [(reference, Greek words, English, source)]
        self.verse, self.names = {}, {}
        br = vpl(next((SRC / "ebible/brenton/x").glob("*_vpl.txt")))
        for (book, c, v), e in sorted(br.items()):
            g = gwords(L.text(f"ps~psa{c}.v{v}.text")) if book == "PSA" else []
            if g:
                if v == 1 and "δαυιδ" not in g[:6] and "αλληλουια" not in g[:2]:
                    e = TITLE.sub("", e)
                e = e.removeprefix("A Song of Degrees. ")
                self.parts[f"ps{c}"].append((f"Ps {c}:{v}", g, e, "brenton"))
        web = vpl(next((SRC / "ebible/web/x").glob("*_vpl.txt")))
        for k, b in enumerate(json.loads((APP / "nt/books.json").read_text())):
            self.names[b["en"]] = k
            d = json.loads((APP / f"nt/{k + 1:02}.json").read_text())
            ends = [x[2] for x in d["v"][1:]] + [len(d["w"])]
            for (c, v, at), end in zip(d["v"], ends):
                if e := web.get((WEB[k], c, v)):
                    x = (f"{b['en']} {c}:{v}", gwords(" ".join(w[0] for w in d["w"][at:end])), e, "web")
                    self.parts[f"{WEB[k]}{c}"].append(x)
                    self.verse[k, c, v] = x
        self.index = collections.defaultdict(set)
        for p, vs in self.parts.items():
            for x in vs:
                for w in x[1]:
                    self.index[loose(w)].add(p)

    def cited(self, cite):
        """The verses of "Hebrews 10:35 – 39; 11:1 – 7"."""
        m = re.match(r"((?:\d )?[A-Za-z]+)\s+(.*)$", cite or "")
        if not m or m[1] not in self.names:
            return []
        k = self.names[m[1]]
        order = [r for r in self.verse if r[0] == k]
        one = len({r[1] for r in order}) == 1
        out, c = [], 1 if one else None
        for bit in re.split(r"[;,.]", m[2]):
            n = re.findall(r"(?:(\d+):)?(\d+)", bit)
            if not n:
                continue
            c = int(n[0][0]) if n[0][0] else c
            if c is None:
                return []
            lo = (k, c, int(n[0][1]))
            if len(n) > 1 and n[-1][0]:
                c = int(n[-1][0])
            hi = (k, c, int(n[-1][1]))
            out += [self.verse[r] for r in order if lo <= r <= hi]
        return out


def glosses():
    d = json.loads((APP / "lexicon.json").read_text())
    return {f: d["lemmas"][i][1] for f, i in d["forms"].items()}


def loose(w):
    """Without the final ν or ς that comes and goes (εἶπε/εἶπεν, οὕτω/οὕτως)."""
    return w[:-1] if len(w) > 3 and w[-1] in "νσ" else w


def lay(sents, verses, gloss, slack=None):
    """English for each sentence from these verses: [(english, references, source, share of its words found)]."""
    words = [(w, i) for i, s in enumerate(sents) for w in gwords(s)]
    there = [(w, v) for v, x in enumerate(verses) for w in x[1]]
    sm = difflib.SequenceMatcher(None, [loose(w) for w, _ in words], [loose(w) for w, _ in there], autojunk=False)
    bl = [b for b in sm.get_matching_blocks() if b.size]
    out = [None] * len(sents)
    if not bl:
        return out
    if slack is not None:                                  # common words match far away: keep what lines up
        big = max(bl, key=lambda b: b.size)
        bl = [b for b in bl if abs((b.b - b.a) - (big.b - big.a)) <= slack]
    owner = [None] * len(there)
    hit = collections.Counter()
    for b in bl:
        for x in range(b.size):
            owner[b.b + x] = words[b.a + x][1]
            hit[words[b.a + x][1]] += 1
    size = collections.Counter(i for _, i in words)
    if slack is None:                                      # a reading: where the wording differs, by position
        for x, y in zip(bl, bl[1:]):
            a, b, n, m = x.a + x.size, x.b + x.size, y.a - x.a - x.size, y.b - x.b - x.size
            for k in range(m if m <= 3 * n + 2 and n <= 3 * m + 2 and n else 0):
                owner[b + k] = words[a + k * n // m][1]
    got, refs = collections.defaultdict(list), collections.defaultdict(list)
    at = 0
    for ref, g, e, src in verses:
        own = owner[at:at + len(g)]; at += len(g)
        known = [x for x, o in enumerate(own) if o is not None]
        if len(known) < min(2, len(g)):
            continue
        # Words of the verse that our text leaves out at either end are a piece of their own, unless only a few.
        first, last = known[0] if known[0] > 1 else 0, known[-1] if len(g) - 1 - known[-1] > 1 else len(g) - 1
        cur = own[known[0]]
        for x in range(len(g)):
            if x < first or x > last:
                own[x] = None
            else:
                cur = own[x] = own[x] if own[x] is not None else cur
        pieces = []
        for w, o in zip(g, own):
            if not pieces or pieces[-1][0] != o:
                pieces.append((o, []))
            pieces[-1][1].append(w)
        cut, _ = split([" ".join(p) for _, p in pieces], e, [" ".join(gloss.get(w, "") for w in p) for _, p in pieces])
        for (o, _), t in zip(pieces, cut):
            if o is not None and t:
                got[o].append(t); refs[o].append((ref, src))
    for i in got:
        out[i] = (" ".join(got[i]), refs[i][0][0] + (" – " + refs[i][-1][0].split(" ")[-1] if len(refs[i]) > 1 else ""),
                  refs[i][0][1], hit[i] / max(1, size[i]))
    return out


def find(sents, bible, gloss):
    """The part of the Psalter or New Testament these sentences come from, laid out as `lay` does."""
    ws = [w for s in sents for w in gwords(s)]
    votes = collections.Counter()
    for w in set(map(loose, ws)):
        for p in bible.index.get(w, ()):
            votes[p] += 1 / len(bible.index[w]) ** 0.5
    best = (0, None)
    for p, _ in votes.most_common(12):
        out = lay(sents, bible.parts[p], gloss, slack=max(4, len(ws) // 3))
        s = sum((x[3] if x else 0) * len(gwords(g)) for x, g in zip(out, sents)) / max(1, len(ws)) + (0.02 if p.startswith("ps") else 0)
        if s > best[0]:
            best = (s, out)
    return best[1] or [None] * len(sents)


def main():
    L, E = ages.load(), ages_english.load()
    more_english(E)
    bible, gloss = Bible(L), glosses()
    path = APP / "translations" / "en.json"
    en = json.loads(path.read_text())
    before = dict(en)
    lit = json.loads((APP / "liturgy.json").read_text())
    days = json.loads((APP / "days" / "texts.json").read_text())
    days = days.get("texts", days)
    rows, tally, fixed = [], collections.defaultdict(collections.Counter), {}
    said = lambda d: {" ".join(gwords(g)): e for g, e in d.items()}
    openings, own = said(OPENINGS), said(OWN)

    def blocks():
        for svc in lit["services"]:
            for sec in svc["sections"]:
                for b, blk in enumerate(sec["blocks"]):
                    if blk["r"] != "rubric":
                        yield svc["id"], f"{svc['id']}.{sec['id']}.b{b}", blk, {}
        for id_, t in days.items():
            for b, blk in enumerate(t.get("blocks") or []):
                if blk["r"] != "rubric":
                    yield "day " + ("verses" if "verses~" in id_ else re.split(r"[.~]", id_)[0]), f"{id_}.b{b}", blk, t

    for _, key, blk, _ in blocks():
        for i, g in enumerate(sentences(blk["t"])):
            if e := before.get(f"{key}.s{i}"):
                fixed.setdefault(" ".join(gwords(g)), e)

    for kind, key, blk, t in blocks():
        sents = sentences(blk["t"])
        miss = [i for i in range(len(sents)) if f"{key}.s{i}" not in before]
        if not miss:
            continue
        got = [None] * len(sents)
        src = blk.get("ref") or t.get("ref")
        if kind == "day le":
            # The openings aren't Scripture, so they take no part in the matching.
            text = ["" if " ".join(gwords(g)) in openings else g for g in sents]
            vs = bible.cited(t.get("cite"))
            got = lay(text, vs, gloss) if vs else got
            n = sum(len(gwords(g)) for g in text)
            if sum(x[3] * len(gwords(g)) for x, g in zip(got, text) if x) < 0.5 * n:     # cited wrongly
                got = find(text, bible, gloss)
                if sum(x[3] * len(gwords(g)) for x, g in zip(got, text) if x) < 0.5 * n:
                    print("  no match:", key, t.get("cite"))
                    got = [None] * len(sents)
            got = [x if x and (x[3] >= 0.15 or len(gwords(g)) <= 3) else None for x, g in zip(got, text)]
        elif "verses" in kind or not kind.startswith("day"):
            got = find(sents, bible, gloss)
            for i in miss:                                 # a verse put together from several places
                if not got[i] or got[i][3] < 0.7:
                    got[i] = find([sents[i]], bible, gloss)[0] if len(gwords(sents[i])) > 2 else None
        elif len(miss) == len(sents) and src:
            for lib in [ages_english.REDIRECTS, *MORE]:
                e, l = E._follow(lib, src)
                if e and l in MORE and tidy(e):
                    got = [(x, src, l, 1) if x else None for x in split(sents, tidy(e), [""] * len(sents))[0]]
                    break
        for i in miss:
            g = " ".join(gwords(sents[i]))
            x = got[i] if got[i] and (kind == "day le" or got[i][3] >= (0.55 if kind.startswith("day") else 0.45)) else None
            if g in openings or g in own:
                x = (openings.get(g) or own[g], "", "lalia", 1)
            elif g in fixed and (x is None or len(g.split()) < 3):
                x = (fixed[g], "", "same line elsewhere", 1)
            tally[kind][x[2] if x else "none"] += 1
            if x:
                en[f"{key}.s{i}"] = x[0]
            rows.append((f"{key}.s{i}", x[2] if x else "-", x[1] if x else "", f"{got[i][3]:.2f}" if got[i] else "", sents[i], x[0] if x else ""))
    for k, c in tally.items():
        print(f"{k:14}", dict(c.most_common()))
    assert all(en[k] == v for k, v in before.items())
    (WORK / "fill-report.tsv").write_text("".join("\t".join(r) + "\n" for r in rows))
    print(len(en) - len(before), "lines added;", len(en), "in all")
    if "--dry" not in sys.argv:
        path.write_text(json.dumps(en, ensure_ascii=False, indent=0) + "\n")


if __name__ == "__main__":
    main()
