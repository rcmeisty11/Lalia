"""Shared alignment code for Lalia's Mac-side tools.

Forced alignment of Greek audio to known text with Meta's MMS aligner (wav2vec2 CTC) and a
lenient Viterbi pass written with numba. "Lenient" means the recording may:
  - start and stop anywhere in the text (a partial recording),
  - skip sentences (petitions left out, silent priest's prayers),
  - contain material that isn't in the text (sermon, hymns of the day, repeats); this is
    absorbed by a "filler" state between sentences.

Used by align_nt.py, tag_service.py and review.py.
"""
import json
import math
import subprocess
import sys
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from numba import njit

MODEL = "MahmoudAshraf/mms-300m-1130-forced-aligner"
SR = 16000
FRAME = 0.02            # seconds per model output frame
WINDOW = 30.0           # seconds of audio per model pass
CONTEXT = 2.0           # extra seconds each side of a window, discarded after
STAR_LOGP = math.log(0.05)   # per-frame cost of speech that isn't in the text
JUMP_PENALTY = 15.0     # cost of skipping ahead in the text (any distance: one jump, one cost)
INNER_BLANK = 0.05      # per-frame cost of a pause inside a sentence, so a sentence doesn't
                        # stretch over speech that isn't it (that goes to the filler instead)
OPT_PENALTY = 1.0       # cost of not pronouncing an optional letter
DRIFT = 0.01            # tiny extra cost per sentence skipped, so the nearer match wins a tie
LOW = 0.35              # confidence below this is flagged for review

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "Lalia" / "Resources" / "Data"


# ================================================================ audio

def to_wav16k(src, dest):
    """Any audio macOS can read (mp3, m4a, wav, caf, aiff…) -> 16 kHz mono 16-bit WAV."""
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16@16000", "-c", "1", str(src), str(dest)],
                   check=True, capture_output=True)


def to_m4a(src, dest, kbps=96):
    """Mono AAC copy at the source's sample rate, for listening (review page, app catalog).
    afconvert refuses bit rates too high for the sample rate, so step down until it accepts."""
    for k in (kbps, 64, 48, 32):
        r = subprocess.run(["afconvert", "-f", "m4af", "-d", "aac", "-b", str(k * 1000), "-c", "1",
                            str(src), str(dest)], capture_output=True)
        if r.returncode == 0:
            return
    raise RuntimeError(f"afconvert could not encode {src}: {r.stderr.decode()[:200]}")


def to_wav(src, dest):
    """Decode to 16-bit WAV at the source's own sample rate (for cutting full-quality clips)."""
    subprocess.run(["afconvert", "-f", "WAVE", "-d", "LEI16", "-c", "1", str(src), str(dest)],
                   check=True, capture_output=True)


def load_audio(path):
    """Mono float32 at 16 kHz."""
    import soundfile as sf
    path = Path(path)
    try:
        a, sr = sf.read(str(path), dtype="float32", always_2d=True)
    except Exception:
        # m4a/AAC and friends: let macOS decode it.
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d) / "a.wav"
            to_wav16k(path, tmp)
            a, sr = sf.read(str(tmp), dtype="float32", always_2d=True)
    a = a.mean(axis=1)
    if sr != SR:
        from scipy.signal import resample_poly
        g = math.gcd(sr, SR)
        a = resample_poly(a, SR // g, sr // g).astype(np.float32)
    return a


# ================================================================ model

_model = None


def vocab():
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(MODEL).get_vocab()


def default_device():
    import torch
    return "mps" if torch.backends.mps.is_available() else "cpu"


def emissions(audio, device=None, cache=None, progress=True):
    """Log-probabilities per 20 ms frame, shape (T, V). Cached as float16 .npy if `cache` is given."""
    if cache and Path(cache).exists():
        em = np.load(cache).astype(np.float32)
        if abs(len(em) - len(audio) // int(FRAME * SR)) <= 1:
            return em
    global _model
    import torch
    from transformers import Wav2Vec2ForCTC
    device = device or default_device()
    if _model is None:
        _model = Wav2Vec2ForCTC.from_pretrained(MODEL).to(device).eval()
    win, ctx = int(WINDOW * SR), int(CONTEXT * SR)
    spf = int(FRAME * SR)
    n_frames = len(audio) // spf
    out = []
    for s in range(0, len(audio), win):
        lo, hi = max(0, s - ctx), min(len(audio), s + win + ctx)
        x = torch.from_numpy(audio[lo:hi]).to(device)[None]
        x = (x - x.mean()) / (x.std() + 1e-7)
        with torch.inference_mode():
            lp = torch.log_softmax(_model(x).logits[0].float(), -1).cpu().numpy()
        a = (s - lo) // spf
        out.append(lp[a:a + win // spf])
        if progress:
            print(f"  listening {min(s + win, len(audio)) / SR / 60:5.1f} / {len(audio) / SR / 60:.1f} min",
                  end="\r", file=sys.stderr)
    if progress:
        print(file=sys.stderr)
    em = np.concatenate(out)[:n_frames]
    if cache:
        np.save(cache, em.astype(np.float16))
    return em


# ================================================================ text -> letters

# Modern Greek pronunciation, spelled the way the MMS model writes what it hears.
# Each sound is a set of letters, any of which counts (the model writes χ as h, j or g …).
# A trailing "?" marks a letter the speaker may not pronounce (the h of θ/δ, a vowel that runs
# into the one before it, a final ν). The aligner may skip it for a small cost.
VOWELS = {"a", "e", "iy", "o", "u"}
FRONT = set("εηιυ")
VOICED = set("βγδζλμνρ")
SINGLE = {
    "α": ["a"], "β": ["vb"], "δ": ["dt", "h?"], "ε": ["e"], "ζ": ["zs"], "η": ["iy"],
    "θ": ["t", "h?"], "ι": ["iy"], "κ": ["kcq"], "λ": ["l"], "μ": ["m"], "ν": ["n"],
    "ξ": ["kcx", "s"], "ο": ["o"], "π": ["p"], "ρ": ["r"], "σ": ["s"], "τ": ["t"],
    "υ": ["iy"], "φ": ["f"], "ψ": ["p", "s"], "ω": ["o"],
}


def modern_greek(text):
    """Polytonic Greek word -> list of letter sets, e.g. καὶ -> ['kcq', 'e']."""
    d = unicodedata.normalize("NFD", text.lower())
    chars, diaer = [], []
    for ch in d:
        if ch == "̈" and chars:
            diaer[-1] = True
        elif unicodedata.category(ch) == "Ll" and "Ͱ" <= ch <= "Ͽ":
            chars.append("σ" if ch == "ς" else ch)
            diaer.append(False)
    s, out, i, n = "".join(chars), [], 0, len(chars)

    def nxt(k):
        return s[k] if k < n else ""

    def front_at(k):
        return nxt(k) in FRONT or (s[k:k + 2] in ("αι", "ει", "οι") and not diaer[k + 1])

    while i < n:
        c, two = s[i], s[i:i + 2]
        plain2 = i + 1 < n and not diaer[i + 1]
        if plain2 and two == "αι":
            out += ["e"]; i += 2; continue
        if plain2 and two in ("ει", "οι", "υι"):
            out += ["iy"]; i += 2; continue
        if plain2 and two == "ου":
            out += ["u"]; i += 2; continue
        if plain2 and two in ("αυ", "ευ", "ηυ"):
            after = nxt(i + 2)
            voiced = after in VOICED or after in "αεηιουω"
            out += [{"α": "a", "ε": "e", "η": "iy"}[c], "v" if voiced else "fv"]; i += 2; continue
        if two in ("μπ", "ντ", "γκ", "γγ"):
            stop = {"μπ": "bp", "ντ": "dt", "γκ": "gk", "γγ": "gk"}[two]
            out += ([stop] if i == 0 else ["mn" if c == "μ" else "n", stop]); i += 2; continue
        if c == "γ":
            out += ["yjg" if front_at(i + 1) else "gy"]; i += 1; continue
        if c == "χ":
            out += ["hjgx"]; i += 1; continue
        if c == "σ" and nxt(i + 1) in VOICED:
            out += ["zs"]; i += 1; continue
        if c in SINGLE:
            if nxt(i + 1) == c and c not in "αεηιουω":   # double consonants are said once
                i += 1
            out += SINGLE[c]
        i += 1
    for k in range(1, len(out)):
        if out[k] in VOWELS and out[k - 1].rstrip("?") in VOWELS:
            out[k] += "?"
    if out and out[-1] == "n":
        out[-1] = "n?"
    return out


_uroman = None


def word_tokens(text, voc, pron="modern"):
    """One word -> list of (letter set as a tuple of vocab ids, optional?) (empty for punctuation)."""
    global _uroman
    if pron == "modern":
        sets = modern_greek(text)
    else:
        if _uroman is None:
            import uroman as ur
            _uroman = ur.Uroman()
        r = unicodedata.normalize("NFKD", _uroman.romanize_string(text, lcode="ell").lower())
        sets = [ch for ch in r if ch in voc and ch != "'"]
    out = []
    for st in sets:
        ids = tuple(voc[ch] for ch in st.rstrip("?") if ch in voc)
        if ids:
            out.append((ids, st.endswith("?")))
    return out


# ================================================================ texts

def ends_sentence(word):
    w = word.rstrip("»”’\"'")
    return bool(w) and w[-1] in ".;·;·!"


@dataclass
class Line:
    """One sentence of text: the unit the aligner may skip."""
    key: str                 # Lalia chant key of the passage it belongs to, e.g. chrysostom.creed / nt.4.1
    words: list              # [(word index within the passage, text)]
    role: str = ""
    block: int = 0           # which block (paragraph) of the passage
    label: str = ""          # verse number etc.
    quiet: bool = False      # a priest's prayer often said silently: may well not be heard


def service_lines(service_id, liturgy=None):
    """The fixed text of a service as sentences, with word indices matching the app's FlatSection."""
    liturgy = liturgy or json.loads((DATA / "liturgy.json").read_text())
    svc = next((s for s in liturgy["services"] if s["id"] == service_id), None)
    if svc is None:
        sys.exit(f"Unknown service {service_id!r}")
    lines = []
    for sec in svc["sections"]:
        key = f"{service_id}.{sec['id']}"
        wi = 0
        for b, blk in enumerate(sec["blocks"]):
            if blk["r"] == "rubric":
                continue
            cur = []
            for w in blk["t"].split():
                cur.append((wi, w))
                wi += 1
                if ends_sentence(w):
                    lines.append(Line(key, cur, blk["r"], b, quiet=bool(blk.get("q")))); cur = []
            if cur:
                lines.append(Line(key, cur, blk["r"], b, quiet=bool(blk.get("q"))))
    return lines


def section_titles(liturgy=None):
    liturgy = liturgy or json.loads((DATA / "liturgy.json").read_text())
    out = {}
    for s in liturgy["services"]:
        out[s["id"]] = {"en": s["en"], "gr": s["gr"]}
        for sec in s["sections"]:
            out[f"{s['id']}.{sec['id']}"] = {"en": sec["en"], "gr": sec["gr"], "service": s["id"]}
    return out


def nt_lines(book, chapter, verses=None):
    """NT chapter as sentences. Word indices are global within the book (as in the app)."""
    d = json.loads((DATA / "nt" / f"{book:02d}.json").read_text())
    vs, key, lines = d["v"], f"nt.{book}.{chapter}", []
    for k, (c, v, start) in enumerate(vs):
        if c != chapter or (verses and not (verses[0] <= v <= verses[1])):
            continue
        end = vs[k + 1][2] if k + 1 < len(vs) else len(d["w"])
        cur = []
        for i in range(start, end):
            w = d["w"][i][0]
            cur.append((i, w))
            if ends_sentence(w):
                lines.append(Line(key, cur, block=v, label=str(v))); cur = []
        if cur:
            lines.append(Line(key, cur, block=v, label=str(v)))
    return lines


# ================================================================ the aligner

@njit(cache=True)
def _step(t, E, fe, lab, moves, ls, le, line_of, pen, tok, fil, ntok, nfil, J, start,
          bp_tok, bp_jun, row):
    """Advance one frame. Reads tok/fil (time t-1), writes ntok/nfil (time t)."""
    NEG = -1e30
    N = len(ls)
    jump, drift, optpen, inblank = pen[0], pen[1], pen[2], pen[3]
    # Junction j sits before line j (j = N: after the last line). Non-emitting.
    #   x_j: arrive here normally (from filler j, or from the end of line j-1)
    #   K_j: best x_k for any k < j (a jump forward over lines k..j-1), minus a tiny cost per line
    #   J_j = max(x_j, K_j - jump): one fixed cost however far the jump goes.
    # Backpointer bits: 0-2 source of x (0 filler, 1/2 end of previous line, 4 start),
    #                   8: J came from K,  16: K came from K_{j-1} (else from x_{j-1}).
    K = NEG
    xprev = NEG
    for j in range(N + 1):
        if start:
            x, sx = 0.0, 4
        else:
            x, sx = fil[j], 0
            if j > 0:
                a, b = tok[le[j - 1]], tok[le[j - 1] - 1]
                if a > x:
                    x, sx = a, 1
                if b > x:
                    x, sx = b, 2
        code = sx
        if j > 0:
            if K - drift > xprev:
                K = K - drift
                code |= 16
            else:
                K = xprev
        if K - jump > x:
            J[j] = K - jump
            code |= 8
        else:
            J[j] = x
        xprev = x
        if row >= 0:
            bp_jun[row, j] = code
    for j in range(N + 1):
        nfil[j] = J[j] + fe[t]
    # Moves into state s (bit flags in `moves`): 1 from s-1; 2 from s-2; 4 from s-2 skipping an
    # optional letter; 8 from s-3 and 16 from s-4 (skipping an optional letter). Code 7 = from junction.
    S = len(lab)
    for s in range(S):
        best, src = (NEG, 0) if start else (tok[s], 0)
        if not start:
            m = moves[s]
            if m & 1 and tok[s - 1] > best:
                best, src = tok[s - 1], 1
            if m & 2 and tok[s - 2] > best:
                best, src = tok[s - 2], 2
            if m & 4 and tok[s - 2] - optpen > best:
                best, src = tok[s - 2] - optpen, 2
            if m & 8 and tok[s - 3] - optpen > best:
                best, src = tok[s - 3] - optpen, 3
            if m & 16 and tok[s - 4] - optpen > best:
                best, src = tok[s - 4] - optpen, 4
        j = line_of[s]
        if (s == ls[j] or s == ls[j] + 1) and J[j] > best:
            best, src = J[j], 7
        ntok[s] = best + E[t, lab[s]] - (inblank if lab[s] == 0 else 0.0)
        if row >= 0:
            bp_tok[row, s] = src


@njit(cache=True)
def _run(E, fe, lab, moves, ls, le, line_of, pen, t0, t1, tok, fil, bp_tok, bp_jun, store,
         ck_every, ck_tok, ck_fil):
    N = len(ls)
    J = np.empty(N + 1, np.float64)
    ntok = np.empty_like(tok)
    nfil = np.empty_like(fil)
    for t in range(t0, t1):
        _step(t, E, fe, lab, moves, ls, le, line_of, pen, tok, fil, ntok, nfil, J, t == 0,
              bp_tok, bp_jun, (t - t0) if store else -1)
        tok[:] = ntok
        fil[:] = nfil
        if ck_every > 0 and (t + 1) % ck_every == 0:
            k = (t + 1) // ck_every - 1
            ck_tok[k] = tok
            ck_fil[k] = fil


@njit(cache=True)
def _back(t0, t1, state, S, bp_tok, bp_jun, line_of, le, path):
    """Walk back from `state` at frame t1-1 to frame t0. Returns the state at t0-1 (-1 = start)."""
    for t in range(t1 - 1, t0 - 1, -1):
        path[t] = state
        r = t - t0
        if state < S:
            b = bp_tok[r, state]
            if b != 7:
                state = state - b
                continue
            j = line_of[state]
        else:
            j = state - S
        # Resolve the junction at this frame: follow a jump back to where it started.
        if bp_jun[r, j] & 8:
            k = j
            while bp_jun[r, k] & 16:
                k -= 1
            j = k - 1
        sx = bp_jun[r, j] & 7
        if sx == 0:
            state = S + j
        elif sx == 1:
            state = le[j - 1]
        elif sx == 2:
            state = le[j - 1] - 1
        else:
            state = -1
    return state


@dataclass
class Graph:
    lines: list
    tokens: list = field(default_factory=list)   # per line: list of (word position in line, column)
    lab: np.ndarray = None
    word_of: np.ndarray = None    # per state: word position in its line (-1 for blank)
    line_of: np.ndarray = None
    ls: np.ndarray = None
    le: np.ndarray = None
    opt: np.ndarray = None        # per state: an optional letter


_vowel_ids = None


def voc_is_vowel(st, voc):
    global _vowel_ids
    if _vowel_ids is None:
        _vowel_ids = {voc[c] for c in "aeiouy"}
    return st[0] in _vowel_ids


def build(lines, E, voc, pron="modern"):
    """Letter-set columns are appended to E (max over the set). Returns (graph, E_ext)."""
    cols, extra = {}, []

    def col(st):
        if len(st) == 1:
            return st[0]
        if st not in cols:
            cols[st] = E.shape[1] + len(extra)
            extra.append(E[:, list(st)].max(axis=1))
        return cols[st]

    lab, word_of, line_of, ls, le, opt = [], [], [], [], [], []
    keep = []
    for line in lines:
        toks = []
        for p, (_, w) in enumerate(line.words):
            wt = word_tokens(w, voc, pron)
            if wt and toks:
                # Across a word boundary, a repeated sound (τῆς σωτηρίας) or two vowels run together.
                prev, (st, o) = toks[-1][1], wt[0]
                if st == prev or (len(st) == 1 and len(prev) == 1 and voc_is_vowel(st, voc) and voc_is_vowel(prev, voc)):
                    wt[0] = (st, True)
            toks += [(p, st, o) for st, o in wt]
        if not toks:
            continue
        j = len(keep)
        keep.append(line)
        ls.append(len(lab))
        for p, st, o in toks:
            lab += [0, col(st)]; word_of += [-1, p]; line_of += [j, j]; opt += [False, o]
        lab.append(0); word_of.append(-1); line_of.append(j); opt.append(False)
        le.append(len(lab) - 1)
    if extra:
        E = np.concatenate([E, np.stack(extra, axis=1)], axis=1)
    g = Graph(keep, lab=np.array(lab, np.int32), word_of=np.array(word_of, np.int32),
              opt=np.array(opt, np.bool_),
              line_of=np.array(line_of, np.int32), ls=np.array(ls, np.int32), le=np.array(le, np.int32))
    return g, np.ascontiguousarray(E, dtype=np.float32)


def _moves(g):
    """Allowed moves into each state, as bit flags (see _step)."""
    lab, line, opt = g.lab, g.line_of, g.opt
    S = len(lab)
    m = np.zeros(S, np.int8)
    for s in range(1, S):
        same = lambda k: s - k >= 0 and line[s - k] == line[s]
        if same(1):
            m[s] |= 1
        if lab[s] != 0:   # a letter
            if same(2) and lab[s - 2] != lab[s]:
                m[s] |= 2
            if same(3) and opt[s - 2]:
                m[s] |= 8
            if same(4) and opt[s - 2] and lab[s - 4] != lab[s]:
                m[s] |= 16
        elif same(2) and opt[s - 1]:
            m[s] |= 4     # blank to blank, leaving out the optional letter between
    return m


def viterbi(g, E, inner_blank=INNER_BLANK, jump=JUMP_PENALTY, star=STAR_LOGP, segment=3000, path_needed=True):
    """Lenient forced alignment. Returns (score, path) where path[t] is a token state (< S),
    a filler state (S + junction) or -1 before the first state."""
    T, S, N = len(E), len(g.lab), len(g.ls)
    lab = g.lab
    moves = _moves(g)
    fe = np.maximum(E[:, 0], star).astype(np.float32)
    pen = np.array([jump, DRIFT, OPT_PENALTY, inner_blank], np.float64)
    NEG = -1e30
    tok = np.full(S, NEG, np.float64)
    fil = np.full(N + 1, NEG, np.float64)
    n_ck = T // segment
    ck_tok = np.empty((max(n_ck, 1), S), np.float64)
    ck_fil = np.empty((max(n_ck, 1), N + 1), np.float64)
    dummy8 = np.zeros((1, 1), np.int8)
    _run(E, fe, lab, moves, g.ls, g.le, g.line_of, pen, 0, T, tok, fil, dummy8, dummy8, False,
         segment, ck_tok, ck_fil)
    end_tok, end_fil = int(tok.argmax()), int(fil.argmax())
    score = max(tok[end_tok], fil[end_fil])
    if not path_needed:
        return score, None
    state = end_tok if tok[end_tok] >= fil[end_fil] else S + end_fil
    path = np.full(T, -1, np.int32)
    bp_tok = np.empty((segment, S), np.int8)
    bp_jun = np.empty((segment, N + 1), np.int8)
    t1 = T
    while t1 > 0 and state >= 0:
        t0 = ((t1 - 1) // segment) * segment
        if t0 == 0:
            tok[:] = NEG; fil[:] = NEG
        else:
            tok[:] = ck_tok[t0 // segment - 1]; fil[:] = ck_fil[t0 // segment - 1]
        _run(E, fe, lab, moves, g.ls, g.le, g.line_of, pen, t0, t1, tok, fil, bp_tok, bp_jun, True,
             0, ck_tok, ck_fil)
        state = _back(t0, t1, state, S, bp_tok, bp_jun, g.line_of, g.le, path)
        t1 = t0
    return score, path


def read_path(g, E, path):
    """Turn a frame path into lines with word timings. Lines the recording skipped have start=None."""
    S = len(g.lab)
    first = {}
    for t, s in enumerate(path):
        if 0 <= s < S and g.word_of[s] >= 0:
            j, p = int(g.line_of[s]), int(g.word_of[s])
            d = first.setdefault((j, p), [t, t, []])
            d[1] = t
            d[2].append(E[t, g.lab[s]])
    out = []
    for j, line in enumerate(g.lines):
        words = []
        for p, (wi, text) in enumerate(line.words):
            d = first.get((j, p))
            if d:
                words.append({"w": wi, "text": text, "start": round(d[0] * FRAME, 2),
                              "end": round((d[1] + 1) * FRAME, 2),
                              "score": round(float(np.exp(np.mean(d[2]))), 3)})
            else:
                words.append({"w": wi, "text": text, "start": None, "end": None, "score": 0.0})
        timed = [w for w in words if w["start"] is not None]
        out.append({
            "key": line.key, "block": line.block, "role": line.role, "label": line.label,
            "text": " ".join(t for _, t in line.words),
            "start": timed[0]["start"] if timed else None,
            "end": timed[-1]["end"] if timed else None,
            "score": round(float(np.mean([w["score"] for w in timed])), 3) if timed else 0.0,
            "words": words,
        })
    return out


def filler_spans(g, path, min_len=6.0):
    """Stretches the aligner put outside the text (sermon, hymns of the day…), in seconds."""
    S = len(g.lab)
    spans, t, T = [], 0, len(path)
    is_fill = (path >= S) | (path < 0)
    while t < T:
        if is_fill[t]:
            u = t
            while u < T and is_fill[u]:
                u += 1
            if (u - t) * FRAME >= min_len:
                spans.append((round(t * FRAME, 2), round(u * FRAME, 2)))
            t = u
        else:
            t += 1
    return spans


def align_lines(lines, em, voc, pron="modern", **kw):
    """Convenience: align `lines` to emissions; returns (score, timed lines, filler spans)."""
    g, E = build(lines, em, voc, pron)
    score, path = viterbi(g, E, **kw)
    return score, read_path(g, E, path), filler_spans(g, path)
