#!/usr/bin/env python3
"""Review page for tagged liturgy recordings. Runs on this Mac only (http://127.0.0.1:8765).

  tools/.venv/bin/python tools/review.py

Lists every recording in ~/Lalia/LaliaData/work that tag_service.py has tagged. For each one you can
listen with the text highlighting, fix where parts start and end, name the stretches outside
the text (sermon, hymn of the day + tone…), re-align a part, and Approve. Approving writes
training clips and app sync files (export_dataset.py) into ~/Lalia/LaliaData/dataset.
"""
import json
import re
import shutil
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402
import export_dataset  # noqa: E402
import match_text  # noqa: E402
import transcribe  # noqa: E402
from datetime import datetime, timezone  # noqa: E402
from tag_service import WORK  # noqa: E402

PAGE = Path(__file__).resolve().parent / "review" / "index.html"
TPAGE = Path(__file__).resolve().parent / "review" / "transcript.html"
PORT = 8765
LITURGY = json.loads((LA.DATA / "liturgy.json").read_text())
_lock = threading.Lock()      # one alignment at a time
_voc = None
_em_cache = {}


def workdir(rec):
    """The work folder named `rec`, only if it is one (file-based recordings keep their Greek names)."""
    if not rec or rec in (".", "..") or "/" in rec or "\\" in rec or "\0" in rec:
        return None
    d = WORK / rec
    return d if d.parent == WORK and (d / "tags.json").exists() else None


def services():
    """Service and part names, in order, for the page's menus."""
    return [{"id": s["id"], "en": s["en"], "gr": s["gr"],
             "sections": [{"key": f"{s['id']}.{x['id']}", "en": x["en"], "gr": x["gr"]} for x in s["sections"]]}
            for s in LITURGY["services"]]


_text_cache = {}


def service_text(service_id):
    """Every sentence of a service's fixed text, in order, for marking by hand on the review page."""
    if service_id not in _text_cache:
        if not any(s["id"] == service_id for s in LITURGY["services"]):
            return None
        _text_cache[service_id] = [{"key": ln.key, "role": ln.role, "text": " ".join(w for _, w in ln.words)}
                                   for ln in LA.service_lines(service_id, LITURGY)]
    return _text_cache[service_id]


def clean_lines(lines):
    """Transcript lines from the page, checked."""
    out = []
    for ln in lines:
        a, b = float(ln["start"]), float(ln["end"])
        if not (0 <= a < b):
            raise ValueError(f"line at {a}: its end must come after its start")
        words = [{"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"]), "p": w.get("p")}
                 for w in ln.get("words") or []]
        out.append({"id": int(ln["id"]), "start": round(a, 2), "end": round(b, 2), "text": str(ln.get("text", "")).strip(),
                    "heard": str(ln.get("heard", "")), "words": words,
                    **({"source": str(ln["source"])} if ln.get("source") else {})})
    return sorted(out, key=lambda l: l["start"])


def clean_anchors(anchors, wd):
    """Your tags: text word (key, w) sung at t. A new click (no "t" yet) is moved to the start of the
    word: the end of a pause just before it, when there is one."""
    out = []
    pz = None
    for a in anchors:
        x = {"key": str(a["key"]), "w": int(a["w"]), "text": str(a.get("text", ""))}
        if int(a.get("occ") or 0):
            x["occ"] = int(a["occ"])          # the 2nd, 3rd… time this sentence was sung
        if a.get("t") is None:
            if pz is None:
                pz = match_text.pauses(wd)
            x["raw"] = round(float(a["raw"]), 2)
            x["t"] = pz.onset(x["raw"])
        else:
            x["t"] = round(float(a["t"]), 2)
            if a.get("raw") is not None:
                x["raw"] = round(float(a["raw"]), 2)
        out.append(x)
    # one tag per word (per time it was sung): the latest click wins
    seen = {}
    for x in out:
        seen[(x["key"], x["w"], x.get("occ", 0))] = x
    return sorted(seen.values(), key=lambda x: x["t"])


def clean_ends(items, wd=None):
    """Sentence ends. One sent with "after" (you clicked the last word then) and no "t": it ends
    where that word ends, at the next pause."""
    seen = {}
    pz = None
    for e in items:
        if e.get("t") is None:
            if pz is None:
                pz = match_text.pauses(wd)
            t = pz.word_end(float(e["after"]), str(e.get("text", "")))
        else:
            t = float(e["t"])
        seen[(str(e["key"]), int(e["w"]), int(e.get("occ") or 0))] = round(t, 2)
    return [{"key": k, "w": w, "t": t, **({"occ": o} if o else {})} for (k, w, o), t in sorted(seen.items(), key=lambda x: x[1])]


def clean_parts(items):
    seen = {}
    for m in items:
        seen[str(m["key"])] = round(float(m["t"]), 2)     # one start per part: the latest wins
    return [{"key": k, "t": t} for k, t in sorted(seen.items(), key=lambda x: x[1])]


def clean_unlinked(items):
    return [{"key": str(u["key"]), "w0": int(u["w0"]), "w1": int(u["w1"]), "lines": [int(i) for i in u.get("lines", [])]}
            for u in items]


EDITS = WORK.parent / "edits.jsonl"     # every change, every recording: for smarter suggestions and training


def diff(old, new):
    """What changed between two transcript.json versions, as a list of small records."""
    out = []

    def keyed(items, k):
        return {k(x): x for x in items or []}
    for name, k in (("anchors", lambda a: (a["key"], a["w"], a.get("occ", 0))), ("ends", lambda a: (a["key"], a["w"], a.get("occ", 0))),
                    ("parts", lambda a: a["key"])):
        a, b = keyed(old.get(name), k), keyed(new.get(name), k)
        for x in b.keys() - a.keys():
            out.append({"what": name[:-1] if name != "ends" else "end", "op": "add", **b[x]})
        for x in a.keys() - b.keys():
            out.append({"what": name[:-1] if name != "ends" else "end", "op": "remove", **a[x]})
        for x in a.keys() & b.keys():
            if a[x].get("t") != b[x].get("t"):
                out.append({"what": name[:-1] if name != "ends" else "end", "op": "move", **b[x], "from": a[x].get("t")})
    uk = lambda u: (u["key"], u["w0"], u["w1"], tuple(u.get("lines", [])))
    a, b = keyed(old.get("unlinked"), uk), keyed(new.get("unlinked"), uk)
    out += [{"what": "unlink", "op": "add", **b[x]} for x in b.keys() - a.keys()]
    out += [{"what": "unlink", "op": "remove", **a[x]} for x in a.keys() - b.keys()]
    a, b = keyed(old.get("lines"), lambda l: l["id"]), keyed(new.get("lines"), lambda l: l["id"])
    for i in b.keys() - a.keys():
        l = b[i]
        out.append({"what": "line", "op": "add", "id": i, "start": l["start"], "end": l["end"], "text": l["text"],
                    "source": l.get("source", "you")})
    for i in a.keys() - b.keys():
        l = a[i]
        out.append({"what": "line", "op": "delete", "id": i, "start": l["start"], "end": l["end"], "text": l["text"],
                    "heard": l.get("heard")})
    for i in a.keys() & b.keys():
        x, y = a[i], b[i]
        if x["text"] != y["text"]:
            out.append({"what": "line", "op": "edit", "id": i, "start": y["start"], "end": y["end"],
                        "from": x["text"], "to": y["text"], "heard": y.get("heard")})
        if (x["start"], x["end"]) != (y["start"], y["end"]):
            out.append({"what": "line", "op": "retime", "id": i, "from": [x["start"], x["end"]], "to": [y["start"], y["end"]]})
    return out


def log_edits(wd, old, new, action):
    changes = diff(old, new)
    if not changes:
        return
    rec = {"time": datetime.now(timezone.utc).isoformat(timespec="seconds"), "recording": wd.name,
           "action": action or "", "changes": changes}
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    for f in (wd / "edits.jsonl", EDITS):
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(line)


def relisten(wd, t0, t1, key=None):
    """Listen to t0..t1 again, expecting the untagged text that belongs there; replace the
    untouched machine lines in that stretch with what's heard now."""
    with _lock:
        f = wd / "transcript.json"
        doc = json.loads(f.read_text())
        view = match_text.run(wd, write=False)
        expect = match_text.expected_text(view["text"], t0, t1, key)
        prompt = " ".join(" ".join(w["text"] for w in x["words"]) for x in expect)
        new, hits = transcribe.transcribe_span(wd, t0, t1, prompt)
        if new:
            old = json.loads(json.dumps(doc))
            nid = max([l["id"] for l in doc["lines"]] + [-1]) + 1
            keep = [l for l in doc["lines"] if not (t0 - 0.5 <= l["start"] and l["end"] <= t1 + 0.5
                                                     and l.get("heard") and l["text"] == l["heard"])]
            for l in new:
                l["id"] = nid
                nid += 1
            doc["lines"] = sorted(keep + new, key=lambda l: l["start"])
            f.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
            log_edits(wd, old, doc, f"relisten {t0:.1f}-{t1:.1f}")
    out = transcript_view(wd)
    if new:      # match again and write tags.json with the new lines
        with _lock:
            out = match_text.run(wd, write=json.loads((wd / "tags.json").read_text()).get("status") != "approved")
    out["relistened"] = {"t0": t0, "t1": t1, "lines": len(new), "expected": len(expect), "words_heard": hits}
    return out


def transcript_view(wd, lines=None, anchors=None, unlinked=None, ends=None, parts=None, action=None):
    """The transcript page's data; with `lines`, save them (and your tags and undone links) first.
    Matching writes tags.json."""
    with _lock:
        tags = json.loads((wd / "tags.json").read_text())
        if lines is not None:
            if tags.get("status") == "approved":
                raise ValueError("This recording is approved. Click Reopen to change it.")
            f = wd / "transcript.json"
            doc = json.loads(f.read_text())
            before = json.loads(json.dumps(doc))
            if not (wd / "transcript.whisper.json").exists():
                shutil.copy(f, wd / "transcript.whisper.json")     # keep what Whisper heard
            doc["lines"] = clean_lines(lines)
            if anchors is not None:
                doc["anchors"] = clean_anchors(anchors, wd)
            if unlinked is not None:
                doc["unlinked"] = clean_unlinked(unlinked)
            if ends is not None:
                doc["ends"] = clean_ends(ends, wd)
            if parts is not None:
                doc["parts"] = clean_parts(parts)
            doc["edited"] = True
            log_edits(wd, before, doc, action)
            f.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        write = lines is not None or tags.get("method") != "transcript"
        return match_text.run(wd, write=write and tags.get("status") != "approved")


def listing():
    out = []
    for d in sorted(WORK.glob("*"), key=lambda p: p.stat().st_mtime, reverse=True):
        f = d / "tags.json"
        if not f.exists():
            continue
        t = json.loads(f.read_text())
        segs = t.get("segments", [])
        out.append({"id": d.name, "service": t.get("service"), "duration": t.get("duration"),
                    "status": t.get("status"), "parts": sum(1 for s in segs if s["kind"] == "section"),
                    "flagged": sum(1 for s in segs if s.get("review")),
                    "unlabeled": sum(1 for s in segs if s["kind"] == "gap" and not s.get("label")),
                    "transcript": (d / "transcript.json").exists(),
                    "info": t.get("info", {})})
    return out


def realign(rec, start, end, key):
    """Align one part's text inside [start, end] seconds. Returns a section segment (absolute times)."""
    global _voc
    wd = WORK / rec
    svc = key.split(".")[0]
    if svc == "day":
        raise ValueError("Re-aligning the day's own texts (readings, hymns) isn't supported yet; tag them on the transcript page")
    lines = [ln for ln in LA.service_lines(svc, LITURGY) if ln.key == key]
    if not lines:
        raise ValueError(f"No text for {key}")
    with _lock:
        if _voc is None:
            _voc = LA.vocab()
        if rec not in _em_cache:
            _em_cache.clear()
            _em_cache[rec] = np.load(wd / "emissions.npy").astype(np.float32)
        em = _em_cache[rec]
        a, b = int(start / LA.FRAME), int(end / LA.FRAME)
        _, timed, _ = LA.align_lines(lines, em[a:b], _voc)
    off = a * LA.FRAME
    for ln in timed:
        for w in ln["words"]:
            if w["start"] is not None:
                w["start"] = round(w["start"] + off, 2)
                w["end"] = round(w["end"] + off, 2)
        if ln["start"] is not None:
            ln["start"] = round(ln["start"] + off, 2)
            ln["end"] = round(ln["end"] + off, 2)
    heard = [ln for ln in timed if ln["start"] is not None]
    if not heard:
        raise ValueError("None of that part's text was found there.")
    words = [w for ln in heard for w in ln["words"] if w["start"] is not None]
    title = next((x["en"] for s in services() for x in s["sections"] if x["key"] == key), key)
    score = round(float(np.mean([w["score"] for w in words])), 3)
    return {"kind": "section", "key": key, "title": title, "start": heard[0]["start"], "end": heard[-1]["end"],
            "lines": heard, "skipped": [ln["text"] for ln in timed if ln["start"] is None],
            "score": score, "review": score < 0.6, "edited": True}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body=b"", ctype="application/json", extra=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_GET(self):
        p = unquote(self.path.split("?")[0])
        if p == "/":
            return self.send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        if p == "/transcript":
            return self.send(200, TPAGE.read_bytes(), "text/html; charset=utf-8")
        m = re.match(r"^/api/transcript/([^/]+)$", p)
        if m:
            wd = workdir(m[1])
            if not wd or not (wd / "transcript.json").exists():
                return self.send(404, {"error": "Not transcribed yet. Run tools/transcribe.py on it first."})
            return self.send(200, transcript_view(wd))
        if p == "/api/list":
            return self.send(200, listing())
        if p == "/api/services":
            return self.send(200, services())
        m = re.match(r"^/api/text/([^/]+)$", p)
        if m:
            t = service_text(m[1])
            return self.send(200, t) if t is not None else self.send(404, {"error": "unknown service"})
        m = re.match(r"^/api/rec/([^/]+)$", p)
        if m:
            wd = workdir(m[1])
            return self.send(200, (wd / "tags.json").read_bytes()) if wd else self.send(404, {"error": "not found"})
        m = re.match(r"^/audio/([^/]+)$", p)
        if m:
            wd = workdir(m[1])
            f = wd and (wd / "listen.m4a")
            if not f or not f.exists():
                return self.send(404, {"error": "no audio"})
            return self.send_file(f, "audio/mp4")
        self.send(404, {"error": "not found"})

    do_HEAD = do_GET

    def send_file(self, f, ctype):
        """Serve with Range support, so the browser can seek in a two-hour recording."""
        size = f.stat().st_size
        rng = self.headers.get("Range")
        start, end = 0, size - 1
        if rng:
            m = re.match(r"bytes=(\d*)-(\d*)", rng)
            if m:
                if m[1]:
                    start = int(m[1])
                    end = int(m[2]) if m[2] else size - 1
                else:
                    start = size - int(m[2])
            end = min(end, size - 1)
        n = end - start + 1
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(n))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
            return
        with open(f, "rb") as fh:
            fh.seek(start)
            left = n
            try:
                while left > 0:
                    chunk = fh.read(min(1 << 16, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def do_POST(self):
        p = unquote(self.path.split("?")[0])
        n = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self.send(400, {"error": "bad JSON"})
        m = re.match(r"^/api/transcript/([^/]+)/relisten$", p)
        if m:
            wd = workdir(m[1])
            if not wd or not (wd / "transcript.json").exists():
                return self.send(404, {"error": "not transcribed"})
            try:
                t0, t1 = float(body["t0"]), float(body["t1"])
                if not 0 <= t0 < t1 or t1 - t0 > 600:
                    raise ValueError("Choose a stretch of up to 10 minutes.")
                return self.send(200, relisten(wd, t0, t1, body.get("key")))
            except (ValueError, KeyError, TypeError) as e:
                return self.send(400, {"error": str(e)})
        m = re.match(r"^/api/transcript/([^/]+)$", p)
        if m:
            wd = workdir(m[1])
            if not wd or not (wd / "transcript.json").exists():
                return self.send(404, {"error": "not transcribed"})
            try:
                return self.send(200, transcript_view(wd, body["lines"], body.get("anchors"), body.get("unlinked"), body.get("ends"), body.get("parts"),
                                                      body.get("action")))
            except (ValueError, KeyError, TypeError) as e:
                return self.send(400, {"error": str(e)})
        m = re.match(r"^/api/rec/([^/]+)/(save|realign|approve|reopen)$", p)
        if not m:
            return self.send(404, {"error": "not found"})
        wd = workdir(m[1])
        if not wd:
            return self.send(404, {"error": "not found"})
        action = m[2]
        try:
            if action == "realign":
                return self.send(200, realign(m[1], float(body["start"]), float(body["end"]), body["key"]))
            tags = json.loads((wd / "tags.json").read_text())
            if not (wd / "tags.auto.json").exists():
                shutil.copy(wd / "tags.json", wd / "tags.auto.json")   # keep the machine's first guess
            if "segments" in body:
                segs = sorted(body["segments"], key=lambda s: s["start"])
                tags["segments"] = segs
            if action == "approve":
                tags["status"] = "approved"
                # approved while the page showed the day's own texts (readings, hymns): they count as
                # checked, and training may use them (train_lora.py)
                import daytext
                day = daytext.recording_date(wd)
                if day and daytext.candidates(tags["service"], day):
                    tags["day_texts"] = {"date": day.isoformat(), "approved": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            elif action == "reopen":
                tags["status"] = "reviewing"
            elif tags.get("status") != "approved":
                tags["status"] = "reviewing"
            (wd / "tags.json").write_text(json.dumps(tags, ensure_ascii=False, indent=1), encoding="utf-8")
            result = {"status": tags["status"]}
            if action == "approve":
                result["export"] = export_dataset.export(wd, quiet=True)
            return self.send(200, result)
        except (ValueError, KeyError) as e:
            return self.send(400, {"error": str(e)})
        except Exception as e:  # keep the server up; show the problem on the page
            return self.send(500, {"error": f"{type(e).__name__}: {e}"})


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    url = f"http://127.0.0.1:{PORT}/"
    print(f"Transcript page: {url}transcript\nParts page:      {url}   (Ctrl-C to stop)", file=sys.stderr)
    if "--no-browser" not in sys.argv:
        webbrowser.open(url + "transcript")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
