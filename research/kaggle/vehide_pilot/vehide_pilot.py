"""Check GPU training and polygon-to-box conversion on a bounded VehiDE sample."""

from collections import Counter
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
import torch
from torch import nn


SEED = 9026
DATASET = Path("/kaggle/input")
OUT = Path("/kaggle/working")
SIDE = 144
BATCH_SIZE = 24
EPOCHS = 4


def order(name):
    return hashlib.sha256(f"{SEED}:{name}".encode()).digest()


def region_boxes(regions, width, height):
    boxes = []
    for region in regions:
        shape = region.get("shape_attributes", region)
        xs = shape.get("all_points_x", shape.get("all_x"))
        ys = shape.get("all_points_y", shape.get("all_y"))
        if xs is not None and ys is not None:
            if not xs or not ys:
                continue
            raw = (min(xs), min(ys), max(xs), max(ys))
        elif all(key in shape for key in ("x", "y", "width", "height")):
            raw = (shape["x"], shape["y"], shape["x"] + shape["width"], shape["y"] + shape["height"])
        else:
            continue
        box = tuple(max(0.0, min(1.0, coordinate / scale))
                    for coordinate, scale in zip(raw, (width, height, width, height)))
        if area(box) > 0:
            boxes.append(box)
    return boxes


def area(box):
    return (box[2] - box[0]) * (box[3] - box[1]) if box[2] > box[0] and box[3] > box[1] else 0


def load_split(annotation, image_paths, limit, used_hashes):
    source = annotation.read_bytes()
    payload = json.loads(source)
    payload = payload.get("_via_img_metadata", payload) if isinstance(payload, dict) else payload
    indexed = payload.items() if isinstance(payload, dict) else enumerate(payload)
    records = [(record.get("filename") or record.get("name") or str(key), record)
               for key, record in indexed if isinstance(record, dict) and "regions" in record]
    samples, targets, skipped, region_labels = [], [], Counter(), Counter()
    for name, record in sorted(records, key=lambda row: order(row[0])):
        filename = Path(name).name
        paths = image_paths.get(filename, [])
        if len(paths) != 1:
            skipped["missing_or_ambiguous_path"] += 1
            continue
        path = paths[0]
        image_hash = hashlib.sha256(path.read_bytes()).digest()
        if image_hash in used_hashes:
            skipped["duplicate_bytes"] += 1
            continue
        regions = record.get("regions") or []
        if isinstance(regions, dict):
            regions = list(regions.values())
        try:
            with Image.open(path) as image:
                boxes = region_boxes(regions, image.width, image.height)
                if not boxes:
                    skipped["no_usable_region"] += 1
                    continue
                array = np.asarray(image.convert("RGB").resize((SIDE, SIDE)), dtype=np.uint8)
        except OSError:
            skipped["unreadable_image"] += 1
            continue
        samples.append(array)
        targets.append(max(boxes, key=area))
        region_labels.update(str(region.get("class", "unspecified")) for region in regions)
        used_hashes.add(image_hash)
        if len(samples) >= limit:
            break
    if len(samples) < 24:
        raise RuntimeError(f"Insufficient labeled photos from {annotation.name}: {len(samples)}, {dict(skipped)}")
    features = torch.from_numpy(np.stack(samples)).permute(0, 3, 1, 2).to("cuda").float().div_(255)
    labels = torch.tensor(targets, dtype=torch.float32, device="cuda")
    return features, labels, {"annotation_sha256": hashlib.sha256(source).hexdigest(),
                              "available_rows": len(records), "used": len(samples), "skipped": dict(skipped),
                              "sample_region_labels": dict(region_labels)}


def sorted_boxes(prediction):
    low = torch.minimum(prediction[:, :2], prediction[:, 2:])
    high = torch.maximum(prediction[:, :2], prediction[:, 2:])
    return torch.cat((low, high), dim=1)


def iou(pred, known):
    overlap = (torch.minimum(pred[:, 2:], known[:, 2:]) - torch.maximum(pred[:, :2], known[:, :2])).clamp_min(0)
    overlap = overlap.prod(dim=1)
    union = (pred[:, 2:] - pred[:, :2]).prod(dim=1) + (known[:, 2:] - known[:, :2]).prod(dim=1) - overlap
    return overlap / union.clamp_min(1e-8)


def main():
    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle did not provide the requested CUDA GPU")
    torch.manual_seed(SEED)
    paths = {}
    for p in DATASET.rglob("*"):
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png"}:
            paths.setdefault(p.name, []).append(p)
    train_annotations = next(DATASET.rglob("0Train_via_annos.json"))
    validation_annotations = next(DATASET.rglob("0Val_via_annos.json"))
    used_hashes = set()
    train_x, train_y, train_report = load_split(train_annotations, paths, 192, used_hashes)
    val_x, val_y, val_report = load_split(validation_annotations, paths, 64, used_hashes)
    layers = []
    for first, last in ((3, 16), (16, 32), (32, 48)):
        layers.extend((nn.Conv2d(first, last, 3, stride=2, padding=1), nn.ReLU()))
    model = nn.Sequential(*layers, nn.AdaptiveAvgPool2d(4), nn.Flatten(), nn.Linear(48 * 16, 4), nn.Sigmoid())
    model.cuda()
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    loss_fn = nn.SmoothL1Loss()
    losses = []
    for _ in range(EPOCHS):
        batches = torch.randperm(len(train_y), device="cuda").split(BATCH_SIZE)
        accumulated = 0.0
        for batch in batches:
            optimizer.zero_grad()
            loss = loss_fn(sorted_boxes(model(train_x[batch])), train_y[batch])
            loss.backward()
            optimizer.step()
            accumulated += loss.item() * len(batch)
        losses.append(accumulated / len(train_y))
    model.eval()
    with torch.no_grad():
        validation_iou = iou(sorted_boxes(model(val_x)), val_y)
        constant_iou = iou(train_y.mean(dim=0, keepdim=True).expand_as(val_y), val_y)
    report = {
        "task": "One largest annotated damage region per image, GPU feasibility pilot",
        "gpu": torch.cuda.get_device_name(0), "cuda_devices": torch.cuda.device_count(),
        "torch": torch.__version__, "seed": SEED, "epochs": EPOCHS, "training_losses": losses,
        "train": train_report, "validation": val_report,
        "validation_mean_iou": validation_iou.mean().item(),
        "validation_iou_ge_0_5": (validation_iou >= 0.5).float().mean().item(),
        "constant_mean_box_validation_iou": constant_iou.mean().item(),
    }
    (OUT / "vehide-gpu-pilot.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
