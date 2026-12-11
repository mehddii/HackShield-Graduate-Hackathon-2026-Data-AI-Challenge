"""Score independently labeled repair-quote PDFs on the reviewer's machine."""

import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import statistics
from time import perf_counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from vericlaim import pipeline
from vericlaim.intake import Attachment, resolve_attachment, verified_attachment
from vericlaim.stages import StageWorker


FIELDS = ("date", "net", "tax", "amount")


class Label(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    pages: list[int] = Field(min_length=1)


class QuoteLabels(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date: Label | None
    net: Label | None
    tax: Label | None
    amount: Label | None


class QuoteCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    attachment: Attachment
    language: Literal["en", "fr", "mixed"]
    quality: Literal["clean", "degraded"]
    expected: QuoteLabels


class Benchmark(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset: Literal["real_holdout", "synthetic_smoke"]
    cases: list[QuoteCase] = Field(min_length=1)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def field_value(field, value):
    return pipeline.iso(value) if field == "date" else pipeline.money(value)


def check_manifest(benchmark, root):
    ids, digests = set(), set()
    for case in benchmark.cases:
        relative, _, _ = resolve_attachment(case.attachment.path, root)
        if not relative.casefold().endswith(".pdf") or (case.attachment.type, case.attachment.role) != (
            "pdf", "repair_quote"
        ):
            raise ValueError(f"{case.id}: benchmark attachment must be a repair-quote PDF")
        digest = case.attachment.sha256.casefold()
        if case.id in ids or digest in digests:
            raise ValueError(f"{case.id}: duplicate case ID or PDF checksum")
        ids.add(case.id)
        digests.add(digest)
        for name in FIELDS:
            label = getattr(case.expected, name)
            if label and (field_value(name, label.value) is None or any(page < 1 for page in label.pages)):
                raise ValueError(f"{case.id}: invalid {name} label")


def extract_quote(data):
    sources = {}
    fields, ambiguous = pipeline.parse_quote(data, ".pdf", page_sources=sources)
    return fields, sources, ambiguous


def score_case(case, root):
    try:
        _, _, _, data = verified_attachment(case.attachment, root)
    except ValueError as error:
        raise ValueError(f"{case.id}: frozen PDF is missing, unreadable or fails its manifest check") from error
    started = perf_counter()
    with StageWorker() as worker:
        result = worker.run("repair_quote", extract_quote, data)
    if result.code:
        fields, sources = {}, {}
        issues = ["extraction_failed" if result.code == "invalid_input" else result.code]
    else:
        fields, sources, ambiguous = result.value
        issues = ["ambiguous_quote"] if ambiguous else []
    elapsed_ms = (perf_counter() - started) * 1000

    entries = {}
    for name in FIELDS:
        match = fields.get(name)
        if match is not None:
            value, page = match
            entries[f"ev-quote-{name}"] = {"page": page, "attributes": {"value": value, **sources.get(page, {})}}
    signals, _, _ = pipeline.audit_evidence(entries, issues)
    fields, backends = {}, set()
    for name in FIELDS:
        label = getattr(case.expected, name)
        entry = entries.get(f"ev-quote-{name}", {})
        attributes = entry.get("attributes", {})
        observed = field_value(name, attributes.get("value"))
        if entry:
            backends.add(attributes.get("ocr_backend", "embedded_text"))
        if label is None:
            fields[name] = {"absent": 1, "false_positive": int(observed is not None)}
        else:
            exact = observed is not None and observed == field_value(name, label.value)
            fields[name] = {
                "present": 1, "exact": int(exact), "missing": int(observed is None),
                "wrong": int(observed is not None and not exact),
                "value_and_page_exact": int(exact and int(entry["page"]) in label.pages),
            }
    needs_review = bool(issues or signals or "ev-quote-amount" not in entries)
    fully_exact = all((values.get("exact") or values.get("absent")) and not values.get("false_positive")
                      for values in fields.values())
    return {
        "language": case.language, "quality": case.quality, "processed_with": sorted(backends),
        "fields": fields, "issue_codes": sorted(set(issues)), "quote_review": needs_review,
        "all_fields_exact": fully_exact, "latency_ms": elapsed_ms,
    }


def summarize(rows):
    fields = {}
    for name in FIELDS:
        counts = Counter(dict.fromkeys(("present", "exact", "missing", "wrong", "absent", "false_positive",
                                        "value_and_page_exact"), 0))
        for row in rows:
            counts.update(row["fields"][name])
        fields[name] = dict(counts, exact_match_rate=counts["exact"] / counts["present"] if counts["present"] else None)
    reviews = sum(row["quote_review"] for row in rows)
    latency = sorted(row["latency_ms"] for row in rows)
    return {
        "cases": len(rows), "all_fields_exact": sum(row["all_fields_exact"] for row in rows),
        "quote_review": reviews, "quote_review_rate": reviews / len(rows),
        "passed_quote_checks_with_field_error": sum(not row["quote_review"] and not row["all_fields_exact"] for row in rows),
        "backend_cases": dict(Counter(backend for row in rows for backend in row["processed_with"])),
        "issues": dict(Counter(issue for row in rows for issue in row["issue_codes"])),
        "latency_ms": {"mean": round(statistics.mean(latency), 2), "p95": round(latency[math.ceil(.95 * len(rows)) - 1], 2)},
        "fields": fields,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path, help="New aggregate JSON report")
    parser.add_argument("--backend", choices=("auto", "cpu"), default="auto")
    parser.add_argument("--manifest-sha256", required=True, help="Digest recorded when the reviewer froze the labels")
    args = parser.parse_args()
    try:
        manifest = args.manifest.resolve()
        raw = manifest.read_bytes()
        if sha(raw) != args.manifest_sha256.casefold():
            raise ValueError("Label manifest does not match its frozen SHA-256")
        if args.out.exists():
            raise ValueError("Choose a new output file for this run")
        benchmark = Benchmark.model_validate_json(raw)
        check_manifest(benchmark, manifest.parent)
        os.environ["VERICLAIM_OCR"] = args.backend
        rows = [score_case(case, manifest.parent) for case in benchmark.cases]
        runtime = Path(pipeline.__file__).resolve().parent
        summary = {"dataset": benchmark.dataset, "preferred_backend": args.backend, "manifest_sha256": sha(raw),
                   "source_sha256": {name: sha((runtime / name).read_bytes())
                                     for name in ("pipeline.py", "ocr.py", "intake.py", "damage.py", "stages.py")},
                   "evaluator_sha256": sha(Path(__file__).read_bytes()), "overall": summarize(rows)}
        for key in ("language", "quality"):
            summary[f"by_{key}"] = {label: summarize([row for row in rows if row[key] == label])
                                    for label in sorted({row[key] for row in rows})}
        with args.out.open("x", encoding="utf-8") as stream:
            json.dump(summary, stream, indent=2)
            stream.write("\n")
    except (OSError, ValueError) as error:
        parser.exit(2, f"Benchmark failed: {error}\n")


if __name__ == "__main__":
    main()
