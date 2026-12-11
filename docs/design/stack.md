# HackShield 2026
## Final upgraded stack and official-case verification

This document records the proposed architecture and model choices. See the [team handoff](../team-handoff.md) for the implemented components and current evaluation.


**Implementation revision · 10 December 2026**

The submission starts with a deterministic Python pipeline and a **GPU-free demo using the claim JSON plus a text-readable repair quote**. EvidenceStore, the blind arbiter and the citation gate remain the core. Qwen3.5-9B supplies the first photo extractor. RF-DETR Large training on VehiDE runs in parallel on the teammate’s Kaggle account. PaddleOCR-VL 1.8 and Cohere Transcribe 2 cover scan and audio extensions.

**Technology icons.** ◆ Python and Pydantic · □ JSON Schema · ◈ Qwen · ◎ RF-DETR · ▣ PaddleOCR · ≋ Cohere audio · ⊞ Next.js and TypeScript · ✓ pytest

**Verification status.** The four official fixtures are in the public kit. The team’s reading matches the proposed check order to all four cases on paper. The automated results are pending. Pin the official kit revision and expected outputs before implementation, and verify the C-02 precedence interpretation with an executable regression test.

## Build order

1. **Freeze the evaluation.** Pin the four official fixtures and expected outputs. Set aside altered claims and real VehiDE test photos, with their labels and scoring rules, before tuning either the decision rules or the models. Record the kit revision and the image split. Use a separate development set for iteration.
2. **Ship the deterministic baseline.** Run the four official cases through the pipeline. Show the form JSON and text-readable repair quote passing through two independent extractors without a GPU. Use the public-kit SVGs when the official case includes them, and exercise their input and extraction path.
3. **Add photos and train in parallel.** Run Qwen3.5-9B through the common EvidenceStore interface while your teammate trains RF-DETR Large on Kaggle. Use Qwen for a panel candidate and RF-DETR to locate and classify damage. Integrate the trained checkpoint into the demo before claiming coverage from that model.
4. **Add scanned PDFs, then audio.** Generate synthetic scanned repair quotes with known line items and totals. Record synthetic customer statements with known critical facts. Measure both extractors on material fields and run the frozen altered-claim tests.
5. **Add the review screen and dashboard.** Demonstrate an automatic decision and a review case, with their citations and reasons. Add SAM 3 last as an optional panel-mask enhancement.

## Deterministic policy check order

Record each check’s outcome and cited evidence so the precedence can be tested and inspected.

1. **Validate and gather evidence.** Check the bundle, parse usable sources, and record missing or ambiguous facts in EvidenceStore. Determine the applicable policy and incident facts. Review contradictions that affect the facts needed for a decision.
2. **Check supported exclusions before requesting missing payout documents.** When reliable incident and policy evidence establishes C-02 engine failure, decline even if the repair quote is missing, under the team’s reading of CLM-SYN-004. Validate that precedence against the pinned official expected output. If the facts for the exclusion are ambiguous, send the case to review.
3. **Check positive coverage in full.** Verify the incident type, the policy’s list of covered incidents, and whether the incident date falls in the applicable policy period. A reliably established incident outside that period is a coverage decline under the governing rule. Missing or contradictory dates go to review when they prevent a coverage decision. Apply the policy’s exact date boundaries.
4. **Check material completeness and calculate payout.** For claims still eligible, send missing payout evidence or material contradictions to review. Apply deductible, caps and rounding with Decimal once the supporting amounts are verified.
5. **Validate citations before release.** Check evidence ownership, clause applicability and support for each material reason. Block invalid drafts under the official error contract. Render any customer letter from the verified outcome.

## Final component stack

### 1. Incoming Claim Folder

**Use a claim manifest with SHA-256 checksums.** Record the claim ID, relative file path, modality, document role, byte size, and checksum. Derive mandatory document roles from the official fixtures and policy. Optional audio stays optional. The manifest provides a reproducible input inventory and supports duplicate-file detection on retries. BagIt is the reference for manifest-based file integrity. [S01]

### 2. Validation

**Use Python and a JSON Schema validator matched to the supplied schema dialect.** Validate the manifest and structured form, then open each PDF, image, or audio file with its own decoder. Check role, format, file size, and readability. Return the official `invalid_input`, `low_quality`, and `extraction_failed` states for their corresponding conditions. For an identifiable claim with missing required evidence, carry the missing role into the official review route. Verify the exact state-to-route mapping against the rubric and fixtures. [S02] [S03]


### 3. Classification

**Use explicit form fields first and validate the incident type against the policy vocabulary.** Keep the original field or supported narrative span with each classification. Route unknown or contradictory types to review when the uncertainty changes the outcome. Use Qwen3 Embedding for retrieval in the contract reasoner. The narrative-classification study remains a reference for how routing errors can propagate. [S04] [S05]

### 4. Deterministic Orchestrator

**Use a FADES-style Python state machine with bounded parallel execution.** Define the validation, extraction, evidence merge, audit, arbitration, and citation-validation steps in code. Run independent specialists concurrently where possible, with explicit timeouts and retry limits. Merge results in a stable order and verify that replaying a claim does not create extra evidence. FADES is a published motor-claims example of backend-enforced workflow control. [S06]


### 5. Image, PDF, Form and Audio Specialists

| Specialist | Exact selection | Evidence to retain |
| --- | --- | --- |
| Image | **`Qwen/Qwen3.5-9B`** for the first panel-label candidate, with an unknown option. Fine-tune **RF-DETR Large** on permitted VehiDE images to classify and localize damage. **SAM 3** is optional for panel masks. | Photo or fixture ID, region where available, panel candidate, damage type, and confidence. Track source type so annotated synthetic fixtures and real photos can be evaluated separately. |
| PDF and text | **pypdf** for embedded text in the GPU-free demo. **`PaddlePaddle/PaddleOCR-VL-1.8`** for scans and table reconstruction. | Page or row, line items, dates, currency, taxes and totals. Generate scanned quotes from known values and check exact field recovery. |
| Form | **Python `json` and Pydantic**, with the applicable schema and validation rules. | Field path, source value, dates, vehicle ID and monetary values. |
| Audio | **`CohereLabs/cohere-transcribe-2.0`** for timestamped transcription. **`openai/whisper-large-v3`** is the reference baseline. | Timestamped fact spans. Record synthetic statements and measure exact recovery of dates, identifiers, and other facts that affect the claim. |

**Fixture SVGs and real photos have different evaluation roles.** Process the kit’s SVGs in the four official cases. According to the team’s inspection, `damage-left-side.svg` labels the front-left door and the front and rear drawings say there is no notable damage. A vision model can read those captions, so the four SVG fixtures establish pipeline behavior only. Report vision scores solely on held-out **real VehiDE photos**. Use the dataset’s damage annotations for RF-DETR detection mAP@50:95, and an independently hand-labeled real-photo subset for panel-name accuracy. Report label coverage or abstentions alongside accuracy. [S06] [S07] [S08] [S09] [S10] [S24] [S27] [S28]

### 6. EvidenceStore

**Use the exact repository schema `contracts/evidence-store.schema.json`.** Specialist records flow into the validated store with the claim ID, `domain: auto`, schema-compliant `ev-…` identifiers, confidence values, fraud signals, and consistency status. Encode source locators only where allowed by the contract. Check that IDs are unique within the claim and stable on replay. Use the **vLLM Guidance backend** where a model needs constrained JSON generation, then validate the result independently. Structural validity and factual support are tested separately. [S02] [S11] [S12]


### 7. Contract Reasoner

**Use `Qwen/Qwen3-Embedding-0.6B` to rank complete clauses and inspect C-01 through C-05 directly.** Ranking helps surface the relevant context. The deterministic policy table still evaluates the full clause set, applying the check order above and the effective version, exclusions, exceptions, date window, and deductible. Retrieve the complete governing text from `data/synthetic-dataset/contracts/auto-policy-synthetic.md` and retain the required citation. LegRAG and Vera-Life are references for retrieval completeness and policy versioning. [S05] [S13] [S14] [S15] [S16]

### 8. Fraud Aggregator

**Use deterministic, evidence-linked flags for the submission.** Cite the facts behind inconsistent material dates, duplicate identifiers, or unsupported amount discrepancies. Emit a 0–1 review-priority score using the rubric’s structured field. The team is skipping CatBoost and XGBoost because the public fraud data has a different feature schema from these claims. Freeze scoring rules and the evaluation split before measuring their out-of-sample behavior. [S17] [S18] [S19]

### 9. Consistency Auditor

**Use typed comparisons for structured facts and RefChecker-style claim verification for narrative conflicts.** Align facts to the same incident, vehicle, panel, quote revision, currency, and tax basis before comparing. Use `consistent`, `ambiguous`, and `inconsistent` as defined by the contract. A bumper outside the image is ambiguous. Two reliable records giving incompatible dates for the same incident produce a contradiction. Preserve both supporting evidence IDs in the result where the schema permits. [S21]

### 10. Blind Arbiter

**Use a Python arbiter whose only case input is the validated EvidenceStore.** The contract reasoner may read the policy upstream. The arbiter receives neither raw uploads nor a way to open them. At the release gate, check that required citations are present, each evidence ID belongs to this claim, each clause belongs to the applicable policy version, and the cited evidence supports the stated reason. An invalid draft produces `citation_invalid`. Test the access boundary with raw inputs unavailable to the arbiter. [S15] [S21] [S22]

### 11. Decision or Human Review

**Use deterministic eligibility and review rules.** Release an automatic coverage outcome only when the validated evidence and policy justify it. Apply the explicit decision order. In claims without a reliably established exclusion or other conclusive denial, missing required evidence, material contradictions, unresolved coverage facts or high risk can route the claim to review under the official rules. Emit the official decision JSON with `claim_id`, `decision`, `route`, `fraud_score`, `fraud_signals`, `eligible_amount_eur`, `citations`, `confidence`, `needs_human_review`, and `explanation`. Track error among automatically decided cases alongside the share sent to review. [S16] [S18] [S23]

### 12. Output Letter

**Render three controlled letter outcomes from a validated decision record.** Approval shows the verified amount and deductible where applicable. Decline states the supported reason and applicable exclusion. A document request lists only the required missing items. Use **`Qwen/Qwen3.5-9B`** only if model-assisted phrasing is useful after the templates pass. Restrict it to permitted wording options and render amounts, document names and clauses from locked fields. Compare the letter to the verified record before release. [S12] [S15] [S24]

## Published benchmark comparisons

| Area | Published comparison | HackShield interpretation |
| --- | --- | --- |
| Workflow and classification | **FADES (2026)** reported an integrated processing time change from **30 to 12 minutes**. A separate 2026 narrative-classification study reported **91.19%** detailed accuracy with the correct route given and **82.58%** with predicted routing on its held-out insurance claims. [S04] [S06] | The time result is for the full FADES deployment. The classifier study used other loss causes and a different embedding model. Measure routing and stage latency locally. |
| PDF and audio | **OmniDocBench v1.6_full:** PaddleOCR-VL 1.8 scored **97.43 overall / 96.63 table TEDS**, versus **96.34 / 94.76** for v1.6. **Cohere's six-European-language comparison:** Transcribe 2 achieved **2.55% WER** versus **4.50%** for Whisper large-v3. [S08] [S09] | Parsing and transcription scores measure different tasks. Compare exact claim-field values on estimates and audio. Include French–Darija examples if required by the demo. |
| Images and severity | **CarDD (2023):** DCN+ and Mask R-CNN with ResNet-101 scored **57.0 vs 49.4 mask AP**. **FADES (2026):** RF-DETR Large scored **47.70% AP50** on its accident set and **11.66%** in its cross-dataset CarDD experiment. **SAM 3** scored **54.1 vs 24.6 cgF1** for OWLv2 on SA-Co/Gold concept segmentation. [S06] [S07] [S25] | Use a frozen real-photo VehiDE split for damage detection mAP and a hand-labeled subset for panel recognition. The official captioned SVGs serve as integration inputs. |
| Policy reasoning and citations | **Legal-DC (2026):** LegRAG reported **78.02% retrieval recall** versus **75.86%** for LightRAG on its Chinese legal corpus. **Vera-Life:** lifecycle exact match improved from **0.374 to 0.623** with the same generator. **InsClaimBench:** the six tested LLMs scored **47.54–73.15%** on joint decision and payout amount. [S14] [S15] [S16] | Check retrieval of every governing clause, policy-version correctness, and exact payout together. A correct label alone is an incomplete acceptance signal. |
| Fraud screening | **Hage et al. (2026):** XGBoost with Boruta scored **0.5594 PR-AUC** versus **0.2161** for logistic regression on the same historical auto-claims dataset. A separate 2026 review-capacity study selected CatBoost and reported **0.530 average precision** and **0.855 recall** on a 305-claim chronological holdout. [S18] [S19] | These are published comparisons on other feature sets. Evaluate the selected evidence-linked rules on the frozen claim tests. |
| Narrative verification and letters | **RefChecker (2024)** found that triplet-level checks improved macro-F1 by about **10 points on average** over checking a response as a whole in its own experiment. The proposed letter configuration has no official HackShield score. [S21] | Validate each material reason against its evidence. Then compare all letter fields to the accepted decision JSON. |

## Verify the four official HackShield cases

Load the four fixture inputs and expected outputs from the pinned public kit. Compare each actual decision and route to its own expected result, and compare the exact euro amount wherever the fixture defines one. Use annotated evidence IDs or expected facts and clause IDs where the official fixture provides them. Generate and check the appropriate letter or review communication when that output is enabled.

| Official case | Expected values to load from the official fixture | Result |
| --- | --- | --- |
| `CLM-SYN-001` | Decision, route, review flag, amount if specified, and expected evidence or clauses if specified. | Pending fixture run |
| `CLM-SYN-002` | Decision, route, review flag, amount if specified, and expected evidence or clauses if specified. | Pending fixture run |
| `CLM-SYN-003` | Decision, route, review flag, amount if specified, and expected evidence or clauses if specified. | Pending fixture run |
| `CLM-SYN-004` | Assert the official outcome and trace the C-02 rule order against the team’s reading. Use the kit’s expected route, amount and citations. | Pending fixture run |

### Assertions to run for each case

1. **Ingestion and evidence.** Confirm the expected file roles and execution of the required specialists. Assert a schema-valid EvidenceStore with the correct claim ID, unique evidence IDs, and traceable material facts. Verify that repeated runs keep the same decision and stable identifiers for unchanged evidence.
2. **Policy and payout.** Compare coverage, applicable exclusions and exceptions, policy version, deductible, and the final amount against the official expected result. Assert exact monetary values at the required precision.
3. **Routing and fraud.** Compare route and review flag. Verify the official route under the proposed precedence, including a supported exclusion alongside a missing quote. Require supporting evidence for every emitted fraud signal.
4. **Citations and blindness.** Assert that every required evidence ID and clause exists, belongs to the right claim or policy, and supports its reason. Re-run arbitration with raw-file access blocked. Require **0% invalid citations among released outputs**.
5. **Letter.** Compare the amount, deductible, exclusion, and missing-document list to the verified decision as applicable. Check that the letter uses the correct outcome and adds no unsupported reason.

### Perturbations and report metrics

Run at least one required perturbation. Choose a suitable official base case, change only the targeted input, and define the expected behavior from the policy and schema before running it. [S16] [S26]

| Perturbation | Expected assertion |
| --- | --- |
| Delete a required quote from an otherwise eligible claim | Record the missing role and assert the required review route and document request. |
| Engine failure plus missing quote | Expect a C-02 decline under the team’s proposed precedence. Confirm the official decline value, route and citation. Keep the missing quote visible in the trace. |
| Change a verified incident date beyond the policy period | Assert the coverage decline and its governing citation. Test an unknown date separately for the review route. |
| Replace a required input with an unreadable file | The appropriate error state is emitted, the pipeline returns a structured result, and no unsupported fact is recorded. |
| Insert an invented, cross-claim, or obsolete citation into a draft | The release gate blocks the draft and produces `citation_invalid` under the official error contract. |

Report **decision accuracy**, **exact decision-and-amount match count**, **human-review rate**, and **invalid citation rate among released decisions**. Also report the count of deliberately invalid drafts rejected. For fraud, show precision, recall, F1, and false-positive counts where the benchmark supplies fraud labels. Mark undefined metrics with the reason. Record mean and p95 latency and estimated cost per claim with model revisions, hardware, run counts, and any token or compute pricing assumptions. Use the four fixtures for acceptance, altered claims for frozen regression checks, and repeated runs for timing. Report real-photo metrics separately. Keep published benchmark scores separate from challenge measurements.

## References

- **S01** [RFC 8493. The BagIt File Packaging Format](https://www.rfc-editor.org/rfc/rfc8493.html).
- **S02** [JSON Schema Validation specification](https://json-schema.org/draft/2020-12/json-schema-validation).
- **S03** [Breck et al. Data Validation for Machine Learning, MLSys 2019](https://research.google/pubs/data-validation-for-machine-learning/).
- **S04** [A Hierarchical Machine Learning Framework for Detecting Loss Cause Misclassification in Insurance Claims Using Narrative Text, Scientific Reports 2026](https://www.nature.com/articles/s41598-026-64027-4).
- **S05** [Qwen3 Embedding paper](https://arxiv.org/abs/2506.05176) and [0.6B checkpoint](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B).
- **S06** [Arconzo et al. FADES, Expert Systems 2026](https://doi.org/10.1111/exsy.70340) and [RF-DETR implementation](https://github.com/roboflow/rf-detr).
- **S07** [SAM 3 paper and benchmark](https://ai.meta.com/research/publications/sam-3-segment-anything-with-concepts/) and [official implementation](https://github.com/facebookresearch/sam3).
- **S08** [PaddleOCR-VL 1.8 report](https://arxiv.org/abs/2612.04209), [checkpoint](https://huggingface.co/PaddlePaddle/PaddleOCR-VL-1.8), and [OmniDocBench leaderboard](https://github.com/opendatalab/OmniDocBench#end-to-end-evaluation).
- **S09** [Cohere Transcribe 2 benchmark and release](https://cohere.com/blog/transcribe-2) and [checkpoint](https://huggingface.co/CohereLabs/cohere-transcribe-2.0).
- **S10** [Whisper paper, ICML 2023](https://proceedings.mlr.press/v202/radford23a.html) and [large-v3 checkpoint](https://huggingface.co/openai/whisper-large-v3).
- **S11** [JSONSchemaBench](https://arxiv.org/abs/2501.10868).
- **S12** [vLLM structured outputs documentation](https://docs.vllm.ai/en/v0.21.0/features/structured_outputs/).
- **S13** [LegalBench-RAG, 2024](https://arxiv.org/abs/2408.10343).
- **S14** [Legal-DC and LegRAG, 2026 preprint](https://arxiv.org/abs/2603.11772).
- **S15** [Vera-Life, GroundLM 2026](https://aclanthology.org/2026.groundlm-1.18/).
- **S16** [InsClaimBench, October 2026 preprint](https://arxiv.org/abs/2610.09671).
- **S17** [Dionne et al. Optimal Auditing with Scoring, Management Science 2009](https://doi.org/10.1287/mnsc.1080.0905).
- **S18** [Insurance fraud risk screening under review capacity constraints, 2026](https://doi.org/10.1111/rmir.70053).
- **S19** [Hage et al. Risk-Based Audit Prioritization for Automobile Insurance Fraud, 2026](https://doi.org/10.3390/risks14110258).
- **S20** [G-GBM, Data Mining and Knowledge Discovery 2026](https://doi.org/10.1007/s10618-026-01249-0).
- **S21** [RefChecker. Knowledge-Centric Hallucination Detection, EMNLP 2024](https://aclanthology.org/2024.emnlp-main.395/).
- **S22** [ALCE. Enabling Large Language Models to Generate Text with Citations, EMNLP 2023](https://aclanthology.org/2023.emnlp-main.398/).
- **S23** [Geifman and El-Yaniv. Selective Classification for Deep Neural Networks, NeurIPS 2017](https://proceedings.neurips.cc/paper/2017/hash/4a8423d5e91fda00bb7e46540e2b0cf1-Abstract.html).
- **S24** [Qwen3.5-9B multimodal checkpoint](https://huggingface.co/Qwen/Qwen3.5-9B).
- **S25** [Wang et al. CarDD, IEEE Transactions on Intelligent Transportation Systems 2023](https://doi.org/10.1109/TITS.2023.3258480).
- **S26** [Ribeiro et al. Beyond Accuracy with CheckList, ACL 2020](https://aclanthology.org/2020.acl-main.442/).
- **S27** [pypdf text extraction documentation](https://pypdf.readthedocs.io/en/stable/user/extract-text.html).
- **S28** [VehiDE dataset paper, IEEE 2023](https://ieeexplore.ieee.org/abstract/document/10299490).

[S01]: https://www.rfc-editor.org/rfc/rfc8493.html
[S02]: https://json-schema.org/draft/2020-12/json-schema-validation
[S03]: https://research.google/pubs/data-validation-for-machine-learning/
[S04]: https://www.nature.com/articles/s41598-026-64027-4
[S05]: https://arxiv.org/abs/2506.05176
[S06]: https://doi.org/10.1111/exsy.70340
[S07]: https://github.com/facebookresearch/sam3
[S08]: https://github.com/opendatalab/OmniDocBench#end-to-end-evaluation
[S09]: https://cohere.com/blog/transcribe-2
[S10]: https://proceedings.mlr.press/v202/radford23a.html
[S11]: https://arxiv.org/abs/2501.10868
[S12]: https://docs.vllm.ai/en/v0.21.0/features/structured_outputs/
[S13]: https://arxiv.org/abs/2408.10343
[S14]: https://arxiv.org/abs/2603.11772
[S15]: https://aclanthology.org/2026.groundlm-1.18/
[S16]: https://arxiv.org/abs/2610.09671
[S17]: https://doi.org/10.1287/mnsc.1080.0905
[S18]: https://doi.org/10.1111/rmir.70053
[S19]: https://doi.org/10.3390/risks14110258
[S20]: https://doi.org/10.1007/s10618-026-01249-0
[S21]: https://aclanthology.org/2024.emnlp-main.395/
[S22]: https://aclanthology.org/2023.emnlp-main.398/
[S23]: https://proceedings.neurips.cc/paper/2017/hash/4a8423d5e91fda00bb7e46540e2b0cf1-Abstract.html
[S24]: https://huggingface.co/Qwen/Qwen3.5-9B
[S25]: https://doi.org/10.1109/TITS.2023.3258480
[S26]: https://aclanthology.org/2020.acl-main.442/
[S27]: https://pypdf.readthedocs.io/en/stable/user/extract-text.html
[S28]: https://ieeexplore.ieee.org/abstract/document/10299490
