"""Prepare one private Kaggle job for the authenticated teammate's account."""

import argparse
import json
from pathlib import Path
import re
from shutil import copy2


ROOT = Path(__file__).resolve().parent
JOBS = ("clause_embeddings", "vehide_pilot", "freeze_photos", "train_rfdetr")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job", choices=JOBS)
    parser.add_argument("--owner", required=True, help="Kaggle username")
    parser.add_argument("--out", type=Path, help="New staging directory")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", args.owner):
        parser.error("--owner must be a Kaggle username")

    source = ROOT / args.job
    destination = args.out or ROOT.parents[1] / "artifacts" / "kaggle" / args.job
    metadata = json.loads((source / "kernel-metadata.json").read_text(encoding="utf-8"))
    metadata["id"] = f"{args.owner}/{metadata['id'].split('/', 1)[1]}"
    metadata["is_private"] = "true"
    metadata["kernel_sources"] = [
        f"{args.owner}/{handle.split('/', 1)[1]}" for handle in metadata["kernel_sources"]
    ]

    destination.mkdir(parents=True)
    copy2(source / metadata["code_file"], destination / metadata["code_file"])
    (destination / "kernel-metadata.json").write_text(
        json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
    )
    print(f"Staged {metadata['id']} in {destination.resolve()}")


if __name__ == "__main__":
    main()
