# Cerno · VeriClaim Review Console

The Next.js dashboard adapts the Review and Evaluation artboards from the [Cerno Paper design](https://app.paper.design/file/01M9KBMT7PD7W3H9R1KS24P2ZQ). It uses the existing VeriClaim pipeline over FastAPI.

## Run locally

Install the backend dependencies from the repository root, then start the API:

```sh
python -m pip install -r requirements.txt
PYTHONPATH=src python -m uvicorn vericlaim.api:app --host 127.0.0.1 --port 8000
```

In a separate terminal, use Node.js 20.9 or newer:

```sh
cd dashboard
npm ci
npm run dev
```

Open [localhost:3000](http://localhost:3000). Set `VERICLAIM_API_URL` in the Next.js process environment if the API is on a different host or port. The Next.js route forwards multipart uploads to `POST /claims` with the API status and response body.

## Review

Choose **New claim** to enter the incident and policy details and optionally attach a garage estimate (PDF or text). The dashboard builds the claim JSON and computes the attachment checksum before submitting to FastAPI. File hashing requires localhost or HTTPS.

**Run scanned PDF sample** submits a synthetic collision claim and an image-only PDF repair estimate through the same API. With OCR available, the sample yields a €835 payout and cites page 1 of the PDF. Use **Run sample claim** for a text estimate.

Use **Upload claim** if you already have the JSON bundle. The picker lists the manifest paths, including paths with subdirectories. Pick the corresponding local file for each path. See the [manifest schema](../contracts/claim-manifest.schema.json) for the required fields.

The queue shows runs for the current page session. Select a run to see its decision, stage diagnostics, evidence sources, citations and letter. Use **Add evidence** to replace or provide a declared attachment and rerun the claim. **Remove repair estimate and rerun** creates a second run without sending the estimate, so both results remain available. The dashboard displays the API's result and lets you download it. Reviewer approval and override would require a write endpoint.

## Evaluation

Import the JSON output from either evaluator in the Evaluation tab. Reports are read in the browser.

```sh
python autoresearch/eval/evaluate.py --candidate . --suite development --out /tmp/evaluation.json
python artifacts/stress-942ec6f/run_stress.py . /tmp/stress-evaluation.json
```

The development report contains release gates and aggregate metrics. The stress report includes per-case results, perturbations, latency and citation counts.

## Build

```sh
npm run build
npm start
```
