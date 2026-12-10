"""Fine-tune RF-DETR Large and score the fixed photo test split after fitting."""

import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


PINNED_FREEZE_SHA256 = "1257556f3a19492928a5fe0a267776b01ae5363abae2361f3f8b6487b4a23aad"
PACKAGE_VERSION = "1.13.0"
OUTPUT = Path("/kaggle/working")
INPUT = Path("/kaggle/input")
SEED = 120926
RESOLUTION = 448
EPOCHS = 3
BATCH_SIZE = 2
GRAD_ACCUM = 8


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_manifest():
    candidates = list(INPUT.rglob("vehide-photo-freeze.json"))
    if len(candidates) != 1:
        raise RuntimeError(f"Expected one mounted photo freeze, saw {len(candidates)}")
    path = candidates[0]
    if file_hash(path) != PINNED_FREEZE_SHA256:
        raise RuntimeError("Mounted photo freeze differs from the frozen SHA-256")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    used_groups, used_hashes = set(), set()
    for name, expected in (("train", 768), ("valid", 128), ("test", 320)):
        images = manifest["splits"][name]["images"]
        groups, hashes = {x["group"] for x in images}, {x["sha256"] for x in images}
        if len(images) != expected or len(hashes) != expected or used_groups & groups or used_hashes & hashes:
            raise RuntimeError(f"Wrong split size or split overlap: {name}")
        used_groups |= groups
        used_hashes |= hashes
    return manifest


def image_paths(manifest):
    names = {image["file_name"] for split in manifest["splits"].values() for image in split["images"]}
    paths = {}
    for path in INPUT.rglob("*"):
        if path.name in names and path.is_file():
            if path.name in paths:
                raise RuntimeError(f"Frozen file has ambiguous input path: {path.name}")
            paths[path.name] = path
    if paths.keys() != names:
        raise RuntimeError("One or more frozen photos were not mounted")
    return paths


def materialize_split(root, manifest, name, paths):
    folder = root / name
    folder.mkdir()
    split = manifest["splits"][name]
    images = []
    for row in split["images"]:
        source = paths[row["file_name"]]
        if file_hash(source) != row["sha256"]:
            raise RuntimeError(f"Frozen image changed in {name}: {row['file_name']}")
        (folder / row["file_name"]).symlink_to(source)
        images.append({key: row[key] for key in ("id", "file_name", "width", "height")})
    coco = {"info": {"description": "VehiDE frozen HackShield benchmark"}, "licenses": [],
            "images": images, "annotations": split["annotations"], "categories": manifest["categories"]}
    (folder / "_annotations.coco.json").write_text(json.dumps(coco), encoding="utf-8")


def summarize_metrics(metrics):
    return {key: float(value) for key, value in metrics.items() if isinstance(value, (float, int))
            or (hasattr(value, "numel") and value.numel() == 1)}


def main():
    manifest = verify_manifest()
    paths = image_paths(manifest)
    os.environ["CUDA_VISIBLE_DEVICES"] = "0"
    subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", f"rfdetr[train]=={PACKAGE_VERSION}"], check=True)
    import torch
    from rfdetr import RFDETRLarge

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is required for this run")
    torch.manual_seed(SEED)
    print(f"Training RF-DETR {importlib.metadata.version('rfdetr')} on {torch.cuda.get_device_name(0)}", flush=True)

    with tempfile.TemporaryDirectory(prefix="vehide-rfdetr-") as work:
        root = Path(work)
        dataset = root / "dataset"
        dataset.mkdir()
        for split in ("train", "valid"):
            materialize_split(dataset, manifest, split, paths)
        checkpoint_dir = root / "training"
        shared = dict(dataset_dir=str(dataset), dataset_file="roboflow", device="cuda", resolution=RESOLUTION,
                      batch_size=BATCH_SIZE, num_workers=2, multi_scale=False, amp_dtype="fp16")
        model = RFDETRLarge()
        model.train(**shared, output_dir=str(checkpoint_dir), epochs=EPOCHS, eval_batch_size=2,
                    grad_accum_steps=GRAD_ACCUM, checkpoint_interval=1, seed=SEED, run_test=False)
        best = checkpoint_dir / "checkpoint_best_total.pth"
        if not best.is_file():
            raise RuntimeError("RF-DETR did not save the validation-selected checkpoint")
        checkpoint = OUTPUT / "vehide-rfdetr-large.pth"
        shutil.copyfile(best, checkpoint)
        print("Training complete. Materializing the frozen test photos for the first time.", flush=True)
        materialize_split(dataset, manifest, "test", paths)
        model = RFDETRLarge.from_checkpoint(checkpoint, trust_checkpoint=True)
        metrics = summarize_metrics(model.evaluate(**shared, split="test", output_dir=str(root / "evaluation")))
        if "test/mAP_50_95" not in metrics:
            raise RuntimeError(f"Expected held-out COCO mAP; received {metrics}")
        report = {
            "rfdetr_version": importlib.metadata.version("rfdetr"), "model": "RFDETRLarge",
            "gpu": torch.cuda.get_device_name(0), "device_count_used": torch.cuda.device_count(),
            "epochs": EPOCHS, "resolution": RESOLUTION, "batch_size": BATCH_SIZE,
            "grad_accum_steps": GRAD_ACCUM, "seed": SEED, "freeze_sha256": PINNED_FREEZE_SHA256,
            "checkpoint": checkpoint.name, "checkpoint_sha256": file_hash(checkpoint),
            "split_sizes": {name: len(split["images"]) for name, split in manifest["splits"].items()},
            "frozen_test_metrics": metrics,
        }
        (OUTPUT / "vehide-rfdetr-metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
