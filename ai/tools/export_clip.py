#!/usr/bin/env python3
"""One-time export of the "does this look like an emergency vehicle?" model (ai/evd/looks.py).

    pip install open_clip_torch      # only here, once; the pipeline itself needs only OpenVINO
    python ai/tools/export_clip.py   # -> ai/models/clip_vitb32/ (image model + text vectors)

A ready-made OpenCLIP ViT-B/32 (LAION-2B weights, MIT licence), no training. Its image half goes to
OpenVINO (FP16, ~176 MB, too big for git: the folder is copied to the team share). The text half is
only needed to turn the descriptions below into vectors, so those are saved once (text.npz) and the
pipeline never runs a text model. Changing a description = run this again.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "ai" / "models" / "clip_vitb32"

# Fixed before the review-mark tests (review marks, 2026-12-01): 0.875 vehicle AUC on day clips,
# 0.80 / 0.92 (duplicate marks fixed) on round 3 that it had never seen.
EMERGENCY = ["an ambulance", "a fire truck", "a fire engine", "a police car", "a police van",
             "an emergency vehicle with a light bar on the roof", "an ambulance with flashing lights",
             "a police car with flashing blue lights"]
ORDINARY = ["a car", "a sedan", "an SUV", "a van", "a delivery van", "a pickup truck", "a truck", "a lorry",
            "a bus", "a taxi", "a motorcycle", "a road with traffic"]
TEMPLATE = "a dashcam photo of %s"


def main() -> int:
    import open_clip
    import openvino as ov
    import torch

    model, _, _ = open_clip.create_model_and_transforms("ViT-B-32", pretrained="laion2b_s34b_b79k")
    model.eval()
    tokenizer = open_clip.get_tokenizer("ViT-B-32")
    with torch.no_grad():
        text = model.encode_text(tokenizer([TEMPLATE % p for p in EMERGENCY + ORDINARY]))
        text = (text / text.norm(dim=-1, keepdim=True)).numpy().astype(np.float32)

    class Image(torch.nn.Module):
        def __init__(self, visual):
            super().__init__()
            self.visual = visual

        def forward(self, x):
            f = self.visual(x)
            return f / f.norm(dim=-1, keepdim=True)

    OUT.mkdir(parents=True, exist_ok=True)
    ov_model = ov.convert_model(Image(model.visual), example_input=torch.zeros(1, 3, 224, 224),
                                input=[(-1, 3, 224, 224)])
    ov.save_model(ov_model, str(OUT / "clip_image.xml"), compress_to_fp16=True)
    np.savez(OUT / "text.npz", vectors=text, emergency=len(EMERGENCY),
             names=np.array(EMERGENCY + ORDINARY), scale=np.float32(100.0))
    print("saved %s (image model + %d text vectors, first %d = emergency)" % (OUT, len(text), len(EMERGENCY)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
