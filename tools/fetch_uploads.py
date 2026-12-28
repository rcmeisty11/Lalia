#!/usr/bin/env python3
"""Collect new liturgy recordings, prepare them, and tag them automatically.

  tools/.venv/bin/python tools/fetch_uploads.py            # sync from R2, take the inbox, tag
  tools/.venv/bin/python tools/fetch_uploads.py --no-sync  # only the inbox and already-synced folders
  tools/.venv/bin/python tools/fetch_uploads.py --no-tag   # prepare, but don't tag yet

Where recordings come from:
  1. Testers pressing Send in the app. They land in the R2 bucket and are copied here with
     rclone (one-time setup: `brew install rclone`, then `rclone config` with an R2 remote
     named "r2"; see tools/upload-worker/README.md).
  2. ~/Lalia/LaliaData/inbox/: drop anything here. Audio files of any kind (mp3, m4a, wav…), or the
     .zip a tester made with "Export as File…" in the app. Handled files move to inbox/done/.

Each recording becomes ~/Lalia/LaliaData/work/<id>/ with audio.wav (16 kHz, for the model),
listen.m4a (full quality, for review), and info.json. Then tag_service.py runs on it.
Next: tools/.venv/bin/python tools/review.py
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lalia_align as LA  # noqa: E402
import tag_service  # noqa: E402

HOME = Path(__file__).resolve().parents[2] / "LaliaData"
SUBMISSIONS = HOME / "submissions"
INBOX = HOME / "inbox"
WORK = tag_service.WORK
REMOTE = "r2:lalia-recordings"


def sync():
    if not shutil.which("rclone"):
        print("rclone isn't installed, so recordings sent from the app weren't downloaded.\n"
              "  Set up once: brew install rclone && rclone config   (an R2 remote named \"r2\")\n"
              "  Or run with --no-sync to use only ~/Lalia/LaliaData/inbox.", file=sys.stderr)
        return
    print(f"Downloading new recordings from {REMOTE}…", file=sys.stderr)
    SUBMISSIONS.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["rclone", "copy", REMOTE, str(SUBMISSIONS), "--exclude", "*.partial"],
                       capture_output=True, text=True)
    if r.returncode:
        print(f"rclone failed: {r.stderr.strip()[:400]}", file=sys.stderr)


def join_chunks(folder, wd):
    """chunk-000.m4a, chunk-001.m4a … -> audio.wav (16 kHz) + listen.m4a (full quality)."""
    chunks = sorted(folder.glob("chunk-*.m4a"))
    if not chunks:
        return False
    with tempfile.TemporaryDirectory() as d:
        parts, sr = [], None
        for c in chunks:
            w = Path(d) / (c.stem + ".wav")
            try:
                LA.to_wav(c, w)
            except subprocess.CalledProcessError:
                print(f"  skipping unreadable {c.name}", file=sys.stderr)
                continue
            a, r = sf.read(w, dtype="float32")
            if sr and r != sr:
                from scipy.signal import resample_poly
                import math
                g = math.gcd(r, sr)
                a = resample_poly(a, sr // g, r // g).astype(np.float32)
            sr = sr or r
            parts.append(a)
        if not parts:
            return False
        full = Path(d) / "full.wav"
        sf.write(full, np.concatenate(parts), sr, subtype="PCM_16")
        LA.to_wav16k(full, wd / "audio.wav")
        LA.to_m4a(full, wd / "listen.m4a")
    return True


def take_submission(folder):
    """A folder with chunk-NNN.m4a + info.json (from R2) or manifest.json (from an exported zip)."""
    meta = folder / "manifest.json" if (folder / "manifest.json").exists() else folder / "info.json"
    if not meta.exists():
        return None          # still uploading: info.json is sent last
    info = json.loads(meta.read_text())
    rid = info.get("recording") or info.get("id") or folder.name
    wd = WORK / rid
    if (wd / "audio.wav").exists():
        return None
    wd.mkdir(parents=True, exist_ok=True)
    print(f"Preparing {rid} ({info.get('duration', 0) / 60:.0f} min)…", file=sys.stderr)
    if not join_chunks(folder, wd):
        print(f"  no readable audio in {folder}", file=sys.stderr)
        shutil.rmtree(wd)
        return None
    if (folder / "live.json").exists():
        # Live listening (LiveCapture): what the phone heard, where it followed, where it was lost
        shutil.copy(folder / "live.json", wd / "live.json")
        lost = json.loads((folder / "live.json").read_text()).get("lost", [])
        if lost:
            print(f"  Lalia lost its place {len(lost)} times; tag these first:", file=sys.stderr)
            for x in lost:
                print(f"    {x['from'] // 60:.0f}:{x['from'] % 60:02.0f}–{x['to'] // 60:.0f}:{x['to'] % 60:02.0f}"
                      f"  after {x.get('before') or '?'}, before {x.get('after') or '?'} ({x.get('hint') or ''})",
                      file=sys.stderr)
    info.setdefault("recording", rid)
    info.setdefault("source", "app")
    (wd / "info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1))
    return wd


def take_inbox():
    out = []
    INBOX.mkdir(parents=True, exist_ok=True)
    done = INBOX / "done"
    for f in sorted(INBOX.iterdir()):
        if f.is_dir() or f.name.startswith("."):
            continue
        if f.suffix.lower() == ".zip":
            with tempfile.TemporaryDirectory() as d:
                with zipfile.ZipFile(f) as z:
                    for m in z.namelist():   # never write outside the temp folder
                        if m.startswith("/") or ".." in Path(m).parts:
                            raise ValueError(f"Unsafe path in {f.name}: {m}")
                    z.extractall(d)
                found = [p.parent for p in Path(d).rglob("chunk-000.m4a")]
                for folder in found:
                    wd = take_submission(folder)
                    if wd:
                        out.append(wd)
        elif f.suffix.lower() in tag_service.AUDIO_EXT:
            print(f"Preparing {f.name}…", file=sys.stderr)
            out.append(tag_service.prepare(f))
        else:
            print(f"Not sure what {f.name} is; leaving it in the inbox.", file=sys.stderr)
            continue
        done.mkdir(exist_ok=True)
        shutil.move(str(f), done / f.name)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-sync", action="store_true")
    ap.add_argument("--no-tag", action="store_true")
    args = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    if not args.no_sync:
        sync()
    new = []
    if SUBMISSIONS.exists():
        for meta in sorted(SUBMISSIONS.glob("*/*/info.json")):
            wd = take_submission(meta.parent)
            if wd:
                new.append(wd)
    new += take_inbox()
    todo = [d for d in sorted(WORK.glob("*")) if (d / "audio.wav").exists() and not (d / "tags.json").exists()]
    print(f"{len(new)} new recording(s); {len(todo)} waiting to be tagged.", file=sys.stderr)
    if args.no_tag:
        return
    for wd in todo:
        tag_service.tag(wd)
    if todo:
        print("\nNext: tools/.venv/bin/python tools/review.py", file=sys.stderr)


if __name__ == "__main__":
    main()
