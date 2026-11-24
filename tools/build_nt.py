#!/usr/bin/env python3
"""Build the app's New Testament data from MorphGNT (SBLGNT) + Dodson lexicon.

Usage:  python3 -I tools/build_nt.py data-raw Lalia/Resources/Data

Outputs:
  nt/<NN>.json   one file per book:
      {"id", "en", "gr", "chapters",
       "w": [[surface_text, lemma_id, pos, parse], ...]   flat word list
       "v": [[chapter, verse, first_word_index], ...]
       "s": [first_word_index_of_each_sentence, ...]}
  nt/books.json  [{"id","en","gr","abbr","chapters"}]
  lexicon.json   {"lemmas": [[lemma, gloss], ...], "forms": {normalized_form: lemma_id}}
"""
import json, os, re, sys, unicodedata
import xml.etree.ElementTree as ET

BOOKS = [
    ("Mt", "Matthew", "Κατὰ Μαθθαῖον"), ("Mk", "Mark", "Κατὰ Μᾶρκον"),
    ("Lk", "Luke", "Κατὰ Λουκᾶν"), ("Jn", "John", "Κατὰ Ἰωάννην"),
    ("Ac", "Acts", "Πράξεις Ἀποστόλων"), ("Ro", "Romans", "Πρὸς Ῥωμαίους"),
    ("1Co", "1 Corinthians", "Πρὸς Κορινθίους Αʹ"), ("2Co", "2 Corinthians", "Πρὸς Κορινθίους Βʹ"),
    ("Ga", "Galatians", "Πρὸς Γαλάτας"), ("Eph", "Ephesians", "Πρὸς Ἐφεσίους"),
    ("Php", "Philippians", "Πρὸς Φιλιππησίους"), ("Col", "Colossians", "Πρὸς Κολοσσαεῖς"),
    ("1Th", "1 Thessalonians", "Πρὸς Θεσσαλονικεῖς Αʹ"), ("2Th", "2 Thessalonians", "Πρὸς Θεσσαλονικεῖς Βʹ"),
    ("1Ti", "1 Timothy", "Πρὸς Τιμόθεον Αʹ"), ("2Ti", "2 Timothy", "Πρὸς Τιμόθεον Βʹ"),
    ("Tit", "Titus", "Πρὸς Τίτον"), ("Phm", "Philemon", "Πρὸς Φιλήμονα"),
    ("Heb", "Hebrews", "Πρὸς Ἑβραίους"), ("Jas", "James", "Ἰακώβου"),
    ("1Pe", "1 Peter", "Πέτρου Αʹ"), ("2Pe", "2 Peter", "Πέτρου Βʹ"),
    ("1Jn", "1 John", "Ἰωάννου Αʹ"), ("2Jn", "2 John", "Ἰωάννου Βʹ"),
    ("3Jn", "3 John", "Ἰωάννου Γʹ"), ("Jud", "Jude", "Ἰούδα"),
    ("Re", "Revelation", "Ἀποκάλυψις Ἰωάννου"),
]

SENTENCE_END = (".", ";", ";", "·", "·")


def bare(s):
    """Lowercase, no diacritics: used to match lemmas/forms loosely."""
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return unicodedata.normalize("NFC", s).replace("ς", "σ")


def load_dodson(path):
    exact, loose = {}, {}
    ns = "{http://www.crosswire.org/2008/TEIOSIS/namespace}"
    for e in ET.parse(path).getroot().iter(ns + "entry"):
        word = unicodedata.normalize("NFC", e.get("n").split("|")[0].strip())
        brief = next((d.text for d in e.iter(ns + "def") if d.get("role") == "brief"), None)
        if not brief:
            continue
        brief = " ".join(brief.split())
        exact.setdefault(word, brief)
        loose.setdefault(bare(word), brief)
    return exact, loose


def lookup(lemma, exact, loose):
    cands = [lemma, re.sub(r"\(.*?\)", "", lemma), lemma.replace("(", "").replace(")", "")]
    b = bare(cands[1])
    for suf, rep in (("ομαι", "ω"), ("ομαι", "εω"), ("αομαι", "αω"), ("οομαι", "οω"), ("εομαι", "εω"), ("ω", "ομαι"), ("οω", "ομαι")):
        if b.endswith(suf):
            cands.append(b[: -len(suf)] + rep)
    for c in cands:
        g = exact.get(c) or loose.get(bare(c))
        if g:
            return g
    return ""


def main(raw, out):
    os.makedirs(os.path.join(out, "nt"), exist_ok=True)
    exact, loose = load_dodson(os.path.join(raw, "dodson", "dodson.xml"))
    lemma_ids, lemmas, forms = {}, [], {}
    missing = 0
    books_meta = []
    for i, (abbr, en, gr) in enumerate(BOOKS, start=1):
        fn = os.path.join(raw, "morphgnt", f"{60 + i}-{abbr}-morphgnt.txt")
        words, verses, sentences = [], [], [0]
        last_cv = None
        with open(fn, encoding="utf-8") as f:
            for line in f:
                bcv, pos, parse, text, word, norm, lemma = line.split()
                text, norm, lemma = (unicodedata.normalize("NFC", x) for x in (text, norm, lemma))
                c, v = int(bcv[2:4]), int(bcv[4:6])
                if (c, v) != last_cv:
                    verses.append([c, v, len(words)])
                    last_cv = (c, v)
                if lemma not in lemma_ids:
                    gloss = lookup(lemma, exact, loose)
                    if not gloss:
                        missing += 1
                    lemma_ids[lemma] = len(lemmas)
                    lemmas.append([lemma, gloss])
                lid = lemma_ids[lemma]
                forms.setdefault(bare(norm), lid)
                words.append([text, lid, pos.rstrip("-"), parse])
                if text.rstrip("’'”\"»)]").endswith(SENTENCE_END):
                    sentences.append(len(words))
        if sentences[-1] == len(words):
            sentences.pop()
        chapters = verses[-1][0]
        book = {"id": i, "en": en, "gr": gr, "chapters": chapters,
                "w": words, "v": verses, "s": sentences}
        with open(os.path.join(out, "nt", f"{i:02d}.json"), "w", encoding="utf-8") as f:
            json.dump(book, f, ensure_ascii=False, separators=(",", ":"))
        books_meta.append({"id": i, "en": en, "gr": gr, "abbr": abbr, "chapters": chapters})
        print(f"{en:16} {len(words):6} words {len(sentences):5} sentences")
    with open(os.path.join(out, "nt", "books.json"), "w", encoding="utf-8") as f:
        json.dump(books_meta, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(out, "lexicon.json"), "w", encoding="utf-8") as f:
        json.dump({"lemmas": lemmas, "forms": forms}, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{len(lemmas)} lemmas, {missing} without gloss, {len(forms)} forms")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
