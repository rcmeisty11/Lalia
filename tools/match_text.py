#!/usr/bin/env python3
"""Find a recording's transcript (transcribe.py) in its service's text, and write tags.json from it.

  tools/.venv/bin/python tools/match_text.py <work dir>

The transcript page runs this each time you correct a line. How it works: every word Whisper heard
and every word of the service text is reduced to how it sounds in modern Greek (η ι υ ει οι → i,
ω → o, αι → e…), so Whisper's spelling «Δεηθόμεν» matches the text's «δεηθῶμεν». Then one pass
finds the best in-order pairing of heard words with text words: runs of words that agree count,
jumps cost a little, so a stray look-alike word far away doesn't get picked. Parts of the text that
weren't sung, and things sung that aren't in the text (sermon, hymns of the day), are skipped.

Text sentences found get word times from Whisper (words between found ones are spread evenly), and
become the same tags the review page and Approve & Export use.

Your own tags (transcript.json "anchors": a text word you clicked as it was sung, at that moment)
are fixed points: the pairing must pass through them, and the words after them are filled in from
the transcript where it has them, else spread to the next known word or the next pause in the audio.
Links you undid ("unlinked": this heard line is not that sentence) are never made again.
Sentence ends you set ("ends": the last word of a sentence ends at t) replace the estimate.
Parts you started by hand ("parts": this part of the service begins at t) run until the next part
begins (yours, or the next sentence found that belongs to another part); stretches in them that
no sentence covers are labeled as that part, so they export as that part's training windows.
"""
import functools
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import soundfile as sf
from numba import njit
from rapidfuzz.distance import Levenshtein
from rapidfuzz.process import cdist

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402

WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"
MIN_SIM = 0.5       # words less alike than this never pair
GAP_OPEN = 0.8      # cost of a jump (skipping heard words, or text words)
SKIP_TEXT = 0.002   # tiny cost per text word skipped, so of two copies of repeated text the nearer wins
MIN_GAP = 6.0       # seconds without a found sentence that become a stretch "outside the text"
LAST_PAIRS = []      # (heard word, text word) pairs of the last match, as sounds: for learn.py
ANCHOR = 100.0      # the pairing's reward for passing through one of your tags: it always does, if it can
SNAP_BEFORE = 0.7   # a click is moved to a pause's end (a word's start) up to this much earlier…
SNAP_AFTER = 0.25   # …or this much later

_SUBS = [("ου", "u"), ("αυ", "αβ"), ("ευ", "εβ"), ("ηυ", "ιβ"), ("ει", "ι"), ("οι", "ι"), ("υι", "ι"),
         ("αι", "ε"), ("η", "ι"), ("υ", "ι"), ("ω", "ο"), ("γγ", "γκ")]


@functools.lru_cache(maxsize=200000)
def sound(word):
    """How a Greek word sounds in modern pronunciation, as plain letters: «δεηθῶμεν» → «διθομεν»…"""
    w = unicodedata.normalize("NFD", word.lower())
    w = "".join(c for c in w if not unicodedata.combining(c)).replace("ς", "σ")
    w = re.sub(r"[^α-ωa-z]", "", w)
    for a, b in _SUBS:
        w = w.replace(a, b)
    w = re.sub(r"(.)\1", r"\1", w)       # double consonants sound single
    return w


def words_of(text):
    return [w for w in text.split() if sound(w)]


@njit(cache=True)
def _pair(ti, xj, sim, weight, anchor, rects, gap_open, min_sim, skip_text, anchor_gain):
    """In-order pairing of heard words (ti) with text words (xj); sim[form_i, form_j]. Three states:
    pair, skip a heard word, skip a text word; jumps cost gap_open once, then nothing.
    anchor[i] >= 0: heard word i is your tag of text word anchor[i]; it pairs only with that word,
    for a large reward. rects: [i0, i1, j0, j1] blocks heard words i0..i1 from text words j0..j1."""
    n, m = len(ti), len(xj)
    NEG = -1e9
    M = np.full(m + 1, NEG); X = np.full(m + 1, NEG); Y = np.full(m + 1, NEG)
    pM = np.full(m + 1, NEG); pX = np.full(m + 1, NEG); pY = np.full(m + 1, NEG)
    back = np.zeros((n + 1, m + 1), np.uint8)      # 2 bits per state: where each came from
    pY[0] = 0.0
    for j in range(1, m + 1):                       # skipping text before anything is heard: free
        pY[j] = 0.0
        back[0, j] = 2 << 4
    for i in range(1, n + 1):
        M[0] = NEG; Y[0] = NEG
        X[0] = 0.0                                  # heard words before the text starts: free
        back[i, 0] = 1 << 2
        a = anchor[i - 1]
        for j in range(1, m + 1):
            b = 0
            gain = NEG
            if a >= 0:
                if a == j - 1:
                    gain = anchor_gain
            else:
                s = sim[ti[i - 1], xj[j - 1]]
                if s >= min_sim:
                    ok = True
                    for r in range(rects.shape[0]):
                        if rects[r, 0] <= i - 1 <= rects[r, 1] and rects[r, 2] <= j - 1 <= rects[r, 3]:
                            ok = False
                            break
                    if ok:
                        gain = ((s - min_sim) * 2.0 + 0.2) * weight[xj[j - 1]]
            if gain > NEG:
                best, k = pM[j - 1], 0
                if pX[j - 1] > best:
                    best, k = pX[j - 1], 1
                if pY[j - 1] > best:
                    best, k = pY[j - 1], 2
                M[j] = best + gain
                b |= k
            else:
                M[j] = NEG
            # skip heard word i
            best, k = pM[j] - gap_open, 0
            if pX[j] > best:
                best, k = pX[j], 1
            if pY[j] - gap_open > best:
                best, k = pY[j] - gap_open, 2
            X[j] = best
            b |= k << 2
            # skip text word j
            best, k = M[j - 1] - gap_open, 0
            if X[j - 1] - gap_open > best:
                best, k = X[j - 1] - gap_open, 1
            if Y[j - 1] > best:
                best, k = Y[j - 1], 2
            Y[j] = best - skip_text
            b |= k << 4
            back[i, j] = b
        for j in range(m + 1):
            pM[j] = M[j]; pX[j] = X[j]; pY[j] = Y[j]
    st = 0
    best = M[m]
    if X[m] > best:
        best, st = X[m], 1
    if Y[m] > best:
        best, st = Y[m], 2
    pairs = []
    i, j = n, m
    while i > 0 or j > 0:
        b = back[i, j]
        if st == 0:
            if i == 0 or j == 0:
                break
            pairs.append((i - 1, j - 1))
            st = b & 3
            i -= 1; j -= 1
        elif st == 1:
            if i == 0:
                st = 2
                continue
            st = (b >> 2) & 3
            i -= 1
        else:
            if j == 0:
                st = 1
                continue
            st = (b >> 4) & 3
            j -= 1
    pairs.reverse()
    return pairs


# --- Pauses in the audio -----------------------------------------------------------------------
_pause_cache = {}


class Pauses:
    """Where the audio goes quiet (100 frames a second), to snap clicks and sentence ends to."""

    def __init__(self, wd):
        wd = Path(wd)
        f = wd / "energy.npy"
        if f.exists():
            db = np.load(f)
        else:
            a, sr = sf.read(wd / "audio.wav", dtype="float32")
            if a.ndim > 1:
                a = a.mean(axis=1)
            hop = sr // 100
            n = len(a) // hop
            db = (10 * np.log10(np.mean(a[:n * hop].reshape(n, hop) ** 2, axis=1) + 1e-10)).astype(np.float32)
            np.save(f, db)
        # Quiet = well below the loud level of the surrounding ~15 s (chant rarely goes fully silent).
        B = 500
        nb = (len(db) + B - 1) // B
        loud = np.array([np.percentile(db[max(0, (k - 1) * B):(k + 2) * B], 90) for k in range(nb)])
        thr = np.repeat(loud - 15.0, B)[:len(db)]
        quiet = db < thr
        edges = np.diff(np.concatenate([[0], quiet.astype(np.int8), [0]]))
        starts, ends = np.where(edges == 1)[0], np.where(edges == -1)[0]
        keep = ends - starts >= 15                 # at least 0.15 s
        self.starts = starts[keep] / 100.0         # a pause starts = a word ended
        self.ends = ends[keep] / 100.0             # a pause ends = a word starts

    @staticmethod
    def _near(arr, t, lo, hi):
        c = arr[(arr >= lo) & (arr <= hi)]
        return float(c[np.argmin(np.abs(c - t))]) if len(c) else None

    def onset(self, t):
        """A click at t (a little after the word began): the word's start, if a pause ends near."""
        x = self._near(self.ends, t, t - SNAP_BEFORE, t + SNAP_AFTER)
        return round(x, 2) if x is not None else round(t, 2)

    def word_end(self, t, text):
        """You clicked a sentence's last word at t: where it ends. The next pause starting 0.3–3 s
        later, or else a typical length for a chanted word of that many letters."""
        c = self.starts[(self.starts >= t + 0.3) & (self.starts <= t + 3.0)]
        if len(c):
            return round(float(c[0]), 2)
        return round(t + min(2.5, max(0.6, 0.12 * len(text))), 2)

    def offset(self, t, lo, hi):
        """The end of a sentence estimated at t: the start of the nearest pause between lo and hi."""
        x = self._near(self.starts, t, lo, hi)
        return round(x, 2) if x is not None else round(min(max(t, lo), hi), 2)


def pauses(wd):
    wd = Path(wd)
    if wd not in _pause_cache:
        _pause_cache[wd] = Pauses(wd)
    return _pause_cache[wd]


# --- Matching ----------------------------------------------------------------------------------
def heard_words(transcript, anchors=True):
    """Every heard word, in time order, with its transcript line, plus your tags as heard words.
    Lines whose text was corrected get their word times spread over the line, by length."""
    out = []
    for ln in sorted(transcript["lines"], key=lambda l: l["start"]):
        toks = words_of(ln["text"])
        if not toks:
            continue
        old = ln.get("words") or []
        if [w["text"] for w in old] == toks or (ln["text"] == ln.get("heard") and len(old) == len(toks)):
            times = [(w["start"], w["end"]) for w in old]
        else:
            total = sum(len(t) + 1 for t in toks)
            t, times = ln["start"], []
            for tok in toks:
                d = (ln["end"] - ln["start"]) * (len(tok) + 1) / total
                times.append((t, t + d)); t += d
        for tok, (a, b) in zip(toks, times):
            out.append({"text": tok, "start": a, "end": b, "line": ln["id"]})
    for a in (transcript.get("anchors", []) if anchors else []):
        out.append({"text": a.get("text", ""), "start": a["t"], "end": a["t"], "line": None,
                    "anchor": (a["key"], a["w"])})
    out.sort(key=lambda h: (h["start"], "anchor" not in h))
    return out


def variants_of(service):
    """{section key: (slot, variant)} for the service's parts with more than one form (Antiphons or
    Typika; the Communion Hymn of each weekday)."""
    lit = json.loads((LA.DATA / "liturgy.json").read_text())
    svc = next(s for s in lit["services"] if s["id"] == service)
    return {f"{service}.{x['id']}": (x["alt"], x["variant"]) for x in svc["sections"] if x.get("alt")}


def tagged_keys(transcript):
    return {a["key"] for a in transcript.get("anchors", [])}


USE_DAY = True        # add the recording's date's own texts (daytext.py); eval can turn it off


def all_titles():
    import daytext
    return {**LA.section_titles(), **daytext.titles()}


def match(transcript, service, pz=None, day=None):
    """Pair the transcript with the service text. A part with more than one form is matched twice:
    first with every form, then with only the form that was sung, so words the forms share
    («…Θεοτόκου καὶ ἀειπαρθένου Μαρίας») can't wander into a form that wasn't. A form you tagged a
    word of counts as sung, and stays in. Returns (every text line, timed lines, per-transcript-line
    results, forms chosen)."""
    if day and USE_DAY:
        import daytext
        every, day_alts = daytext.service_lines(service, day)
    else:
        every, day_alts = LA.service_lines(service), {}
    alts = {**variants_of(service), **day_alts}
    lines, timed, results = _match(transcript, every, pz)
    if day_alts is not None and any(ln.key.startswith("day.") for ln in every):
        # The day's candidate texts (several Gospels, hymns…): keep only those really heard — at least
        # 40% of their sentences found — or that you tagged, and match again without the others, so a
        # stray sentence of an unused reading can't take words from the fixed text around it.
        mine_day = {a["key"] for a in transcript.get("anchors", []) if a["key"].startswith("day.")}
        n, got = {}, {}
        for ln in timed:
            if ln["key"].startswith("day."):
                n[ln["key"]] = n.get(ln["key"], 0) + 1
                got[ln["key"]] = got.get(ln["key"], 0) + (ln["start"] is not None)
        heard_day = {k for k in n if got[k] >= max(1, 0.4 * n[k])} | mine_day
        heard_day |= {k for k in n if k.startswith("day.lit.antiphons")}   # refrains: matched by refrains()
        if set(n) - heard_day:
            every = [ln for ln in every if not ln.key.startswith("day.") or ln.key in heard_day]
            alts = {k: v for k, v in alts.items() if not k.startswith("day.") or k in heard_day}
            lines, timed, results = _match(transcript, every, pz)
    # Which form was sung is decided only by sentences that form doesn't share with another: the daily
    # Antiphons' psalm verses are also in the Typika, and must not count for either.
    by_slot = {}
    for ln in every:
        if ln.key in alts:
            by_slot.setdefault(alts[ln.key][0], {}).setdefault(
                " ".join(sound(t) for _, t in ln.words), set()).add(alts[ln.key][1])
    shared = set()
    for forms in by_slot.values():            # the same verse in two forms, even spelled a little differently
        txts = list(forms)
        for a in txts:
            if len(forms[a]) > 1 or any(forms[b] - forms[a] and Levenshtein.normalized_similarity(a, b) >= 0.9
                                        for b in txts if b != a):
                shared.add(a)
    found = {}
    for ln in timed:
        if ln["key"] in alts and " ".join(sound(w["text"]) for w in ln["words"]) not in shared:
            found.setdefault(alts[ln["key"]], 0)
            found[alts[ln["key"]]] += sum(w["score"] for w in ln["words"] if w["score"] > 0.2)
            found[alts[ln["key"]]] += 1000 * sum(1 for w in ln["words"] if w.get("manual"))
    chosen = {}
    for (slot, variant), n in found.items():
        if n > chosen.get(slot, (None, 0))[1]:
            chosen[slot] = (variant, n)
    chosen = {slot: v for slot, (v, n) in chosen.items() if n >= 5}
    if chosen:
        mine = tagged_keys(transcript) | {m["key"] for m in transcript.get("parts", [])}
        keep = [ln for ln in every if ln.key not in alts or ln.key in mine
                or chosen.get(alts[ln.key][0], alts[ln.key][1]) == alts[ln.key][1]]
        lines, timed, results = _match(transcript, keep, pz)
    refrains(transcript, every, timed, results, chosen, alts)
    return every, timed, results, chosen


# The antiphons' refrains. Many Greek parishes sing the Typika's psalm verses with these refrains, so
# when another form was chosen they're still matched, once each time they're sung.
REFRAIN_STARTS = ("Ταῖς πρεσβείαις τῆς Θεοτόκου", "Σῶσον ἡμᾶς, Υἱὲ Θεοῦ")


def refrains(transcript, every, timed, results, chosen, alts):
    if not chosen.get("antiphons"):
        return
    present = {(t["key"], t["words"][0]["w"]) for t in timed if t["start"] is not None}
    cands = [ln for ln in every if ((ln.key in alts and alts[ln.key][0] == "antiphons") or ln.key.startswith("day.lit.antiphons"))
             and " ".join(w for _, w in ln.words).startswith(REFRAIN_STARTS)
             and (ln.key, ln.words[0][0]) not in present]
    if not cands:
        return
    outside = [(o["t0"], o["t1"]) for o in transcript.get("outside", [])]
    titles = all_titles()
    occ = {}
    free = [l for l in transcript["lines"] if l["id"] not in results and not any(a <= l["start"] < b for a, b in outside)]
    refs = [(ln, [sound(w) for _, w in ln.words if sound(w)]) for ln in cands]
    vocab = {r for _, ref in refs for r in ref}
    toks = {l["id"]: [sound(w) for w in l["text"].split() if sound(w)] for l in free}
    sim = functools.lru_cache(maxsize=None)(lambda r, h: Levenshtein.normalized_similarity(r, h) >= 0.75)
    used = set()
    for i, line in enumerate(free):
        if line["id"] in used or not any(h in vocab for h in toks[line["id"]]):
            continue                    # shares no word with any refrain: not one
        best = None
        # the refrain on one heard line, or split over two or three that follow closely
        for n in (1, 2, 3):
            group = free[i:i + n]
            if len(group) < n or any(group[j + 1]["start"] - group[j]["end"] > 2.0 for j in range(n - 1)):
                break
            heard = [h for g in group for h in toks[g["id"]]]
            for ln, ref in refs:
                if not heard or len(heard) > len(ref) + 3:
                    continue
                hit = sum(1 for r in ref if any(sim(r, h) for h in heard))
                extra = sum(1 for h in heard if not any(sim(r, h) for r in ref))
                sc = hit / len(ref) - 0.5 * extra / len(heard)      # words heard that this wording lacks count against it
                if sc >= 0.55 and (best is None or sc > best[0]):
                    best = (sc, ln, group)
        if not best:
            continue
        sc, ln, group = best
        used |= {g["id"] for g in group}
        k = (ln.key, ln.words[0][0])
        n = occ.get(k, 0)
        occ[k] = n + 1
        a, b = group[0]["start"], max(group[-1]["end"], group[0]["start"] + 0.5)
        step = (b - a) / len(ln.words)
        words = [{"w": wi, "text": tx, "start": round(a + i * step, 2), "end": round(a + (i + 1) * step, 2),
                  "score": round(sc, 3), "est": i > 0} for i, (wi, tx) in enumerate(ln.words)]
        timed.append({"key": ln.key, "block": ln.block, "role": ln.role, "label": ln.label,
                      "text": " ".join(t for _, t in ln.words), "words": words, "manual": False, "occ": n,
                      "fixed": None, "start": round(a, 2), "end": round(b, 2), "score": round(sc, 3), "refrain": True})
        for g in group:
            results[g["id"]] = {"key": ln.key, "title": titles.get(ln.key, {}).get("en", ln.key),
                                "sentences": [k], "text": " ".join(t for _, t in ln.words), "score": round(sc, 3)}


def _match(transcript, lines, pz=None):
    """Your tags are final: a sentence you tagged any word of is placed exactly where you tagged it,
    in any order, as often as it was sung (each repeat is an "occ"). Only the rest of the text is
    paired with the transcript in order, leaving out what was heard inside your tagged stretches."""
    sent_of = {(ln.key, wi): li for li, ln in enumerate(lines) for wi, _ in ln.words}
    yours = {}                                     # (sentence, occurrence) → {word: time}
    for a in transcript.get("anchors", []):
        li = sent_of.get((a["key"], a["w"]))
        if li is not None:
            yours.setdefault((li, a.get("occ", 0)), {})[a["w"]] = a["t"]
    fixed = {}                                     # (sentence, occurrence) → where you closed it
    for e in transcript.get("ends", []):
        li = sent_of.get((e["key"], e["w"]))
        if li is not None and lines[li].words[-1][0] == e["w"]:
            fixed[(li, e.get("occ", 0))] = e["t"]
    mine = {li for li, _ in yours}
    spans = []
    for k, ws in yours.items():
        t0 = min(ws.values())
        t1 = fixed.get(k, max(ws.values()) + 1.0)
        spans.append((t0 - 0.2, max(t1, t0 + 0.5) + 0.2))
    spans.sort()

    def in_yours(t):
        return any(a <= t < b for a, b in spans)

    xs = [(li, p, wi, text) for li, ln in enumerate(lines) if li not in mine
          for p, (wi, text) in enumerate(ln.words) if sound(text)]
    where = {(lines[li].key, wi): j for j, (li, p, wi, text) in enumerate(xs)}
    # Stretches marked as outside the service (e.g. Orthros before the Liturgy, whose litanies share
    # the Liturgy's words): nothing heard there is paired with the text. Your own tags there still count.
    outside = [(o["t0"], o["t1"]) for o in transcript.get("outside", [])]
    hs = [dict(h, mine=in_yours(h["start"])) for h in heard_words(transcript, anchors=False)
          if not any(a <= h["start"] < b for a, b in outside)]
    tforms, xforms = {}, {}
    ti = np.array([tforms.setdefault(sound(h["text"]) or "-", len(tforms)) for h in hs], np.int32)
    xj = np.array([xforms.setdefault(sound(x[3]), len(xforms)) for x in xs], np.int32)
    anchor = np.full(len(hs), -1, np.int32)
    # Links you undid: these heard lines may not pair with those text words.
    rects = []
    pos = {}
    for i, h in enumerate(hs):
        a, b = pos.get(h["line"], (i, i))
        pos[h["line"]] = (min(a, i), max(b, i))
    for u in transcript.get("unlinked", []):
        js = [j for (key, wi), j in where.items() if key == u["key"] and u["w0"] <= wi <= u["w1"]]
        if not js:
            continue
        for lid in u.get("lines", []):
            if lid in pos:
                rects.append((pos[lid][0], pos[lid][1], min(js), max(js)))
    rects = np.array(rects, np.int32).reshape(-1, 4)
    sim = cdist(list(tforms), list(xforms), scorer=Levenshtein.normalized_similarity, dtype=np.float32,
                workers=-1) if len(ti) and len(xj) else np.zeros((1, 1), np.float32)
    # Whisper's usual spellings of the service's words, learned from your tagged recordings
    # (learn.py), count as that word.
    from learn import spellings
    xi = {f: k for k, f in enumerate(xforms)}
    for f, k in tforms.items():
        for x, n in spellings().get(f, {}).items():
            if n >= 2 and x in xi:
                sim[k, xi[x]] = max(sim[k, xi[x]], 0.9)
    # Short words (καί, τοῦ, ὁ) agree by chance; they count for less.
    weight = np.array([0.25 if len(f) <= 2 else 0.5 if len(f) <= 3 else 1.0 for f in xforms], np.float64)
    # The priest's prayers often said silently ("quiet" lines) are paired only in a second pass: read aloud,
    # they're said while the choir sings or the deacon leads a litany, so their place among the other
    # text varies from priest to priest. First everything else is paired in order; then the quiet
    # prayers, which keep their order among themselves, are paired with the heard words left over.
    quiet = np.array([bool(getattr(lines[x[0]], "quiet", False)) for x in xs], bool)

    def run_pass(I, J):
        if not len(I) or not len(J):
            return []
        rs = []
        for i0, i1, j0, j1 in rects:
            a, b = np.searchsorted(I, i0), np.searchsorted(I, i1, side="right") - 1
            c, d = np.searchsorted(J, j0), np.searchsorted(J, j1, side="right") - 1
            if a <= b and c <= d:
                rs.append((a, b, c, d))
        rs = np.array(rs, np.int32).reshape(-1, 4)
        got_ = _pair(ti[I], xj[J], sim, weight, anchor[I], rs, GAP_OPEN, MIN_SIM, SKIP_TEXT, ANCHOR)
        return [(int(I[a]), int(J[b])) for a, b in got_]

    pairs = []
    if len(ti) and len(xj):
        # Words heard inside your tagged stretches aren't paired with other text…
        free = np.array([i for i, h in enumerate(hs) if not h["mine"]], np.int64)
        pairs = run_pass(free, np.flatnonzero(~quiet))
        if quiet.any():
            # …except a quiet prayer's: the priest may read it over the choir's hymn you tagged.
            used_i, used_j = {i for i, _ in pairs}, {j for _, j in pairs}
            rest_i = np.array([i for i in range(len(hs)) if i not in used_i], np.int64)
            rest_j = np.array([j for j in np.flatnonzero(quiet) if j not in used_j], np.int64)
            pairs = sorted(pairs + run_pass(rest_i, rest_j))

    global LAST_PAIRS
    LAST_PAIRS = [(sound(hs[i]["text"]), sound(xs[j][3])) for i, j in pairs]
    got = {}                                       # (text line, word pos) → (heard word, similarity)
    for i, j in pairs:
        li, p, _, _ = xs[j]
        got[(li, p)] = (hs[i], float(sim[ti[i], xj[j]]))

    timed, per_line = [], {}
    by_li = {}
    for (li, occ), ws in yours.items():
        by_li.setdefault(li, []).append((occ, ws))
    for li, ln in enumerate(lines):
        base = {"key": ln.key, "block": ln.block, "role": ln.role, "label": ln.label,
                "text": " ".join(t for _, t in ln.words)}
        if li in mine:
            for occ, ws in sorted(by_li[li]):
                words = [{"w": wi, "text": text, "start": ws.get(wi), "end": ws.get(wi),
                          "score": 1.0 if wi in ws else 0.0, **({"manual": True} if wi in ws else {})}
                         for wi, text in ln.words]
                timed.append(dict(base, words=words, manual=True, occ=occ, fixed=fixed.get((li, occ))))
            continue
        words = []
        for p, (wi, text) in enumerate(ln.words):
            g = got.get((li, p))
            words.append({"w": wi, "text": text, "start": round(g[0]["start"], 2) if g else None,
                          "end": round(g[0]["end"], 2) if g else None, "score": round(g[1], 3) if g else 0.0})
            if g:
                per_line.setdefault(g[0]["line"], []).append((li, g[1]))
        found = [k for k, w in enumerate(words) if w["start"] is not None]
        # A sentence counts as heard if enough of it was found; one look-alike word isn't enough.
        enough = (found and (len(found) >= 3 or (len(found) >= 2 or len(words) <= 2) and len(found) >= 0.3 * len(words)))
        if enough and getattr(ln, "quiet", False):      # a quiet prayer needs more: no stray sermon words
            ts = [words[k]["start"] for k in found]
            enough = (len(found) >= 4 and len(found) >= 0.4 * len(words)
                      and max(ts) - min(ts) <= max(8.0, 0.8 * len(words)))   # heard as one stretch
        if not enough:
            for w in words:
                w.update(start=None, end=None, score=0.0)
        timed.append(dict(base, words=words, manual=False, occ=0, fixed=fixed.get((li, 0))))
    fill_times(timed, pz)

    titles = all_titles()
    index = {(t["key"], t["words"][0]["w"]): k for k, t in enumerate(timed) if t["occ"] == 0}
    results = {}
    for lid, hits in per_line.items():
        hits = [(li, s) for li, s in hits if timed[index[(lines[li].key, lines[li].words[0][0])]]["start"] is not None]
        if not hits:
            continue
        lis = sorted({li for li, _ in hits})
        results[lid] = {"key": lines[lis[0]].key, "title": titles.get(lines[lis[0]].key, {}).get("en", lines[lis[0]].key),
                        "sentences": [(lines[li].key, lines[li].words[0][0]) for li in lis],
                        "text": " ".join(" ".join(w for _, w in lines[li].words) for li in lis),
                        "score": round(float(np.mean([s for _, s in hits])), 3)}
    return lines, timed, results


def fill_times(timed, pz=None):
    """Times for the words of each heard sentence that weren't found or tagged: between two known
    words, spread by length; after the last known word, to where you closed the sentence, or else
    up to the next known word in time (or an estimate from the sentence's pace), ending at a pause
    in the audio when one is near."""
    import bisect
    known = sorted(w["start"] for ln in timed for w in ln["words"] if w["start"] is not None)
    for ln in timed:
        words = ln["words"]
        found = [i for i, w in enumerate(words) if w["start"] is not None]
        if not found:
            ln.update(start=None, end=None, score=0.0, fixed_end=False)
            continue
        for a, b in zip(found, found[1:]):         # between two known words
            t0, t1 = words[a]["start"], words[b]["start"]
            if t1 < t0:
                t1 = t0
            chars = [len(words[i]["text"]) + 1 for i in range(a, b)]
            tot, t = sum(chars), t0
            for i, c in zip(range(a, b), chars):
                d = (t1 - t0) * c / tot
                if i > a:
                    words[i].update(start=round(t, 2), score=0.2, est=True)
                words[i]["end"] = round(t + d, 2)
                t += d
        last = found[-1]
        fix = ln.get("fixed")
        if fix is not None and fix <= words[last]["start"]:
            fix = None
        rest = words[last:]
        chars = [len(w["text"]) + 1 for w in rest]
        sure = [i for i in found if not words[i].get("est")]
        if len(sure) >= 2 and words[sure[-1]]["start"] - words[sure[0]]["start"] >= 1.0:
            span = sum(len(words[i]["text"]) + 1 for i in range(sure[0], sure[-1]))
            pace = (words[sure[-1]]["start"] - words[sure[0]]["start"]) / max(span, 1)
        else:
            pace = 0.3 if ln["manual"] else 0.1      # seconds per letter: chant is slow
        pace = min(max(pace, 0.05), 1.0)
        t0 = words[last]["start"]
        own = {w["start"] for w in words if w["start"] is not None}
        k = bisect.bisect_right(known, t0 + 0.05)
        while k < len(known) and known[k] in own:
            k += 1
        cap = known[k] - 0.05 if k < len(known) else t0 + 60
        need = fix is not None or len(rest) > 1 or ln["manual"] or words[last]["end"] is None or words[last]["end"] <= t0
        if need:
            if fix is not None:
                end = fix
            else:
                est = min(t0 + pace * sum(chars), max(cap, t0 + 0.3))
                end = pz.offset(est, max(t0 + 0.3, est - 1.5), min(max(cap, t0 + 0.3), est + 1.5)) if pz else est
                end = max(end, t0 + 0.2)
            tot, t = sum(chars), t0
            for i, c in enumerate(chars):
                d = (end - t0) * c / tot
                w = rest[i]
                if i > 0:
                    w.update(start=round(t, 2), score=0.2, est=True)
                w["end"] = round(t + d, 2)
                t += d
        tw = [w for w in words if w["start"] is not None]
        ln["start"], ln["end"] = tw[0]["start"], tw[-1]["end"]
        ln["fixed_end"] = fix is not None
        sc = float(np.mean([w["score"] for w in tw]))
        if ln["manual"] and words[0].get("manual"):
            sc = max(sc, 0.6)       # you tagged where it starts: good enough to train on
        ln["score"] = round(sc, 3)


def gaps_from(timed, duration, min_gap=MIN_GAP):
    spans = sorted((ln["start"], ln["end"]) for ln in timed if ln["start"] is not None)
    gaps, t = [], 0.0
    for a, b in spans:
        if a - t >= min_gap:
            gaps.append((round(t, 2), round(a, 2)))
        t = max(t, b)
    if duration - t >= min_gap:
        gaps.append((round(t, 2), round(duration, 2)))
    return gaps


def part_spans(parts, timed, duration):
    """Your part marks → (start, end, key): each runs until the next mark, or the next found
    sentence of another part, or the end of the recording."""
    marks = sorted(parts, key=lambda m: m["t"])
    found = sorted((ln["start"], ln["key"]) for ln in timed if ln["start"] is not None)
    out = []
    for i, m in enumerate(marks):
        end = marks[i + 1]["t"] if i + 1 < len(marks) else duration
        nxt = next((t for t, k in found if t > m["t"] + 1.0 and k != m["key"]), None)
        if nxt is not None:
            end = min(end, nxt)
        if end > m["t"]:
            out.append((round(m["t"], 2), round(end, 2), m["key"]))
    return out


def label_parts(segs, spans, titles):
    """Cut the stretches outside the text at your part marks; the pieces inside a mark are that part."""
    out = []
    for s in segs:
        if s["kind"] != "gap":
            out.append(s)
            continue
        cuts = sorted({s["start"], s["end"], *[t for a, b, _ in spans for t in (a, b) if s["start"] < t < s["end"]]})
        for a, b in zip(cuts, cuts[1:]):
            if b - a < 0.3:
                continue
            g = dict(s, start=a, end=b)
            span = next((sp for sp in spans if sp[0] <= a + 0.01 and b <= sp[1] + 0.01), None)
            if span and not (g.get("label") and not g.get("part")):
                g.update(part=span[2], label=titles.get(span[2], {}).get("en", span[2]))
            out.append(g)
    return out


def write_tags(wd, timed, old, spans=()):
    """tags.json from the matched text. Names you gave stretches outside the text are kept where the
    stretch is still (mostly) there."""
    from tag_service import segments_from
    segs = segments_from(timed, gaps_from(timed, old["duration"]))
    titles = all_titles()
    named = [s for s in old.get("segments", []) if s["kind"] == "gap" and (s.get("label") or s.get("text"))]
    for s in segs:
        if s["kind"] == "section":
            s["title"] = titles.get(s["key"], {}).get("en", s["key"])
            continue
        for o in named:
            overlap = min(s["end"], o["end"]) - max(s["start"], o["start"])
            if overlap > 0.5 * (s["end"] - s["start"]):
                for k in ("label", "part", "tone", "note", "text"):
                    if o.get(k):
                        s[k] = o[k]
                break
    if spans:
        segs = label_parts(segs, spans, titles)
    tags = dict(old, segments=segs, matched=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                method="transcript")
    tags.pop("warning", None)
    if tags.get("status") == "auto":
        tags["status"] = "reviewing"
    (wd / "tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
    return tags


def flags(text, lines, results, spans):
    """Places where the matching may have lost track, for you to check, in time order:
      hole   a part goes on in the text, but a long stretch between its found sentences (or after
             where you started it) has none: "Listen again" re-transcribes it, expecting that text
      stray  a heard line inside a part that matches nothing (Whisper's garble, or a wrong line)
      weak   a sentence matched with low confidence
      pace   a sentence far longer or shorter than its neighbours (a sign it's stretched over the
             wrong audio)"""
    out = []
    by_key = {}
    for x in text:
        by_key.setdefault(x["key"], []).append(x)
    mark = {k: (a, b) for a, b, k in spans}
    for key, xs in by_key.items():
        if xs[0].get("sung") is False:
            continue
        tagged = [k for k, x in enumerate(xs) if x["start"] is not None]
        bounds = []
        for a, b in zip(tagged, tagged[1:]):
            if b - a > 1:
                bounds.append((xs[a]["end"], xs[b]["start"], xs[a + 1:b]))
        if key in mark:
            m0, m1 = mark[key]
            if tagged and tagged[0] > 0 and xs[tagged[0]]["start"] - m0 >= 15:
                bounds.append((m0, xs[tagged[0]]["start"], xs[:tagged[0]]))
            last = tagged[-1] if tagged else -1
            t_last = xs[last]["end"] if tagged else m0
            if last < len(xs) - 1 and m1 - t_last >= 15:
                bounds.append((t_last, m1, xs[last + 1:]))
        for t0, t1, missing in bounds:
            if t1 - t0 >= 15 and missing:
                out.append({"kind": "hole", "t0": round(t0, 2), "t1": round(t1, 2), "key": key,
                            "title": xs[0]["title"], "sentences": [x["i"] for x in missing],
                            "msg": f"{len(missing)} sentence{'s' if len(missing) > 1 else ''} of {xs[0]['title']} not found "
                                   f"in these {int(t1 - t0)} s"})
        # pace: seconds per letter against the part's median
        paces = [((x["end"] - x["start"]) / max(1, sum(len(w["text"]) for w in x["words"])), x) for x in xs
                 if x["start"] is not None and x["end"] is not None]
        if len(paces) >= 4:
            med = float(np.median([p for p, _ in paces]))
            for p, x in paces:
                d, nw = x["end"] - x["start"], len(x["words"])
                if med > 0 and ((p > 4 * med and d > 12) or (p < med / 4 and nw >= 6)):
                    out.append({"kind": "pace", "t0": x["start"], "t1": x["end"], "key": key, "title": x["title"],
                                "sentences": [x["i"]],
                                "msg": f"“{' '.join(w['text'] for w in x['words'][:4])}…” lasts {x['end'] - x['start']:.0f} s: "
                                       f"{'much longer' if p > med else 'much shorter'} than the rest of the part"})
    for x in text:
        mine = any(w.get("m") for w in x["words"]) or x["fe"]
        if x["start"] is not None and not mine and x["score"] < 0.55:
            out.append({"kind": "weak", "t0": x["start"], "t1": x["end"], "key": x["key"], "title": x["title"],
                        "sentences": [x["i"]], "msg": f"Weak match ({round(x['score'] * 100)}%): "
                                                     f"“{' '.join(w['text'] for w in x['words'][:5])}…”"})
    for ln in lines:
        if ln["id"] in results or ln["end"] - ln["start"] < 2.5 or not ln["text"]:
            continue
        inside = next(((a, b, k) for a, b, k in spans if a <= ln["start"] < b), None)
        near = inside or next(((None, None, x["key"]) for x in text if x["start"] is not None and x["end"] is not None
                               and x["start"] - 20 < ln["start"] < x["end"] + 20), None)
        if near:
            prev = out[-1] if out and out[-1]["kind"] == "stray" else None
            if prev and ln["start"] - prev["t1"] < 4:       # neighbours: one flag
                prev["t1"] = ln["end"]; prev["lines"].append(ln["id"])
                prev["msg"] = f"{len(prev['lines'])} heard lines here match no text, from “{prev['first'][:40]}”"
            else:
                out.append({"kind": "stray", "t0": ln["start"], "t1": ln["end"], "lines": [ln["id"]], "first": ln["text"],
                            "msg": f"Heard “{ln['text'][:50]}” here, but it matches no text"})
    return sorted(out, key=lambda f: f["t0"])


def expected_text(text, t0, t1, key=None):
    """The untagged sentences that should fall between t0 and t1: those after the last sentence
    tagged before t0 and before the first tagged after t1 (in the part `key`, if given)."""
    xs = [x for x in text if (key is None or x["key"] == key) and x.get("sung") is not False]
    before = [k for k, x in enumerate(xs) if x["start"] is not None and x["end"] <= t0 + 1]
    after = [k for k, x in enumerate(xs) if x["start"] is not None and x["start"] >= t1 - 1]
    a = before[-1] + 1 if before else 0
    b = after[0] if after else len(xs)
    return [x for x in xs[a:b] if x["start"] is None]


def ignored(transcript, timed, titles):
    """Your tags the matcher couldn't use: they contradict the order of the text (a later part
    tagged earlier in the recording than an earlier part, or the other way round)."""
    used = {(ln["key"], w["w"]) for ln in timed for w in ln["words"] if w.get("manual")}
    return [dict(a, title=titles.get(a["key"], {}).get("en", a["key"])) for a in transcript.get("anchors", [])
            if (a["key"], a["w"]) not in used]


def run(wd, write=True):
    """Match the work folder's transcript; write tags.json (keeping the aligner's version once, as
    tags.aligned.json). Returns what the transcript page shows: every sentence of the service (all
    forms), each word with its time if tagged."""
    wd = Path(wd)
    transcript = json.loads((wd / "transcript.json").read_text())
    old = json.loads((wd / "tags.json").read_text())
    try:
        pz = pauses(wd)
    except Exception:          # no audio.wav: snapping is a nicety
        pz = None
    import daytext
    day = daytext.recording_date(wd)
    every, timed, results, chosen = match(transcript, old["service"], pz, day)
    spans = part_spans(transcript.get("parts", []), timed, old["duration"])
    if write and old.get("status") != "approved":
        if not (wd / "tags.aligned.json").exists():
            (wd / "tags.aligned.json").write_text((wd / "tags.json").read_text(), encoding="utf-8")
        write_tags(wd, timed, old, spans)
    titles = all_titles()
    alts = {**variants_of(old["service"]), **(daytext.service_lines(old["service"], day)[1] if day and USE_DAY else {})}
    mine_keys = tagged_keys(transcript) | {m["key"] for m in transcript.get("parts", [])}
    by = {}                                  # sentence → its times (one per time it was sung)
    for ln in timed:
        by.setdefault((ln["key"], ln["words"][0]["w"]), []).append(ln)
    heard = {}
    for lid, r in results.items():
        for s in r["sentences"]:
            heard.setdefault(tuple(s), []).append(lid)
    text, index = [], {}
    for ln in every:
        k = (ln.key, ln.words[0][0])
        occs = sorted(by.get(k, []), key=lambda t: t["occ"]) or [None]
        index[k] = len(text)
        for n, t in enumerate(occs):
            x = {"i": len(text), "key": ln.key, "title": titles.get(ln.key, {}).get("en", ln.key), "role": ln.role,
                 "w0": ln.words[0][0], "w1": ln.words[-1][0], "occ": t["occ"] if t else 0, "repeat": n,
                 "start": t["start"] if t else None, "end": t["end"] if t else None,
                 "fe": 1 if t and t.get("fixed_end") else 0,
                 "score": t["score"] if t else 0.0, "heard": heard.get(k, []) if t and not t["manual"] else [],
                 "words": [{"w": w["w"], "text": w["text"], "t": w["start"], "e": w["end"],
                            "m": 1 if w.get("manual") else 0, "est": 1 if w.get("est") else 0}
                           for w in t["words"]] if t else [{"w": wi, "text": tx, "t": None} for wi, tx in ln.words]}
            if ln.key in alts:
                slot, variant = alts[ln.key]
                x["form"] = variant
                # a form you tagged any of was sung, even mixed with another (Typika verses with
                # the regular refrains, as many Greek parishes sing them)
                x["sung"] = chosen.get(slot) in (None, variant) or ln.key in mine_keys or bool(t and t.get("refrain"))
            text.append(x)
    for r in results.values():
        r["sentences"] = [index[tuple(s)] for s in r["sentences"] if tuple(s) in index]
    # Heard lines you attached by hand (their words aren't the text's, so they didn't pair): the
    # sentences with your times that cover most of the line.
    mine = [x for x in text if x["start"] is not None and (x["fe"] or any(w.get("m") for w in x["words"]))]
    for ln in transcript["lines"]:
        if ln["id"] in results or ln["end"] <= ln["start"]:
            continue
        hit = [x for x in mine if min(ln["end"], x["end"]) - max(ln["start"], x["start"]) > 0.5 * (ln["end"] - ln["start"])]
        if hit:
            results[ln["id"]] = {"key": hit[0]["key"], "title": hit[0]["title"], "sentences": [x["i"] for x in hit],
                                 "text": " ".join(" ".join(w["text"] for w in x["words"]) for x in hit),
                                 "score": 1.0, "manual": True}
    out = {"service": old["service"], "date": day.isoformat() if day else None, "status": old.get("status"), "duration": old["duration"], "forms": chosen,
            "lines": transcript["lines"], "anchors": transcript.get("anchors", []), "ends": transcript.get("ends", []),
            "parts": [{"key": k, "t": a, "end": b} for a, b, k in spans],
            "ignored": ignored(transcript, timed, titles),
            "unlinked": transcript.get("unlinked", []), "results": results, "text": text}
    out["flags"] = flags(text, transcript["lines"], results, spans)
    # Where the parts not found yet probably are, from your tagged recordings (learn.py).
    from learn import suggest
    try:
        out["suggestions"] = suggest(out, old["service"])
    except Exception as e:      # a suggestion is a nicety; never break the page for it
        print(f"suggestions failed: {e}", file=sys.stderr)
        out["suggestions"] = []
    for g in out["suggestions"]:
        out["flags"].append({"kind": "suggest", "t0": g["t"], "t1": g["end"], "key": g["key"],
                             "msg": f"{g['title']} probably starts about here ({g['why']})"})
    out["flags"].sort(key=lambda f: f["t0"])
    return out


def main():
    for t in sys.argv[1:]:
        p = Path(t).expanduser()
        r = run(p if p.is_dir() else WORK / t)
        found = [x for x in r["text"] if x["start"] is not None]
        secs = {}
        for x in found:
            secs.setdefault(x["title"], 0)
            secs[x["title"]] += 1
        print(f"{len(r['results'])} of {len(r['lines'])} transcript lines found in the text; "
              f"{len(found)} of {len(r['text'])} text sentences heard", file=sys.stderr)
        for k, v in secs.items():
            print(f"  {v:4d}  {k}", file=sys.stderr)


if __name__ == "__main__":
    main()
