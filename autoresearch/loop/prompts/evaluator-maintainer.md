# HackShield frozen evaluator and split setup

Work in a separate reviewer-controlled directory outside the candidate Git repository. Use the team's current architecture and actual public kit. Evaluate on local synthetic/public material. Label and freeze development and holdout cases before any rule or model tuning. Keep held-out inputs, labels and detailed outputs inaccessible to the research and experiment agents. Provide only aggregate inventory metadata for sealed splits and verify group overlap within the reviewer-controlled environment. Do not infer official outcomes from the architecture proposal.

Build a deterministic evaluator with this invocation:

```powershell
python evaluate.py --candidate <clean-candidate-checkout> --suite development --out <metrics.json>
```

Use the actual repo's documented Python entry point and run candidates as subprocesses with timeouts and a clean environment. Do not import candidate code into the scoring process. Match SHA-256 values of the protocol inputs and expected outputs on every invocation. Keep the expected labels in the evaluator process. Pass only allowed input bundles to the candidate. Write `freeze.json` with the official kit commit, the policy and schema revision or hashes, split algorithm/seed and group IDs, checksums of input fixtures and expected outputs, field normalization and comparison rules, candidate entry point, evaluation commands and exact acceptance criteria. Treat evaluator code and configuration as frozen along with that manifest. Move any sensitive input paths out of report output.

Use four official acceptance fixtures, frozen altered-claim regressions and separately labeled development cases. Do not count official fixture copies in development metrics. Group by base/synthetic generator source and relevant near-duplicates when partitioning. Pick development examples that cover C-02 precedence, unknown versus out-of-period dates, missing quote, unreadable data, duplicates, contradictory material facts, fabricated/wrong-claim citations, and Decimal tie or boundary cases. Use public SVGs strictly for integration. VehiDE real-photo splits belong to the later image track.

On development runs, output only the following shape to the requested path. These numbers are illustrations and must never be used as evaluation results:

```json
{
  "protocol_sha256": "<sha256 of the freeze.json bytes>",
  "gates": {
    "official_contract": true,
    "evidence_schema": true,
    "citation_gate": true,
    "blind_arbiter": true,
    "replay": true,
    "letter_consistency": true
  },
  "dev_case_count": 24,
  "exact_decision_route_amount": 20,
  "material_facts_total": 100,
  "material_facts_correct": 91,
  "wrong_auto": 0,
  "unnecessary_review": 4
}
```

- Derive every field from subprocess outputs and frozen labels. Do not accept candidate-produced scores. Require exact applicable decision/route/review flag and euro amount for the joint metric. A missing prediction counts as wrong when a required value is expected. Count a correct material fact only if its normalized value and provenance meet the fixed requirements. Define wrong automatic decisions and unnecessary reviews against the expected case outcome.
- Gate official conformance on pinned contract fixtures and the required altered-claim checks. Include cases that reject an unsupported but syntactically valid citation. Exercise the arbiter with a schema-valid store and raw files inaccessible. Check idempotence, official output JSON, and that generated letters match validated decisions. If a candidate crashes, return valid metrics with the failed gate and appropriate zero/wrong counts on the same denominators. Use a nonzero process exit for an evaluator error or a broken freeze.
- Keep fraud metrics separate and report precision/recall only when reliable labels exist. Track p50/p95 latency on repeated comparable runs, CPU and memory separately. The initial promotion policy intentionally compares deterministic quality counts first. Add a reproducible latency budget deliberately as a reviewed new protocol if needed.
- Provide an explicit reviewer-only holdout invocation outside the supervisor. Report the exact evaluated commit. Keep its results outside the agent's recent-history context. If holdout feedback drives a new design, retire that holdout as a final unbiased test.

Document the freeze/check commands, the contents of each suite, the exact candidate entry point and any unavailable evidence. Validate the evaluator itself against a known-correct sample plus deliberately bad schema, citation and result samples.
