#!/usr/bin/env python3
"""Review page for tagged liturgy recordings. Runs on this Mac only (http://127.0.0.1:8765).

  tools/.venv/bin/python tools/review.py

Lists every recording in ~/LaliaData/work that tag_service.py has tagged. For each one you can
listen with the text highlighting, fix where parts start and end, name the stretches outside
the text (sermon, hymn of the day + tone…), re-align a part, and Approve. Approving writes
training clips and app sync files (export_dataset.py) into ~/LaliaData/dataset.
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
from tag_service import WORK  # noqa: E402

PAGE = Path(__file__).resolve().parent / "review" / "index.html"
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
                    "info": t.get("info", {})})
    return out


def realign(rec, start, end, key):
    """Align one part's text inside [start, end] seconds. Returns a section segment (absolute times)."""
    global _voc
    wd = WORK / rec
    svc = key.split(".")[0]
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
        if p == "/api/list":
            return self.send(200, listing())
        if p == "/api/services":
            return self.send(200, services())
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
    print(f"Review page: {url}   (Ctrl-C to stop)", file=sys.stderr)
    if "--no-browser" not in sys.argv:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
