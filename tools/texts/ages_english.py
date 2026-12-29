"""The English of an AGES text ID, as the Greek Orthodox Archdiocese's Digital Chant Stand picks it.

`en-redirects-goarch` says which translator's text the GOA uses for each ID; the texts themselves are in one
library per translator. Where it points to a library we don't have, or to nothing, the libraries are tried in
the order of LIBS. See LaliaData/sources/README.md for each one's licence.

    import ages_english; E = ages_english.load(); E.text("eu.lichrysbasil~euLI.Key1305.text")
    → ("Let us lift up our hearts.", "en_US_goa")
"""
import pickle
import re
import sys
from pathlib import Path

SOURCES = Path(__file__).resolve().parents[3] / "LaliaData" / "sources"
CACHE = SOURCES / "ages-en-cache.pickle"
REPOS = ["en-redirects-goarch", "ages-alwb-library-en-us-goa", "alwb-library-en-us-goadedes",
         "ages-alwb-library-en-us-dedes", "ages-alwb-library-en-us-holycross"]
LIBS = ["en_US_goa", "en_US_goadedes", "en_US_dedes", "en_US_holycross"]
REDIRECTS = "en_redirects_goarch"
_LINE = re.compile(r'^([A-Za-z][\w.\-]*)\s*=\s*(.*)$')
_NAME = re.compile(r'^(.+?)_((?:en|gr)_(?:[A-Z]{2}_[a-z]+|redirects_goarch))$')
_REF = re.compile(r'^(.+?)_((?:en|gr)_(?:[A-Z]{2}_[a-z]+|redirects_goarch))\.(.+)$')


def _value(raw):
    raw = raw.strip()
    if raw.startswith('"'):
        out, i = [], 1
        while i < len(raw) and raw[i] != '"':
            if raw[i] == "\\" and i + 1 < len(raw):
                i += 1
            out.append(raw[i]); i += 1
        return "text", " ".join("".join(out).split())
    m = _REF.match(raw.split("//")[0].strip())
    return ("ref", (m[2], f"{m[1]}~{m[3]}")) if m else ("text", "")


class English:
    def __init__(self, raw):
        self.raw = raw                    # (library, id) -> ("text", str) | ("ref", (library, id))

    def _follow(self, lib, id_, depth=0):
        v = self.raw.get((lib, id_))
        if v is None or depth > 20:
            return "", lib
        return self._follow(*v[1], depth + 1) if v[0] == "ref" else (v[1], lib)

    def text(self, id_):
        """(English, library it came from), or ("", "")."""
        for lib in [REDIRECTS] + LIBS:
            t, src = self._follow(lib, id_)
            if t:
                return t, src
        return "", ""


def load(refresh=False):
    files = [f for r in REPOS for f in (SOURCES / r).rglob("*.ares")]
    if not refresh and CACHE.exists() and CACHE.stat().st_mtime > max(f.stat().st_mtime for f in files):
        return English(pickle.loads(CACHE.read_bytes()))
    raw = {}
    for f in files:
        topic = None
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _LINE.match(line.strip())
            if not m:
                continue
            if m[1] == "A_Resource_Whose_Name":
                n = _NAME.match(m[2].strip())
                topic = n and (n[2], n[1])
            elif topic:
                raw[(topic[0], f"{topic[1]}~{m[1]}")] = _value(m[2])
    CACHE.write_bytes(pickle.dumps(raw))
    return English(raw)


if __name__ == "__main__":
    E = load(refresh="--refresh" in sys.argv)
    print(len(E.raw), "entries")
    for i in sys.argv[1:] or ["eu.lichrysbasil~euLI.Key1305.text", "oc.m4.d1~ocVE.Apolytikion.text"]:
        if "~" in i:
            print(i, "→", E.text(i))
