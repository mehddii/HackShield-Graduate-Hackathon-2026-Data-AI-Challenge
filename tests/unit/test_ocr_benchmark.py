import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

from test_ocr import ENGLISH, FRENCH, cpu_ocr, scanned_pdf


SCRIPT = Path(__file__).resolve().parents[2] / "research/ocr/benchmark.py"


def write_case(folder, case_id, data, language, quality):
    filename = f"{case_id}.pdf"
    (folder / filename).write_bytes(data)
    values = {"date": "2025-07-18", "net": "800", "tax": "160", "amount": "960"}
    return {
        "id": case_id, "language": language, "quality": quality,
        "attachment": {"path": filename, "type": "pdf", "role": "repair_quote",
                       "size_bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()},
        "expected": {name: {"value": value, "pages": [1]} for name, value in values.items()},
    }


def freeze(folder, cases):
    manifest = folder / "manifest.json"
    manifest.write_text(json.dumps({"dataset": "synthetic_smoke", "cases": cases}), encoding="utf-8")
    return manifest, hashlib.sha256(manifest.read_bytes()).hexdigest()


def run_benchmark(manifest, digest, output):
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--manifest", str(manifest), "--manifest-sha256", digest,
         "--backend", "cpu", "--out", str(output)],
        env={**os.environ, "PYTHONPATH": str(SCRIPT.parents[2] / "src")},
        capture_output=True, text=True, timeout=35,
    )


def test_benchmark_scores_bilingual_scans_and_a_frozen_unreadable_pdf(cpu_ocr, tmp_path):
    en = write_case(tmp_path, "EN", scanned_pdf(ENGLISH), "en", "clean")
    fr = write_case(tmp_path, "FR", scanned_pdf(FRENCH), "fr", "clean")
    bad = write_case(tmp_path, "BAD", b"broken frozen PDF", "en", "degraded")
    fr["expected"]["amount"]["pages"] = [2]
    manifest, digest = freeze(tmp_path, [en, fr, bad])
    output = tmp_path / "result.json"

    result = run_benchmark(manifest, digest, output)
    assert result.returncode == 0, result.stderr
    report = json.loads(output.read_text())
    assert report["dataset"] == "synthetic_smoke"
    assert report["overall"]["cases"] == 3
    assert report["overall"]["all_fields_exact"] == 2
    assert report["overall"]["backend_cases"] == {"tesseract_cpu": 2}
    assert report["overall"]["fields"]["amount"] == {
        "present": 3, "exact": 2, "missing": 1, "wrong": 0, "absent": 0, "false_positive": 0,
        "value_and_page_exact": 1, "exact_match_rate": 2 / 3,
    }
    assert report["by_quality"]["degraded"]["quote_review"] == 1
    assert report["by_language"]["fr"]["quote_review"] == 0
    assert "BAD.pdf" not in output.read_text()


def test_benchmark_refuses_changed_labels_or_pdf_bytes(tmp_path):
    case = write_case(tmp_path, "Q1", b"frozen scan bytes", "en", "clean")
    manifest, digest = freeze(tmp_path, [case])
    output = tmp_path / "result.json"
    (tmp_path / "Q1.pdf").write_bytes(b"changed scan bytes")

    changed_pdf = run_benchmark(manifest, digest, output)
    assert changed_pdf.returncode == 2
    assert "manifest check" in changed_pdf.stderr
    manifest.write_bytes(manifest.read_bytes() + b"\n")
    changed_labels = run_benchmark(manifest, digest, output)
    assert changed_labels.returncode == 2
    assert "Label manifest does not match" in changed_labels.stderr
    assert not output.exists()
