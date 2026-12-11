# Reviewer-side OCR benchmark

Run this benchmark on a reviewer-controlled set of approved, de-identified scanned repair quotes. Keep the PDFs, label manifest, and results in the reviewer's workspace. Include French and English quotes from multiple layouts or repair shops and label scan quality. Keep revisions and near-duplicates together when separating development from the final holdout.

Have reviewers transcribe the date, net amount, tax, and gross amount from the original quote independently of OCR. Reconcile discrepancies before freezing the manifest. Record a field as `null` only when its absence is known. If a scan is unreadable, use the verified original for its labels. Use EUR quotes because the current parser scores EUR amounts. Record acceptable PDF page numbers, starting at 1.

Save a manifest next to the documents. Use pseudonymous filenames and case IDs. Calculate each PDF's byte size and SHA-256 after de-identification. The example shows the format and must be filled with the actual size and checksum.

```json
{
  "dataset": "real_holdout",
  "cases": [
    {
      "id": "Q-001",
      "language": "fr",
      "quality": "clean",
      "attachment": {
        "path": "scans/Q-001.pdf",
        "type": "pdf",
        "role": "repair_quote",
        "size_bytes": 123456,
        "sha256": "<SHA-256 of the de-identified PDF>"
      },
      "expected": {
        "date": { "value": "2025-07-18", "pages": [1] },
        "net": { "value": "800.00", "pages": [2] },
        "tax": { "value": "160.00", "pages": [2] },
        "amount": { "value": "960.00", "pages": [2] }
      }
    }
  ]
}
```

Record the manifest's SHA-256 before evaluating. Use `--backend auto` on the GPU host and `--backend cpu` for the CPU comparison. Use the same frozen manifest digest and different output files. The report counts the actual OCR engines seen in the extracted evidence, so a GPU run that falls back remains visible.

```sh
PYTHONPATH=src python research/ocr/benchmark.py \
  --manifest /path/to/reviewer/manifest.json \
  --manifest-sha256 <recorded-sha256> \
  --backend auto --out /path/to/reviewer/gpu-result.json
```

The aggregate report includes per-field exact match among present fields, wrong and missing values, unexpected values for fields known to be absent, exact value plus source page, latency, and quote-only review rate. It also counts quotes with field errors that still passed the quote checks. Breakdowns by language and scan quality retain their sample sizes. A quote can pass those checks and still require review for claim or policy reasons in the full pipeline.

The benchmark calls the production quote parser and consistency checks locally. Labels stay with the scorer and the report contains no PDF names, OCR text, or individual field values. A missing PDF or a digest mismatch invalidates the run. A frozen but unreadable document counts as an extraction failure. Use `synthetic_smoke` for generated cases and keep their report separate from the real holdout.
