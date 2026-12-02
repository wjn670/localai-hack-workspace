#!/usr/bin/env python3
"""Download and build `ev_external_v1` (224x224 real-world EV & hard-negative dataset) + `manako_yolov11n_ev`.

Sources combined (zero toy-car Roboflow sets, zero synthetic Unity sets):
  1. Google Open Images V7 (`validation` + `test`, strictly `IsDepiction=0, IsGroupOf=0` = real photos only):
     - Exact bounding-box crops (+10% margin) for `Ambulance`, `Police car`/`Police van` (human-verified image
       label + single/dominant vehicle box), `Fire apparatus` (human-verified + dominant truck/vehicle box),
       and hard-negative street boxes (`Bus`, `Truck`, `Van`, `Taxi`, `Car`).
  2. Hugging Face `shravya11/ambulance-images` (CC-BY-4.0): real `ambulance` vs `noambulance` street scenes.
  3. Hugging Face `mlnomad/imnet1k_*` vehicle subsets: `ambulance`, `fire_engine`, `police_van`,
     `tow_truck`, `snowplow`, `garbage_truck` (`amber_work`), `school_bus`, and ordinary road vehicles
     (`pickup`, `minivan`, `moving_van`, `cab`, `station_wagon`, `jeep`, `trailer_truck`, `sports_car`).
  4. Hugging Face `manako/Detect-emergency-vehicles-detection` (`weights.onnx` YOLOv11n, 10.6 MB).

Outputs:
  - `datasets/ev_external_v1/` -> `datasets/ev_external_v1.tar.gz` (ready for `yolo classify train`)
  - `eval/ev_external_v1_manifest.jsonl`
  - `datasets/manako_yolov11n_ev.tar.gz`
"""
from __future__ import annotations

import collections
import concurrent.futures
import csv
import hashlib
import io
import json
import shutil
import ssl
import tarfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import certifi
import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "datasets" / "ev_external_v1"
TAR_PATH = ROOT / "datasets" / "ev_external_v1.tar.gz"
MANAKO_DIR = ROOT / "datasets" / "manako_yolov11n_ev"
MANAKO_TAR = ROOT / "datasets" / "manako_yolov11n_ev.tar.gz"
MANIFEST_GIT = ROOT / "eval" / "ev_external_v1_manifest.jsonl"

CTX = ssl.create_default_context(cafile=certifi.where())
UA = {"User-Agent": "Mozilla/5.0"}
CROP_SIZE = 224
MARGIN = 0.10


def fetch_bytes(url: str, timeout: int = 30) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout, context=CTX) as r:
        return r.read()


def decode_img(data: bytes) -> Optional[np.ndarray]:
    arr = np.frombuffer(data, dtype=np.uint8)
    if arr.size == 0:
        return None
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None or img.shape[0] < 36 or img.shape[1] < 36:
        return None
    return img


def resize_224(img: np.ndarray) -> np.ndarray:
    return cv2.resize(img, (CROP_SIZE, CROP_SIZE), interpolation=cv2.INTER_AREA)


def det_split(uid: str, val_ratio: float = 0.15) -> str:
    h = int(hashlib.md5(uid.encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    return "val" if h < val_ratio else "train"


def collect_open_images_tasks() -> List[dict]:
    """Build download+crop tasks from Open Images V7 validation & test splits (`IsDepiction=0`)."""
    print("Fetching Open Images metadata CSVs...", flush=True)
    # MIDs
    AMBULANCE = "/m/012n7d"
    POLICE_LABELS = {"/m/04qvtq", "/m/03wc5wd", "/m/0c_zfj"}  # Police car, Police van, Crown Vic Interceptor
    FIRE_LABELS = {"/m/012ndj"}  # Fire apparatus
    VEH_BOX_MIDS = {"/m/0k4j", "/m/0h2r6", "/m/07r04", "/m/01prls", "/m/07yv9", "/m/01bjv", "/m/0pg52"}
    NEG_MAP = {
        "/m/01bjv": ("civilian", "oid_bus", 130),
        "/m/07r04": ("civilian", "oid_truck", 180),
        "/m/0h2r6": ("civilian", "oid_van", 180),
        "/m/0pg52": ("civilian", "oid_taxi", 130),
        "/m/0k4j": ("civilian", "oid_car", 250),
    }

    tasks: List[dict] = []
    neg_counts = collections.Counter()

    for oi_split in ("validation", "test"):
        lbl_url = f"https://storage.googleapis.com/openimages/v5/{oi_split}-annotations-human-imagelabels.csv"
        box_url = f"https://storage.googleapis.com/openimages/v5/{oi_split}-annotations-bbox.csv"

        lbl_txt = fetch_bytes(lbl_url, timeout=90).decode("utf-8")
        police_imgs, fire_imgs, any_ev_imgs = set(), set(), set()
        for row in csv.DictReader(io.StringIO(lbl_txt)):
            mid, conf = row["LabelName"], row["Confidence"]
            iid = row["ImageID"]
            if conf == "1":
                if mid in POLICE_LABELS:
                    police_imgs.add(iid)
                    any_ev_imgs.add(iid)
                elif mid in FIRE_LABELS:
                    fire_imgs.add(iid)
                    any_ev_imgs.add(iid)
                elif mid == AMBULANCE:
                    any_ev_imgs.add(iid)

        box_txt = fetch_bytes(box_url, timeout=120).decode("utf-8")
        ev_boxes_by_img: Dict[str, List[Tuple[str, float, List[float]]]] = collections.defaultdict(list)
        amb_direct = []
        neg_candidates = []

        for row in csv.DictReader(io.StringIO(box_txt)):
            if row.get("IsDepiction") == "1" or row.get("IsGroupOf") == "1":
                continue
            iid = row["ImageID"]
            mid = row["LabelName"]
            xmin, xmax = float(row["XMin"]), float(row["XMax"])
            ymin, ymax = float(row["YMin"]), float(row["YMax"])
            area = (xmax - xmin) * (ymax - ymin)
            if xmax - xmin < 0.06 or ymax - ymin < 0.06:
                continue

            if mid == AMBULANCE:
                amb_direct.append((iid, [xmin, ymin, xmax, ymax]))
                any_ev_imgs.add(iid)
            elif iid in police_imgs and mid in VEH_BOX_MIDS and area >= 0.04:
                ev_boxes_by_img[iid].append(("police_vehicle", area, [xmin, ymin, xmax, ymax]))
            elif iid in fire_imgs and mid in VEH_BOX_MIDS and area >= 0.04:
                ev_boxes_by_img[iid].append(("fire_engine", area, [xmin, ymin, xmax, ymax]))
            elif iid not in any_ev_imgs and mid in NEG_MAP and area >= 0.04:
                neg_candidates.append((mid, iid, [xmin, ymin, xmax, ymax]))

        for idx, (iid, nb) in enumerate(amb_direct):
            tasks.append({
                "uid": f"oid_{oi_split}_amb_{iid}_{idx}",
                "url": f"https://s3.amazonaws.com/open-images-dataset/{oi_split}/{iid}.jpg",
                "norm_box": nb,
                "class": "ambulance",
                "tag": "oid_ambulance",
                "dataset": "open_images_v7",
            })

        # For police_imgs / fire_imgs, take only the largest primary vehicle box (when <= 2 vehicles in scene
        # so we don't accidentally crop a civilian background car in a busy street!)
        for iid, blist in ev_boxes_by_img.items():
            if len(blist) > 2:
                continue
            blist.sort(key=lambda x: -x[1])
            cls_name, _, nb = blist[0]
            tasks.append({
                "uid": f"oid_{oi_split}_{cls_name[:3]}_{iid}",
                "url": f"https://s3.amazonaws.com/open-images-dataset/{oi_split}/{iid}.jpg",
                "norm_box": nb,
                "class": cls_name,
                "tag": f"oid_{cls_name}",
                "dataset": "open_images_v7",
            })

        # Deterministic sample of negative street vehicles
        neg_candidates.sort(key=lambda x: hashlib.md5(f"{x[1]}:{x[2][0]}".encode()).hexdigest())
        seen_neg_img = set()
        for mid, iid, nb in neg_candidates:
            cls_name, tag, cap = NEG_MAP[mid]
            if neg_counts[tag] >= cap or iid in seen_neg_img:
                continue
            seen_neg_img.add(iid)
            neg_counts[tag] += 1
            tasks.append({
                "uid": f"oid_{oi_split}_{tag}_{iid}",
                "url": f"https://s3.amazonaws.com/open-images-dataset/{oi_split}/{iid}.jpg",
                "norm_box": nb,
                "class": cls_name,
                "tag": tag,
                "dataset": "open_images_v7",
            })

    print(f"Open Images tasks queued: {len(tasks)}", flush=True)
    return tasks


def collect_shravya_tasks() -> List[dict]:
    print("Listing shravya11/ambulance-images on Hugging Face...", flush=True)
    tasks: List[dict] = []
    for folder, cls_name, tag, limit in (
        ("ambulance", "ambulance", "hf_shravya_ambulance", 300),
        ("noambulance", "civilian", "hf_shravya_noambulance", 300),
    ):
        url = f"https://huggingface.co/api/datasets/shravya11/ambulance-images/tree/main/{folder}"
        items = json.loads(fetch_bytes(url, timeout=30).decode("utf-8"))
        files = [x["path"] for x in items if x.get("type") == "file" and x["path"].lower().endswith((".jpg", ".jpeg", ".png"))]
        files.sort(key=lambda p: hashlib.md5(p.encode()).hexdigest())
        for i, rel in enumerate(files[:limit]):
            qrel = urllib.parse.quote(rel, safe="/")
            tasks.append({
                "uid": f"shravya_{folder}_{i:04d}",
                "url": f"https://huggingface.co/datasets/shravya11/ambulance-images/resolve/main/{qrel}",
                "norm_box": None,
                "class": cls_name,
                "tag": tag,
                "dataset": "hf_shravya11_ambulance",
            })
    print(f"shravya11 tasks queued: {len(tasks)}", flush=True)
    return tasks


def collect_imnet_tasks() -> List[dict]:
    print("Querying mlnomad ImageNet-1K vehicle subsets via Hugging Face datasets-server...", flush=True)
    specs = [
        ("mlnomad/imnet1k_ambulance", "ambulance", "imnet_ambulance", 250),
        ("mlnomad/imnet1k_fire_engine_fire_truck", "fire_engine", "imnet_fire_engine", 350),
        ("mlnomad/imnet1k_police_van_police_wagon_paddy_wagon_patrol_wagon_wagon_black_Maria", "police_vehicle", "imnet_police_van", 350),
        ("mlnomad/imnet1k_tow_truck_tow_car_wrecker", "amber_work", "imnet_tow_truck", 220),
        ("mlnomad/imnet1k_snowplow_snowplough", "amber_work", "imnet_snowplow", 220),
        ("mlnomad/imnet1k_garbage_truck_dustcart", "amber_work", "imnet_garbage_truck", 160),
        ("mlnomad/imnet1k_school_bus", "school_bus", "imnet_school_bus", 250),
        ("mlnomad/imnet1k_pickup_pickup_truck", "civilian", "imnet_pickup", 110),
        ("mlnomad/imnet1k_minivan", "civilian", "imnet_minivan", 110),
        ("mlnomad/imnet1k_moving_van", "civilian", "imnet_moving_van", 110),
        ("mlnomad/imnet1k_cab_hack_taxi_taxicab", "civilian", "imnet_taxi", 90),
        ("mlnomad/imnet1k_beach_wagon_station_wagon_wagon_estate_car_beach_waggon_station_waggon_waggon", "civilian", "imnet_wagon", 90),
        ("mlnomad/imnet1k_jeep_landrover", "civilian", "imnet_jeep", 90),
        ("mlnomad/imnet1k_trailer_truck_tractor_trailer_trucking_rig_rig_articulated_lorry_semi", "civilian", "imnet_semi_truck", 100),
        ("mlnomad/imnet1k_sports_car_sport_car", "civilian", "imnet_sports_car", 80),
    ]
    tasks: List[dict] = []
    for ds_id, cls_name, tag, want in specs:
        got = 0
        offset = 0
        while got < want:
            length = min(100, want - got)
            qds = urllib.parse.quote(ds_id, safe="")
            api = f"https://datasets-server.huggingface.co/rows?dataset={qds}&config=default&split=train&offset={offset}&length={length}"
            try:
                js = json.loads(fetch_bytes(api, timeout=30).decode("utf-8"))
                rows = js.get("rows", [])
            except Exception as e:
                print(f"  warn {ds_id} offset={offset}: {e}", flush=True)
                break
            if not rows:
                break
            for r in rows:
                src = ((r.get("row") or {}).get("image") or {}).get("src")
                if src:
                    tasks.append({
                        "uid": f"{tag}_{r['row_idx']:04d}",
                        "url": src,
                        "norm_box": None,
                        "class": cls_name,
                        "tag": tag,
                        "dataset": ds_id,
                    })
                    got += 1
            offset += len(rows)
            if len(rows) < length:
                break
        print(f"  {tag}: {got} URLs", flush=True)
    print(f"ImageNet tasks queued: {len(tasks)}", flush=True)
    return tasks


def download_manako_model() -> None:
    print("Downloading manako/Detect-emergency-vehicles-detection (YOLOv11-nano ONNX)...", flush=True)
    if MANAKO_DIR.exists():
        shutil.rmtree(MANAKO_DIR)
    MANAKO_DIR.mkdir(parents=True, exist_ok=True)
    base = "https://huggingface.co/manako/Detect-emergency-vehicles-detection/resolve/main/"
    for fname in ("weights.onnx", "class_names.txt", "model_type.json", "README.md"):
        data = fetch_bytes(base + fname, timeout=120)
        (MANAKO_DIR / fname).write_bytes(data)
    info = """# manako/Detect-emergency-vehicles-detection (YOLOv11-nano ONNX)

Source: https://huggingface.co/manako/Detect-emergency-vehicles-detection
Classes (0..2): `paramedic vehicle`, `police vehicle`, `fire vehicle`

Convert to OpenVINO FP16:
```bash
ovc weights.onnx --compress_to_fp16=True --output_model manako_ev_yolo11n_fp16
```
"""
    (MANAKO_DIR / "CONVERT_OPENVINO.md").write_text(info, encoding="utf-8")
    with tarfile.open(MANAKO_TAR, "w:gz") as t:
        t.add(MANAKO_DIR, arcname="manako_yolov11n_ev")
    print(f"Packed {MANAKO_TAR} ({MANAKO_TAR.stat().st_size / 1e6:.1f} MB)", flush=True)


def process_one(task: dict) -> Optional[dict]:
    try:
        raw = fetch_bytes(task["url"], timeout=25)
        img = decode_img(raw)
        if img is None:
            return None
        h, w = img.shape[:2]
        nb = task["norm_box"]
        if nb is not None:
            x0, y0, x1, y1 = nb[0] * w, nb[1] * h, nb[2] * w, nb[3] * h
            bw, bh = x1 - x0, y1 - y0
            if bw < 36 or bh < 36:
                return None
            mx, my = MARGIN * bw, MARGIN * bh
            cx0, cy0 = max(int(x0 - mx), 0), max(int(y0 - my), 0)
            cx1, cy1 = min(int(x1 + mx), w), min(int(y1 + my), h)
            crop = img[cy0:cy1, cx0:cx1]
        else:
            crop = img
        if crop.size == 0 or crop.shape[0] < 32 or crop.shape[1] < 32:
            return None
        c224 = resize_224(crop)
        split = det_split(task["uid"])
        cls = task["class"]
        rel = f"crops/{split}/{cls}/{task['uid']}.jpg"
        dst = OUT_DIR / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        cv2.imwrite(str(dst), c224, [cv2.IMWRITE_JPEG_QUALITY, 90])
        family_b2 = (
            "ev" if cls in ("ambulance", "police_vehicle", "fire_engine")
            else ("amber_work" if cls == "amber_work" else "civilian")
        )
        return {
            "id": task["uid"],
            "class": cls,
            "family_b2": family_b2,
            "tag": task["tag"],
            "dataset": task["dataset"],
            "split": split,
            "crop": rel,
        }
    except Exception:
        return None


def main() -> int:

    if OUT_DIR.exists():
        shutil.rmtree(OUT_DIR)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    all_tasks = collect_open_images_tasks() + collect_shravya_tasks() + collect_imnet_tasks()
    print(f"Downloading & cropping {len(all_tasks)} images with 20 workers...", flush=True)

    manifest: List[dict] = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=20) as ex:
        for res in ex.map(process_one, all_tasks):
            done += 1
            if res is not None:
                manifest.append(res)
            if done % 500 == 0:
                print(f"  progress: {done}/{len(all_tasks)} (saved {len(manifest)})", flush=True)

    manifest.sort(key=lambda r: (r["split"], r["class"], r["id"]))
    mtext = "\n".join(json.dumps(r, separators=(",", ":")) for r in manifest) + "\n"
    (OUT_DIR / "manifest.jsonl").write_text(mtext, encoding="utf-8")
    MANIFEST_GIT.write_text(mtext, encoding="utf-8")

    by_cls = collections.Counter(r["class"] for r in manifest)
    by_fam = collections.Counter(r["family_b2"] for r in manifest)
    by_ds = collections.Counter(r["dataset"] for r in manifest)
    by_sp = collections.Counter(r["split"] for r in manifest)

    readme = f"""# ev_external_v1 — Real-World Street Emergency & Hard-Negative Vehicle Crops (`224x224`)

100% real photographs (Open Images V7 `IsDepiction=0, IsGroupOf=0` + HuggingFace `shravya11/ambulance-images` + ImageNet-1K vehicle subsets). **Zero toy-car Roboflow sets, zero synthetic Unity sets.**

## Summary
- Total `224x224` JPEG crops: **{len(manifest)}** (`train`: {by_sp['train']}, `val`: {by_sp['val']})
- 6-way classes (`crops/<split>/<class>/*.jpg`, ready for `yolo classify train`):
  `{dict(by_cls)}`
- 3-way B2 family (`family_b2` in `manifest.jsonl`):
  `{dict(by_fam)}`
- Source breakdown:
  `{dict(by_ds)}`

## 1-Line Ultralytics Classifier Training (`yolo11n-cls`, ~3 MB INT8 on Intel NPU)
```bash
yolo classify train data=datasets/ev_external_v1/crops model=yolo11n-cls.pt imgsz=224 epochs=15
```
"""
    (OUT_DIR / "README.md").write_text(readme, encoding="utf-8")

    print("Packing ev_external_v1.tar.gz...", flush=True)
    with tarfile.open(TAR_PATH, "w:gz") as t:
        t.add(OUT_DIR, arcname="ev_external_v1")
    print(f"Done! {TAR_PATH} ({TAR_PATH.stat().st_size / 1e6:.1f} MB), total saved={len(manifest)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
