#!/usr/bin/env python3
"""Build "what is sung today": for each date, the Divine Liturgy (and Vespers the evening before, and
Orthros: see hours.py) as fixed parts plus the parts that change, each filled with the day's text, where it comes from, and why it was chosen.

  tools/.venv/bin/python tools/texts/build_days.py [--from 2026-01-01] [--to 2027-12-31] [--old]

Writes into the app's data (Lalia/Resources/Data/days/):
  maps.json     each service as an ordered list of parts. A part is a fixed section of liturgy.json,
                a slice of one, or a SLOT: a place whose text changes (antiphons, apolytikia,
                readings…). Orthros and Vespers get maps in the same format.
  texts.json    every text a slot can hold: Greek blocks, title, source book, AGES ID.
  YYYY.json     per date: the commemoration, tone, and for each slot the chosen text(s), the reason,
                how sure the rule is (certain / likely / possible), and the alternatives a parish may
                use instead.

Texts come from the AGES Initiatives Greek library (~/Lalia/LaliaData/sources, see its README for the
licence status) and Lalia's own liturgy.json. The rules are Greek parish usage, simplified; every
rule says which it is, and the app shows that, so a wrong guess is visible and easy to correct.
"""
import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ages  # noqa: E402
import calendar_gr as C  # noqa: E402
import hours  # noqa: E402

APP = Path(__file__).resolve().parents[2] / "Lalia" / "Resources" / "Data"
OUT = APP / "days"
MONTHS = ["", "January", "February", "March", "April", "May", "June", "July", "August", "September",
          "October", "November", "December"]
GR_WEEKDAY = ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"]

# The Great Feasts (Menaion date → name). Lord's feasts replace the Sunday entirely.
LORD = {"m09.d14": "Elevation of the Cross", "m12.d25": "Nativity of Christ", "m01.d01": "Circumcision",
        "m01.d06": "Theophany", "m02.d02": "Meeting of the Lord", "m08.d06": "Transfiguration"}
THEOTOKOS = {"m09.d08": "Nativity of the Theotokos", "m11.d21": "Entry of the Theotokos",
             "m03.d25": "Annunciation", "m08.d15": "Dormition of the Theotokos"}
# Afterfeasts (through the leave-taking): during them the feast's hymns continue.
AFTERFEAST = {"m09.d08": (9, 12), "m09.d14": (9, 21), "m11.d21": (11, 25), "m12.d25": (12, 31),
              "m01.d06": (1, 14), "m02.d02": (2, 9), "m08.d06": (8, 13), "m08.d15": (8, 23)}
SPECIAL_NAMES = {"m09.dSunBC": "Sunday before the Elevation", "m09.dSatBC": "Saturday before the Elevation",
                 "m09.dSunAC": "Sunday after the Elevation", "m09.dSatAC": "Saturday after the Elevation",
                 "m12.dFF": "Sunday of the Forefathers", "m12.dSunBC": "Sunday before Nativity",
                 "m12.dSatBC": "Saturday before Nativity", "m12.dSunAC": "Sunday after Nativity",
                 "m12.dSatAC": "Saturday after Nativity", "m12.dSunBE": "Sunday before Theophany",
                 "m12.dSatBE": "Saturday before Theophany", "m01.dSunAE": "Sunday after Theophany",
                 "m01.dSatAE": "Saturday after Theophany", "m07.dHF": "Fathers of the Fourth Council",
                 "m10.dHF": "Fathers of the Seventh Council"}
MOVABLE_FEASTS = {64: "Palm Sunday", 71: "Pascha", 110: "Ascension", 120: "Pentecost"}

SLOTS = {
    "antiphons": ("Τὰ Ἀντίφωνα", "The Antiphons",
                  "Three psalm sets with refrains. Most days use «Ταῖς πρεσβείαις»; Great Feasts of the Lord "
                  "have their own psalm verses; many monasteries sing the Typika and Beatitudes instead."),
    "eisodikon": ("Τὸ Εἰσοδικόν", "Entrance Verse",
                  "Sung as the Gospel is carried in. Its refrain changes: Sundays, weekdays and feasts differ."),
    "apolytikia": ("Τὰ Ἀπολυτίκια", "Apolytikia",
                   "The hymns of the day: on Sundays the Resurrection hymn of the week's tone, then the saint or "
                   "feast of the day, then the hymn of the church's patron."),
    "kontakion": ("Τὸ Κοντάκιον", "Kontakion",
                  "One kontakion closes the hymns: the feast's or the season's when there is one."),
    "trisagion": ("Ὁ Τρισάγιος Ὕμνος", "The Trisagion Hymn",
                  "«Ἅγιος ὁ Θεός» on most days; baptismal feasts and Cross feasts replace it."),
    "prokeimenon": ("Τὸ Προκείμενον", "Prokeimenon",
                    "A psalm verse before the Epistle: on Sundays by the tone of the week, on feasts their own."),
    "epistle": ("Ὁ Ἀπόστολος", "The Epistle",
                "From Acts or the Epistles. A yearly cycle counted from Pascha, unless a feast has its own."),
    "alleluia": ("Τὸ Ἀλληλουϊάριον", "Alleluia Verses",
                 "Psalm verses sung with Alleluia before the Gospel; by tone or by feast."),
    "gospel": ("Τὸ Εὐαγγέλιον", "The Gospel",
               "Matthew from Pentecost to mid-September, then Luke (the 'Lukan jump'), Mark in Lent, John at "
               "Pascha, unless a feast has its own."),
    "theotokion": ("Ἄξιόν ἐστιν", "Hymn to the Theotokos",
                   "«Ἄξιόν ἐστιν» on most days; a Great Feast and its afterfeast replace it with the feast's own."),
    "koinonikon": ("Τὸ Κοινωνικόν", "Communion Hymn",
                   "«Αἰνεῖτε» on Sundays, a hymn for each weekday, or the feast's own."),
    "communion-prayers": ("Εὐχαὶ πρὸ τῆς Θείας Κοινωνίας", "Prayers before Communion",
                          "In some churches a reader says these aloud while the people prepare."),
}


def theotokion_range(blocks):
    """The hymn to the Theotokos in the anaphora («Ἄξιόν ἐστιν» or «Ἐπὶ σοὶ χαίρει»), with its rubric."""
    c = next(i for i, b in enumerate(blocks) if b["r"] == "choir" and b["t"].startswith(("Ἄξιόν ἐστιν", "Ἐπὶ σοὶ χαίρει")))
    a0 = c - 1 if c and blocks[c - 1]["r"] == "rubric" and "«" in blocks[c - 1]["t"] else c
    a1 = c + 1
    while a1 < len(blocks) and blocks[a1]["r"] == "choir" and not blocks[a1]["t"].startswith("Καὶ πάντων"):
        a1 += 1
    return a0, a1


# ----------------------------------------------------------------------------------------- service maps

def build_maps(liturgy):
    """Each Liturgy as parts; slot positions are found by their rubrics, so the map follows liturgy.json."""
    maps = {}
    for sid in ("chrysostom", "basil"):
        svc = next(s for s in liturgy["services"] if s["id"] == sid)
        secs = {s["id"]: s for s in svc["sections"]}

        def idx(sec, pred):
            return next(i for i, b in enumerate(secs[sec]["blocks"]) if pred(b))

        ent_e = idx("entrance", lambda b: b["r"] == "choir")                       # «Δεῦτε προσκυνήσωμεν…»
        ent_a = idx("entrance", lambda b: b["r"] == "rubric" and "apolytikia" in b["t"])
        rd = secs["readings"]["blocks"]
        r_prok = idx("readings", lambda b: "Prokeimenon" in b["t"])
        r_epann = idx("readings", lambda b: "Epistle" in b["t"])
        r_all = idx("readings", lambda b: "Ἀλληλούϊα" in b["t"])
        r_gos = idx("readings", lambda b: b["t"] == "The Gospel is read.")
        an = secs["anaphora"]["blocks"]
        a0, a1 = theotokion_range(an)
        parts = []
        for s in svc["sections"]:
            i = s["id"]
            if s.get("alt") == "antiphons":
                if not parts or parts[-1].get("slot") != "antiphons":
                    parts.append({"slot": "antiphons"})
                continue
            if s.get("alt") == "koinonikon":
                if not parts or parts[-1].get("slot") != "koinonikon":
                    parts.append({"slot": "koinonikon"})
                continue
            if i == "communion":
                parts.append({"slot": "communion-prayers"})
            if i == "entrance":
                parts.append({"section": i, "items": [
                    {"blocks": [0, ent_e]}, {"slot": "eisodikon"}, {"slot": "apolytikia"}, {"slot": "kontakion"},
                    {"blocks": [ent_a + 1, len(s["blocks"])]}]})
            elif i == "trisagion":
                parts.append({"slot": "trisagion"})
            elif i == "readings":
                parts.append({"section": i, "items": [
                    {"blocks": [0, r_prok]}, {"slot": "prokeimenon"}, {"blocks": [r_prok + 1, r_epann]},
                    {"blocks": [r_epann + 1, r_epann + 2]}, {"slot": "epistle"},
                    {"blocks": [r_epann + 2, r_all + 1]}, {"slot": "alleluia"},
                    {"blocks": [r_all + 1, r_gos]}, {"slot": "gospel"}, {"blocks": [r_gos + 1, len(rd)]}]})
            elif i == "anaphora":
                parts.append({"section": i, "items": [
                    {"blocks": [0, a0]}, {"slot": "theotokion"}, {"blocks": [a1, len(an)]}]})
            else:
                parts.append({"section": i})
        maps[sid] = {"service": sid, "parts": parts}
    maps.update(hours.build_maps(liturgy))
    slots = {k: {"gr": v[0], "en": v[1], "about": v[2]} for k, v in {**SLOTS, **hours.SLOTS}.items()}
    return {"slots": slots, "services": maps}


# ----------------------------------------------------------------------------------------------- texts

class Texts:
    def __init__(self, L, liturgy):
        self.L, self.opts = L, {}
        self.lit = {s["id"]: {x["id"]: x for x in s["sections"]} for s in liturgy["services"]}

    def add(self, oid, **kw):
        if oid not in self.opts:
            self.opts[oid] = {k: v for k, v in kw.items() if v not in (None, "", [])}
        return oid

    def t(self, i):
        return self.L.text(i)

    def mode(self, topic, key):
        m = self.t(f"{topic}~{key}.mode")
        return m.rstrip(".") if m else None

    def sections(self, oid, service, ids, gr, en, src):
        return self.add(oid, gr=gr, en=en, src=src, sections=ids)

    def blocks_of(self, service, sec, a, b):
        return self.lit[service][sec]["blocks"][a:b]

    def hymn(self, topic, key, gr, en, src):
        text = self.t(f"{topic}~{key}.text")
        if not text:
            return None
        return self.add(f"{topic}~{key}", gr=gr, en=en, src=src, ref=f"{topic}~{key}.text",
                        mode=self.mode(topic, key), blocks=[{"r": "choir", "t": text}])

    def verses(self, prefix, gr, en, src, refrain=None, intro=None):
        """Psalm verses (psLI…) as choir blocks, optionally each followed by a refrain."""
        topic, key = prefix.split("~")
        vs = sorted({k.split(".")[len(key.split("."))] for k in self.L.keys(topic, key + ".v")},
                    key=lambda v: (int(re.sub(r"\D", "", v) or 0), v))
        blocks = [{"r": "rubric", "t": intro}] if intro else []
        title = self.t(f"{prefix}.title")
        if title:
            blocks.append({"r": "rubric", "t": title})
        for v in vs:
            txt = self.t(f"{prefix}.{v}.text")
            if not txt:
                continue
            blocks.append({"r": "choir", "t": txt})
            if refrain:
                blocks.append({"r": "choir", "t": refrain})
        if len(blocks) <= (1 if intro else 0) + (1 if title else 0):
            return None
        return self.add(prefix, gr=gr, en=en, src=src, ref=prefix, blocks=blocks)

    def reading(self, topic, key, kind, src_hint):
        """An Epistle or Gospel from the AGES lectionary: its title, citation and text."""
        text = self.t(f"{topic}~{key}.text")
        if not text:
            return None
        book = self.t(f"{topic}~{key}.book_string")
        cv = self.t(f"{topic}~{key}.chapverse")
        title = self.t(f"{topic}~{key}.title")
        fin = self.L.final_ref(f"{topic}~{key}.book_string")
        en_book = re.sub(r"\.text$", "", fin.split("~", 1)[1]).replace("_", " ") if fin.startswith("bible~") else ""
        en_book = re.sub(r"^(.*?)(\d)$", r"\2 \1", en_book)          # Corinthians1 → 1 Corinthians
        cite = f"{en_book} {cv}".strip()
        role = "reader" if kind == "epistle" else "priest"
        blocks = [{"r": "rubric", "t": f"{title} · {book} {cv}".strip(" ·")}, {"r": role, "t": text}]
        return self.add(f"{topic}~{key}", gr=title or book, en=cite, src=f"Lectionary · {src_hint}",
                        ref=f"{topic}~{key}.text", cite=cite, blocks=blocks)


# ----------------------------------------------------------------------------------------------- rules

# How «Σῶσον ἡμᾶς, Υἱὲ Θεοῦ, …, ψάλλοντάς σοι· Ἀλληλούϊα» goes on, by feast (AGES ty.li.incipit, antiphon2.*).
# Id, the words, the English (Lalia's own, after the GOA's «Save us, O Son of God»).
REFRAINS = {
    "weekday": ("ὁ ἐν ἁγίοις θαυμαστός", "who are wondrous in Your saints"),
    "sunday": ("ὁ ἀναστὰς ἐκ νεκρῶν", "who rose from the dead"),
    "m12.d25": ("ὁ ἐκ Παρθένου τεχθείς", "who were born of a Virgin"),
    "m01.d01": ("ὁ σαρκὶ περιτμηθείς", "who were circumcised in the flesh"),
    "m01.d06": ("ὁ ἐν Ἰορδάνῃ ὑπὸ Ἰωάννου βαπτισθείς", "who were baptized by John in the Jordan"),
    "m02.d02": ("ὁ ἐν ἀγκάλαις τοῦ Δικαίου Συμεὼν βασταχθείς", "who were held in the arms of the righteous Symeon"),
    "m03.d25": ("ὁ διʼ ἡμᾶς σαρκωθείς", "who became incarnate for us"),
    "m08.d06": ("ὁ ἐν τῷ ὄρει τῷ Θαβὼρ μεταμορφωθείς", "who were transfigured on Mount Tabor"),
    "m09.d14": ("ὁ σαρκὶ σταυρωθείς", "who were crucified in the flesh"),
    "palm": ("ὁ ἐπὶ πώλου ὄνου καθεσθείς", "who sat on the colt of a donkey"),
    "ascension": ("ὁ ἐν δόξῃ ἀναληφθεὶς ἀφʼ ἡμῶν εἰς τοὺς οὐρανούς", "who were taken up from us in glory to the heavens"),
    "pentecost": (None, None),          # «Σῶσον ἡμᾶς, Παράκλητε ἀγαθέ, …»
}


COME = "Come, let us worship and bow down before Christ. "


def refrain(which):
    """The refrain of the second antiphon and the entrance, in Greek and English."""
    if which == "pentecost":
        return "Σῶσον ἡμᾶς, Παράκλητε ἀγαθέ, ψάλλοντάς σοι· Ἀλληλούϊα.", "Save us, O good Comforter, as we sing to You: Alleluia."
    gr, en = REFRAINS[which]
    return f"Σῶσον ἡμᾶς, Υἱὲ Θεοῦ, {gr}, ψάλλοντάς σοι· Ἀλληλούϊα.", f"Save us, O Son of God, {en}, as we sing to You: Alleluia."


def refrain_of(d):
    """Which refrain is sung: a Lord's feast keeps its own until its leave-taking, except on Sundays."""
    fixed = d.md if d.md in REFRAINS else None
    movable = {64: "palm", 110: "ascension", 120: "pentecost"}.get(d.mc)
    if movable or fixed:
        return movable or fixed
    if d.is_sunday or 71 <= d.mc <= 109:                # Pascha until its leave-taking, weekdays too
        return "sunday"
    if 111 <= d.mc <= 118:
        return "ascension"
    if 121 <= d.mc <= 126:
        return "pentecost"
    af = afterfeast_of(d)
    return af if af in REFRAINS else "weekday"


# Said before Communion, after «Πιστεύω, Κύριε» (which the Liturgy's own text has).
COMMUNION_PRAYERS = ("110", "130", "141", "151", "161")

def fill(pick, why, sure, alts=()):
    pick = [p for p in (pick if isinstance(pick, list) else [pick]) if p]
    alts = [a for a in alts if a and a["pick"]]
    return {"pick": pick, "why": why, "sure": sure, **({"alts": alts} if alts else {})} if pick else None


def alt(pick, why):
    pick = [p for p in (pick if isinstance(pick, list) else [pick]) if p]
    return {"pick": pick, "why": why}


def afterfeast_of(d):
    """The Great Feast whose afterfeast this day is (not the feast day itself), as its Menaion code."""
    m, dd = d.menaion.month, d.menaion.day
    for f, (em, ed) in AFTERFEAST.items():
        fm, fd = int(f[1:3]), int(f[5:7])
        if (m, dd) > (fm, fd) and (m, dd) <= (em, ed) and m in (fm, em):
            return f
    return None


def menaion_label(d):
    return f"Menaion · {d.menaion.day} {MONTHS[d.menaion.month]}"


def day_fills(T, d, service):
    L = T.L
    md, me = d.md, f"me.{d.md}"
    sun = d.is_sunday
    lord, theo = LORD.get(md), THEOTOKOS.get(md)
    mov_name = MOVABLE_FEASTS.get(d.mc)
    feast = lord or (mov_name if mov_name and mov_name != "Pascha" else None)
    mv = f"tr.d{d.mc:03d}" if d.mc <= 70 else f"pe.d{d.mc:03d}" if d.mc <= 127 else None
    mv_book = "Triodion" if d.mc <= 70 else "Pentecostarion"
    mv_title = ""
    if mv:
        mv_title = L.text(f"le.go.mc.d{d.mc:03d}~lemcLI.Gospel.title") or L.text(f"le.ep.mc.d{d.mc:03d}~lemcLI.Epistle.title")
    tone = d.tone
    oc = f"oc.m{tone}.d1" if tone else None
    F = {}

    # ---- Antiphons
    std = T.sections("lit.antiphons", service, ["antiphons"], "«Ταῖς πρεσβείαις»", "Daily antiphons", "Liturgy (fixed text)")
    typ = T.sections("lit.typika", service, ["typika-1", "typika-2", "beatitudes"], "Τυπικά", "Typika and Beatitudes",
                     "Liturgy (fixed text)")
    fest_src = f"psLI.{md.replace('.', '.')}" if (lord or theo) else (f"psLI.{'tr' if d.mc <= 70 else 'pe'}.d{d.mc:03d}" if mov_name else None)
    fest = None
    if fest_src:
        topic = "movable.verses" if mov_name else "menaion.verses"
        a = [T.verses(f"{topic}~{fest_src}.antiphon{n}", f"Ἀντίφωνον {n}", f"Festal antiphon {n}",
                      menaion_label(d) if not mov_name else mv_book, intro=None) for n in (1, 2, 3)]
        if all(a):
            fest = a
    if fest and (lord or mov_name):
        F["antiphons"] = fill(fest, f"{lord or mov_name}: a Great Feast of the Lord has its own antiphon verses.",
                              "certain", [alt(typ, "Some monasteries")])
    elif fest and theo:
        F["antiphons"] = fill(fest, f"{theo}: the feast's psalm verses, with the usual refrains.", "likely",
                              [alt(std, "The daily antiphons"), alt(typ, "Monasteries: the Typika")])
    elif not sun:
        which = refrain_of(d)
        gr, en = refrain(which)
        words = REFRAINS[which][0] or "Παράκλητε ἀγαθέ"
        wk_ref = None if which == "sunday" else T.add(
            f"lit.antiphons.{which}-refrain", gr=f"«…{words}»",
            en="Weekday second refrain" if which == "weekday" else "The feast's second refrain",
            src="Liturgy · weekday" if which == "weekday" else "Typikon · refrains",
            blocks=[{"r": "rubric", "t": "On weekdays the second antiphon's refrain is:" if which == "weekday" else
                     "Until the feast's leave-taking the second antiphon's refrain is:"}, {"r": "choir", "t": gr, "en": en}])
        F["antiphons"] = fill([std, wk_ref], "Greek parish usage on weekdays: the daily antiphons, the second refrain "
                              f"being «{words}».", "likely",
                              [alt(typ, "Monasteries and some parishes: the Typika and Beatitudes")])
    else:
        F["antiphons"] = fill(std, "Greek parish usage on " + ("Sundays" if sun else "weekdays") +
                              ("" if sun else " (the second refrain becomes «ὁ ἐν ἁγίοις θαυμαστός»)") + ".",
                              "likely", [alt(typ, "Monasteries and some parishes: the Typika and Beatitudes")])

    # ---- Entrance verse
    ent = T.blocks_of(service, "entrance", 0, 10)
    deute = next(b["t"] for b in ent if b["r"] == "choir")
    e_sun = T.add("lit.eisodikon.sunday", gr="«…ὁ ἀναστὰς ἐκ νεκρῶν»", en="Sunday entrance verse",
                  src="Liturgy (fixed text)", blocks=[{"r": "choir", "t": deute, "en": COME + refrain("sunday")[1]}])
    e_wk = T.add("lit.eisodikon.weekday", gr="«…ὁ ἐν ἁγίοις θαυμαστός»", en="Weekday entrance verse",
                 src="Liturgy (fixed text)",
                 blocks=[{"r": "choir", "t": deute.replace("ὁ ἀναστὰς ἐκ νεκρῶν", "ὁ ἐν ἁγίοις θαυμαστός"),
                          "en": COME + refrain("weekday")[1]}])
    which = refrain_of(d)
    if which not in ("sunday", "weekday"):
        gr, en = refrain(which)
        e_wk = T.add(f"lit.eisodikon.{which}", gr=f"«…{REFRAINS[which][0] or 'Παράκλητε ἀγαθέ'}»",
                     en="The feast's entrance verse", src="Typikon · refrains",
                     blocks=[{"r": "choir", "t": f"Δεῦτε προσκυνήσωμεν καὶ προσπέσωμεν Χριστῷ. {gr}",
                              "en": COME + en}])
    e_fest = None
    if lord or mov_name:
        topic = "movable.verses" if mov_name else "menaion.verses"
        e_fest = T.verses(f"{topic}~{fest_src}.entrance", "Εἰσοδικὸν τῆς ἑορτῆς", "Festal entrance verse",
                          menaion_label(d) if not mov_name else mv_book)
        # Their second refrain closes the entrance verse and the second antiphon (AGES gives only the verses).
        if which not in ("sunday", "weekday"):
            for o in (e_fest, fest and fest[1]):
                if o and not any(b.get("en") for b in T.opts[o]["blocks"]):
                    T.opts[o]["blocks"].append({"r": "choir", "t": refrain(which)[0], "en": refrain(which)[1]})
    if e_fest:
        F["eisodikon"] = fill(e_fest, f"{lord or mov_name} has its own entrance verse.", "certain")
    elif which == "sunday":
        F["eisodikon"] = fill(e_sun, "Sunday: the Resurrection." if sun else
                              "From Pascha to its leave-taking: the Resurrection.", "certain" if sun else "likely")
    else:
        F["eisodikon"] = fill(e_wk, "Weekday: «ὁ ἐν ἁγίοις θαυμαστός»." if which == "weekday" else
                              "The feast's refrain is kept until its leave-taking.", "certain" if which == "weekday" else "likely")

    # ---- Apolytikia and kontakion
    def menaion_apolytikia():
        ks = [k[:-5] for k in L.keys(me, "meVE.Apolytikion") if k.endswith(".text") and L.has(f"{me}~{k}")]
        name = L.text(f"{me}~meDA.commemoration.full") or menaion_label(d)
        out, seen = [], set()
        for k in ks:
            t = L.text(f"{me}~{k}.text")
            if t not in seen:
                seen.add(t); out.append(T.hymn(me, k, "Ἀπολυτίκιον", name, menaion_label(d)))
        return out[:3] or hours.general_apolytikia(T, me, "Ἀπολυτίκιον", name, menaion_label(d))[:1]

    def movable(prefix, gr, en):
        if not mv:
            return []
        ks = [k[:-5] for k in L.keys(mv, prefix) if k.endswith(".text") and L.has(f"{mv}~{k}")]
        return [T.hymn(mv, k, gr, mv_title or en, mv_book) for k in ks]

    patron = T.add("patron", gr="Ἀπολυτίκιον τοῦ Ναοῦ", en="The church's patron saint",
                   src="Your parish", blocks=[{"r": "rubric", "t": "The apolytikion of the church's patron saint is sung here."}])
    res = T.hymn(oc, "ocVE.Apolytikion", "Ἀναστάσιμον Ἀπολυτίκιον", f"Resurrection hymn, tone {tone}",
                 f"Octoechos · Tone {tone} · Sunday") if oc else None
    men = [x for x in menaion_apolytikia() if x]
    for sp in d.special:
        st = f"me.{sp}"
        sk = [k[:-5] for k in L.keys(st, "meVE.Apolytikion") if k.endswith(".text") and L.has(f"{st}~{k}")]
        men = [T.hymn(st, k, "Ἀπολυτίκιον", L.text(f"le.go.{st}~lemeLI.Gospel.title") or sp, f"Menaion · {SPECIAL_NAMES.get(sp, sp)}") for k in sk[:1]] + men
    af = afterfeast_of(d)
    af_name = (LORD.get(af) or THEOTOKOS.get(af)) if af else None
    if af:
        ftopic = f"me.{af}"
        fk = next((k[:-5] for k in L.keys(ftopic, "meVE.Apolytikion") if k.endswith(".text") and L.has(f"{ftopic}~{k}")), None)
        fa = T.hymn(ftopic, fk, "Ἀπολυτίκιον τῆς ἑορτῆς", af_name, f"Menaion · {int(af[5:7])} {MONTHS[int(af[1:3])]}") if fk else None
        men = [x for x in [fa] + men if x]
    mova = [x for x in movable("trVE.Apolytikion" if d.mc <= 70 else "peVE.Apolytikion", "Ἀπολυτίκιον", mv_book) if x]
    if 71 <= d.mc <= 77:
        F["apolytikia"] = fill(T.hymn(f"pe.d{d.mc:03d}" if L.has(f"pe.d{d.mc:03d}~peMA.Troparion.text") else "pe.d071",
                                      "peMA.Troparion", "«Χριστὸς ἀνέστη»", "The Paschal troparion", "Pentecostarion"),
                               "Pascha and Bright Week: «Χριστὸς ἀνέστη ἐκ νεκρῶν».", "certain")
    elif lord or mov_name or theo:
        F["apolytikia"] = fill((mova if mov_name else men)[:1], f"{lord or mov_name or theo}: only the feast's hymn.",
                               "certain" if not theo else "likely")
    elif sun and mova and d.mc >= 71:
        F["apolytikia"] = fill(mova + men + [patron], f"{mv_title or 'Pentecostarion Sunday'}: the season's hymns.", "likely")
    elif sun:
        F["apolytikia"] = fill([res] + mova + men + [patron],
                               f"Sunday, tone {tone}: the Resurrection hymn, " +
                               ("the Triodion's, " if mova else "") + (f"the {af_name} (afterfeast), " if af else "") +
                               "the saint of the day, the church's patron.",
                               "likely", [alt([res] + mova + [patron], "Without the saint of the day")])
    else:
        F["apolytikia"] = fill(men + [patron], "Weekday: " + (f"the {af_name} (afterfeast), " if af else "") +
                               "the saint of the day and the church's patron.", "likely")

    prost = T.add("ho.ho07~hoTY.Key0408", gr="«Προστασία τῶν Χριστιανῶν»", en="Kontakion of the Theotokos",
                  src="Horologion", ref="ho.ho07~hoTY.Key0408.text",
                  blocks=[{"r": "choir", "t": L.text("ho.ho07~hoTY.Key0408.text")}])
    day_name = L.text(f"{me}~meDA.commemoration.full") or "Saint of the day"
    k_saint = next((T.hymn(me, k, "Κοντάκιον", day_name, menaion_label(d)) for k in ("meLI.Kontakion1", "meMA.Kontakion1")
                    if L.has(f"{me}~{k}.text")), None)
    k_af = None
    if af:
        ft = f"me.{af}"
        k_af = next((T.hymn(ft, k, "Κοντάκιον τῆς ἑορτῆς", af_name, f"Menaion · {int(af[5:7])} {MONTHS[int(af[1:3])]}")
                     for k in ("meLI.Kontakion1", "meMA.Kontakion1") if L.has(f"{ft}~{k}.text")), None)
    k_mov = None
    if mv:
        for k in ("trLI.Kontakion1", "peLI.Kontakion1", "trMA.Kontakion1", "peMA.Kontakion1"):
            if L.has(f"{mv}~{k}.text"):
                k_mov = T.hymn(mv, k, "Κοντάκιον", mv_title or mv_book, mv_book)
                break
    k_res = T.hymn(oc, "ocMA.Kontakion", "Ἀναστάσιμον Κοντάκιον", f"Resurrection kontakion, tone {tone}",
                   f"Octoechos · Tone {tone} · Sunday") if oc else None
    k_spec = next((T.hymn(f"me.{sp}", "meLI.Kontakion1", "Κοντάκιον", L.text(f"le.go.me.{sp}~lemeLI.Gospel.title") or sp,
                          f"Menaion · {SPECIAL_NAMES.get(sp, sp)}") for sp in d.special if L.has(f"me.{sp}~meLI.Kontakion1.text")), None)
    if k_spec and not (lord or theo):
        F["kontakion"] = fill(k_spec, "A special Sunday with its own kontakion.", "likely", [alt(prost, "«Προστασία»")])
    elif (lord or theo) and k_saint:
        F["kontakion"] = fill(k_saint, f"{lord or theo}: the feast's kontakion.", "certain")
    elif k_mov and (mov_name or d.mc >= 71 or sun):
        F["kontakion"] = fill(k_mov, f"{mv_title or mv_book}: the season's kontakion.", "likely",
                              [alt(prost, "«Προστασία», the usual kontakion")])
    elif k_af:
        F["kontakion"] = fill(k_af, f"The afterfeast of the {af_name}: the feast's kontakion.", "likely",
                              [alt(k_saint, "The saint of the day's"), alt(prost, "«Προστασία»")])
    elif sun:
        F["kontakion"] = fill(prost, "An ordinary Sunday: Greek parishes usually sing «Προστασία τῶν Χριστιανῶν».",
                              "likely", [alt(k_res, "The Resurrection kontakion of the tone"),
                                         alt(k_saint, "The saint of the day's")])
    else:
        F["kontakion"] = fill(k_saint or prost, "The saint of the day's kontakion." if k_saint else
                              "No kontakion of the day: «Προστασία τῶν Χριστιανῶν».", "likely",
                              [alt(prost, "«Προστασία»")] if k_saint else [])

    # ---- Trisagion
    tri = T.sections("lit.trisagion", service, ["trisagion"], "«Ἅγιος ὁ Θεός»", "The Trisagion", "Liturgy (fixed text)")
    hosoi = T.add("liturgical.verses~psLI.trisagionbaptized", gr="«Ὅσοι εἰς Χριστὸν»", en="Baptismal hymn",
                  src="Liturgy", ref="liturgical.verses~psLI.trisagionbaptized.text",
                  blocks=[{"r": "choir", "t": L.text("liturgical.verses~psLI.trisagionbaptized.text")},
                          {"r": "rubric", "t": "Sung in place of the Trisagion."}])
    cross = T.add("lalia.trisagion.cross", gr="«Τὸν Σταυρόν σου»", en="Hymn of the Cross", src="Liturgy",
                  blocks=[{"r": "choir", "t": "Τὸν Σταυρόν σου προσκυνοῦμεν, Δέσποτα, καὶ τὴν ἁγίαν σου Ἀνάστασιν δοξάζομεν."},
                          {"r": "rubric", "t": "Sung in place of the Trisagion."}])
    if md in ("m12.d25", "m01.d06") or d.mc in (63, 120) or 71 <= d.mc <= 77:
        F["trisagion"] = fill(hosoi, "A baptismal feast: «Ὅσοι εἰς Χριστὸν ἐβαπτίσθητε» replaces the Trisagion.", "certain")
    elif md == "m09.d14" or d.mc == 43:
        F["trisagion"] = fill(cross, "A feast of the Cross: «Τὸν Σταυρόν σου» replaces the Trisagion.", "certain")
    else:
        F["trisagion"] = fill(tri, "Most days.", "certain")

    # ---- Prokeimenon and Alleluia
    def verses_for(kind):
        if mov_name or (mv and L.keys("movable.verses", f"psLI.{'tr' if d.mc <= 70 else 'pe'}.d{d.mc:03d}.{kind}")):
            p = f"movable.verses~psLI.{'tr' if d.mc <= 70 else 'pe'}.d{d.mc:03d}.{kind}"
            v = T.verses(p, "Προκείμενον" if kind == "prokeimenon" else "Ἀλληλουϊάριον", mv_title or mv_book, mv_book)
            if v:
                return v, f"{mv_title or mv_book}: its own verses.", "certain"
        fv = T.verses(f"menaion.verses~psLI.{md}.{kind}", "Προκείμενον" if kind == "prokeimenon" else "Ἀλληλουϊάριον",
                      L.text(f"{me}~meDA.commemoration.full") or "Feast", menaion_label(d))
        sv = T.verses(f"liturgical.verses~psLI.sunday.m{tone}.{kind}",
                      "Προκείμενον" if kind == "prokeimenon" else "Ἀλληλουϊάριον", f"Sunday, tone {tone}",
                      f"Octoechos · Tone {tone}") if tone else None
        wv = T.verses(f"liturgical.verses~psLI.weekday.d{(d.weekday + 1) % 7 + 1}.{kind}",
                      "Προκείμενον" if kind == "prokeimenon" else "Ἀλληλουϊάριον", C.WEEKDAYS[d.weekday],
                      "Liturgy · weekday")
        if fv and (lord or theo):
            return fv, f"{lord or theo}: the feast's own.", "certain"
        if sun and sv:
            return sv, f"Sunday, tone {tone}.", "likely" if fv else "certain"
        if fv:
            return fv, "The saint of the day has their own.", "likely"
        if wv:
            return wv, f"{C.WEEKDAYS[d.weekday]}: the weekday verses.", "likely"
        return None, "", ""

    for kind in ("prokeimenon", "alleluia"):
        v, why, sure = verses_for(kind)
        F[kind] = fill(v, why, sure)

    # ---- Epistle and Gospel
    def lect(kind, code, label):
        pre = "ep" if kind == "epistle" else "go"
        word = "Epistle" if kind == "epistle" else "Gospel"
        dom = re.sub(r"^(mc|lu|me)\..*", r"\1", code)
        t = f"le.{pre}.{code}"
        k = f"le{dom}LI.{word}"
        if code == "mc.d068" and not L.has(f"{t}~{k}.text"):
            k = f"le{dom}VE.{word}"               # Holy Thursday: the Liturgy is joined to Vespers
        return T.reading(t, k, kind, label) if L.has(f"{t}~{k}.text") else None

    # A church's own feast (the patron): the general readings for that kind of saint. Half the Liturgies
    # recorded online are a parish's or monastery's feast, and the recordings show they use these.
    PATRON = {"epistle": [("theotokos", "the Theotokos"), ("hierarch", "a hierarch"), ("martyr", "a martyr"),
                          ("monastic", "a monastic saint")],
              "gospel": [("theotokos", "the Theotokos"), ("hierarch", "a hierarch"), ("martyr", "a martyr"),
                         ("apostle", "an apostle"), ("unmercenary", "unmercenary saints")]}

    def patron_alts(kind):
        pre, word = ("ep", "Epistle") if kind == "epistle" else ("go", "Gospel")
        out = []
        for code, who in PATRON[kind]:
            o = T.reading(f"le.{pre}.ge.{code}", f"legeLI.{word}", kind, f"general · {who}")
            if o:
                out.append(alt(o, f"If it is the church's feast and its patron is {who}"))
        return out

    for kind in ("epistle", "gospel"):
        own = lect(kind, f"me.{md}", menaion_label(d))
        spec = next((lect(kind, f"me.{s}", SPECIAL_NAMES.get(s, s)) for s in d.special if lect(kind, f"me.{s}", s)), None)
        cyc, cyc_why = None, ""
        if d.mt:                        # a Sunday of Matthew read after Theophany: its Epistle and Gospel
            cyc = lect(kind, f"mc.d{C.MT_DAY[d.mt]:03d}", f"Sunday {d.mt} of Matthew")
            cyc_why = f"Sunday {d.mt} of Matthew, read after Theophany" if cyc else ""
        elif d.mc <= 127 or kind == "epistle":
            cyc = lect(kind, f"mc.d{d.mc:03d}", f"movable cycle, day {d.mc}")
            cyc_why = (mv_title or f"Day {d.mc} of the year's cycle from Pascha") if cyc else ""
        if kind == "gospel" and not cyc:
            if d.lu:
                cyc = lect(kind, f"lu.d{d.lu:03d}", f"Luke, day {d.lu}")
                cyc_why = f"Week {(d.lu - 1) // 7 + 1} of Luke" if cyc else ""
            else:
                cyc = lect(kind, f"mc.d{d.mc:03d}", f"Matthew, day {d.mc}")
                cyc_why = f"Week {(d.mc - 127) // 7 + 1} after All Saints (Matthew)" if cyc else ""
        if (lord or theo or mov_name) and (own or cyc):
            F[kind] = fill(own if (lord or theo) and own else cyc, f"{lord or theo or mov_name}: the feast's reading.", "certain")
        elif spec:
            F[kind] = fill(spec, "A special Sunday or Saturday around a feast has its own reading.", "likely",
                           [alt(cyc, cyc_why)])
        elif own and not sun and d.mc > 127 and cyc:
            F[kind] = fill(own, "The saint of the day has their own reading.", "likely", [alt(cyc, cyc_why + " (the daily cycle)")])
        elif cyc:
            F[kind] = fill(cyc, cyc_why + ".", "likely" if own else "certain",
                           [alt(own, "The saint of the day's reading")] if own else [])
        elif own:
            F[kind] = fill(own, "The saint of the day's reading.", "possible")
        if F.get(kind) and not (lord or mov_name):
            F[kind].setdefault("alts", []).extend(patron_alts(kind))

    # ---- Hymn to the Theotokos
    ax_blocks = T.blocks_of(service, "anaphora", 0, 99)
    a0, a1 = theotokion_range(ax_blocks)
    axion = T.add(f"lit.theotokion.{service}", gr="«Ἄξιόν ἐστιν»" if service == "chrysostom" else "«Ἐπὶ σοὶ χαίρει»",
                  en="Hymn to the Theotokos", src="Liturgy (fixed text)", blocks=ax_blocks[a0:a1])
    th = None
    for topic, book in ((mv if service != "basil" else None, mv_book), (me, menaion_label(d))):
        if topic and L.has(f"{topic}~{topic[:2]}LI.TheotokosHymn.text" if topic != me else f"{me}~meLI.TheotokosHymn.text"):
            pfx = "meLI" if topic == me else ("trLI" if topic.startswith("tr") else "peLI")
            blocks = []
            if L.has(f"{topic}~{pfx}.TheotokosHymnVerse.text"):
                blocks.append({"r": "choir", "t": L.text(f"{topic}~{pfx}.TheotokosHymnVerse.text")})
            blocks.append({"r": "choir", "t": L.text(f"{topic}~{pfx}.TheotokosHymn.text")})
            th = T.add(f"{topic}~{pfx}.TheotokosHymn", gr="Ἀντὶ τοῦ «Ἄξιόν ἐστιν»", en="The feast's hymn to the Theotokos",
                       src=book, ref=f"{topic}~{pfx}.TheotokosHymn.text", blocks=blocks)
            break
    if th and (lord or theo or mov_name):
        F["theotokion"] = fill(th, f"{lord or theo or mov_name}: the feast's own hymn replaces «Ἄξιόν ἐστιν».", "certain")
    elif th:
        src_book = T.opts[th]["src"]
        F["theotokion"] = fill(th, f"The {src_book} gives its own hymn for today in place of «Ἄξιόν ἐστιν» "
                               "(a feast's season, until its leave-taking).", "likely", [alt(axion, "«Ἄξιόν ἐστιν»")])
    else:
        F["theotokion"] = fill(axion, "Most days.", "certain")

    # ---- Communion hymn
    wk = ["koinonikon-monday", "koinonikon-tuesday", "koinonikon-theotokos", "koinonikon-thursday",
          "koinonikon-friday", "koinonikon-saturday", "koinonikon"]
    secs = T.lit[service]
    k_day = T.sections(f"lit.{wk[d.weekday]}", service, [wk[d.weekday]], secs[wk[d.weekday]]["gr"],
                       secs[wk[d.weekday]]["en"], "Liturgy (fixed text)")
    k_fest = None
    if mov_name or (mv and L.keys("movable.verses", f"psLI.{'tr' if d.mc <= 70 else 'pe'}.d{d.mc:03d}.communion")):
        k_fest = T.verses(f"movable.verses~psLI.{'tr' if d.mc <= 70 else 'pe'}.d{d.mc:03d}.communion",
                          "Κοινωνικόν", mv_title or mv_book, mv_book, refrain="Ἀλληλούϊα.")
    if not k_fest and mv:
        ck = ("trLI" if d.mc <= 70 else "peLI") + ".CommunionHymn"
        if L.has(f"{mv}~{ck}.text"):
            k_fest = T.add(f"{mv}~{ck}", gr="Κοινωνικόν", en=mv_title or mv_book, src=mv_book, ref=f"{mv}~{ck}.text",
                           blocks=[{"r": "choir", "t": L.text(f"{mv}~{ck}.text")}])
    if not k_fest:
        k_fest = T.verses(f"menaion.verses~psLI.{md}.communion", "Κοινωνικόν",
                          L.text(f"{me}~meDA.commemoration.full") or "Feast", menaion_label(d), refrain="Ἀλληλούϊα.")
    if k_fest and (lord or theo or mov_name or 71 <= d.mc <= 77):
        F["koinonikon"] = fill(k_fest, f"{lord or theo or mov_name}: the feast's own.", "certain")
    elif k_fest and not sun:
        F["koinonikon"] = fill(k_fest, "The saint or feast of the day has its own.", "likely", [alt(k_day, f"{C.WEEKDAYS[d.weekday]}'s")])
    else:
        F["koinonikon"] = fill(k_day, f"{C.WEEKDAYS[d.weekday]}.", "certain" if sun else "likely",
                               [alt(k_fest, "The saint's own")] if k_fest else [])

    prayers = [f"ho.ho21~hoPrayer.Key{n}.text" for n in COMMUNION_PRAYERS]
    F["communion-prayers"] = fill(T.add(
        "ho.ho21~hoPrayer.before", gr="Εὐχαὶ πρὸ τῆς Θείας Κοινωνίας", en="Prayers before Communion", src="Horologion",
        blocks=[{"r": "reader", "t": L.text(k).replace(" * ", " "), "ref": k} for k in prayers]),
        "Said aloud in some churches before Communion.", "possible")
    return {k: v for k, v in F.items() if v}


def service_for(d):
    """Which Liturgy (if any) is served: Basil on its days, none on Lenten weekdays."""
    p = d.pascha
    md = d.md
    lent_sun = [p - timedelta(days=7 * k) for k in range(2, 7)]     # Sundays 1–5 of Lent
    if d.date in lent_sun or d.date in (p - timedelta(days=3), p - timedelta(days=1)) or md == "m01.d01":
        return "basil", "St Basil's Liturgy: served on the Sundays of Lent, Holy Thursday, Holy Saturday and 1 January."
    if md in ("m12.d24", "m01.d05"):
        return "basil", "The eve of the feast: St Basil's Liturgy (with Vespers)."
    if d.date == p - timedelta(days=2):
        return None, "Great and Holy Friday: no Liturgy."
    if md == "m03.d25":
        return "chrysostom", "The Annunciation: the Liturgy is served even in Lent."
    if p - timedelta(days=48) <= d.date <= p - timedelta(days=1) and d.weekday < 5:
        if d.weekday in (2, 4) or d.date >= p - timedelta(days=6):
            return "presanctified", "A weekday of Great Lent: the Liturgy of the Presanctified Gifts, usually in the evening."
        return None, "A weekday of Great Lent: no Divine Liturgy."
    if d.date == p - timedelta(days=2):
        return None, "Great and Holy Friday: no Liturgy."
    return "chrysostom", ""


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", default="2026-01-01")
    ap.add_argument("--to", dest="end", default="2027-12-31")
    ap.add_argument("--old", action="store_true", help="Old (Julian) calendar for the fixed feasts")
    ap.add_argument("--out", help="write here instead of the app (e.g. ~/Lalia/LaliaData/days for past years the tools need)")
    args = ap.parse_args()
    liturgy = json.loads((APP / "liturgy.json").read_text())
    L = ages.load()
    T = Texts(L, liturgy)
    out = Path(args.out).expanduser() if args.out else OUT
    out.mkdir(parents=True, exist_ok=True)
    maps = build_maps(liturgy)
    H = hours.Hours(T, sys.modules[__name__], C)
    years = {}
    d0, d1 = date.fromisoformat(args.start), date.fromisoformat(args.end)
    x = d0
    while x <= d1:
        d = C.day(x, old=args.old)
        me = f"me.{d.md}"
        mv_title = ""
        if d.mc <= 127:
            mv_title = L.text(f"le.go.mc.d{d.mc:03d}~lemcLI.Gospel.title") or L.text(f"le.ep.mc.d{d.mc:03d}~lemcLI.Epistle.title")
        elif d.is_sunday and d.mt:
            mv_title = L.text(f"le.go.mc.d{C.MT_DAY[d.mt]:03d}~lemcLI.Gospel.title")
        elif d.is_sunday and d.lu:
            mv_title = L.text(f"le.go.lu.d{d.lu:03d}~leluLI.Gospel.title")
        elif d.is_sunday:
            mv_title = L.text(f"le.go.mc.d{d.mc:03d}~lemcLI.Gospel.title")
        service, note = service_for(d)
        rec = {"wd": GR_WEEKDAY[d.weekday], "day": L.text(f"{me}~meDA.commemoration.full"),
               "week": mv_title, "tone": d.tone, "eothinon": d.eothinon, "mc": d.mc,
               "feast": LORD.get(d.md) or THEOTOKOS.get(d.md) or MOVABLE_FEASTS.get(d.mc),
               "service": service, "note": note}
        if service in ("chrysostom", "basil"):
            rec["fills"] = day_fills(T, d, service)
        rec["vespers"] = H.vespers(d)          # sung the evening before
        rec["orthros"] = H.orthros(d)
        years.setdefault(x.year, {})[x.isoformat()] = {k: v for k, v in rec.items() if v not in (None, "", {})}
        x += C.DAY
    for y, days in years.items():
        (out / f"{y}.json").write_text(json.dumps(days, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (out / "maps.json").write_text(json.dumps(maps, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "texts.json").write_text(json.dumps(T.opts, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    sizes = ", ".join(f"{f.name} {f.stat().st_size // 1024} KB" for f in sorted(out.glob("*.json")))
    print(f"{sum(len(v) for v in years.values())} days, {len(T.opts)} texts → {out}\n  {sizes}")


if __name__ == "__main__":
    main()
