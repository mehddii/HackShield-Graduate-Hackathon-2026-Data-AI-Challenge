# Team 1demi foundation

Start from [the team branch](https://github.com/mehddii/HackShield-Graduate-Hackathon-2026-Data-AI-Challenge/tree/BRANCH_1demi). The implementation baseline evaluated for this handoff is `493ea1ef8ffe2d200f460f18d4648cb764865103`. See the [checkout and verification commands](../README.md).

| Location | What it contains |
| --- | --- |
| [Runtime](../src/vericlaim) | Strict attachment intake, bounded specialist workers, embedded-text quote parsing, English and French damage consistency, policy ranking, blind adjudication, citation checks and letter output. |
| [Contracts](../contracts) | The claim manifest and EvidenceStore JSON schemas. |
| [Official fixtures](../data/synthetic-dataset) | The synthetic claims, policy snapshots, expected outcomes and five clauses. |
| [Autoresearch](../autoresearch) | Frozen public evaluator, development inputs, reviewer-side scoring tool, supervisor launcher and agent prompts. |
| [Dataset study](../research/DATA_REPORT.md) | Original Base data inventory and approved feature hypotheses. See also the [registry](../research/feature_registry.json) and [backlog](../research/BACKLOG.md). |
| [Kaggle jobs](../research/kaggle) | Four published script sources and their metadata, with instructions to stage and run private copies under a teammate’s account. |
| [Project brief](../BRIEF.md) | Hackathon requirements and Base, Medium and Advanced scope. [Architecture](../ARCHITECTURE.md) · [Evaluation rubric](../EVALUATION.md) · [Submission checklist](../SUBMISSION.md) |
| [Team design](design/stack.md) | Planned components and official-case verification. [Base diagram](design/01-base.png) · [Medium diagram](design/02-medium.png) · [Advanced diagram](design/03-advanced.png) |

## Measured baseline

| Check | Result |
| --- | --- |
| Unit tests | 49 passing |
| Frozen development | 12/12 exact outcomes, 55/55 material facts, all six gates |
| Original 36-case synthetic regression replay | 36/36 exact outcomes, up from 33/36, and zero wrong automatic decisions |
| Fresh 32-case targeted synthetic suite | 31/32 exact outcomes, with zero wrong automatic decisions and 7/8 fraud-review recall |
| RF-DETR Large real-photo test | 10.49% mAP@0.50:0.95, 15.06% mAP@0.50 and 41.34% mean average recall |

The 32-case suite was sealed before implementation and authored by the same agent that implemented the fixes. The one miss was a repair described as “right side mirror” after the claimant said the right mirror was intact. The extractor recognized the mirror and missed the side qualifier. The claim went to ordinary human review with no payout. The three previous failures are covered by regressions for contradictory narrative damage, alternative gross-total labels, and multi-revision quotes.

The Base runs on CPU for claim JSON and embedded-text PDF or plain-text quotes. The SVG path verifies the synthetic fixtures as integration inputs. The policy ranker uses committed Qwen3 embeddings and the coverage rules run deterministically. OCR for scans, real-photo evidence and audio are extension work.

## Continue from here

1. Verify the clone with the unit tests and frozen evaluator.
2. Add a development regression for “right side mirror” and equivalent side phrases. Verify that an ambiguous side still routes to ordinary review.
3. Measure the next candidate on a reviewer-controlled set with representative claim narratives, PDFs and scanned quotes before expanding automatic routing. Keep the claim pack and case-level results with the reviewer.
4. Use the Base as the control for Medium integration. Keep the contract, structured evidence, blind arbiter and citation checks in the main decision path.
5. Continue the GPU track on the frozen training and validation splits. Select experiments on validation. Use a separate untouched benchmark for the next real-photo generalization result. [Kaggle setup and known results](../research/kaggle/README.md)
