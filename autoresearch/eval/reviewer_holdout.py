"""Run the sealed VeriClaim claim holdout on the reviewer workstation."""

import argparse
from collections import Counter
from decimal import Decimal
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from zipfile import ZipFile

from jsonschema import Draft202012Validator


PINNED_CANDIDATE = "694089022fe24187b90e3920c2a704f8f1a09625"


def sha(source):
    return hashlib.sha256(source).hexdigest()


def assert_payload(pack, manifest):
    actual = {name for name in pack.namelist() if name.startswith("inputs/") and not name.endswith("/")}
    if actual != set(manifest["input_sha256"]):
        raise ValueError("Archive input files differ from the frozen inventory")
    for name, expected in manifest["input_sha256"].items():
        parts = name.split("/")
        if any(part in ("", ".", "..") or "\\" in part or ":" in part for part in parts):
            raise ValueError(f"Invalid archive input name: {name}")
        if sha(pack.read(name)) != expected:
            raise ValueError(f"Input hash changed: {name}")
    labels = pack.read("reviewer/labels.json")
    if sha(labels) != manifest["labels_sha256"]:
        raise ValueError("Reviewer labels differ from the frozen labels digest")
    return json.loads(labels)


def run_case(candidate, bundle, dependencies, require_manifest=False):
    inherited = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE", "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    env = {key: value for key, value in os.environ.items() if key.upper() in inherited}
    env["PYTHONPATH"] = os.pathsep.join(map(str, [candidate / "src", *dependencies]))
    env["PYTHONUTF8"] = "1"
    started = perf_counter()
    try:
        command = [sys.executable, "-m", "vericlaim", "run", str(bundle)]
        if require_manifest:
            command.append("--require-manifest")
        job = subprocess.run(command, cwd=candidate,
                             env=env, capture_output=True, text=True, encoding="utf-8", timeout=25)
        result = json.loads(job.stdout) if job.returncode == 0 else {}
    except (subprocess.TimeoutExpired, ValueError):
        result = {}
    return result, (perf_counter() - started) * 1000


def exact_amount(observed, expected):
    if observed is None or expected is None:
        return observed is expected
    try:
        return Decimal(str(observed)) == Decimal(str(expected))
    except ArithmeticError:
        return False


def candidate_export(pack, repo, commit=PINNED_CANDIDATE):
    if repo:
        return subprocess.check_output(["git", "-C", str(repo), "archive", "--format=zip", commit])
    snapshot = pack.read("reviewer/candidate.zip")
    snapshot_info = json.loads(pack.read("reviewer/candidate.json"))
    if snapshot_info["commit"] != PINNED_CANDIDATE or sha(snapshot) != snapshot_info["sha256"]:
        raise ValueError("Attached snapshot does not match the reviewer package's pinned candidate")
    return snapshot


def ratio(top, bottom):
    return top / bottom if bottom else None


def canonical_bundle(bundle):
    payload = json.loads(bundle.read_text(encoding="utf-8"))
    claim = payload["claim"]
    attachments = []
    for raw in claim.pop("attachments", []):
        path = (bundle.parent / raw["path"]).resolve()
        if not path.is_relative_to(bundle.parent):
            raise ValueError("Holdout attachment path is outside its frozen claim folder")
        role = "damage_photo" if raw["type"] == "image" else "repair_quote"
        kind = "text" if raw["type"] == "pdf" and path.suffix.lower() == ".txt" else raw["type"]
        content = path.read_bytes() if path.is_file() else b""
        attachments.append({"path": raw["path"], "type": kind, "role": role, "size_bytes": len(content),
                            "sha256": raw.get("sha256") or sha(content)})
    payload["manifest"] = {"claim_id": claim["claim_id"], "attachments": attachments}
    canonical = bundle.with_name("canonical-run.json")
    canonical.write_text(json.dumps(payload), encoding="utf-8")
    return canonical


def score(cases, root, candidate, dependencies, require_manifest=False):
    schema = Draft202012Validator(json.loads((candidate / "contracts/evidence-store.schema.json").read_text()))
    totals, fraud, rows, timings = Counter(), Counter(), [], []
    for case in cases:
        bundle = root / case["bundle"]
        if require_manifest:
            bundle = canonical_bundle(bundle)
        result, elapsed_ms = run_case(candidate, bundle, dependencies, require_manifest)
        timings.append(elapsed_ms)
        dec, store = result.get("decision", {}), result.get("evidence_store")
        expected = case["expected"]
        route = dec.get("route")
        review = route in {"human_review", "fraud_review"}
        expected_review = expected["route"] != "automatic"
        matched_decision = dec.get("decision") == expected["decision"]
        matched_route = route == expected["route"]
        matched_amount = exact_amount(dec.get("eligible_amount_eur"), expected["amount"])
        matched = (matched_decision and matched_route and matched_amount
                   and dec.get("needs_human_review") is expected_review)
        totals.update({"cases": 1, "decisions": matched_decision, "routes": matched_route,
                       "exact": matched, "wrong_auto": route == "automatic" and not matched,
                       "auto_outputs": route == "automatic", "correct_auto": route == "automatic" and matched,
                       "expected_reviews": expected_review, "reviews": review,
                       "correct_reviews": review and expected_review,
                       "unnecessary_review": review and not expected_review})
        stages = result.get("stages", [])
        totals["ranked_claims"] += bool(result.get("policy_ranking", {}).get("clauses"))
        totals["stage_timeouts"] += sum(stage.get("code") == "stage_timeout" for stage in stages)
        totals["exact_payments"] += bool(expected["amount"] is not None and matched_amount)
        totals["payment_cases"] += expected["amount"] is not None
        valid = schema.is_valid(store)
        totals["schema_failures"] += not valid
        entries = {entry["evidence_id"]:entry for entry in store["evidences"]} if valid else {}
        refs = dec.get("citations", [])
        invalid = sum((f"ev-contract-{key.lower()}" if key.startswith("C-") else key) not in entries for key in refs)
        totals.update({"citation_references": len(refs), "invalid_citation_references": invalid,
                       "decisions_without_valid_citations": bool(dec) and (not refs or bool(invalid)),
                       "required_clause_match": set(expected["clauses"]) <= set(refs)})
        for key, value in case["facts"].items():
            evidence = entries.get(key, {})
            observed = evidence.get("attributes", {}).get("value")
            correct = exact_amount(observed, value) if key.endswith("-amount") else observed == value
            totals["facts_total"] += 1
            totals["facts_exact"] += bool(correct and evidence.get("source_ref"))
        label = expected["fraud"]
        predicted = route == "fraud_review"
        if label is not None:
            fraud["tp" if predicted and label else "fp" if predicted else "fn" if label else "tn"] += 1
        rows.append({"id": case["id"], "group": case["group"], "exact": matched, "actual_route": route,
                     "actual_decision": dec.get("decision"), "actual_amount": dec.get("eligible_amount_eur")})
        if len(rows) % 6 == 0:
            print(f"Evaluated {len(rows)}/{len(cases)} cases", file=sys.stderr, flush=True)
    tp, fp, fn = fraud["tp"], fraud["fp"], fraud["fn"]
    return {
        "counts": dict(totals), "decision_accuracy": ratio(totals["decisions"], totals["cases"]),
        "route_accuracy": ratio(totals["routes"], totals["cases"]),
        "joint_accuracy": ratio(totals["exact"], totals["cases"]),
        "automatic_outcome_precision": ratio(totals["correct_auto"], totals["auto_outputs"]),
        "review_precision": ratio(totals["correct_reviews"], totals["reviews"]),
        "review_recall": ratio(totals["correct_reviews"], totals["expected_reviews"]),
        "extraction_exact_match": ratio(totals["facts_exact"], totals["facts_total"]),
        "fraud_review": {"confusion": {key: fraud[key] for key in ("tp", "fp", "tn", "fn")},
                         "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn),
                         "f1": ratio(2 * tp, 2 * tp + fp + fn)},
        "latency_ms": {"mean": statistics.mean(timings),
                       "p95": sorted(timings)[math.ceil(0.95 * len(timings)) - 1]},
        "private_rows": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="Optional Git checkout to export in place of the attached snapshot")
    parser.add_argument("--candidate-ref", help="Evaluate an explicitly selected immutable Git commit")
    parser.add_argument("--require-manifest", action="store_true", help="Exercise the candidate's strict manifest entry")
    parser.add_argument("--pack", type=Path, required=True, help="ZIP delivered to the reviewer")
    parser.add_argument("--out", type=Path, required=True, help="Reviewer-private metrics output")
    parser.add_argument("--dependency-path", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.candidate_ref and (not args.repo or not re.fullmatch("[a-f0-9]{40}", args.candidate_ref)):
        parser.error("--candidate-ref requires a full commit SHA and --repo")
    if args.out.exists():
        parser.error("Output already exists. Preserve the first reviewer result.")
    commit = args.candidate_ref or PINNED_CANDIDATE
    with ZipFile(args.pack) as pack:
        manifest_raw = pack.read("reviewer/freeze.json")
        manifest = json.loads(manifest_raw)
        if manifest["candidate_commit"] != PINNED_CANDIDATE:
            raise ValueError("Pack targets a different candidate")
        cases = assert_payload(pack, manifest)
        if len(cases) != manifest["case_count"] or len({case["id"] for case in cases}) != len(cases):
            raise ValueError("Reviewer case count or IDs differ from the manifest")
        if any(case["bundle"] not in manifest["input_sha256"] for case in cases):
            raise ValueError("Reviewer labels reference an unfrozen bundle")
        export = candidate_export(pack, args.repo, commit)
        with TemporaryDirectory(prefix="hackshield-reviewer-") as directory:
            root = Path(directory)
            candidate = root / "candidate"
            with ZipFile(io.BytesIO(export)) as clean:
                clean.extractall(candidate)
            for name in manifest["input_sha256"]:
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(pack.read(name))
            result = score(cases, root, candidate, [p.resolve() for p in args.dependency_path], args.require_manifest)
    result.update(candidate_commit=commit, freeze_sha256=sha(manifest_raw), strict_manifest=args.require_manifest)
    with args.out.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    print(json.dumps({key: value for key, value in result.items() if key != "private_rows"}, indent=2))


if __name__ == "__main__":
    main()
