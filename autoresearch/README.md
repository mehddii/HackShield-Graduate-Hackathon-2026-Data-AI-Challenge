# Base evaluation and experiments

Run from the repository root with Python 3.11 and the dependencies in [requirements.txt](../requirements.txt). A baseline verifies the six release gates and seeds the local `hackshield-experiment-best` ref from the current commit on a fresh clone.

```powershell
python autoresearch/start.py baseline
New-Item -ItemType Directory -Path artifacts -Force | Out-Null
python autoresearch/eval/evaluate.py --candidate . --suite development --out artifacts/development-result.json
```

The expected result is 12/12 exact development decisions, routes and payouts and 55/55 evidence facts. `eval/freeze.json` pins the development data and the public kit. Keep those bytes intact. The reviewer can use `eval/reviewer_holdout.py` with a private pack, a full candidate SHA and a new private output destination.

```text
python autoresearch/eval/reviewer_holdout.py --repo . --candidate-ref <full-sha> --require-manifest --pack <private-pack.zip> --out <new-private-result.json>
```

## Developer and data scientist

The data scientist reviews approved data and records hypotheses in [DATA_REPORT.md](../research/DATA_REPORT.md), [feature_registry.json](../research/feature_registry.json), and [BACKLOG.md](../research/BACKLOG.md). The developer uses those versioned notes and recent development results. Use the [data scientist prompt](loop/prompts/data-scientist.md) and [evaluator maintainer prompt](loop/prompts/evaluator-maintainer.md) when refreshing the study or designing a new benchmark. Keep private holdout data in the reviewer’s workspace.

The supervisor starts one fresh implementation session per round. It allows edits under `src/` and `tests/unit/` and evaluates the resulting commit from a second clean worktree. The main checkout supplies the public evaluator and frozen manifest. The supervisor pins them and keeps both worktrees in its external state directory. A promotion requires all six release gates, fixed denominators, no metric regressions, and at least one measurable gain. The data scientist is a separate study and review step.

## Run the supervisor

Authenticate the Codex CLI first. Run a smoke round, then one candidate round on a reviewed development protocol with room for improvement.

```text
python autoresearch/start.py smoke
python autoresearch/start.py optimize --rounds 1
```

Omit `--rounds` to run continuously in the foreground. The default state directory sits next to the clone and ends in `-autoresearch-state`. Use `--state <path-outside-checkout>` to choose another directory. Create a `STOP` file there to request a graceful stop, or use Ctrl+C to interrupt the active process. Remove the marker before resuming. The state directory contains `experiments.jsonl` and the per-run logs. Reuse the matching Git ref and protocol state on the same machine.

The published Base already scores the maximum on the current development protocol. Use a separate clone and state directory for a reviewed protocol change. Give any new behavior a development regression and evaluate it on an independent reviewer set before drawing a broader generalization conclusion.
