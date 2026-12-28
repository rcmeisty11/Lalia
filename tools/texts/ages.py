"""Read the AGES Initiatives Greek library (.ares key = value files) into one lookup.

An AGES text ID is topic~key, for example
    me.m11.d21~meVE.Apolytikion1.text   (Menaion, 21 November, Vespers apolytikion 1)
    oc.m4.d1~ocVE.Apolytikion.text      (Octoechos, tone 4, Sunday)
which is the same ID the AGES Digital Chant Stand and the OCMC lectionary use, so texts here can be
matched to theirs (and to other libraries that adopt it).

Values are either "quoted text" or a reference to another ID (topic_gr_GR_cog.key); references are
followed. Media and empty values come back as "".

    import ages; L = ages.load(); L.text("me.m11.d21~meLI.Megalynarion.text")
"""
import pickle
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3] / "LaliaData" / "sources" / "ages-alwb-library-gr-gr-cog" / \
    "net.ages.liturgical.workbench.library_gr_GR_cog"
CACHE = Path(__file__).resolve().parents[3] / "LaliaData" / "sources" / "ages-gr-cache.pickle"
LIB = "_gr_GR_cog"
_LINE = re.compile(r'^([A-Za-z][\w.\-]*)\s*=\s*(.*)$')


def _value(raw):
    """("text", str) for a quoted value, ("ref", id) for a reference, ignoring // comments."""
    raw = raw.strip()
    if raw.startswith('"'):
        out, i = [], 1
        while i < len(raw):
            c = raw[i]
            if c == "\\" and i + 1 < len(raw):
                out.append(raw[i + 1]); i += 2; continue
            if c == '"':
                break
            out.append(c); i += 1
        return "text", "".join(out)
    tok = raw.split("//")[0].strip()
    if LIB + "." in tok:
        topic, key = tok.split(LIB + ".", 1)
        return "ref", f"{topic}~{key}"
    return "text", ""


class Library:
    def __init__(self, raw):
        self.raw = raw            # id -> ("text"|"ref", value)

    def text(self, id_, depth=0):
        v = self.raw.get(id_)
        if v is None or depth > 20:
            return ""
        kind, val = v
        return self.text(val, depth + 1) if kind == "ref" else val

    def final_ref(self, id_, depth=0):
        """The last ID a chain of references reaches (e.g. bible~Luke.text), or id_ itself."""
        v = self.raw.get(id_)
        if v and v[0] == "ref" and depth < 20:
            return self.final_ref(v[1], depth + 1)
        return id_

    def has(self, id_):
        return bool(self.text(id_))

    def keys(self, topic, prefix=""):
        """The keys of one file (topic) that start with prefix, in file order."""
        start = f"{topic}~{prefix}"
        return [k.split("~", 1)[1] for k in self.raw if k.startswith(start)]


def _parse_all():
    raw = {}
    for f in sorted(ROOT.rglob("*.ares")):
        topic = None
        for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _LINE.match(line.strip())
            if not m:
                continue
            k, v = m.groups()
            if k == "A_Resource_Whose_Name":
                topic = v.strip().removesuffix(LIB)
                continue
            if topic:
                raw[f"{topic}~{k}"] = _value(v)
    return raw


def load(refresh=False):
    newest = max(f.stat().st_mtime for f in ROOT.rglob("*.ares"))
    if not refresh and CACHE.exists() and CACHE.stat().st_mtime > newest:
        return Library(pickle.loads(CACHE.read_bytes()))
    raw = _parse_all()
    CACHE.write_bytes(pickle.dumps(raw))
    return Library(raw)


if __name__ == "__main__":
    L = load(refresh=True)
    print(len(L.raw), "entries")
    for i in ("me.m11.d21~meVE.Apolytikion1.text", "me.m11.d21~meLI.Kontakion1.text",
              "oc.m4.d1~ocVE.Apolytikion.text", "le.go.lu.d007~leluLI.Gospel.chapverse"):
        print(i, "→", L.text(i)[:90])
