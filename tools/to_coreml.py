#!/usr/bin/env python3
"""Convert a Whisper model trained here (MLX, ~/Lalia/LaliaData/models/<name>) for the iPhone (WhisperKit, Core ML).

  tools/.venv-coreml/bin/python tools/to_coreml.py ~/Lalia/LaliaData/models/small-1
  tools/.venv-coreml/bin/python tools/to_coreml.py --check      # stock MLX small → must equal openai/whisper-small

Steps:
  1. MLX weights → a Hugging Face checkpoint (<model>/hf), with OpenAI's tokenizer and settings for its size.
  2. whisperkittools converts that to Core ML (<model>/coreml/*.mlpackage) and tests it against PyTorch.
  3. Xcode's coremlcompiler compiles each package to .mlmodelc, which is what WhisperKit loads.
     (xcode-select points at the Command Line Tools, which lack it, so Xcode's own folder is used.)

Runs in tools/.venv-coreml (whisperkittools pins its own torch and transformers):
  /opt/homebrew/bin/python3.11 -m venv tools/.venv-coreml
  tools/.venv-coreml/bin/pip install git+https://github.com/argmaxinc/whisperkittools
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import torch

XCODE = "/Applications/Xcode.app/Contents/Developer"
# MLX's model size (n_audio_layer, n_audio_state) → the OpenAI checkpoint with the same shape
SIZES = {(4, 384): "openai/whisper-tiny", (6, 512): "openai/whisper-base", (12, 768): "openai/whisper-small",
         (24, 1024): "openai/whisper-medium"}


def load_mlx(folder):
    folder = Path(folder)
    cfg = json.loads((folder / "config.json").read_text())
    f = folder / "weights.safetensors"
    if f.exists():
        from safetensors.numpy import load_file
        w = load_file(str(f))
    else:
        w = dict(np.load(folder / "weights.npz"))
    return cfg, w


def hf_name(k):
    """MLX whisper parameter name → Hugging Face WhisperForConditionalGeneration name (None: not stored there)."""
    if k == "alignment_heads":
        return None
    p = k.split(".")
    side = p[0]                                   # encoder / decoder
    if p[1] == "blocks":
        n, rest = p[2], p[3:]
        sub = {"attn": "self_attn", "cross_attn": "encoder_attn"}.get(rest[0])
        if sub:
            proj = {"query": "q_proj", "key": "k_proj", "value": "v_proj", "out": "out_proj"}[rest[1]]
            return f"model.{side}.layers.{n}.{sub}.{proj}.{rest[2]}"
        ln = {"attn_ln": "self_attn_layer_norm", "cross_attn_ln": "encoder_attn_layer_norm",
              "mlp_ln": "final_layer_norm", "mlp1": "fc1", "mlp2": "fc2"}[rest[0]]
        return f"model.{side}.layers.{n}.{ln}.{rest[1]}"
    top = {"conv1": "conv1", "conv2": "conv2", "ln_post": "layer_norm", "ln": "layer_norm",
           "token_embedding": "embed_tokens", "positional_embedding": "embed_positions"}[p[1]]
    if p[1] == "positional_embedding":
        return f"model.{side}.embed_positions.weight"
    return f"model.{side}.{top}.{p[-1]}"


def to_hf(mlx_folder, out):
    from transformers import WhisperForConditionalGeneration, WhisperProcessor, GenerationConfig
    cfg, w = load_mlx(mlx_folder)
    ref = SIZES[(cfg["n_audio_layer"], cfg["n_audio_state"])]
    model = WhisperForConditionalGeneration.from_pretrained(ref, torch_dtype=torch.float32)
    sd = model.state_dict()
    done = set()
    for k, v in w.items():
        name = hf_name(k)
        if name is None:
            continue
        v = np.asarray(v, dtype=np.float32)
        if ".conv" in name and name.endswith("weight"):
            v = v.transpose(0, 2, 1)              # MLX conv (out, k, in) → PyTorch (out, in, k)
        assert sd[name].shape == v.shape, (k, name, sd[name].shape, v.shape)
        sd[name] = torch.from_numpy(v)
        done.add(name)
    # Not in MLX's file: the encoder's fixed sinusoid positions (kept from OpenAI) and the output
    # projection, which is tied to the token embedding.
    left = set(sd) - done - {"model.encoder.embed_positions.weight", "proj_out.weight"}
    assert not left, sorted(left)[:5]
    model.load_state_dict(sd)
    model.tie_weights()
    out = Path(out)
    model.save_pretrained(out, safe_serialization=True)
    WhisperProcessor.from_pretrained(ref).save_pretrained(out)
    GenerationConfig.from_pretrained(ref).save_pretrained(out)
    if not (out / "tokenizer.json").exists():     # the fast tokenizer, which WhisperKit reads
        from huggingface_hub import hf_hub_download
        shutil.copy(hf_hub_download(ref, "tokenizer.json"), out / "tokenizer.json")
    return out, ref


def check():
    """Stock MLX small, converted, must give OpenAI's own whisper-small weights back."""
    from huggingface_hub import snapshot_download
    from transformers import WhisperForConditionalGeneration
    tmp = Path(os.environ.get("TMPDIR", "/tmp")) / "lalia-coreml-check"
    out, ref = to_hf(snapshot_download("mlx-community/whisper-small-mlx"), tmp)
    a = WhisperForConditionalGeneration.from_pretrained(out).state_dict()
    b = WhisperForConditionalGeneration.from_pretrained(ref).state_dict()
    worst = max(((a[k].float() - b[k].float()).abs().max().item(), k) for k in b)
    print(f"largest difference from {ref}: {worst[0]:.2e} ({worst[1]})")
    assert worst[0] < 2e-3, "conversion doesn't reproduce OpenAI's weights"
    print("ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("model", nargs="?", help="MLX model folder (config.json + weights)")
    ap.add_argument("--check", action="store_true", help="check the MLX → Hugging Face step on stock whisper-small")
    args = ap.parse_args()
    if args.check:
        return check()
    src = Path(args.model).expanduser()
    hf, ref = to_hf(src, src / "hf")
    print(f"Hugging Face checkpoint: {hf} (shape of {ref})", file=sys.stderr)
    coreml = src / "coreml"
    gen = Path(sys.executable).parent / "whisperkit-generate-model"
    # The generator names its output folder after the model path, with "/" → "_".
    env = dict(os.environ, DEVELOPER_DIR=XCODE)
    subprocess.run([str(gen), "--model-version", str(hf), "--output-dir", str(coreml)], check=False, env=env)
    raw = coreml / str(hf).replace("/", "_")
    assert raw.exists(), f"no Core ML output in {coreml}"
    made = coreml / src.name                  # what the app loads: <model>/coreml/<name>
    if made.exists():
        shutil.rmtree(made)
    raw.rename(made)
    for pkg in sorted(made.glob("*.mlpackage")):
        target = made / (pkg.stem + ".mlmodelc")
        if target.exists():
            shutil.rmtree(target)
        subprocess.run(["xcrun", "coremlcompiler", "compile", str(pkg), str(made)], check=True, env=env,
                       stdout=subprocess.DEVNULL)
    # settings and tokenizer beside the models, so WhisperKit loads everything offline from this folder
    for f in ("config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json",
              "vocab.json", "merges.txt", "added_tokens.json", "special_tokens_map.json",
              "normalizer.json", "preprocessor_config.json"):
        if (hf / f).exists():
            shutil.copy(hf / f, made / f)
    print(f"Core ML model for WhisperKit: {made}", file=sys.stderr)


if __name__ == "__main__":
    main()
