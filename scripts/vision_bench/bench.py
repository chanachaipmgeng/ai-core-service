"""Compare YOLO and RF-DETR on one labelled dataset: same images, same scorer, same timer.

    python bench.py prepare --voc DIR --out DATA --classes helmet head
    python bench.py train   --engine yolo   --weights yolov8n.pt --data DATA --out RUNS/yolo
    python bench.py train   --engine rfdetr --size nano          --data DATA --out RUNS/rfdetr
    python bench.py eval    --engine yolo   --weights RUNS/yolo/best.pt --data DATA --out yolo.json

Neither library's own validation numbers are used, because they differ in confidence cut-off
and detection cap. `eval` scores both with pycocotools. See README.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import statistics
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

SPLITS = ("train", "valid", "test")
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
MAX_DETECTIONS = 100
# Low on purpose: average precision needs the whole precision-recall curve.
MIN_SCORE = 0.001

# (x1, y1, x2, y2, score, class index)
Detection = tuple[float, float, float, float, float, int]


def split_for(content: bytes, valid: float = 0.1, test: float = 0.2) -> str:
    """Pick a split from the image bytes, so exact duplicates never straddle two splits."""
    bucket = int(hashlib.sha256(content).hexdigest()[:8], 16) / 0x1_0000_0000
    if bucket < test:
        return "test"
    return "valid" if bucket < test + valid else "train"


def voc_boxes(xml_path: Path, classes: list[str]) -> list[str]:
    """YOLO label lines for one Pascal VOC file. Classes that were not asked for are dropped."""
    root = ET.parse(xml_path).getroot()
    width = float(root.findtext("size/width") or 0)
    height = float(root.findtext("size/height") or 0)
    if width <= 0 or height <= 0:
        raise ValueError(f"{xml_path}: missing image size")
    lines = []
    for obj in root.iter("object"):
        name = (obj.findtext("name") or "").strip()
        if name not in classes:
            continue
        x1, y1, x2, y2 = (float(obj.findtext(f"bndbox/{k}") or 0) for k in ("xmin", "ymin", "xmax", "ymax"))
        x1, x2 = max(0.0, x1), min(width, x2)
        y1, y2 = max(0.0, y1), min(height, y2)
        if x2 <= x1 or y2 <= y1:
            continue
        box = ((x1 + x2) / 2 / width, (y1 + y2) / 2 / height, (x2 - x1) / width, (y2 - y1) / height)
        lines.append(f"{classes.index(name)} " + " ".join(f"{v:.6f}" for v in box))
    return lines


def write_data_yaml(out: Path, classes: list[str]) -> None:
    lines = [f"path: {json.dumps(str(out.resolve()))}"]
    lines += ["train: train/images", "val: valid/images", "test: test/images"]
    lines += [f"nc: {len(classes)}", f"names: {json.dumps(classes)}"]
    (out / "data.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")


def prepare(voc: Path, out: Path, classes: list[str]) -> dict[str, Any]:
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    images = {p.stem: p for p in voc.rglob("*") if p.suffix.lower() in IMAGE_SUFFIXES}
    counts: dict[str, Counter[str]] = {s: Counter() for s in SPLITS}
    for split in SPLITS:
        (out / split / "images").mkdir(parents=True)
        (out / split / "labels").mkdir(parents=True)
    skipped = 0
    for xml_path in sorted(voc.rglob("*.xml")):
        image = images.get(xml_path.stem)
        if image is None:
            skipped += 1
            continue
        lines = voc_boxes(xml_path, classes)
        split = split_for(image.read_bytes())
        shutil.copyfile(image, out / split / "images" / image.name)
        (out / split / "labels" / f"{image.stem}.txt").write_text("\n".join(lines), encoding="utf-8")
        counts[split]["images"] += 1
        counts[split].update(classes[int(line.split()[0])] for line in lines)
    write_data_yaml(out, classes)
    return {"counts": {s: dict(c) for s, c in counts.items()}, "annotations_without_image": skipped}


def load_classes(data: Path) -> list[str]:
    for line in (data / "data.yaml").read_text(encoding="utf-8").splitlines():
        if line.startswith("names:"):
            return list(json.loads(line.removeprefix("names:")))
    raise SystemExit(f"{data}/data.yaml has no names")


# What a run needs to continue: the best weights so far, then the newest checkpoint.
CHECKPOINTS = {
    "yolo": ("weights/best.pt", "weights/last.pt"),
    "rfdetr": ("checkpoint_best_regular.pth", "checkpoint_best_ema.pth", "last.ckpt"),
}


def copy_atomic(source: Path, target: Path) -> None:
    """Copy so that a process killed half way leaves the previous copy usable."""
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    shutil.copyfile(source, partial)
    os.replace(partial, target)


def save_checkpoints(run: Path, saved: Path, names: tuple[str, ...]) -> None:
    """Copy changed, complete checkpoints. A torch file cut short is not a readable zip."""
    for name in names:
        source, target = run / name, saved / name
        if not source.is_file() or not zipfile.is_zipfile(source):
            continue
        if target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
            continue
        copy_atomic(source, target)


@contextmanager
def checkpoints(run: Path, saved: Path, names: tuple[str, ...], minutes: float) -> Iterator[None]:
    """Restore the saved checkpoints into the run folder, then save new ones while training runs.

    The engines overwrite their newest checkpoint in place. If the machine stops during that
    write the file is ruined, so training never resumes from the run folder directly.
    """
    for name in names:
        (run / name).unlink(missing_ok=True)
        if (saved / name).is_file():
            copy_atomic(saved / name, run / name)
    stop = threading.Event()

    def loop() -> None:
        while not stop.wait(minutes * 60):
            try:
                save_checkpoints(run, saved, names)
            except OSError as exc:
                print(f"checkpoint not saved, will try again: {exc}", flush=True)

    thread = threading.Thread(target=loop, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
        save_checkpoints(run, saved, names)


def train(args: argparse.Namespace) -> Path:
    """Train, or continue an interrupted run that used the same --out. Returns the best weights."""
    args.out.mkdir(parents=True, exist_ok=True)
    best = args.out / ("best.pt" if args.engine == "yolo" else "best.pth")
    if best.is_file():
        print(f"{best} exists, nothing to train")
        return best
    run = (args.work or args.out / "run").resolve()
    names = CHECKPOINTS[args.engine]
    with checkpoints(run, args.out / "checkpoint", names, args.save_minutes):
        last = run / names[-1]
        result = (train_yolo if args.engine == "yolo" else train_rfdetr)(args, run, last if last.is_file() else None)
    copy_atomic(result, best)
    return best


def train_yolo(args: argparse.Namespace, run: Path, last: Path | None) -> Path:
    from ultralytics import YOLO

    if last:
        model = YOLO(str(last))
        model.train(resume=True, device=args.device, workers=args.workers)
    else:
        model = YOLO(args.weights or "yolov8n.pt")
        model.train(
            data=str(args.data / "data.yaml"),
            epochs=args.epochs,
            imgsz=args.imgsz or 640,
            batch=args.batch,
            device=args.device,
            seed=args.seed,
            workers=args.workers,
            project=str(run.parent),
            name=run.name,
            exist_ok=True,
        )
    return Path(model.trainer.best)


def train_rfdetr(args: argparse.Namespace, run: Path, last: Path | None) -> Path:
    model = rfdetr_class(args.size)(**({"pretrain_weights": local_path(args.weights)} if args.weights else {}))
    model.train(
        **({"resume": str(last)} if last else {}),
        dataset_dir=str(args.data),
        dataset_file="yolo",
        epochs=args.epochs,
        batch_size=args.batch,
        # Keep the effective batch at 16, which the published learning rate assumes.
        grad_accum_steps=max(1, 16 // args.batch),
        output_dir=str(run),
        device=args.device,
        seed=args.seed,
        num_workers=args.workers,
        tensorboard=False,
    )
    return run / "checkpoint_best_total.pth"


def local_path(weights: str) -> str:
    """RF-DETR looks up a bare file name in its own cache, so hand it an absolute path."""
    path = Path(weights)
    return str(path.resolve()) if path.is_file() else weights


def rfdetr_class(size: str) -> Any:
    import rfdetr

    return {"nano": rfdetr.RFDETRNano, "small": rfdetr.RFDETRSmall, "medium": rfdetr.RFDETRMedium}[size]


def yolo_predictor(args: argparse.Namespace) -> Callable[[Any], list[Detection]]:
    from ultralytics import YOLO

    model = YOLO(args.weights)

    def predict(rgb: Any) -> list[Detection]:
        result = model.predict(
            rgb[:, :, ::-1],
            conf=MIN_SCORE,
            max_det=MAX_DETECTIONS,
            imgsz=args.imgsz or 640,
            device=args.device,
            verbose=False,
        )[0].boxes
        rows = zip(result.xyxy.tolist(), result.conf.tolist(), result.cls.tolist(), strict=True)
        return [(*box, score, int(cls)) for box, score, cls in rows]

    return predict


def rfdetr_predictor(args: argparse.Namespace) -> Callable[[Any], list[Detection]]:
    native = rfdetr_class(args.size)(pretrain_weights=local_path(args.weights), device=args.device)
    # Inference-only copy, not compiled: YOLO also runs as plain PyTorch, so the timing is like for like.
    model = native.inference(compile=False)

    def predict(rgb: Any) -> list[Detection]:
        found = model.predict(rgb, threshold=MIN_SCORE, include_source_image=False)
        rows = zip(found.xyxy.tolist(), found.confidence.tolist(), found.class_id.tolist(), strict=True)
        best = sorted(((*box, score, int(cls)) for box, score, cls in rows), key=lambda d: -d[4])
        return best[:MAX_DETECTIONS]

    return predict


def ground_truth(data: Path, split: str, classes: list[str]) -> tuple[dict[str, Any], list[Path]]:
    from PIL import Image

    paths = sorted(p for p in (data / split / "images").iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
    images, annotations = [], []
    for image_id, path in enumerate(paths, start=1):
        with Image.open(path) as im:
            width, height = im.size
        images.append({"id": image_id, "file_name": path.name, "width": width, "height": height})
        label = data / split / "labels" / f"{path.stem}.txt"
        for line in label.read_text(encoding="utf-8").splitlines() if label.exists() else []:
            cls, cx, cy, w, h = line.split()
            bw, bh = float(w) * width, float(h) * height
            x, y = float(cx) * width - bw / 2, float(cy) * height - bh / 2
            annotations.append(
                {
                    "id": len(annotations) + 1,
                    "image_id": image_id,
                    "category_id": int(cls) + 1,
                    "bbox": [x, y, bw, bh],
                    "area": bw * bh,
                    "iscrowd": 0,
                }
            )
    categories = [{"id": i + 1, "name": name} for i, name in enumerate(classes)]
    return {"info": {}, "images": images, "annotations": annotations, "categories": categories}, paths


def score(truth: dict[str, Any], detections: list[dict[str, Any]], classes: list[str]) -> dict[str, Any]:
    """COCO box AP, overall and per class. A class with no ground truth scores None, not zero."""
    from pycocotools.coco import COCO
    from pycocotools.cocoeval import COCOeval

    if not truth["annotations"]:
        raise SystemExit("the split has no labelled boxes to score against")
    if not detections:
        return {"mAP50-95": 0.0, "mAP50": 0.0, "AP50": dict.fromkeys(classes, 0.0)}
    coco = COCO()
    coco.dataset = truth
    coco.createIndex()
    run = COCOeval(coco, coco.loadRes(detections), "bbox")
    run.evaluate()
    run.accumulate()
    run.summarize()
    # precision: [IoU, recall, class, area=all, maxDets=100]; -1 marks "no ground truth"
    ap50 = run.eval["precision"][0, :, :, 0, 2]
    per_class = {
        name: (round(float(ap50[:, i].mean()), 4) if (ap50[:, i] >= 0).any() else None)
        for i, name in enumerate(classes)
    }
    return {"mAP50-95": round(float(run.stats[0]), 4), "mAP50": round(float(run.stats[1]), 4), "AP50": per_class}


def evaluate(args: argparse.Namespace) -> dict[str, Any]:
    import numpy as np
    from PIL import Image

    classes = load_classes(args.data)
    truth, paths = ground_truth(args.data, args.split, classes)
    if not paths:
        raise SystemExit(f"no images in {args.data / args.split}")
    predict = (yolo_predictor if args.engine == "yolo" else rfdetr_predictor)(args)

    def load(path: Path) -> Any:
        with Image.open(path) as im:
            return np.ascontiguousarray(np.asarray(im.convert("RGB")))

    for _ in range(args.warmup):
        predict(load(paths[0]))
    detections, times = [], []
    for image_id, path in enumerate(paths, start=1):
        rgb = load(path)
        started = time.perf_counter()
        # Both predictors return plain floats, which forces the GPU to finish before the clock stops.
        found = predict(rgb)
        times.append((time.perf_counter() - started) * 1000)
        for x1, y1, x2, y2, conf, cls in found:
            if 0 <= cls < len(classes):
                detections.append(
                    {
                        "image_id": image_id,
                        "category_id": cls + 1,
                        "bbox": [x1, y1, x2 - x1, y2 - y1],
                        "score": conf,
                    }
                )
    times.sort()
    return {
        "engine": args.engine,
        "weights": str(args.weights),
        "device": args.device,
        "split": args.split,
        "images": len(paths),
        **score(truth, detections, classes),
        "latency_ms": {
            "median": round(statistics.median(times), 2),
            "p95": round(times[min(len(times) - 1, int(len(times) * 0.95))], 2),
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("prepare", help="Pascal VOC folder to one dataset both engines read")
    p.add_argument("--voc", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--classes", nargs="+", required=True)

    for name in ("train", "eval"):
        p = commands.add_parser(name)
        p.add_argument("--engine", choices=("yolo", "rfdetr"), required=True)
        p.add_argument("--size", choices=("nano", "small", "medium"), default="nano", help="RF-DETR size")
        p.add_argument("--weights", required=name == "eval")
        p.add_argument("--data", type=Path, required=True)
        p.add_argument("--out", type=Path, required=True)
        p.add_argument("--device", default="cuda")
        p.add_argument("--imgsz", type=int, help="YOLO only; RF-DETR uses the size's own resolution")
        if name == "train":
            p.add_argument("--epochs", type=int, default=50)
            p.add_argument("--batch", type=int, default=8)
            p.add_argument("--seed", type=int, default=0)
            p.add_argument("--workers", type=int, default=2, help="data loader processes; fewer use less RAM")
            p.add_argument("--work", type=Path, help="fast local folder for the live run (default: OUT/run)")
            p.add_argument("--save-minutes", type=float, default=10, help="how often to copy checkpoints to OUT")
        else:
            p.add_argument("--split", choices=SPLITS, default="test")
            p.add_argument("--warmup", type=int, default=10)

    args = parser.parse_args()
    if args.command == "prepare":
        print(json.dumps(prepare(args.voc, args.out, args.classes), indent=2))
    elif args.command == "train":
        print(train(args))
    else:
        result = evaluate(args)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
