#!/usr/bin/env python3
"""Exports a YOLO model to OpenVINO and puts it in ai/models/.

    python ai/tools/export_model.py                      # yolo11n, FP16
    python ai/tools/export_model.py --weights best.pt    # our fine-tuned model
    python ai/tools/export_model.py --int8 --data coco8.yaml

Needs the training packages: pip install -r requirements-dev.txt
"""
from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / "models"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default="yolo11n.pt", help="Ultralytics weights (.pt) or a model name")
    ap.add_argument("--imgsz", type=int, default=640)
    ap.add_argument("--int8", action="store_true", help="INT8 quantisation (needs --data and nncf)")
    ap.add_argument("--data", default=None, help="dataset YAML used to calibrate INT8")
    args = ap.parse_args()

    import openvino as ov
    from ultralytics import YOLO

    MODELS.mkdir(parents=True, exist_ok=True)
    weights = Path(args.weights)
    if not weights.is_file():
        weights = MODELS / weights.name  # downloaded here on first use, ignored by git
    model = YOLO(str(weights))
    kwargs = {"format": "openvino", "imgsz": args.imgsz, "half": not args.int8}
    if args.int8:
        kwargs.update(int8=True, data=args.data)
    exported = Path(model.export(**kwargs))

    target = MODELS / exported.name
    if exported.resolve() != target.resolve():
        shutil.rmtree(target, ignore_errors=True)
        shutil.move(str(exported), str(target))

    # DL Streamer's gvadetect reads the model type from the model file itself.
    xml = next(target.glob("*.xml"))
    ov_model = ov.Core().read_model(str(xml))
    ov_model.set_rt_info("yolo_v11", ["model_info", "model_type"])
    tmp = target / "_tagged.xml"
    ov.save_model(ov_model, str(tmp), compress_to_fp16=False)
    del ov_model
    tmp.replace(xml)
    (target / "_tagged.bin").replace(xml.with_suffix(".bin"))

    print("Model ready: %s" % xml)
    print("Set detector.model in config/default.yaml if the name changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
