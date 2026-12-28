"""Vespers and Orthros for build_days.py: service maps (fixed sections of liturgy.json with slots where
the day's hymns go) and, per day, which AGES texts fill each slot.

A liturgical day begins at Vespers, so a day's record carries the Vespers sung **the evening before** it
(Saturday evening's Great Vespers is filed under Sunday) and that morning's Orthros.

Simplified Greek parish usage, and every fill says how sure it is:
- **Vespers:** «Μακάριος ἀνήρ» on Saturday evening. «Κύριε ἐκέκραξα» takes the Octoechos stichera of the
  tone (Resurrection on Saturday evening, the weekday's otherwise) with the Menaion's, or only the feast's
  on a Great Feast. Glory: the Menaion's doxastikon; Both now: its theotokion, or the tone's dogmatikon.
  The prokeimenon goes by the evening. The aposticha are the Octoechos', or the feast's on a Great Feast,
  with Glory and Both as above. Apolytikia: Resurrection, saint, theotokion on Saturday evening; the
  saint's and «Θεοτόκε Παρθένε» otherwise; only the feast's on a Great Feast.
- **Orthros** (Sunday-shaped, like liturgy.json's): apolytikia after «Θεὸς Κύριος»; the sessional hymns;
  hypakoe, anabathmoi and prokeimenon of the tone; the Eothinon Gospel (or the feast's); after Psalm 50;
  kontakion and oikos; exaposteilaria (the Eothinon's on Sunday); the lauds with their Glory (the
  Eothinon doxastikon on Sunday) and «Ὑπερευλογημένη»; the troparion after the Doxology by tone.
- **Not yet:** the Old Testament readings of feast-day Vespers (AGES links them for only a few dates), the
  canon's katavasiae (AGES has their titles but not their text), the Triodion's and Pentecostarion's own
  orders beyond adding their hymns.
"""
import re

SLOTS = {
    "ve.kathisma": ("Μακάριος ἀνήρ", "“Blessed is the man”",
                    "Saturday evening: the first stasis of the Psalter, with Alleluia."),
    "ve.stichera": ("Στιχηρὰ τοῦ Κύριε ἐκέκραξα", "Stichera at “Lord, I have cried”",
                    "Hymns sung between the last verses of the evening psalms: from the Octoechos (the tone of the "
                    "week) and the Menaion (the saint), or only the feast's."),
    "ve.sticglory": ("Δόξα… Καὶ νῦν…", "Glory… Both now…",
                     "The saint's or feast's doxastikon, then a hymn to the Theotokos: on Saturday evening the "
                     "Dogmatikon of the tone."),
    "ve.prokeimenon": ("Προκείμενον τῆς ἡμέρας", "Evening prokeimenon",
                       "A psalm verse that changes with the evening of the week."),
    "ve.aposticha": ("Τὰ Ἀπόστιχα", "Aposticha", "Hymns with psalm verses near the end of Vespers."),
    "ve.aposglory": ("Δόξα… Καὶ νῦν…", "Glory… Both now…", "The doxastikon of the aposticha and its theotokion."),
    "ve.apolytikia": ("Τὰ Ἀπολυτίκια", "Apolytikia",
                      "On Saturday evening the Resurrection hymn of the tone, the saint's and a theotokion; on other "
                      "evenings the saint's and «Θεοτόκε Παρθένε»; on a Great Feast only the feast's."),
    "or.apolytikia": ("Τὰ Ἀπολυτίκια", "Apolytikia", "After «Θεὸς Κύριος»: the hymns of the day."),
    "or.kathismata": ("Τὰ Καθίσματα", "Sessional hymns",
                      "Hymns after each reading from the Psalter: on Sunday the Resurrection ones of the tone."),
    "or.hypakoe": ("Ἡ Ὑπακοή", "Hypakoe", "A short hymn of the tone on Sundays."),
    "or.anavathmoi": ("Οἱ Ἀναβαθμοί", "Anabathmoi", "The Songs of Ascent of the tone, in three antiphons."),
    "or.prokeimenon": ("Προκείμενον", "Prokeimenon", "Before the Gospel: by the tone on Sundays."),
    "or.gospel": ("Τὸ Ἑωθινὸν Εὐαγγέλιον", "Orthros Gospel",
                  "On Sundays one of the eleven Resurrection Gospels in turn; on feasts the feast's own."),
    "or.postgospel": ("Μετὰ τὸν Νʹ Ψαλμόν", "After Psalm 50",
                      "«Ταῖς τῶν Ἀποστόλων πρεσβείαις…» and «Ἀναστὰς ὁ Ἰησοῦς» on Sundays; a feast's own hymns."),
    "or.kontakion": ("Κοντάκιον καὶ Οἶκος", "Kontakion and Oikos", "After the sixth ode of the canon."),
    "or.exaposteilaria": ("Τὰ Ἐξαποστειλάρια", "Exaposteilaria",
                          "After the canon: on Sundays the one of the week's Eothinon Gospel, then the saint's."),
    "or.lauds": ("Στιχηρὰ τῶν Αἴνων", "Stichera at the Praises", "Hymns sung between the last verses of Psalms 148–150."),
    "or.laudsglory": ("Δόξα… Καὶ νῦν…", "Glory… Both now…",
                      "On Sundays the Eothinon doxastikon and «Ὑπερευλογημένη ὑπάρχεις»."),
    "or.troparion": ("Τροπάριον μετὰ τὴν Δοξολογίαν", "Troparion after the Doxology",
                     "«Σήμερον σωτηρία» in the odd tones, «Ἀναστὰς ἐκ τοῦ μνήματος» in the even."),
}

WEEKDAY_EN = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
GLORY = "Δόξα Πατρὶ καὶ Υἱῷ καὶ Ἁγίῳ Πνεύματι."
BOTH = "Καὶ νῦν καὶ ἀεὶ καὶ εἰς τοὺς αἰῶνας τῶν αἰώνων. Ἀμήν."


def general_apolytikia(T, topic, gr, en, src):
    """A saint's apolytikion given as a general one (AGES meVE.GeneralApolytikionN): the shared hymn
    (he.ga, e.g. «Κανόνα πίστεως») with the saint's name in the middle: text1 + name + text2."""
    L, out = T.L, []
    for k in L.keys(topic, "meVE.GeneralApolytikion"):
        if not k.endswith(".name"):
            continue
        base = k[:-5]
        mel = L.final_ref(f"{topic}~{base}.melody")           # he.ga~heGA.KanonaPisteos.name
        if not mel.startswith("he.ga~") or not mel.endswith(".name"):
            continue
        tpl = mel[:-5]
        a, b, name = L.text(f"{tpl}.text1"), L.text(f"{tpl}.text2"), L.text(f"{topic}~{k}")
        if not (a and name):
            continue
        text = " ".join(x for x in (a, name, b) if x)
        out.append(T.add(f"{topic}~{base}", gr=gr, en=en, src=src, ref=f"{topic}~{base}",
                         mode=(L.text(f"{tpl}.mode") or "").rstrip(".") or None, blocks=[{"r": "choir", "t": text}]))
    return out


def build_maps(liturgy):
    lit = {s["id"]: {x["id"]: x for x in s["sections"]} for s in liturgy["services"]}
    ve, orr = lit["vespers"], lit["orthros"]

    def n(svc, sec):
        return len(svc[sec]["blocks"])

    def idx(svc, sec, pred):
        return next(i for i, b in enumerate(svc[sec]["blocks"]) if pred(b))

    lihc_end = idx(ve, "lord-i-call", lambda b: b["t"].startswith("Δόξα Πατρὶ"))
    god_end = idx(orr, "god-is-the-lord", lambda b: b["r"] == "rubric")
    gos_ask = idx(orr, "gospel", lambda b: b["r"] == "deacon")
    gos_read = idx(orr, "gospel", lambda b: b["r"] == "rubric" and "Gospels is read" in b["t"])
    vespers = [
        {"section": "opening"}, {"section": "psalm-103"}, {"section": "great-litany"},
        {"section": "kathisma", "items": [{"slot": "ve.kathisma"}, {"blocks": [1, n(ve, "kathisma")]}]},
        {"section": "lord-i-call", "items": [{"blocks": [0, lihc_end]}, {"slot": "ve.stichera"},
                                             {"slot": "ve.sticglory"}]},
        {"section": "entrance"},
        {"section": "prokeimenon", "items": [{"blocks": [0, 1]}, {"slot": "ve.prokeimenon"}]},
        {"section": "fervent-litany"}, {"section": "vouchsafe"}, {"section": "supplication"},
        {"section": "aposticha", "items": [{"slot": "ve.aposticha"}, {"slot": "ve.aposglory"}]},
        {"section": "nunc-dimittis"}, {"section": "trisagion"},
        {"section": "apolytikion", "items": [{"slot": "ve.apolytikia"}]},
        {"section": "dismissal"},
    ]
    orthros = [
        {"section": "opening"}, {"section": "hexapsalmos"}, {"section": "great-litany"},
        {"section": "god-is-the-lord", "items": [{"blocks": [0, god_end]}, {"slot": "or.apolytikia"},
                                                 {"slot": "or.kathismata"}]},
        {"section": "evlogitaria"},
        {"section": "gospel", "items": [{"slot": "or.hypakoe"}, {"slot": "or.anavathmoi"}, {"slot": "or.prokeimenon"},
                                        {"blocks": [gos_ask, gos_read]}, {"slot": "or.gospel"},
                                        {"blocks": [gos_read + 1, n(orr, "gospel")]}]},
        {"section": "having-beheld"}, {"section": "psalm-50"}, {"slot": "or.postgospel"},
        {"section": "canon", "items": [{"blocks": [0, 1]}, {"slot": "or.kontakion"}, {"slot": "or.exaposteilaria"}]},
        {"section": "magnificat"},
        {"section": "praises", "items": [{"blocks": [0, n(orr, "praises")]}, {"slot": "or.lauds"},
                                         {"slot": "or.laudsglory"}]},
        {"section": "doxology"},
        {"section": "apolytikion", "items": [{"slot": "or.troparion"}]},
    ]
    return {"vespers": {"service": "vespers", "parts": vespers},
            "orthros": {"service": "orthros", "parts": orthros}}


class Hours:
    """Fills for one day's Vespers (sung the evening before) and Orthros. `B` is build_days (its rules
    for feasts and afterfeasts are shared)."""

    def __init__(self, T, B, C):
        self.T, self.L, self.B, self.C = T, T.L, B, C
        self.lit = T.lit

    # ---- small helpers

    def numbered(self, topic, prefix):
        """Keys prefix1, prefix2… (or prefix01…) that have text, in file order."""
        if not topic:
            return []
        pat = re.compile(re.escape(prefix) + r"\d+\.text$")
        return [k[:-5] for k in self.L.keys(topic, prefix) if pat.match(k) and self.L.has(f"{topic}~{k}")]

    def hymns(self, topic, prefix, gr, en, src):
        return [x for x in (self.T.hymn(topic, k, gr, en, src) for k in self.numbered(topic, prefix)) if x]

    def one(self, topic, key, gr, en, src):
        return self.T.hymn(topic, key, gr, en, src) if topic and self.L.has(f"{topic}~{key}.text") else None

    def marker(self, which):
        t = GLORY if which == "glory" else BOTH
        return self.T.add(f"lalia.{which}", gr="Δόξα" if which == "glory" else "Καὶ νῦν",
                          en="Glory" if which == "glory" else "Both now", src="Fixed text",
                          blocks=[{"r": "choir", "t": t}])

    def psalm_verses(self, key, gr, en, src, refrain=None):
        """liturgical.verses~<key>.v1, v2…: whole verses only (not the v1a/v1b halves)."""
        L = self.L
        pat = re.compile(re.escape(key) + r"\.v(\d+)\.text$")
        vs = sorted((int(m.group(1)), k) for k in L.keys("liturgical.verses", key)
                    if (m := pat.match(k)) and L.has(f"liturgical.verses~{k}"))
        if not vs:
            return None
        blocks = []
        for _, k in vs:
            blocks.append({"r": "choir", "t": L.text(f"liturgical.verses~{k}")})
            if refrain:
                blocks.append({"r": "choir", "t": refrain})
        return self.T.add(f"liturgical.verses~{key}", gr=gr, en=en, src=src, ref=f"liturgical.verses~{key}",
                          blocks=blocks)

    def ctx(self, d):
        """What kind of day d is: (Menaion topic, Octoechos topic, movable topic, feast name, label…)."""
        B, L = self.B, self.L
        md = d.md
        lord, theo = B.LORD.get(md), B.THEOTOKOS.get(md)
        mov = B.MOVABLE_FEASTS.get(d.mc)
        feast = lord or theo or mov
        mv = f"tr.d{d.mc:03d}" if d.mc <= 70 else f"pe.d{d.mc:03d}" if d.mc <= 127 else None
        if mv and not any(k.endswith(".text") for k in L.keys(mv, "")):
            mv = None
        k = (d.weekday + 1) % 7 + 1                      # AGES Octoechos day: 1 = Sunday … 7 = Saturday
        # The Octoechos is not sung from Palm Sunday to All Saints (the Pentecostarion has its own).
        oc = f"oc.m{d.tone}.d{k}" if d.tone and not (64 <= d.mc <= 127) else None
        name = L.text(f"me.{md}~meDA.commemoration.full") or B.menaion_label(d)
        mv_book = "Triodion" if d.mc <= 70 else "Pentecostarion"
        return dict(me=f"me.{md}", oc=oc, mv=mv, mv_pre=("trVE", "trMA") if d.mc <= 70 else ("peVE", "peMA"),
                    mv_book=mv_book, feast=feast, great=bool(lord or theo or mov), name=name,
                    label=B.menaion_label(d), tone=d.tone, sun=d.is_sunday, k=k)

    # ---- Vespers (the evening before d)

    def vespers(self, d):
        T, L, B = self.T, self.L, self.B
        c = self.ctx(d)
        me, oc, mv = c["me"], c["oc"], c["mv"]
        ve_mv = c["mv_pre"][0]
        tone_src = f"Octoechos · Tone {c['tone']}" + (" · Saturday evening" if c["sun"] else "")
        F = {}

        # «Μακάριος ἀνήρ»: on the eve of Sundays and feasts
        if c["sun"] or c["great"]:
            mk = self.psalm_verses("psVE.kathisma1.selection01", "«Μακάριος ἀνήρ»", "First stasis of the Psalter",
                                   "Psalter", refrain="Ἀλληλούϊα.")
            F["ve.kathisma"] = B.fill(mk, "The eve of a Sunday or feast: the first stasis, «Μακάριος ἀνήρ».", "likely")

        # Stichera at «Κύριε ἐκέκραξα»
        men = self.hymns(me, "meVE.Stichera", "Στιχηρὸν", c["name"], c["label"])
        octo = self.hymns(oc, "ocVE.Stichera", "Στιχηρὸν ἀναστάσιμον" if c["sun"] else "Στιχηρὸν",
                          f"Tone {c['tone']}", tone_src)
        mov = self.hymns(mv, f"{ve_mv}.Stichera", "Στιχηρὸν", c["mv_book"], c["mv_book"])
        if c["great"] and (mov or men):
            F["ve.stichera"] = B.fill(mov or men, f"{c['feast']}: only the feast's stichera.", "certain")
        elif mov:
            F["ve.stichera"] = B.fill((octo if c["sun"] and d.mc <= 70 else []) + mov + men,
                                      f"The {c['mv_book']}'s stichera" + (", with the Resurrection stichera of the tone"
                                                                          if c["sun"] and d.mc <= 70 else "") +
                                      " and the saint's.", "possible")
        else:
            F["ve.stichera"] = B.fill(octo + men, ("Saturday evening: the Resurrection stichera of the tone, then the "
                                                   "saint's." if c["sun"] else "The weekday stichera of the tone, then "
                                                   "the saint's.") + " Parishes often sing only some of them.", "likely")

        # Glory… Both now…
        def glory_both(glory_keys, both_keys, oc_both, why_both):
            g = next((x for x in (self.one(t, k, "Δοξαστικόν", n, s) for t, k, n, s in glory_keys) if x), None)
            b = next((x for x in (self.one(t, k, "Θεοτοκίον", n, s) for t, k, n, s in both_keys) if x), None)
            if c["great"] and g and not b:
                # a Great Feast: «Δόξα… Καὶ νῦν…» together, then the feast's doxastikon
                return [self.marker("glory"), self.marker("both"), g], f"{c['feast']}: Glory… Both now…, the feast's doxastikon."
            b = b or oc_both
            picks = ([self.marker("glory"), g] if g else []) + ([self.marker("both"), b] if b else [])
            return picks, ("The saint's or feast's doxastikon; " if g else "") + why_both

        mvt = [(mv, f"{ve_mv}.SticGlory", c["mv_book"], c["mv_book"])] if mv else []
        mvb = [(mv, f"{ve_mv}.SticBoth", c["mv_book"], c["mv_book"])] if mv else []
        dog = self.one(oc, "ocVE.SticTheotokion", "Δογματικόν" if c["sun"] else "Θεοτοκίον", f"Tone {c['tone']}", tone_src)
        picks, why = glory_both(mvt + [(me, "meVE.SticGlory", c["name"], c["label"])],
                                mvb + [(me, "meVE.SticBoth", c["name"], c["label"])], dog,
                                "then the Dogmatikon of the tone." if c["sun"] else "then a theotokion.")
        F["ve.sticglory"] = B.fill(picks, why, "likely")

        # Evening prokeimenon: by the evening of the week (the day before d)
        ev = WEEKDAY_EN[(d.weekday - 1) % 7]
        pk = self.psalm_verses(f"psVE.prokeimenon.{ev}", "Προκείμενον", f"{ev.capitalize()} evening", "Vespers")
        F["ve.prokeimenon"] = B.fill(pk, f"{ev.capitalize()} evening's prokeimenon.", "certain")

        # Aposticha
        men_a = self.hymns(me, "meVE.Aposticha", "Ἀπόστιχον", c["name"], c["label"])
        oc_a = self.hymns(oc, "ocVE.Aposticha", "Ἀπόστιχον", f"Tone {c['tone']}", tone_src)
        mv_a = self.hymns(mv, f"{ve_mv}.Aposticha", "Ἀπόστιχον", c["mv_book"], c["mv_book"])
        if c["great"] and (mv_a or men_a):
            F["ve.aposticha"] = B.fill(mv_a or men_a, f"{c['feast']}: the feast's aposticha.", "certain")
        elif mv_a:
            F["ve.aposticha"] = B.fill(mv_a, f"The {c['mv_book']}'s aposticha.", "possible")
        else:
            F["ve.aposticha"] = B.fill(oc_a, "The aposticha of the tone.", "likely")
        apos_th = self.one(oc, "ocVE.AposTheotokion", "Θεοτοκίον", f"Tone {c['tone']}", tone_src)
        mvt = [(mv, f"{ve_mv}.AposGlory", c["mv_book"], c["mv_book"])] if mv else []
        mvb = [(mv, f"{ve_mv}.AposBoth", c["mv_book"], c["mv_book"])] if mv else []
        picks, why = glory_both(mvt + [(me, "meVE.AposGlory", c["name"], c["label"])],
                                mvb + [(me, "meVE.AposBoth", c["name"], c["label"])], apos_th,
                                "then the theotokion.")
        F["ve.aposglory"] = B.fill(picks, why, "likely")

        # Apolytikia
        picks, why, sure = self.apolytikia(d, c)
        if not c["sun"] and not c["great"]:
            sec = self.lit["vespers"]["apolytikion"]["blocks"]
            tp = T.add("lalia.vespers.theotoke-parthene", gr="«Θεοτόκε Παρθένε»", en="Hymn to the Theotokos",
                       src="Vespers (fixed text)", blocks=[b for b in sec if b["r"] != "rubric"])
            picks = picks + [tp]
            why += " Then «Θεοτόκε Παρθένε»."
        F["ve.apolytikia"] = B.fill(picks, why, sure)
        return {k: v for k, v in F.items() if v}

    def apolytikia(self, d, c):
        """The apolytikia of the day (Vespers' end and Orthros' «Θεὸς Κύριος»)."""
        B, L = self.B, self.L
        me, oc, mv = c["me"], c["oc"], c["mv"]
        men = []
        for k in self.numbered(me, "meVE.Apolytikion"):
            x = self.one(me, k, "Ἀπολυτίκιον", c["name"], c["label"])
            if x and x not in men:
                men.append(x)
        men = (men or general_apolytikia(self.T, me, "Ἀπολυτίκιον", c["name"], c["label"]))[:1]
        af = B.afterfeast_of(d)
        if af:
            ft = f"me.{af}"
            fk = next(iter(self.numbered(ft, "meVE.Apolytikion")), None)
            fa = self.one(ft, fk, "Ἀπολυτίκιον τῆς ἑορτῆς", B.LORD.get(af) or B.THEOTOKOS.get(af), "Menaion") if fk else None
            men = [x for x in [fa] + men if x]
        mvh = [x for x in (self.one(mv, k, "Ἀπολυτίκιον", c["mv_book"], c["mv_book"])
                           for k in self.numbered(mv, c["mv_pre"][0] + ".Apolytikion")) if x] if mv else []
        if not mvh and mv:
            mvh = [x for x in [self.one(mv, c["mv_pre"][0] + ".Apolytikion", "Ἀπολυτίκιον", c["mv_book"], c["mv_book"])] if x]
        res = self.one(f"oc.m{c['tone']}.d1", "ocVE.Apolytikion", "Ἀναστάσιμον Ἀπολυτίκιον",
                       f"Resurrection hymn, tone {c['tone']}", f"Octoechos · Tone {c['tone']}") if c["tone"] and c["sun"] else None
        th = self.one(f"oc.m{c['tone']}.d1", "ocVE.ApolTheotokionVM", "Θεοτοκίον", f"Tone {c['tone']}",
                      f"Octoechos · Tone {c['tone']}") if c["tone"] and c["sun"] else None
        if 71 <= d.mc <= 77:
            x = self.one(f"pe.d{d.mc:03d}" if L.has(f"pe.d{d.mc:03d}~peMA.Troparion.text") else "pe.d071",
                         "peMA.Troparion", "«Χριστὸς ἀνέστη»", "The Paschal troparion", "Pentecostarion")
            return [x], "Pascha and Bright Week: «Χριστὸς ἀνέστη».", "certain"
        if c["great"]:
            return (mvh or men)[:1], f"{c['feast']}: only the feast's hymn.", "certain"
        if c["sun"]:
            return ([res] + mvh + men + [th]), "Sunday: the Resurrection hymn of the tone, " + \
                ("the season's, " if mvh else "") + "the saint's, then the theotokion.", "likely"
        return mvh + men, "The saint's apolytikion" + (" (with the afterfeast's)" if af else "") + ".", "likely"

    # ---- Orthros (the morning of d)

    def orthros(self, d):
        T, L, B = self.T, self.L, self.B
        c = self.ctx(d)
        me, oc, mv = c["me"], c["oc"], c["mv"]
        ma_mv = c["mv_pre"][1]
        sun_oc = f"oc.m{c['tone']}.d1" if c["tone"] and c["sun"] and oc else None
        tone_src = f"Octoechos · Tone {c['tone']}" + (" · Sunday" if c["sun"] else "")
        F = {}

        picks, why, sure = self.apolytikia(d, c)
        F["or.apolytikia"] = B.fill(picks, why, sure)

        # Sessional hymns
        if sun_oc and not c["great"]:
            F["or.kathismata"] = B.fill(self.hymns(sun_oc, "ocMA.Kathisma", "Κάθισμα", f"Tone {c['tone']}", tone_src),
                                        "Sunday: the Resurrection sessional hymns of the tone.", "likely")
        else:
            ks = self.hymns(mv, f"{ma_mv}.Kathisma", "Κάθισμα", c["mv_book"], c["mv_book"]) or \
                self.hymns(me, "meMA.Kathisma", "Κάθισμα", c["name"], c["label"]) or \
                self.hymns(oc, "ocMA.Kathisma", "Κάθισμα", f"Tone {c['tone']}", tone_src)
            F["or.kathismata"] = B.fill(ks, "The sessional hymns of the day.", "possible")

        # Hypakoe, anabathmoi, prokeimenon, Gospel: Sundays (or a feast's own Gospel)
        if sun_oc and not c["great"]:
            F["or.hypakoe"] = B.fill(self.one(sun_oc, "ocMA.Hypakoe", "Ὑπακοή", f"Tone {c['tone']}", tone_src),
                                     f"Sunday, tone {c['tone']}.", "certain")
            F["or.anavathmoi"] = B.fill(self.hymns(sun_oc, "ocMA.Antiphon", "Ἀναβαθμοί", f"Tone {c['tone']}", tone_src),
                                        f"Sunday, tone {c['tone']}.", "likely")
        if c["sun"] and c["tone"] and not c["great"]:
            pk = self.psalm_verses(f"psMA.sunday.m{c['tone']}.prokeimenon", "Προκείμενον", f"Tone {c['tone']}",
                                   f"Octoechos · Tone {c['tone']}")
            F["or.prokeimenon"] = B.fill(pk, f"Sunday: the prokeimenon of tone {c['tone']}.", "certain")
        own = T.reading(f"le.go.me.{d.md}", "lemeMA.Gospel", "gospel", c["label"]) \
            if L.has(f"le.go.me.{d.md}~lemeMA.Gospel.text") else None
        if c["great"] and own:
            F["or.gospel"] = B.fill(own, f"{c['feast']}: the feast's Orthros Gospel.", "certain")
        elif c["sun"] and d.eothinon:
            eo = T.reading(f"le.go.eo.w{d.eothinon:02d}", "leeoMA.Gospel", "gospel", f"Eothinon {d.eothinon}")
            F["or.gospel"] = B.fill(eo, f"Sunday: the {d.eothinon}th of the eleven Resurrection Gospels.", "certain",
                                    [B.alt(own, "The saint's own Gospel (a vigil)")] if own else [])
        elif own:
            F["or.gospel"] = B.fill(own, "The saint of the day's Orthros Gospel (when Orthros has a Gospel).", "possible")

        # After Psalm 50
        if c["sun"] and not c["great"]:
            ap = self.one("ho.ho03", "hoMA.PostGospelApostles", "«Ταῖς τῶν Ἀποστόλων πρεσβείαις»", "After Psalm 50",
                          "Horologion")
            an = self.one("ho.ho03", "hoMA.SunPostGospel", "«Ἀναστὰς ὁ Ἰησοῦς»", "Sunday hymn after Psalm 50",
                          "Horologion")
            F["or.postgospel"] = B.fill([self.marker("glory"), ap, an], "Sunday.", "likely")
        else:
            g = self.one(me, "meMA.PostGospelGlory", "Δοξαστικόν", c["name"], c["label"])
            b = self.one(me, "meMA.PostGospelBoth", "Θεοτοκίον", c["name"], c["label"])
            i = self.one(me, "meMA.PostGospelIdiomelon", "Ἰδιόμελον", c["name"], c["label"])
            if g or i:
                F["or.postgospel"] = B.fill(([self.marker("glory"), g] if g else []) + ([self.marker("both"), b] if b else [])
                                            + ([i] if i else []), "The feast's or saint's own hymns.", "likely")

        # Kontakion and oikos
        ko = []
        if c["great"] or not c["sun"]:
            ko = [self.one(t, k, g, c["name"] if t == me else c["mv_book"], c["label"] if t == me else c["mv_book"])
                  for t, k, g in ((mv, f"{ma_mv}.Kontakion1", "Κοντάκιον"), (mv, f"{ma_mv}.Oikos1", "Οἶκος"))] if mv else []
            ko = [x for x in ko if x] or [x for x in (self.one(me, "meMA.Kontakion1", "Κοντάκιον", c["name"], c["label"]),
                                                       self.one(me, "meMA.Oikos1", "Οἶκος", c["name"], c["label"])) if x]
            why = "The feast's or saint's kontakion and oikos."
        if not ko and sun_oc:
            ko = [x for x in (self.one(sun_oc, "ocMA.Kontakion", "Κοντάκιον", f"Tone {c['tone']}", tone_src),
                              self.one(sun_oc, "ocMA.Oikos", "Οἶκος", f"Tone {c['tone']}", tone_src)) if x]
            why = "Sunday: the Resurrection kontakion and oikos of the tone."
        if ko:
            F["or.kontakion"] = B.fill(ko, why, "likely")

        # Exaposteilaria
        ex = []
        if c["sun"] and d.eothinon and not c["great"]:
            eo = f"eo.e{d.eothinon:02d}"
            ex = [self.one(eo, "eo.Exaposteilarion", "Ἐξαποστειλάριον", f"Eothinon {d.eothinon}", "Eothina")]
        ex += self.hymns(me, "meMA.Exaposteilarion", "Ἐξαποστειλάριον", c["name"], c["label"])[:1]
        if c["sun"] and d.eothinon and not c["great"]:
            ex.append(self.one(f"eo.e{d.eothinon:02d}", "eo.Theotokion", "Θεοτοκίον", f"Eothinon {d.eothinon}", "Eothina"))
        elif not ex:
            wd = ["Mon", "Tue", "WedFri", "Thu", "WedFri", "Sat"][d.weekday] if d.weekday < 6 else None
            if wd:
                ex = [self.one("ho.ho03", f"hoMA.Exap{wd}1", "Ἐξαποστειλάριον", "Of the weekday", "Horologion"),
                      self.one("ho.ho03", f"hoMA.Exap{wd}Th", "Θεοτοκίον", "Of the weekday", "Horologion")]
        F["or.exaposteilaria"] = B.fill([x for x in ex if x], "Sunday: the Eothinon's exaposteilarion, the saint's, "
                                        "the theotokion." if c["sun"] else "The saint's or the weekday's.", "likely")

        # Lauds
        if c["sun"] or c["great"]:
            if c["great"]:
                la = self.hymns(mv, f"{ma_mv}.Lauds", "Στιχηρὸν τῶν Αἴνων", c["mv_book"], c["mv_book"]) or \
                    self.hymns(me, "meMA.Lauds", "Στιχηρὸν τῶν Αἴνων", c["name"], c["label"])
                why = f"{c['feast']}: the feast's stichera."
            else:
                la = self.hymns(sun_oc, "ocMA.Lauds", "Στιχηρὸν ἀναστάσιμον", f"Tone {c['tone']}", tone_src) + \
                    self.hymns(me, "meMA.Lauds", "Στιχηρὸν τῶν Αἴνων", c["name"], c["label"])
                why = "Sunday: the Resurrection stichera of the tone (and the saint's, if any)."
            F["or.lauds"] = B.fill(la, why, "likely")
            if c["sun"] and d.eothinon and not c["great"]:
                g = self.one(f"eo.e{d.eothinon:02d}", "eo.Doxasticon", "Ἑωθινὸν Δοξαστικόν", f"Eothinon {d.eothinon}", "Eothina")
                b = self.one("ho.ho03", "hoMA.LaudsSunTheotokion", "«Ὑπερευλογημένη ὑπάρχεις»", "Sunday theotokion",
                             "Horologion")
                F["or.laudsglory"] = B.fill([self.marker("glory"), g, self.marker("both"), b],
                                            "Sunday: the Eothinon doxastikon and «Ὑπερευλογημένη».", "certain")
            else:
                g = self.one(me, "meMA.LaudsGlory", "Δοξαστικόν", c["name"], c["label"])
                b = self.one(me, "meMA.LaudsBoth", "Θεοτοκίον", c["name"], c["label"]) or \
                    self.one(me, "meMA.LaudsTheotokion", "Θεοτοκίον", c["name"], c["label"])
                F["or.laudsglory"] = B.fill(([self.marker("glory"), g] if g else []) + ([self.marker("both"), b] if b else []),
                                            "The feast's doxastikon.", "likely")

        # Troparion after the Great Doxology
        if c["sun"] and c["tone"] and not c["great"]:
            k = "hoMA.SunTroparion1" if c["tone"] % 2 else "hoMA.SunTroparion2"
            F["or.troparion"] = B.fill(self.one("ho.ho03", k, "«Σήμερον σωτηρία»" if c["tone"] % 2 else "«Ἀναστὰς ἐκ τοῦ μνήματος»",
                                                "After the Doxology", "Horologion"),
                                       f"Tone {c['tone']} is {'odd' if c['tone'] % 2 else 'even'}.", "certain")
        elif c["great"]:
            F["or.troparion"] = B.fill(picks[:1], f"{c['feast']}: the feast's apolytikion.", "likely")
        return {k: v for k, v in F.items() if v}
