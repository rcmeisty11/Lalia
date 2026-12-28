#!/usr/bin/env python3
"""Fine-tune Whisper on your tagged service audio with LoRA, on this Mac's GPU (MLX).

  tools/.venv/bin/python tools/train_lora.py                     # full run (3 passes over the data)
  tools/.venv/bin/python tools/train_lora.py --steps 20 --name trial   # quick check of speed/memory

Trains on ~/Lalia/LaliaData/dataset: every exact-text sentence clip (all.jsonl) and every heard line you
corrected (asr.jsonl), up to 30 s each (Whisper's window; longer melismatic clips are left out).
A few clips are kept aside to check it's learning (validation loss before and after).

LoRA adds small trainable layers beside the model's own (which stay frozen) in the encoder's and
decoder's self-attention and the decoder's feed-forward layers. The decoder's cross-attention, which
gives word timings, is left alone. At the end the LoRA layers are merged in and the model is saved
in the same format as mlx-community/whisper-large-v3-turbo, so transcribe.py can use it:

  ~/Lalia/LaliaData/models/<name>/   config.json, weights.safetensors (merged), adapters.safetensors, train.json
  LALIA_WHISPER_MODEL=~/Lalia/LaliaData/models/<name> tools/.venv/bin/python tools/transcribe.py …

The phone model (whisper-small, every weight trained, plus lora-4's confident pre-tags of the teacher pool):

  tools/.venv/bin/python tools/train_lora.py --name small-1 --base small --full --teacher \
      --test <held-out recording id> --batch 8 --epochs 4 --lr 1e-5 [--speed 0.1]

  --teacher  adds ~/Lalia/LaliaData/dataset/teacher.jsonl (export_dataset.py --teacher); test recordings stay out
  --speed    plays half the examples 0.9–1.1× as fast (pitch moves with it), for chanters' keys and pace
Then tools/to_coreml.py converts the result for the iPhone (WhisperKit).
"""
import argparse
import json
import math
import random
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import mlx.core as mx
import mlx.nn as nn
import mlx.optimizers as optim
import numpy as np
import soundfile as sf
from mlx.utils import tree_flatten, tree_unflatten
from mlx_whisper.audio import N_SAMPLES, log_mel_spectrogram, pad_or_trim
from mlx_whisper.load_models import load_model
from mlx_whisper.tokenizer import get_tokenizer

BASE = "mlx-community/whisper-large-v3-turbo"
BASES = {"turbo": BASE, "small": "mlx-community/whisper-small-mlx"}
DATA = Path(__file__).resolve().parents[2] / "LaliaData" / "dataset"
MODELS = Path(__file__).resolve().parents[2] / "LaliaData" / "models"
MAX_SECONDS = 29.5


class LoRALinear(nn.Module):
    """y = base(x) + scale · x A B. Only A and B train; B starts at zero, so it begins as the base."""

    def __init__(self, base: nn.Linear, rank: int, alpha: float):
        super().__init__()
        self.base = base
        n_out, n_in = base.weight.shape
        self.scale = alpha / rank
        self.lora_a = mx.random.normal((n_in, rank)) * (1 / math.sqrt(n_in))
        self.lora_b = mx.zeros((rank, n_out))

    def __call__(self, x):
        y = self.base(x)
        z = (x.astype(mx.float32) @ self.lora_a) @ self.lora_b
        return y + (self.scale * z).astype(y.dtype)

    def merged(self):
        w = self.base.weight.astype(mx.float32) + self.scale * (self.lora_a @ self.lora_b).T
        out = nn.Linear(w.shape[1], w.shape[0], bias="bias" in self.base)
        out.weight = w.astype(self.base.weight.dtype)
        if "bias" in self.base:
            out.bias = self.base.bias
        return out


def targets(model):
    """(block, attribute path) of every layer that gets LoRA."""
    out = []
    for b in model.encoder.blocks:
        out += [(b.attn, "query"), (b.attn, "value"), (b.attn, "out")]
    for b in model.decoder.blocks:
        out += [(b.attn, "query"), (b.attn, "value"), (b.attn, "out"), (b, "mlp1"), (b, "mlp2")]
    return out


def add_lora(model, rank, alpha):
    model.freeze()
    for parent, name in targets(model):
        setattr(parent, name, LoRALinear(getattr(parent, name), rank, alpha))
    checkpoint_encoder(model)


def checkpoint_encoder(model):
    """Checkpoint each encoder block: keeps memory down by recomputing its activations on the way back."""
    global CKPT
    CKPT = [nn.utils.checkpoint(b, lambda h, b=b: b(h)[0]) for b in model.encoder.blocks]


CKPT = None


def encode(model, mel):
    if CKPT is None:
        return model.encoder(mel)
    enc = model.encoder
    x = nn.gelu(enc.conv1(mel))
    x = nn.gelu(enc.conv2(x))
    x = x + enc._positional_embedding
    for f in CKPT:
        x = f(x)
    return enc.ln_post(x)


def base_weights(base):
    """The base model's own saved weights (safetensors or npz) and its folder."""
    p = Path(base)
    if not p.exists():
        p = Path(__import__("huggingface_hub").snapshot_download(base))
    f = p / "weights.safetensors"
    return dict(mx.load(str(f if f.exists() else p / "weights.npz"))), p


def merge_lora(model):
    for parent, name in targets(model):
        m = getattr(parent, name)
        if isinstance(m, LoRALinear):
            setattr(parent, name, m.merged())


WORK = Path(__file__).resolve().parents[2] / "LaliaData" / "work"
MAX_LINE = 8.0      # seconds: a tagged sentence longer than this is split at its word tags
MAX_GAP = 5.0       # untagged audio longer than this ends a window (it would teach skipping)
WINDOW = 28.5
# Recordings kept for testing models: never trained on, whatever --test says.
TEST_ONLY = ["9CiA4NqtVI4",         # Evia, 9th Sunday of Luke, 22 Nov 2026
             "dc4SWAuP0tk"]         # 9 Oct 2026, St James (Friday); pre-tagged with the stock model


def lines_of(sentence):
    """Split a placed sentence into short timed lines at its word tags (preferring punctuation)."""
    words = [w for w in sentence["words"] if w.get("t") is not None and w.get("e") is not None]
    # Words whose time was only guessed at the start or end of a sentence (nothing heard or tagged
    # after them, e.g. the rest of a verse the choir left out) may not have been sung: drop them.
    # Guessed words between heard ones were sung, and stay.
    while words and words[-1].get("est"):
        words.pop()
    while words and words[0].get("est"):
        words.pop(0)
    out, cur = [], []
    for w in words:
        if cur and w["e"] - cur[0]["t"] > MAX_LINE:
            cut = max((i for i, c in enumerate(cur) if c["text"][-1:] in ",.·;:" and i > 0), default=len(cur) - 1)
            out.append(cur[:cut + 1])
            cur = cur[cut + 1:]
        cur.append(w)
    if cur:
        out.append(cur)
    return [{"start": c[0]["t"], "end": c[-1]["e"], "text": " ".join(x["text"] for x in c)}
            for c in out if c[-1]["e"] - c[0]["t"] < WINDOW - 0.5]


def windows_of(wd, keep=None, use_day=None):
    """30-second training windows cut from an approved recording, as Whisper hears it: each window
    holds the tagged lines inside it, each with its start and end time.

    keep(sentence) -> bool picks which placed sentences train (the teacher pool keeps only confident
    ones). The audio of a sentence left out is a barrier: no window reaches into it, so a window
    never holds sung words without their text."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import match_text as MT
    # The day's readings and hymns train only once you've checked them: the recording was approved on
    # the page while it showed them (review.py marks this as "day_texts" in tags.json).
    MT.USE_DAY = bool(json.loads((wd / "tags.json").read_text()).get("day_texts")) if use_day is None else use_day
    view = MT.run(wd, write=False)
    placed = [x for x in view["text"] if x["start"] is not None]
    kept = [x for x in placed if keep is None or keep(x)]
    barriers = sorted((x["start"], x["end"]) for x in placed if not (keep is None or keep(x)))

    def blocked(a, b):
        return any(s < b and e > a for s, e in barriers)

    lines = sorted((ln for x in kept for ln in lines_of(x)), key=lambda l: l["start"])
    lines = [l for l in lines if not blocked(l["start"] - 0.4, l["end"] + 0.3)]
    wins, i = [], 0
    while i < len(lines):
        t0 = max(0.0, lines[i]["start"] - 0.4)
        if wins and t0 < wins[-1]["t1"]:
            t0 = wins[-1]["t1"]
        segs = []
        while i < len(lines) and lines[i]["end"] + 0.3 - t0 <= WINDOW and lines[i]["start"] >= t0 and \
                (not segs or lines[i]["start"] - segs[-1]["end"] <= MAX_GAP) and \
                not blocked(t0, lines[i]["end"] + 0.3):
            segs.append(lines[i])
            i += 1
        if not segs:            # overlaps the window before it: skip this line
            i += 1
            continue
        t1 = segs[-1]["end"] + 0.3
        wins.append({"src": str(wd / "audio.wav"), "t0": t0, "t1": t1, "duration": t1 - t0,
                     "recording": wd.name, "text": " ".join(s["text"] for s in segs),
                     "segs": [{"start": s["start"] - t0, "end": s["end"] - t0, "text": s["text"]} for s in segs]})
    return wins


def load_windows(test):
    train, val, sentence_only = [], [], set()
    for wd in sorted(WORK.iterdir()):
        t = wd / "tags.json"
        if not t.exists() or json.loads(t.read_text()).get("status") != "approved":
            continue
        held_out = (test and test in wd.name) or any(x in wd.name for x in TEST_ONLY)
        if held_out and not (test and test in wd.name):
            continue                       # a fixed test recording: never trained on
        if (wd / "transcript.json").exists():
            (val if held_out else train).extend(windows_of(wd))
        else:
            sentence_only.add(wd.name)
    # recordings tagged by whole sentences only (the hymn videos): their sentence clips, text only,
    # so they teach the words without teaching Whisper to make one long line per sentence
    rows = [json.loads(l) for l in (DATA / "all.jsonl").read_text().splitlines() if l.strip()]
    train += [dict(r, nots=True) for r in rows if r["recording"] in sentence_only and r.get("text")
              and 0.3 < r["duration"] <= MAX_SECONDS and (DATA / r["audio"]).exists()]
    return train, val


def load_teacher(test):
    """lora-4's confident windows from the teacher pool (export_dataset.py --teacher). Test recordings
    never train, even if one found its way into the pool."""
    p = DATA / "teacher.jsonl"
    assert p.exists(), "no teacher.jsonl: run export_dataset.py --teacher first"
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    out = [r for r in rows if not any(x in r["recording"] for x in TEST_ONLY + ([test] if test else []))]
    return [r for r in out if Path(r["src"]).exists()]


def load_rows(val_frac, seed):
    rows = []
    for f in ("all.jsonl", "asr.jsonl"):
        p = DATA / f
        if p.exists():
            rows += [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    rows = [r for r in rows if r.get("text") and 0.3 < r["duration"] <= MAX_SECONDS and (DATA / r["audio"]).exists()]
    rnd = random.Random(seed)
    rnd.shuffle(rows)
    n_val = max(16, int(len(rows) * val_frac))
    return rows[n_val:], rows[:n_val]


class Batcher:
    def __init__(self, model, tok):
        self.n_mels = model.dims.n_mels
        self.tok = tok
        self.cache = {}
        self.ts_share = 0.5
        self.speed = 0.0        # ±share: half the examples play this much faster or slower

    def mel(self, r):
        path = r.get("src") or r["audio"]
        key = (path, r.get("t0"))
        if key not in self.cache:
            if "src" in r:
                a, sr = sf.read(path, dtype="float32", start=int(r["t0"] * 16000), stop=int(r["t1"] * 16000))
            else:
                a, sr = sf.read(DATA / path, dtype="float32")
            assert sr == 16000, path
            if a.ndim > 1:
                a = a.mean(1)
            self.cache[key] = np.array(log_mel_spectrogram(pad_or_trim(mx.array(a), N_SAMPLES), n_mels=self.n_mels),
                                       dtype=np.float16)
        return self.cache[key]

    def sped(self, r, rnd):
        """r played f× as fast (resampled, so pitch moves too), with its times scaled to match;
        r itself when it isn't sped up this time, or when slowing it would overrun Whisper's 30 s."""
        if not self.speed or "segs" not in r or rnd.random() < 0.5:
            return r, None
        f = 1 + rnd.uniform(-self.speed, self.speed)
        if r["duration"] / f > MAX_SECONDS:
            return r, None
        a, sr = sf.read(r["src"], dtype="float32", start=int(r["t0"] * 16000), stop=int(r["t1"] * 16000))
        if a.ndim > 1:
            a = a.mean(1)
        n = int(len(a) / f)
        a = np.interp(np.arange(n) * f, np.arange(len(a)), a).astype(np.float32)
        mel = np.array(log_mel_spectrogram(pad_or_trim(mx.array(a), N_SAMPLES), n_mels=self.n_mels), dtype=np.float16)
        segs = [dict(s, start=s["start"] / f, end=s["end"] / f) for s in r["segs"]]
        return dict(r, segs=segs, duration=r["duration"] / f), mel

    def tokens(self, r, timestamps):
        t = self.tok
        text = t.encode(" " + r["text"].strip())
        ts = lambda s: t.timestamp_begin + max(0, min(1500, int(round(s / 0.02))))
        if r.get("nots"):
            timestamps = False
        if timestamps and "segs" in r:   # a window: every line with its own start and end time
            seq = list(t.sot_sequence)
            for s in r["segs"]:
                seq += [ts(s["start"])] + t.encode(" " + s["text"].strip()) + [ts(s["end"])]
            seq.append(t.eot)
        elif timestamps:        # half the time with Whisper's timestamp tokens, so it keeps using them
            end = t.timestamp_begin + min(1500, int(round(r["duration"] / 0.02)))
            seq = list(t.sot_sequence) + [t.timestamp_begin] + text + [end, t.eot]
        else:
            seq = list(t.sot_sequence_including_notimestamps) + text + [t.eot]
        first = len(t.sot_sequence) + (0 if timestamps else 1)   # loss from the first text token on
        return seq[:448], first

    def __call__(self, rows, rnd, augment=False):
        if augment and self.speed:
            pairs = [self.sped(r, rnd) for r in rows]
            rows = [r for r, _ in pairs]
            mels = np.stack([m if m is not None else self.mel(r) for r, m in pairs])
        else:
            mels = np.stack([self.mel(r) for r in rows])
        seqs = [self.tokens(r, rnd.random() < self.ts_share) for r in rows]
        L = max(len(s) for s, _ in seqs) - 1
        x = np.full((len(rows), L), self.tok.eot, np.int32)
        y = np.full((len(rows), L), self.tok.eot, np.int32)
        m = np.zeros((len(rows), L), np.float32)
        for i, (s, first) in enumerate(seqs):
            n = len(s) - 1
            x[i, :n] = s[:-1]
            y[i, :n] = s[1:]
            m[i, first - 1:n] = 1
        return mx.array(mels).astype(mx.bfloat16), mx.array(x), mx.array(y), mx.array(m)


def loss_fn(model, mel, x, y, m):
    logits = model.decoder(x, encode(model, mel))[0].astype(mx.float32)
    ce = nn.losses.cross_entropy(logits, y, reduction="none")
    return (ce * m).sum() / m.sum()


def evaluate(model, batcher, rows, bs):
    rnd = random.Random(0)
    tot = n = 0.0
    for i in range(0, len(rows), bs):
        mel, x, y, m = batcher(rows[i:i + bs], rnd)
        logits = model.decoder(x, encode(model, mel))[0].astype(mx.float32)
        ce = (nn.losses.cross_entropy(logits, y, reduction="none") * m).sum()
        mx.eval(ce)
        tot += ce.item()
        n += m.sum().item()
    return tot / n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default="lora-" + datetime.now().strftime("%Y%m%d-%H%M"))
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--steps", type=int, default=0, help="stop after this many steps (a quick trial)")
    ap.add_argument("--batch", type=int, default=4)
    ap.add_argument("--rank", type=int, default=32)
    ap.add_argument("--alpha", type=float, default=64)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--val", type=float, default=0.05)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--clips", action="store_true", help="train on one-sentence clips (lora-1's way) instead of windows")
    ap.add_argument("--test", default="hM2K7jPZGWw",
                    help="recording kept out of training and used to check it (windows mode)")
    ap.add_argument("--ts", type=float, default=0.8, help="share of examples with timestamp tokens")
    ap.add_argument("--checks", type=int, default=2, help="validation checks per pass (the best one is kept)")
    ap.add_argument("--base", default="turbo", help="turbo, small, or a model folder / Hugging Face repo")
    ap.add_argument("--full", action="store_true", help="train every weight instead of LoRA (for small models)")
    ap.add_argument("--teacher", action="store_true", help="also train on teacher.jsonl (lora-4's confident pre-tags)")
    ap.add_argument("--speed", type=float, default=0.0, help="speed/pitch change for half the windows, e.g. 0.1")
    args = ap.parse_args()
    out = MODELS / args.name
    out.mkdir(parents=True, exist_ok=True)
    mx.random.seed(args.seed)

    base = BASES.get(args.base, args.base)
    model = load_model(base, dtype=mx.bfloat16)
    model.set_dtype(mx.bfloat16)
    tok = get_tokenizer(True, num_languages=model.num_languages, language="el", task="transcribe")
    log = lambda s: print(s, file=sys.stderr, flush=True)
    if args.clips:
        train, val = load_rows(args.val, args.seed)
    else:
        train, val = load_windows(args.test)
        assert val, f"no approved recording matching --test {args.test}"
        val = random.Random(0).sample(val, min(64, len(val)))
        segs = sorted(s['end'] - s['start'] for r in train for s in r.get('segs', []))
        log(f"windows: {sum('segs' in r for r in train)} windows with {len(segs)} timed lines (median {segs[len(segs) // 2]:.1f} s), "
            f"{sum(1 for r in train if r.get('nots'))} hymn clips as text only; "
            f"checking on {args.test}, which is left out of training")
    if args.teacher:
        tw = load_teacher(args.test)
        train += tw
        log(f"teacher pool: {len(tw)} windows ({sum(r['duration'] for r in tw) / 3600:.2f} h) "
            f"from {len({r['recording'] for r in tw})} services")
    recs = sorted({r["recording"] for r in train})
    log(f"{len(train)} training examples ({sum(r['duration'] for r in train) / 3600:.2f} h), {len(val)} kept aside to check, "
        f"from {len(recs)} recordings")
    batcher = Batcher(model, tok)
    batcher.ts_share = args.ts
    batcher.speed = args.speed

    t0 = time.time()
    base_val = evaluate(model, batcher, val, args.batch)
    log(f"validation loss before training: {base_val:.3f} ({time.time() - t0:.0f} s)")

    if args.full:
        model.unfreeze()
        model.freeze(recurse=False, keys=["alignment_heads"])     # which heads give word timings: fixed
        checkpoint_encoder(model)        # without it a full fine-tune of small peaks at ~17 GB and swaps
        n_train = sum(v.size for _, v in tree_flatten(model.trainable_parameters()))
        log(f"full fine-tune: {n_train / 1e6:.1f} M trainable parameters")
    else:
        add_lora(model, args.rank, args.alpha)
        n_train = sum(v.size for _, v in tree_flatten(model.trainable_parameters()))
        log(f"LoRA: {n_train / 1e6:.1f} M trainable parameters (rank {args.rank})")

    steps_per_epoch = math.ceil(len(train) / args.batch)
    total = args.steps or int(steps_per_epoch * args.epochs)
    warm = min(50, total // 10 + 1)
    sched = optim.join_schedules([optim.linear_schedule(1e-7, args.lr, warm),
                                  optim.cosine_decay(args.lr, max(1, total - warm), args.lr * 0.05)], [warm])
    opt = optim.AdamW(learning_rate=sched, weight_decay=0.01)
    step_fn = nn.value_and_grad(model, loss_fn)

    rnd = random.Random(args.seed)
    order = []
    hist = []
    every = max(1, steps_per_epoch // max(1, args.checks))
    best = (base_val, 0, {k: mx.array(p) for k, p in tree_flatten(model.trainable_parameters())})   # step 0 = the stock model
    t0 = time.time()
    for step in range(1, total + 1):
        if not order:
            order = train[:]
            rnd.shuffle(order)
        batch, order = order[:args.batch], order[args.batch:]
        mel, x, y, m = batcher(batch, rnd, augment=True)
        loss, grads = step_fn(model, mel, x, y, m)
        opt.update(model, grads)
        mx.eval(model.trainable_parameters(), opt.state, loss)
        hist.append(loss.item())
        if step % 10 == 0 or step == total:
            dt = (time.time() - t0) / step
            log(f"step {step}/{total}  loss {np.mean(hist[-10:]):.3f}  {dt:.2f} s/step  "
                f"~{(total - step) * dt / 60:.0f} min left  peak memory {mx.get_peak_memory() / 2**30:.1f} GB")
        if step % every == 0 or step == total:
            v = evaluate(model, batcher, val, args.batch)
            mark = ""
            if v < best[0]:
                best = (v, step, {k: mx.array(p) for k, p in tree_flatten(model.trainable_parameters())})
                mark = "  (best so far)"
            log(f"  pass {step / steps_per_epoch:.1f}: validation loss {v:.3f}{mark}")

    final_val, best_step, params = best
    model.update(tree_unflatten(list(params.items())))
    log(f"validation loss after training: {final_val:.3f} at step {best_step} of {total} (before: {base_val:.3f})")

    if not args.full:
        adapters = {k: v for k, v in tree_flatten(model.trainable_parameters())}
        mx.save_safetensors(str(out / "adapters.safetensors"), adapters)
        merge_lora(model)
    stock, base_dir = base_weights(base)
    weights = {k: v.astype(mx.float16) if mx.issubdtype(v.dtype, mx.floating) else v
               for k, v in tree_flatten(model.parameters()) if k in stock}
    weights["alignment_heads"] = stock["alignment_heads"]       # which heads give word timings: unchanged
    assert len(weights) == len(stock), sorted(set(stock) - set(weights))[:5]
    mx.save_safetensors(str(out / "weights.safetensors"), weights)
    cfg = json.loads((base_dir / "config.json").read_text())
    (out / "config.json").write_text(json.dumps(cfg, indent=1))
    (out / "train.json").write_text(json.dumps({
        "base": base, "full": args.full, "created": datetime.now(timezone.utc).isoformat(timespec="seconds"), "args": vars(args),
        "train_examples": len(train), "val_examples": len(val), "best_step": best_step, "hours": round(sum(r["duration"] for r in train) / 3600, 3),
        "recordings": recs, "val_loss_before": base_val, "val_loss_after": final_val,
        "minutes": round((time.time() - t0) / 60, 1), "loss_history": hist[::5]}, ensure_ascii=False, indent=1))
    log(f"saved {out}")


if __name__ == "__main__":
    main()
