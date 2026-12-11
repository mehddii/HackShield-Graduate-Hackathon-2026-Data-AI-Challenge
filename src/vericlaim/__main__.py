"""Process a claim bundle, or arbitrate and verify an EvidenceStore in isolation."""

import argparse
import json
from pathlib import Path

from .pipeline import arbitrate, check_store, prepare_bundle, process, release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "manifest", "arbitrate", "verify"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--draft", type=Path)
    parser.add_argument("--require-manifest", action="store_true", help="Reject older bundles without a manifest")
    args = parser.parse_args()
    try:
        payload = json.loads(args.input.read_text(encoding="utf-8-sig"))
        if args.action == "run":
            result = process(payload, args.input.resolve().parent, require_manifest=args.require_manifest)
        elif args.action == "manifest":
            result = prepare_bundle(payload, args.input.resolve().parent)
        else:
            check_store(payload)
            if args.action == "verify":
                if args.draft is None:
                    parser.error("--draft is required for verify")
                result = release(payload, json.loads(args.draft.read_text(encoding="utf-8-sig")))
            else:
                result = arbitrate(payload)
    except (OSError, ValueError) as error:
        result = {"error": "invalid_input", "detail": str(error)}
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
