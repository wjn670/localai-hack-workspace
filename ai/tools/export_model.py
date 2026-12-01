#!/usr/bin/env python3
"""Exports a YOLO model to OpenVINO and puts it in ai/models/<name>_openvino_model/<name>.xml.

    python ai/tools/export_model.py                                     # yolo11n, 640, FP16
    python ai/tools/export_model.py --imgsz 960 --name yolo11n_960      # bigger input: far vehicles
    python ai/tools/export_model.py --imgsz 960 --int8 --data datasets/ev_v6_run.yaml --name yolo11n_960_int8
    python ai/tools/export_model.py --weights runs/ev_v6/weights/best.pt --name ev_v6   # our model

INT8 (Intel NNCF) is ~2x faster on the Intel iGPU/NPU at almost the same accuracy; it needs a
dataset YAML whose images are used to calibrate. Needs: pip install -r requirements-dev.txt
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
from pathlib import Path

MODELS = Path(__file__).resolve().parents[1] / "models"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--weights", default="yolo11n.pt", help="Ultralytics weights (.pt) or a model name")
    ap.add_argument("--imgsz", type=int, default=640, help="input size; larger finds far vehicles, costs speed")
    ap.add_argument("--int8", action="store_true", help="INT8 quantisation with NNCF (needs --data)")
    ap.add_argument("--data", default=None, help="dataset YAML whose images calibrate INT8")
    ap.add_argument("--name", default=None, help="output name (default: the weights' name)")
    args = ap.parse_args()
    if args.int8 and not args.data:
        ap.error("--int8 needs --data (a dataset YAML with images for calibration)")

    import openvino as ov
    from ultralytics import YOLO

    MODELS.mkdir(parents=True, exist_ok=True)
    weights = Path(args.weights)
    if not weights.is_file():
        weights = MODELS / weights.name  # downloaded here on first use, ignored by git
    name = args.name or weights.stem

    # Export from a copy in a temporary folder, so an existing model is never half-overwritten.
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / (name + ".pt")
        shutil.copy(weights, src)
        model = YOLO(str(src))
        kwargs = {"format": "openvino", "imgsz": args.imgsz, "half": not args.int8}
        if args.int8:
            kwargs.update(int8=True, data=args.data)
        exported = Path(model.export(**kwargs))

        target = MODELS / (name + "_openvino_model")
        shutil.rmtree(target, ignore_errors=True)
        shutil.move(str(exported), str(target))

    # DL Streamer's gvadetect reads the model type from the model file itself.
    xml = next(target.glob("*.xml"))
    if xml.stem != name:
        xml.rename(target / (name + ".xml"))
        xml.with_suffix(".bin").rename(target / (name + ".bin"))
        xml = target / (name + ".xml")
    ov_model = ov.Core().read_model(str(xml))
    ov_model.set_rt_info("yolo_v11", ["model_info", "model_type"])
    tagged = target / "_tagged.xml"
    ov.save_model(ov_model, str(tagged), compress_to_fp16=False)
    del ov_model
    tagged.replace(xml)
    (target / "_tagged.bin").replace(xml.with_suffix(".bin"))

    print("Model ready: %s" % xml.relative_to(MODELS.parents[1]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
