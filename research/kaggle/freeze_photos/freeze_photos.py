"""Freeze sampled COCO splits from the official VehiDE partitions before fine-tuning."""

from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

from PIL import Image


DATASET = Path("/kaggle/input")
OUTPUT = Path("/kaggle/working")
SEED = "hackshield-rfdetr-photo-v1"
CLASSES = ("be_den", "mat_bo_phan", "mop_lom", "rach", "thung", "tray_son", "vo_kinh")
CLASS_IDS = {label: index for index, label in enumerate(CLASSES, 1)}
CAPTURE = re.compile(r"^(\d{8}_\d{6})")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def rank(seed, name):
    return sha(f"{seed}:{name}".encode())


def annotation_file(filename):
    matches = list(DATASET.rglob(filename))
    if len(matches) != 1:
        raise RuntimeError(f"Expected one {filename}, found {len(matches)}")
    source = matches[0].read_bytes()
    return sha(source), json.loads(source)


def capture_groups(names):
    groups = {}
    capture_times = []
    for name in names:
        capture = CAPTURE.match(name)
        if capture:
            try:
                timestamp = datetime.strptime(capture.group(1), "%d%m%Y_%H%M%S")
                capture_times.append((timestamp, name))
                continue
            except ValueError:
                pass
        groups[name] = f"filename:{name}"
    previous = None
    for timestamp, name in sorted(capture_times):
        if previous is None or (timestamp - previous).total_seconds() > 90:
            group = "burst:" + timestamp.isoformat()
        groups[name] = group
        previous = timestamp
    return groups


def group_rows(records, groups, excluded):
    result = defaultdict(list)
    for name in records:
        if groups[name] not in excluded:
            result[groups[name]].append(name)
    return result


def image_boxes(regions, width, height):
    annotations = []
    for region in regions:
        label = region.get("class")
        if label not in CLASS_IDS:
            raise ValueError(f"Unexpected VehiDE region class {label!r}")
        xs, ys = region.get("all_x"), region.get("all_y")
        if xs and ys and len(xs) == len(ys):
            left, right = max(0, min(xs)), min(width, max(xs))
            top, bottom = max(0, min(ys)), min(height, max(ys))
            if right > left and bottom > top:
                annotations.append({"category_id": CLASS_IDS[label], "bbox": [left, top, right-left, bottom-top],
                                    "area": (right-left) * (bottom-top), "iscrowd": 0})
    return annotations


def freeze_split(grouped, records, paths, used_hashes, used_groups, split, target):
    rows, annotations = [], []
    for group in sorted(grouped, key=lambda key: rank(f"{SEED}:{split}", key)):
        if group in used_groups:
            continue
        added_group = False
        for name in sorted(grouped[group], key=lambda key: rank(f"{SEED}:{split}", key)):
            path = paths.get(name)
            if path is None:
                continue
            content_hash = sha(path.read_bytes())
            if content_hash in used_hashes:
                continue
            with Image.open(path) as img:
                width, height = img.size
            boxes = image_boxes(records[name]["regions"], width, height)
            if not boxes:
                continue
            image_id = len(rows) + 1
            rows.append({"id": image_id, "file_name": name, "width": width, "height": height,
                         "sha256": content_hash, "group": group})
            for box in boxes:
                annotations.append({**box, "id": len(annotations) + 1, "image_id": image_id})
            used_hashes.add(content_hash)
            added_group = True
            if len(rows) == target:
                break
        if added_group:
            used_groups.add(group)
        if len(rows) == target:
            break
    if len(rows) != target:
        raise RuntimeError(f"{split} collected {len(rows)} of {target} requested images")
    observed = Counter(item["category_id"] for item in annotations)
    if set(observed) != set(CLASS_IDS.values()):
        raise RuntimeError(f"{split} missing class coverage: {observed}")
    return {"images": rows, "annotations": annotations}


def main():
    source_train, train = annotation_file("0Train_via_annos.json")
    source_val, validation = annotation_file("0Val_via_annos.json")
    names = set(train) | set(validation)
    paths = {}
    duplicate_names = set()
    for path in DATASET.rglob("*"):
        if path.name in names and path.is_file():
            if path.name in paths:
                duplicate_names.add(path.name)
            paths[path.name] = path
    for name in duplicate_names:
        del paths[name]
    groups = capture_groups(names)
    # The first pilot had no skipped images, so recover its exact validation sample by seed.
    pilot = sorted(validation, key=lambda name: rank(9026, name))[:64]
    excluded = {groups[name] for name in pilot}
    validation_groups = group_rows(validation, groups, excluded)
    train_groups = group_rows(train, groups, set())
    used_hashes, used_groups = set(), set()
    test = freeze_split(validation_groups, validation, paths, used_hashes, used_groups, "test", 320)
    valid = freeze_split(validation_groups, validation, paths, used_hashes, used_groups, "valid", 128)
    train_split = freeze_split(train_groups, train, paths, used_hashes, used_groups, "train", 768)
    manifest = {"dataset": "hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection",
                "seed": SEED, "capture_gap_seconds": 90, "pilot_validation_groups_excluded": len(excluded),
                "source_sha256": {"original_train": source_train, "original_validation": source_val},
                "categories": [{"id": value, "name": key, "supercategory": "vehicle_damage"}
                               for key, value in CLASS_IDS.items()],
                "splits": {"train": train_split, "valid": valid, "test": test}}
    counts = {}
    for split, value in manifest["splits"].items():
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        counts[split] = {"images": len(value["images"]), "boxes": len(value["annotations"]),
                         "groups": len({image["group"] for image in value["images"]}), "sha256": sha(encoded),
                         "per_class": dict(Counter(CLASSES[ann["category_id"]-1] for ann in value["annotations"]))}
    path = OUTPUT / "vehide-photo-freeze.json"
    path.write_text(json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n", encoding="utf-8")
    summary = {"manifest_sha256": sha(path.read_bytes()), "splits": counts,
               "pilot_validation_groups_excluded": len(excluded),
               "source_sha256": manifest["source_sha256"]}
    (OUTPUT / "vehide-photo-freeze-summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
