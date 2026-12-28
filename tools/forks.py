#!/usr/bin/env python3
"""Where services differ ("forks"): what each machine-tagged service seems to do, for a person to check.

  tools/.venv/bin/python tools/forks.py            the checklist page, http://127.0.0.1:8766 (this Mac only)
  tools/.venv/bin/python tools/forks.py --list     print the guesses

For every full service in ~/Lalia/LaliaData/teacher and …/work (hand-tagged, but these spots often weren't) it asks four things: Antiphons or Typika, whether the litanies of
the catechumens and the faithful are said, which communion hymn, and where the sermon is. The guess comes from the
tags and, separately, from phrases only that part has, looked for by sound in the transcript (it misspells). Answers are saved in
~/Lalia/LaliaData/forks.json; the tags themselves are never changed.
"""
import difflib
import json
import re
import sys
import threading
import unicodedata
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOME = Path(__file__).resolve().parents[2] / "LaliaData"
POOLS, ANSWERS = (HOME / "teacher", HOME / "work"), HOME / "forks.json"
PAGE, PORT = Path(__file__).resolve().parent / "forks.html", 8766
CORE = ("great-litany", "trisagion", "readings", "creed", "anaphora", "lords-prayer")     # a full service has most of these

HYMNS = {"koinonikon": ("Sunday: Αἰνεῖτε τὸν Κύριον ἐκ τῶν οὐρανῶν", ["αινειτε τον κυριον"]),
         "koinonikon-monday": ("Monday, Angels: Ὁ ποιῶν τοὺς Ἀγγέλους", ["ποιων τους αγγελους"]),
         "koinonikon-tuesday": ("Tuesday, saints: Εἰς μνημόσυνον αἰώνιον", ["εις μνημοσυνον", "μνημοσυνον αιωνιον"]),
         "koinonikon-theotokos": ("Wednesday, Theotokos: Ποτήριον σωτηρίου", ["ποτηριον σωτηριου"]),
         "koinonikon-thursday": ("Thursday, Apostles: Εἰς πᾶσαν τὴν γῆν", ["εις πασαν την γην"]),
         "koinonikon-friday": ("Friday, Cross: Σωτηρίαν εἰργάσω", ["σωτηριαν ειργασω"]),
         "koinonikon-saturday": ("Saturday, departed: Μακάριοι οὓς ἐξελέξω", ["μακαριοι ους εξελεξω"])}
PHRASES = {"antiphons": ["ταις πρεσβειαις της θεοτοκου"],
           "typika": ["ευλογει η ψυχη μου τον κυριον", "αινει η ψυχη μου τον κυριον", "μακαριοι οι πτωχοι", "μακαριοι οι πραεις"],
           "catechumens": ["ευξασθε οι κατηχουμενοι", "κατηχησει αυτους τον λογον της αληθειας", "αποκαλυψει αυτοις το ευαγγελιον της δικαιοσυνης",
                          "ενωσει αυτους τη αγια αυτου καθολικη", "οι κατηχουμενοι τας κεφαλας", "οσοι κατηχουμενοι προελθετε"],
           "faithful": ["οσοι πιστοι ετι και ετι", "απο παντος μολυσμου σαρκος και πνευματος", "υπο του κρατους σου παντοτε φυλαττομενοι"]}


def plain(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s.lower()) if not unicodedata.combining(c)).replace("ς", "σ")
    return re.sub(r"[^α-ωa-z]+", " ", s).strip()


def sound(s):
    """Greek as it sounds: αι=ε, ω=ο, and η, ι, υ, ει, οι, υι all one letter."""
    s = plain(s).replace("ου", "u").replace("αι", "ε").replace("ω", "ο")
    s = re.sub("ει|οι|υι|η|υ", "ι", s)
    return re.sub(r"(.)\1", r"\1", s)


def section(key):
    return key.split(".", 1)[1] if key and "." in key else key


def load(wd):
    """(tagged lines that are well matched, transcript words) as [(start, section, text)], [(start, text)]."""
    tags = json.loads((wd / "tags.json").read_text())
    lines = []
    for seg in tags["segments"]:
        for l in seg.get("lines", []):
            real = [w for w in l["words"] if w.get("start") is not None and not w.get("est")]
            if len(real) >= 3 and sum(w["score"] for w in real) / len(real) >= 0.7:
                lines.append((real[0]["start"], section(l["key"]), l["text"]))
    words = []
    for l in json.loads((wd / "transcript.json").read_text())["lines"]:
        for w in l.get("words") or []:
            words.append((w["start"], w.get("text") or w.get("word") or ""))
    return tags, sorted(lines), sorted(words)


def find(words, phrases, a=0, b=1e9, near=0.8):
    """Times where the transcript sounds like one of the phrases between a and b (each at least 20 s after the last)."""
    ws = [(t, sound(x)) for t, x in words if a <= t <= b]
    ws = [(t, x) for t, x in ws if x]
    out = []
    for p in map(sound, phrases):
        n, m = len(p.split()), difflib.SequenceMatcher(autojunk=False)
        m.set_seq2(p)
        for i in range(len(ws) - n + 1):
            m.set_seq1(" ".join(x for _, x in ws[i:i + n]))
            if m.real_quick_ratio() >= near and m.quick_ratio() >= near and m.ratio() >= near:
                out.append(ws[i][0])
    keep = []
    for t in sorted(out):
        if not keep or t - keep[-1] > 20:
            keep.append(t)
    return keep


def heard(words, a, b, n=400):
    return " ".join(x for t, x in words if a <= t <= b)[:n]


def services():
    out = []
    for wd in sorted(x for pool in POOLS for x in pool.iterdir()):
        if not (wd / "tags.json").exists() or not (wd / "transcript.json").exists():
            continue
        tags, lines, words = load(wd)
        have = {s for _, s, _ in lines}
        if tags.get("exclude") or sum(c in have for c in CORE) < 5:
            continue
        out.append((wd, tags, lines, words))
    return out


def bounds(lines, *sections):
    """First and last time of a section, going by the stretch where most of its lines are (strays left out)."""
    t = sorted(x for x, s, _ in lines if s in sections)
    if not t:
        return None
    mid = t[len(t) // 2]
    near = [x for x in t if abs(x - mid) < 1200]
    return near[0], near[-1]


def spots(wd, tags, lines, words):
    """The four questions for one service."""
    end = tags["duration"]
    B = {k: bounds(lines, k) for k in {s for _, s, _ in lines}}
    for seg in tags["segments"]:                    # parts tagged as a whole, with no lines
        if seg.get("key") and seg["kind"] == "section":
            B[section(seg["key"])] = B.get(section(seg["key"])) or (seg["start"], seg["end"])
    def first(*ks, default=0.0): return next((B[k][0] for k in ks if B.get(k)), default)
    def last(*ks, default=0.0): return next((B[k][1] for k in ks if B.get(k)), default)
    tagged = lambda a, b, *ks: [t for t, s, _ in lines if s in ks and a <= t <= b]
    out = []

    a, b = last("great-litany", "opening"), first("trisagion", "readings", default=end)
    ant, typ = find(words, PHRASES["antiphons"], a, b), find(words, PHRASES["typika"], a, b)
    ta, tt = tagged(a, b, "antiphons"), tagged(a, b, "typika-1", "typika-2", "beatitudes")
    A, T = bool(ant) or len(ta) >= 5, bool(typ) or len(tt) >= 5
    out.append(dict(id="antiphons", ask="After the Great Litany: Antiphons or Typika?",
                    options=["Antiphons", "Typika", "Both", "Neither"],
                    guess="Both" if A and T else "Antiphons" if A else "Typika" if T else "Neither",
                    sure=(bool(ant) and len(ta) >= 2) != (bool(typ) and len(tt) >= 2) and A != T,
                    why=f"phrases found: Antiphons {len(ant)}, Typika {len(typ)}; lines placed: {len(ta)} and {len(tt)}",
                    plays=[("after the Great Litany", a)] + [("Antiphons?", t) for t in ant[:2]] + [("Typika?", t) for t in typ[:2]], span=(a, b)))

    b = first("cherubic-hymn", "supplication", "creed", default=end)
    a = max([B[k][1] for k in ("readings", "fervent-litany") if B.get(k) and B[k][1] < b] or [0])
    a = max(a, b - 2400)
    c, f = find(words, PHRASES["catechumens"], a, b), find(words, PHRASES["faithful"], a, b)
    tc, tf = tagged(a, b, "catechumens"), tagged(a, b, "faithful")
    C, F = bool(c) or len(tc) >= 5, bool(f) or len(tf) >= 5
    out.append(dict(id="catechumens", ask="Before the Cherubic Hymn: what is said for the catechumens and the faithful?",
                    options=["Neither (straight to the Cherubic Hymn)", "Catechumens only", "Faithful only (the prayer or the litany)", "Both"],
                    guess="Both" if C and F else "Catechumens only" if C else "Faithful only (the prayer or the litany)" if F else "Neither (straight to the Cherubic Hymn)",
                    sure=(not C and not F and b - a < 120) or (len(c) >= 2 and len(f) >= 1),
                    why=f"phrases found: catechumens {len(c)}, faithful {len(f)}; lines placed: {len(tc)} and {len(tf)}; {(b - a) / 60:.0f} min between the two parts",
                    plays=[("after the Fervent Litany", a)] + [("catechumens?", t) for t in c[:2]] + [("faithful?", t) for t in f[:2]] + [("30 s before the Cherubic Hymn", max(a, b - 30))], span=(a, b)))

    a = last("lords-prayer", "anaphora"); b = last("thanksgiving", "dismissal", default=end)
    got = {k: (find(words, p, a, b), tagged(a, b, k)) for k, (_, p) in HYMNS.items()}
    rank = sorted(got, key=lambda k: -(3 * len(got[k][0]) + len(got[k][1])))
    best = rank[0] if got[rank[0]][0] or got[rank[0]][1] else None
    rest = sum(len(got[k][0]) + len(got[k][1]) for k in rank[1:])
    out.append(dict(id="koinonikon", ask="Which communion hymn is sung?", options=[HYMNS[k][0] for k in HYMNS] + ["Another hymn"],
                    guess=HYMNS[best][0] if best else None, sure=bool(best and got[best][0] and not rest),
                    why="; ".join(f"{HYMNS[k][0].split(':')[0]}: phrase {len(got[k][0])}, lines {len(got[k][1])}" for k in rank if got[k][0] or got[k][1]) or "none recognised",
                    plays=[("after “Holy Things”", last("holy-things", "lords-prayer"))] + [(HYMNS[k][0].split(":")[0] + "?", t) for k in rank[:2] for t in (got[k][0] or got[k][1])[:1]], span=(a, b)))

    # The sermon: a stretch of at least 3 min of steady talk with no text of the service in it.
    places = [("After the Gospel", last("readings"), first("cherubic-hymn", "supplication", "creed", default=end)),
              ("Around Communion", first("holy-things", default=last("lords-prayer")), first("thanksgiving", "dismissal", default=end)),
              ("At the end", last("thanksgiving", "dismissal"), end)]
    cand = []
    for name, a, b in places:
        t = [a] + [x for x, *_ in lines if a < x < b] + [b]
        for x, y in zip(t, t[1:]):
            n = sum(1 for w, _ in words if x < w < y)
            if y - x >= 180 and n / (y - x) >= 0.8:
                cand.append((y - x, name, x, n / (y - x)))
    cand.sort(reverse=True)
    out.append(dict(id="sermon", ask="Where is the sermon?", options=[p[0] for p in places] + ["No sermon"],
                    guess=None, sure=False,          # too unsure to suggest: only where to listen
                    why="; ".join(f"{n}: {d / 60:.0f} min of talk ({r:.1f} words/s)" for d, n, _, r in cand[:3]) or "no long stretch of talk found",
                    plays=[(f"{n}?", x + 45) for _, n, x, _ in cand[:3]] or [(n, a + 20) for n, a, b in places[:2]], span=(0, end)))
    for q in out:
        q["plays"] = [dict(label=l, t=round(max(0, t - 3), 1), heard=heard(words, t - 3, t + 25)) for l, t in q["plays"]]
        q["span"] = [round(x, 1) for x in q["span"]]
    return out


def title(wd):
    return re.sub(r"\s*\[[\w-]{11}\]$", "", wd.name.replace("_", " "))


def saved():
    return json.loads(ANSWERS.read_text()) if ANSWERS.exists() else {}


class Handler(BaseHTTPRequestHandler):
    items, audio, lock = [], {}, threading.Lock()

    def log_message(self, *a):
        pass

    def reply(self, body, kind="application/json", code=200):
        body = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def ours(self):          # only this page may read or save (another site open in the browser may not)
        ok = self.headers.get("Host") in (f"127.0.0.1:{PORT}", f"localhost:{PORT}") and \
            self.headers.get("Origin") in (None, f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}")
        if not ok:
            self.reply("{}", code=403)
        return ok

    def do_GET(self):
        if not self.ours():
            return
        if self.path == "/":
            return self.reply(PAGE.read_bytes(), "text/html")
        if self.path == "/items":
            return self.reply(json.dumps({"items": self.items, "answers": saved()}, ensure_ascii=False))
        if self.path.startswith("/audio/") and self.path[7:] in self.audio:
            return self.send_audio(self.audio[self.path[7:]])
        self.reply("{}", code=404)

    def send_audio(self, f):
        size = f.stat().st_size
        m = re.match(r"bytes=(\d+)-(\d*)$", self.headers.get("Range") or "")
        a = int(m[1]) if m else 0
        b = min(size - 1, int(m[2]) if m and m[2] else size - 1)
        if a > b:
            return self.reply("", code=416)
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", "audio/mp4")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(b - a + 1))
        if m:
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
        self.end_headers()
        with open(f, "rb") as h:
            h.seek(a)
            left = b - a + 1
            try:
                while left > 0 and (x := h.read(min(left, 1 << 18))):
                    self.wfile.write(x)
                    left -= len(x)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        if not self.ours():
            return
        d = json.loads(self.rfile.read(min(20000, int(self.headers.get("Content-Length") or 0))) or "{}")
        ids = {(s["rec"], q["id"]) for s in self.items for q in s["spots"]}
        if self.path != "/answer" or (d.get("rec"), d.get("id")) not in ids:
            return self.reply("{}", code=400)
        with self.lock:
            all_ = saved()
            mine = all_.setdefault(d["rec"], {})
            if d.get("answer") is None and not d.get("note"):
                mine.pop(d["id"], None)
            else:
                mine[d["id"]] = {"answer": d.get("answer"), "note": str(d.get("note") or ""), "guess": d.get("guess")}
            tmp = ANSWERS.with_suffix(".tmp")
            tmp.write_text(json.dumps(all_, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(ANSWERS)
        self.reply("{}")


def main():
    every = []
    for n, (wd, tags, lines, words) in enumerate(services()):
        every.append(dict(rec=wd.name, n=str(n), title=title(wd), service=tags["service"], hand=wd.parent.name == "work", duration=tags["duration"],
                          spots=spots(wd, tags, lines, words)))
        f = next((wd / x for x in ("listen.m4a", "audio.wav") if (wd / x).exists()), None)
        if f:
            Handler.audio[str(n)] = f
    if "--list" in sys.argv:
        from collections import Counter
        for q in every[0]["spots"]:
            mine = [next(x for x in s["spots"] if x["id"] == q["id"]) for s in every]
            print("\n" + q["ask"], dict(Counter(x["guess"] for x in mine)), "fairly sure:", sum(x["sure"] for x in mine))
            for s, x in zip(every, mine):
                print("  ", "hand" if s["hand"] else "auto", s["title"][:44].ljust(44), "→", x["guess"], "" if x["sure"] else "(?)", "|", x["why"])
        return
    Handler.items = every
    print(f"{len(every)} services: http://127.0.0.1:{PORT}  (Ctrl-C to stop)", flush=True)
    if "--no-open" not in sys.argv:
        threading.Timer(0.5, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
