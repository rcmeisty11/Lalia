#!/usr/bin/env python3
"""LineFit: the companion Core ML model Live uses to ask "how well does each of these lines fit the sound?"

  tools/.venv-coreml/bin/python tools/fit_coreml.py ~/Lalia/LaliaData/models/small-2 clip.wav   # any 16 kHz mono clip of 40 s or more, to check it with

The listening model's decoder without its word-by-word cache: 8 lines of up to 36 tokens in one go, sharing the encoder's output.
Input: tokens (8, 36) Int32; encoder_output_embeds (1, 768, 1, 1500), as WhisperKit's AudioEncoder gives it.
Output: scores (8, 35): log-probability of each next token. Writes <model>/coreml/<name>/LineFit.mlmodelc.
"""
import os, subprocess, sys, time
from pathlib import Path
import coremltools as ct, numpy as np, torch
from transformers import WhisperForConditionalGeneration
B, L = 8, 36
KEEP = 1500           # all of the encoder's frames: leaving out the blank ones after the 10 s of sound (520) halved the clear fits
src = Path(sys.argv[1]).expanduser()
m = WhisperForConditionalGeneration.from_pretrained(src / "hf", attn_implementation="eager", torch_dtype=torch.float32).eval()


class Fit(torch.nn.Module):
    def __init__(s, m):
        super().__init__(); s.d = m.model.decoder; s.register_buffer("mask", torch.full((L - 1, L - 1), -1e4).triu(1)[None, None])

    def forward(s, tokens, enc):
        e = enc[:, :, 0, :KEEP].transpose(1, 2)            # once for all eight lines, not eight times
        tokens = tokens.long()
        x = s.d.embed_tokens(tokens[:, :-1]) + s.d.embed_positions.weight[: L - 1]
        for l in s.d.layers:
            h = l.self_attn_layer_norm(x); x = x + att(l.self_attn, h, h, s.mask)
            x = x + att(l.encoder_attn, l.encoder_attn_layer_norm(x), e, None)
            x = x + l.fc2(torch.nn.functional.gelu(l.fc1(l.final_layer_norm(x))))
        x = s.d.layer_norm(x)
        lo = torch.nn.functional.linear(x, s.d.embed_tokens.weight)
        top = lo.max(-1, keepdim=True).values
        return (x * s.d.embed_tokens(tokens[:, 1:])).sum(-1) - top.squeeze(-1) - torch.exp(lo - top).sum(-1).log()


def att(a, x, kv, mask):
    n, d = a.num_heads, a.embed_dim // a.num_heads
    f = lambda t: t.reshape(t.shape[0], -1, n, d).transpose(1, 2)
    w = torch.matmul(f(a.q_proj(x)) * d ** -0.5, f(a.k_proj(kv)).transpose(2, 3))
    if mask is not None: w = w + mask
    return a.out_proj(torch.matmul(torch.softmax(w, -1), f(a.v_proj(kv))).transpose(1, 2).reshape(B, -1, a.embed_dim))


f = Fit(m).eval(); tok = torch.randint(0, 50000, (B, L), dtype=torch.int32); 
import wave
from transformers import WhisperProcessor
pr = WhisperProcessor.from_pretrained(src / "hf"); w = wave.open(sys.argv[2]); w.setpos(16000 * 30); x = np.frombuffer(w.readframes(160000), np.int16).astype(np.float32) / 32768
with torch.no_grad(): enc = m.model.encoder(pr(x, sampling_rate=16000, return_tensors="pt").input_features).last_hidden_state.transpose(1, 2)[:, :, None]
text = ["Ἐν εἰρήνῃ τοῦ Κυρίου δεηθῶμεν.", "Ὑπὲρ τῆς ἄνωθεν εἰρήνης καὶ τῆς σωτηρίας τῶν ψυχῶν ἡμῶν", "Ἀντιλαβοῦ, σῶσον, ἐλέησον καὶ διαφύλαξον ἡμᾶς, ὁ Θεός", "Οἱ τὰ Χερουβὶμ μυστικῶς εἰκονίζοντες"] * 2
sot = [50258, 50281, 50359, 50363]; ids = [(sot + pr.tokenizer(" " + t, add_special_tokens=False).input_ids + [50257] * L)[:L] for t in text]; tok = torch.tensor(ids, dtype=torch.int32)
with torch.no_grad():
    y = f(tok, enc); hf = m(decoder_input_ids=tok[:, :-1].long(), encoder_outputs=(enc.squeeze(2).transpose(1, 2).expand(B, -1, -1),)).logits.log_softmax(-1).gather(-1, tok[:, 1:, None].long()).squeeze(-1)
    print("same as the original decoder within", float((y - hf).abs().max()), "mean", float((y - hf).abs().mean())); t = torch.jit.trace(f, (tok, enc))
c = ct.convert(t, inputs=[ct.TensorType("tokens", tok.shape, dtype=np.int32), ct.TensorType("encoder_output_embeds", enc.shape, dtype=np.float16)],
               outputs=[ct.TensorType("scores", dtype=np.float16)], minimum_deployment_target=ct.target.iOS17, compute_precision=ct.precision.FLOAT16)
import coremltools.optimize.coreml as cto
c = cto.linear_quantize_weights(c, cto.OptimizationConfig(global_config=cto.OpLinearQuantizerConfig(mode="linear_symmetric")))   # 8-bit weights: half the size
out = src / "coreml" / src.name; pkg = Path(os.environ.get("TMPDIR", "/tmp")) / "LineFit.mlpackage"; c.save(str(pkg))
for u in ("ALL", "CPU_AND_GPU", "CPU_AND_NE"):
    k = ct.models.MLModel(str(pkg), compute_units=getattr(ct.ComputeUnit, u)); i = {"tokens": tok.numpy(), "encoder_output_embeds": enc.numpy().astype(np.float16)}; k.predict(i); t0 = time.time()
    for _ in range(3): p = k.predict(i)["scores"]
    print(u, f"{(time.time() - t0) / 3:.3f} s for 8 lines; mean difference {np.abs(p - y.numpy()).mean():.3f}", flush=True)
subprocess.run(["rm", "-rf", str(out / "LineFit.mlmodelc")]); subprocess.run(["xcrun", "coremlcompiler", "compile", str(pkg), str(out)], check=True, stdout=subprocess.DEVNULL, env=dict(os.environ, DEVELOPER_DIR="/Applications/Xcode.app/Contents/Developer"))
print(subprocess.run(["du", "-sh", str(out / "LineFit.mlmodelc")], capture_output=True, text=True).stdout)
