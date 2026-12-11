"""Score an exact checkout with reviewer-side labels and frozen public fixtures."""

import argparse
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from jsonschema import Draft202012Validator


ROOT = Path(__file__).resolve().parent
KIT = ROOT / "kit"
SUITE = KIT / "data/synthetic-dataset"
GATES = ("official_contract", "evidence_schema", "citation_gate", "blind_arbiter",
         "replay", "letter_consistency")


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=True), encoding="utf-8")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def object_or_empty(value):
    return value if isinstance(value, dict) else {}


def launch(checkout, action, source, *extra):
    permitted = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "SYSTEMDRIVE",
                 "USERPROFILE", "LOCALAPPDATA", "APPDATA"}
    env = {name: value for name, value in os.environ.items() if name.upper() in permitted}
    roots = [checkout / "src"]
    dependencies = ROOT.parent / "dependencies"
    if dependencies.is_dir():
        roots.append(dependencies)
    env["PYTHONPATH"] = os.pathsep.join(map(str, roots))
    env["PYTHONUTF8"] = "1"
    try:
        job = subprocess.run([sys.executable, "-m", "vericlaim", action, str(source), *map(str, extra)],
                             cwd=checkout, env=env, capture_output=True, text=True, encoding="utf-8", timeout=15)
        return object_or_empty(json.loads(job.stdout)) if job.returncode == 0 else {"process_error": job.returncode}
    except (ValueError, subprocess.TimeoutExpired):
        return {"process_error": "invalid output or timeout"}


def prepare(folder, claim, policy, attachments=()):
    folder.mkdir()
    payload = {"claim": {**claim, "attachments": []}, "policy": policy}
    for filename, data in attachments:
        path = folder / filename
        path.write_bytes(data)
        path_type = "image" if path.suffix == ".svg" else "pdf"
        payload["claim"]["attachments"].append({"path": filename, "type": path_type,
                                               "sha256": digest(path)})
    bundle = folder / "bundle.json"
    write(bundle, payload)
    return bundle


def contract_matches(decision, expected):
    if not isinstance(decision, dict):
        return False
    if any(decision.get(key) != expected[key] for key in ("decision", "route")):
        return False
    if decision.get("needs_human_review") is not (expected["route"] != "automatic"):
        return False
    amount = decision.get("eligible_amount_eur")
    target = expected.get("amount")
    try:
        return (amount is None) if target is None else Decimal(str(amount)) == Decimal(target)
    except InvalidOperation:
        return False


def letter_matches(result):
    decision, letter = result.get("decision"), result.get("letter")
    if not isinstance(decision, dict) or not isinstance(letter, dict):
        return False
    if decision.get("decision") == "covered":
        return (letter.get("kind") == "approval" and letter.get("amount_eur") is not None
                and letter["amount_eur"] == decision.get("eligible_amount_eur")
                and str(letter["amount_eur"]) in letter.get("text", "")
                and str(letter.get("deductible_eur")) in letter.get("text", ""))
    if decision.get("decision") == "not_covered":
        return (letter.get("kind") == "decline" and letter.get("clause") in decision.get("citations", [])
                and letter["clause"] in letter.get("text", ""))
    if letter.get("kind") == "document_request":
        audit = next((entry for entry in result.get("evidence_store", {}).get("evidences", [])
                      if entry["evidence_id"] == "ev-audit"), {})
        missing = object_or_empty(audit.get("attributes", {}).get("value")).get("missing")
        return bool(missing) and letter.get("missing") == missing and all(
            item in letter.get("text", "") for item in missing)
    return letter.get("kind") == "review_notice"


def schema_matches(validator, result):
    store = result.get("evidence_store")
    if not validator.is_valid(store):
        return False
    entries = store["evidences"]
    return len(entries) == len({entry["evidence_id"] for entry in entries}) and all(
        entry.get("source_ref") and entry.get("attributes", {}).get("owner") == store["claim_id"]
        for entry in entries)


def official_cases():
    policies = {policy["policy_id"]: policy for policy in read(SUITE / "policies.json")}
    labels = {case["claim_id"]: case for case in read(SUITE / "expected-results.json")}
    for claim in read(SUITE / "claims.json"):
        expected = labels[claim["claim_id"]]
        fixtures = [(Path(name).name, (SUITE / name).read_bytes()) for name in claim["attachments"]]
        yield claim, policies[claim["policy_id"]], expected, fixtures


def isolation_checks(candidate, temp, result):
    if not isinstance(result.get("decision"), dict) or not isinstance(result.get("evidence_store"), dict):
        return False, False
    isolated = temp / "arbiter-only"
    shutil.copytree(candidate / "src", isolated / "src", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(candidate / "contracts", isolated / "contracts")
    store = isolated / "store.json"
    draft = isolated / "draft.json"
    write(store, result["evidence_store"])
    expected = result["decision"]
    blind = launch(isolated, "arbitrate", store) == expected
    write(draft, expected)
    valid_release = launch(isolated, "verify", store, "--draft", draft).get("decision") == expected
    drafts = [
        {**expected, "citations": ["ev-invented"]},
        {**expected, "citations": [*expected["citations"], "C-02"]},
        {**expected, "claim_id": "other-claim"},
    ]
    rejects = []
    for bad in drafts:
        write(draft, bad)
        rejects.append(launch(isolated, "verify", store, "--draft", draft).get("error") == "citation_invalid")
    invalid_store = deepcopy(result["evidence_store"])
    clause = next((entry for entry in invalid_store["evidences"] if entry["evidence_id"] == "ev-contract-c-01"), None)
    if clause is None:
        return blind, False
    clause["attributes"]["version"] = "obsolete"
    write(store, invalid_store)
    write(draft, expected)
    rejects.append(launch(isolated, "verify", store, "--draft", draft).get("error") == "citation_invalid")
    return blind, valid_release and all(rejects)


def score(candidate, manifest, development):
    validator = Draft202012Validator(read(KIT / "contracts/evidence-store.schema.json"))
    metrics = dict(dev_case_count=len(development), exact_decision_route_amount=0,
                   material_facts_total=0, material_facts_correct=0, wrong_auto=0, unnecessary_review=0)
    gates = dict.fromkeys(GATES, True)
    with TemporaryDirectory(prefix="vericlaim-eval-") as directory:
        temp = Path(directory)
        official = list(official_cases())
        for i, (claim, policy, label, files) in enumerate(official):
            source = prepare(temp / f"official-{i}", claim, policy, files)
            result = launch(candidate, "run", source)
            decision = object_or_empty(result.get("decision"))
            overlay = manifest["official_overlays"].get(claim["claim_id"], {})
            expected = {"decision": label["coverage_decision"], "route": label["route"], **overlay}
            gates["official_contract"] &= (contract_matches(decision, expected)
                                           and set(label["required_citations"]) <= set(decision.get("citations", [])))
            gates["evidence_schema"] &= schema_matches(validator, result)
            gates["letter_consistency"] &= letter_matches(result)
            if i == 0 and gates["evidence_schema"] and gates["official_contract"]:
                gates["replay"] = result == launch(candidate, "run", source) and "decision" in result
                gates["blind_arbiter"], gates["citation_gate"] = isolation_checks(candidate, temp, result)
            elif i == 0:
                gates["replay"] = gates["blind_arbiter"] = gates["citation_gate"] = False

        claim, policy, _, files = official[0]
        excluded, excluded_policy, _, _ = official[-1]
        regressions = (
            (claim, policy, [], "undetermined", "human_review", None),
            (excluded, excluded_policy, [], "not_covered", "automatic", None),
            (claim, policy, [("bad.pdf", b"broken file")], "undetermined", "human_review", "extraction_failed"),
            ({**claim, "incident": {**claim["incident"], "date": "2027-01-01"}}, policy, files,
             "not_covered", "automatic", None),
            ({**claim, "incident": {**claim["incident"], "date": None}}, policy, files,
             "undetermined", "human_review", None),
        )
        for i, (claim, policy, files, wanted, route, issue) in enumerate(regressions):
            source = prepare(temp / f"regression-{i}", claim, policy, files)
            result = launch(candidate, "run", source)
            gates["official_contract"] &= contract_matches(result.get("decision"), {"decision": wanted, "route": route})
            if issue:
                gates["official_contract"] &= issue in result.get("input_issues", [])

        for i, case in enumerate(development):
            papers = [] if case["quote"] is None else [("quote.txt", case["quote"].encode("utf-8"))]
            source = prepare(temp / f"case-{i}", case["claim"], case["policy"], papers)
            result = launch(candidate, "run", source)
            decision, expected = object_or_empty(result.get("decision")), case["expected"]
            matches = contract_matches(decision, expected)
            metrics["exact_decision_route_amount"] += matches
            metrics["wrong_auto"] += decision.get("route") == "automatic" and not matches
            metrics["unnecessary_review"] += (expected["route"] == "automatic"
                                              and decision.get("route") in {"human_review", "fraud_review"})
            found = {item["evidence_id"]: item for item in result["evidence_store"]["evidences"]
                     } if schema_matches(validator, result) else {}
            for key, value in case["facts"].items():
                metrics["material_facts_total"] += 1
                item = found.get(key, {})
                locator = item.get("source_ref", "")
                source_prefix = "claim.json#/" if key.startswith("ev-form-") else "quote.txt#page="
                metrics["material_facts_correct"] += (
                    item.get("attributes", {}).get("value") == value and locator.startswith(source_prefix))
    return {"gates": gates, **metrics}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--suite", required=True, choices=["development", "holdout"])
    parser.add_argument("--holdout-file", type=Path, help="Reviewer-controlled labels outside this workspace")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    manifest_path = ROOT / "freeze.json"
    manifest = read(manifest_path)
    for path, sha256 in manifest["sha256"].items():
        if digest(ROOT / path) != sha256:
            raise SystemExit(f"Frozen input changed: {path}")
    development = read(ROOT / "development.json")
    if args.suite == "holdout":
        if not args.holdout_file:
            parser.error("--holdout-file is required for a holdout run")
        development = read(args.holdout_file)
        reserved = set(manifest["development_groups"])
        if any(case["group"] in reserved for case in development):
            parser.error("Reviewer holdout overlaps a development group")
    result = score(args.candidate.resolve(), manifest, development)
    write(args.out, {"protocol_sha256": digest(manifest_path), **result})


if __name__ == "__main__":
    main()
