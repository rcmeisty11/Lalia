#!/usr/bin/env python3
"""Live "where are we" tracker: follows a service word by word, knowing only what it has heard so far.

This is the online form of match_text's pairing. match_text sees the whole recording and pairs
heard words with the text in one pass, then traces the best pairing back. Live there is no
"afterwards", so the tracker keeps only the forward half: for every text word j, the score of the best
in-order pairing of everything heard so far that has reached j. Each new heard word updates those
scores in one sweep over the text (O(text words), about a millisecond). The current place is the end of
the best pairing.

The rules are the same as the matcher's:
- words compared by modern-Greek sound,
- runs of agreeing words score,
- a jump (a sermon, a hymn not in the text, a part not sung) costs GAP_OPEN once,
- skipping text costs a little per word, so of two copies of a repeated litany the nearer one wins.

The tracker also notes:
- when the best pairing last paired a word, so the app can show "probably still in X" during a
  long chant the transcript can't hear (the Cherubic Hymn);
- with a template (learn.py), the part that usually comes next, and when.

    T = Tracker(text_lines)          # match_text / daytext service lines, in service order
    for word in heard:               # {"text", "start", "end"}
        T.hear(word)
    T.now(t)                         # {"key", "w", "since", "t_last", "score", "guess"}
"""
import sys
from pathlib import Path

import numpy as np
from numba import njit
from rapidfuzz.distance import Levenshtein
from rapidfuzz.process import cdist

sys.path.insert(0, str(Path(__file__).resolve().parent))
import match_text as MT  # noqa: E402

GAP_OPEN = MT.GAP_OPEN
MIN_SIM = MT.MIN_SIM
SKIP_TEXT = MT.SKIP_TEXT
SKIP_FIXED = 0.005   # live, skipping the service's fixed text costs more per word: a lone look-alike word
                     # far ahead mustn't pull the place there. Optional text (other forms of a part,
                     # the day's candidate readings) stays nearly free to skip.
MARGIN = 1.0         # the shown part changes only when the best place elsewhere beats the best place
                     # in the shown part by this much (about two well-heard words)
PACE = 1.0          # text words a second the service can plausibly move on by (sung, said, or skipped
                     # as silent prayers)…
PACE_COST = 0.05     # …and the extra lead a jump needs per word beyond that: a jump far ahead in little
                     # time (a litany's petition that recurs in a later litany) needs much more evidence
JUMP = 16.0          # the cost of jumping anywhere in the text, back or forward, from the best place
PERSIST = 12         # …and the shown part also changes once the best place elsewhere has led it (by MARGIN)
                     # for this many heard words in a row. Without it, a place reached by a jump back trails
                     # the true place by exactly JUMP forever, and a far jump ahead (opening Lalia in the
                     # middle of a service) never wins.
OFTEN_OMITTED = ("catechumens", "faithful")   # sections many parishes leave out: cheap to skip
SHOW_MIN = 4.0       # walking in: show nothing ("Listening…") until the best place has this much evidence
                     # (about four well-heard words), rather than a guess from one or two look-alikes
COLD_PERSIST = 4     # …and for the first COLD_WORDS heard words after that, change part after only this many
COLD_WORDS = 80      #    words of lead (the first place shown is the least sure)
NEG = -1e9


@njit(cache=True)
def _step(f, sim_row, weight_x, skip_x, M, X, Y, LM, LX, LY, TM, TX, TY, t, gap_open, min_sim, jump):
    """One heard word (its similarities to every text form: sim_row[form]) against text words with
    forms f. M/X/Y: best score with the text pointer at j and (M) this word paired with text word j,
    (X) this word skipped, (Y) text word j skipped. L*: the text word last paired on that pairing;
    T*: when. Updated in place."""
    m = len(f)
    pM = M.copy(); pX = X.copy(); pY = Y.copy()
    pLM = LM.copy(); pLX = LX.copy(); pLY = LY.copy()
    pTM = TM.copy(); pTX = TX.copy(); pTY = TY.copy()
    # The best pairing so far, from which a jump anywhere (back as well as forward) costs `jump`:
    # live, an early wrong place (the Orthros's litanies taken for the Liturgy's) must be escapable.
    top = NEG
    for j in range(m + 1):
        if pM[j] > top:
            top = pM[j]
        if pX[j] > top:
            top = pX[j]
        if pY[j] > top:
            top = pY[j]
    M[0] = NEG; Y[0] = NEG
    X[0] = 0.0; LX[0] = -1; TX[0] = -1.0            # heard words before the text starts: free
    for j in range(1, m + 1):
        s = sim_row[f[j - 1]]
        if s >= min_sim:
            gain = ((s - min_sim) * 2.0 + 0.2) * weight_x[j - 1]
            best = pM[j - 1]
            if pX[j - 1] > best:
                best = pX[j - 1]
            if pY[j - 1] > best:
                best = pY[j - 1]
            if top - jump > best:
                best = top - jump
            M[j] = best + gain
            LM[j] = j - 1
            TM[j] = t
        else:
            M[j] = NEG
        # skip this heard word
        best, l, tt = pM[j] - gap_open, pLM[j], pTM[j]
        if pX[j] > best:
            best, l, tt = pX[j], pLX[j], pTX[j]
        if pY[j] - gap_open > best:
            best, l, tt = pY[j] - gap_open, pLY[j], pTY[j]
        X[j] = best; LX[j] = l; TX[j] = tt
        # skip text word j
        best, l, tt = M[j - 1] - gap_open, LM[j - 1], TM[j - 1]
        if X[j - 1] - gap_open > best:
            best, l, tt = X[j - 1] - gap_open, LX[j - 1], TX[j - 1]
        if Y[j - 1] > best:
            best, l, tt = Y[j - 1], LY[j - 1], TY[j - 1]
        Y[j] = best - skip_x[j - 1]; LY[j] = l; TY[j] = tt


class Tracker:
    def __init__(self, lines, template=None, optional=(), skip_fixed=SKIP_FIXED, margin=MARGIN,
                 pace=PACE, pace_cost=PACE_COST, jump=JUMP, persist=PERSIST, show_min=SHOW_MIN,
                 cold_persist=COLD_PERSIST, cold_words=COLD_WORDS):
        """lines: the service's sentences in order (LA.Line: .key, .words). template: one tagged
        recording's parts [{key, start, end}] (learn.py), for guessing what comes next. optional:
        keys of text that may well not be sung (other forms of a part, the day's candidates);
        "day." keys always are."""
        self.margin, self.pace, self.pace_cost, self.jump, self.persist = margin, pace, pace_cost, jump, persist
        self.lead = 0              # heard words in a row the best place elsewhere has led the shown part
        self.show_min, self.cold_persist, self.cold_words = show_min, cold_persist, cold_words
        self.first_shown = None    # self.heard when a place was first shown
        optional = set(optional) | {ln.key for ln in lines if ln.key.split(".")[-1] in OFTEN_OMITTED}
        self.keys, self.wi, forms = [], [], {}
        f, quiet = [], []
        for ln in lines:
            for wi, text in ln.words:
                s = MT.sound(text)
                if not s:
                    continue
                self.keys.append(ln.key)
                self.wi.append(wi)
                quiet.append(bool(getattr(ln, "quiet", False)))   # a prayer often said silently
                f.append(forms.setdefault(s, len(forms)))
        self.forms = list(forms)
        self.f = np.array(f, np.int32)
        self.skip = np.array([SKIP_TEXT if k in optional or k.startswith("day.") or q else skip_fixed
                              for k, q in zip(self.keys, quiet)], np.float64)
        self.cum = np.cumsum([0.0 if k in optional or k.startswith("day.") or q else 1.0
                              for k, q in zip(self.keys, quiet)])
        ids = {}
        self.kid = np.array([ids.setdefault(k, len(ids)) for k in self.keys], np.int32)
        self.shown = None          # (text word index, when it was heard, score) of the place shown
        self.since = None          # when the shown part was first shown
        # Short words (καί, τοῦ, ὁ) agree by chance; they count for less (as in match_text).
        self.weight = np.array([0.25 if len(self.forms[k]) <= 2 else 0.5 if len(self.forms[k]) <= 3 else 1.0
                                for k in f], np.float64)
        from learn import spellings
        self.spell = {h: {x: n for x, n in d.items() if n >= 2 and x in forms} for h, d in spellings().items()}
        self.form_of = forms
        m = len(f)
        self.M = np.full(m + 1, NEG); self.X = np.full(m + 1, NEG); self.Y = np.zeros(m + 1)
        self.LM = np.full(m + 1, -1, np.int64); self.LX = self.LM.copy(); self.LY = self.LM.copy()
        self.TM = np.full(m + 1, -1.0); self.TX = self.TM.copy(); self.TY = self.TM.copy()
        self._rows = {}
        self.order = []
        for k in self.keys:
            if not self.order or self.order[-1] != k:
                if k not in self.order:
                    self.order.append(k)
        self.template = {p["key"]: (p["start"], p["end"]) for p in (template or [])}
        self.heard = 0

    def _row(self, s):
        r = self._rows.get(s)
        if r is None:
            r = cdist([s], self.forms, scorer=Levenshtein.normalized_similarity, dtype=np.float32)[0]
            for x, n in self.spell.get(s, {}).items():
                r[self.form_of[x]] = max(r[self.form_of[x]], 0.9)
            self._rows[s] = r
        return r

    def hear(self, word):
        s = MT.sound(word["text"])
        if not s:
            return
        _step(self.f, self._row(s), self.weight, self.skip, self.M, self.X, self.Y, self.LM, self.LX, self.LY,
              self.TM, self.TX, self.TY, float(word["end"]), GAP_OPEN, MIN_SIM, self.jump)
        self.heard += 1
        self._update()

    def _best(self, mask=None):
        """(score, last paired word, its time) of the best pairing, or of the best whose last paired
        word is in mask."""
        best, l, t = 0.0, -1, -1.0
        for S, L, T in ((self.M, self.LM, self.TM), (self.X, self.LX, self.TX), (self.Y, self.LY, self.TY)):
            if mask is None:
                j = int(np.argmax(S))
                sc = S[j]
            else:
                Lc = np.clip(L, 0, None)
                ok = (L >= 0) & mask[Lc]
                if not ok.any():
                    continue
                Sm = np.where(ok, S, NEG)
                j = int(np.argmax(Sm))
                sc = Sm[j]
            if sc > best:
                best, l, t = float(sc), int(L[j]), float(T[j])
        return best, l, t

    def _update(self):
        """Move the shown place: freely within the shown part; to another part only when the
        best place there beats the shown part's best by MARGIN."""
        best, l, t = self._best()
        if l < 0:
            return
        if self.shown is None and best < self.show_min:
            return
        if self.shown is None or self.kid[l] == self.kid[self.shown[0]]:
            if self.shown is None:
                self.since = t
                self.first_shown = self.heard
            self.shown = (l, t, best); return
        here = self._best(self.kid == self.kid[self.shown[0]])
        ahead = self.cum[l] - self.cum[self.shown[0]] - self.pace * max(0.0, t - (here[2] if here[1] >= 0 else self.since))
        need = self.margin + self.pace_cost * max(0.0, ahead)
        self.lead = self.lead + 1 if best - here[0] >= self.margin else 0
        cold = self.first_shown is not None and self.heard - self.first_shown < self.cold_words
        persist = self.cold_persist if cold else self.persist
        if best - here[0] >= need or here[1] < 0 or (persist and self.lead >= persist):
            self.shown = (l, t, best)
            self.since = t
            self.lead = 0
        else:
            self.shown = (here[1], here[2], here[0])

    def place(self):
        """(text word index last paired, when, score) of the best pairing so far; (-1, -1, 0) before any."""
        best, l, t = 0.0, -1, -1.0
        for S, L, T in ((self.M, self.LM, self.TM), (self.X, self.LX, self.TX), (self.Y, self.LY, self.TY)):
            j = int(np.argmax(S))
            if S[j] > best:
                best, l, t = float(S[j]), int(L[j]), float(T[j])
        return l, t, best

    def now(self, t):
        """What to show at time t: the part of the text last heard, and, if it was heard long enough
        ago that the template says the next part should have begun, that part as a guess."""
        j, tl, score = self.shown if self.shown else (-1, -1.0, 0.0)
        if j < 0:
            return {"key": None, "w": None, "t_last": None, "score": 0.0, "guess": None}
        key = self.keys[j]
        out = {"key": key, "w": self.wi[j], "t_last": tl, "score": round(score, 2), "guess": None}
        if self.template and key in self.template:
            # how far into the part we'd be by now, by the template's clock
            a, b = self.template[key]
            k = self.order.index(key)
            # the template's time of the word last heard: spread across its part by position
            first = self.keys.index(key)
            last = len(self.keys) - 1 - self.keys[::-1].index(key)
            frac = (j - first) / max(1, last - first)
            t_tpl = a + frac * (b - a) + (t - tl)
            for nxt in self.order[k + 1:]:
                if nxt in self.template:
                    if self.template[nxt][0] <= t_tpl:
                        out["guess"] = nxt
                    else:
                        break
        return out
