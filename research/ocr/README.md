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

## Public receipt recognition benchmark

[SROIE](https://huggingface.co/datasets/jsdnrs/ICDAR2019-SROIE) supplies dates and gross totals on scanned receipts. [CORD](https://huggingface.co/datasets/naver-clova-ix/cord-v2) supplies annotated subtotal, tax, and gross-total regions. The preparation command takes the designated slice of each official test split. It retains only annotated date or amount pixels with labels it can verify, masks pixels outside those regions, and adds a white border. Unusable, unavailable, or ambiguous target labels do not enter the denominator. The manifest reports how many source receipts and fields were retained.

```sh
export PYTHONPATH=src
bench=research/ocr/receipt_benchmark.py
python "$bench" prepare --offset 0 --rows 24 --out /tmp/receipt-ocr-frozen
python "$bench" recognize --regions /tmp/receipt-ocr-frozen/regions.zip --backend cpu --out /tmp/receipt-ocr-cpu.json
python "$bench" recognize --regions /tmp/receipt-ocr-frozen/regions.zip --backend gpu --out /tmp/receipt-ocr-gpu.json
python "$bench" score --labels /tmp/receipt-ocr-frozen/labels.json --predictions /tmp/receipt-ocr-cpu.json --out /tmp/receipt-ocr-cpu-score.json
python "$bench" score --labels /tmp/receipt-ocr-frozen/labels.json --predictions /tmp/receipt-ocr-gpu.json --out /tmp/receipt-ocr-gpu-score.json
```

Use the same `regions.zip` on the GPU host. The runner checks that the recognition sessions stay on CUDA. The scorer verifies each region's checksum, compares normalized values in the dataset's original currency, and reports character and word error rates before field normalization. It also reports confidence rejections and accepted errors. Results measure recognition on selected regions. They do not measure field localization on whole receipts, VeriClaim's EUR quote parser, or garage-quote accuracy. Keep the dataset files and predictions outside the tracked repository.

### First measured run

The first 24 rows of each published test split supplied 61 usable labeled regions. SROIE contributed 32 regions from 22 receipts, including 10 dates and 22 totals. CORD contributed 29 regions from 20 receipts, including 7 subtotals, 2 tax amounts, and 20 totals. The frozen label SHA-256 was `3cdf22611791f6a9a85b15a710e55ea54f558e305ee881816422dd7dfae21fdb`. The scorer verified that the same PNG bytes were used by both engines.

| Dataset | CPU exact fields | CUDA exact fields | CPU character error rate | CUDA character error rate |
| --- | ---: | ---: | ---: | ---: |
| SROIE | 22/32 | 27/32 | 8.2% | 4.1% |
| CORD | 4/29 | 11/29 | 84.6% | 45.0% |

The CPU used Tesseract 5.5.5 with the production English and French settings. The two private Kaggle jobs used the production RapidOCR 3.9.2 and ONNX Runtime GPU 1.27.0 configuration on Tesla T4. Labels were scored locally. [SROIE GPU run](https://www.kaggle.com/code/mcquick/vericlaim-receipt-ocr-sroie/1) · [CORD GPU run](https://www.kaggle.com/code/mcquick/vericlaim-receipt-ocr-cord/1)

On SROIE, CPU recovered 6/10 dates and 16/22 totals. CUDA recovered 8/10 dates and 19/22 totals. On CORD, CPU recovered 0/7 subtotals, 0/2 tax amounts, and 4/20 totals. CUDA recovered 3/7 subtotals, 1/2 tax amounts, and 7/20 totals. CORD word error rates were 85.5% on CPU and 58.1% on CUDA. SROIE word error rates were 41.5% on CPU and 19.5% on CUDA.

The OCR confidence gate accepted 11 wrong CORD fields from CUDA. CPU accepted no wrong CORD fields and rejected 25 of the 29 inputs. This check operates on individual regions. It cannot establish the quote review or payout error rate. The small fixed slice and the two labeled CORD tax regions limit generalization.

### Follow-up on row order and rejected values

For an already localized single receipt row, `recognize --backend gpu --region-layout left-to-right --field-syntax-gate` reads detected boxes in horizontal order and rejects OCR text that cannot parse as one amount or date. The benchmark still scores all recognized text, including rejected rows. The gate cannot detect a syntactically valid misread digit. These options apply to the receipt benchmark's single-row regions. Medium continues to use its regular document OCR and evidence checks.

The paired comparison used 27 regions from 20 eligible CORD receipts in test rows 24–47. It included 19 totals and 8 subtotals. No eligible tax regions were present. Both modes processed the same region bytes on a Tesla T4. [Kaggle comparison](https://www.kaggle.com/code/mcquick/vericlaim-receipt-ocr-order-cord/1)

| Metric | Native GPU order | Left-to-right order with field syntax gate |
| --- | ---: | ---: |
| Exact field values | 9/27 | 16/27 |
| Character error rate | 54.3% | 26.5% |
| Rejected fields | 7/27 | 11/27 |
| Incorrect fields accepted | 11 | 0 |

The prior run used test rows 0–23. The follow-up label SHA-256 was `8e59e509de5d13bc3e263ea080d006e1f01a9f4d3fb56c0ccd05d2594b78a645`. This comparison supports the row-order correction for the tested regions. It does not estimate extraction accuracy for complete invoices or garage quotes.
