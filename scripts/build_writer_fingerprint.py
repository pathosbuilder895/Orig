"""Build the folder that WRITER_FINGERPRINT_DIR names: an 8-bit copy of LUAR-MUD.

    python scripts/build_writer_fingerprint.py OUT_DIR

Run it on a workstation in its own environment, never on the server: it needs torch,
transformers (4.57), einops, onnx and onnxruntime, about 3 GB of memory and a 330 MB
download from huggingface.co. Writes model.onnx (82 MB), head.npz and tokenizer.json.
The app needs only requirements-fingerprint.txt to use them, and checks them against a
recorded sentence (original/data/writer_fingerprint_v1.json) before trusting them.

The model's code runs from the pinned revision below. Its license tag is Apache 2.0;
what that does and does not settle is in docs/research/2026-12-30-writer-fingerprint.md.
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

REPO, REVISION = "rrivera1849/LUAR-MUD", "e4f6f815a47bf32cf555229011387a3d467a4162"


def main(out: Path) -> None:
    import numpy as np
    import torch
    from onnxruntime.quantization import QuantType, quantize_dynamic
    from transformers import AutoModel, AutoTokenizer

    out.mkdir(parents=True, exist_ok=True)
    net = AutoModel.from_pretrained(
        REPO, revision=REVISION, trust_remote_code=True, attn_implementation="eager"
    ).eval()
    tokenizer = AutoTokenizer.from_pretrained(REPO, revision=REVISION)
    tokenizer.backend_tokenizer.save(str(out / "tokenizer.json"))

    class Pieces(torch.nn.Module):
        """One row per 32-token piece: the mean of its token states."""

        def __init__(self) -> None:
            super().__init__()
            self.net = net.transformer

        def forward(self, input_ids, attention_mask):
            states = self.net(input_ids=input_ids, attention_mask=attention_mask).last_hidden_state
            on = attention_mask.unsqueeze(-1).to(states.dtype)
            return (states * on).sum(1) / on.sum(1).clamp(min=1e-9)

    with tempfile.TemporaryDirectory() as tmp:
        full = str(Path(tmp) / "pieces.onnx")
        names = ["input_ids", "attention_mask"]
        torch.onnx.export(
            Pieces(),
            (torch.randint(5, 1000, (3, 34)), torch.ones(3, 34, dtype=torch.long)),
            full,
            input_names=names,
            output_names=["pieces"],
            dynamic_axes={n: {0: "n"} for n in [*names, "pieces"]},
            opset_version=17,
            dynamo=False,
        )
        quantize_dynamic(
            full, str(out / "model.onnx"), weight_type=QuantType.QInt8, per_channel=True
        )
    np.savez(
        out / "head.npz",
        weight=net.linear.weight.detach().numpy(),
        bias=net.linear.bias.detach().numpy(),
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(Path(sys.argv[1]))
