# Kaggle notebooks

These are the sources of four completed Kaggle script notebooks. The checked-in scripts can be staged for any teammate’s Kaggle account. The CPU claim pipeline already has the policy embeddings and runs without Kaggle.

| Job folder | Purpose | Previous notebook under `ibrahimtanjaoui` |
| --- | --- | --- |
| [clause_embeddings](clause_embeddings) | Embed five policy clauses and six retrieval contexts with Qwen3-Embedding-0.6B. The staged source contains the pinned model revision and synthetic policy corpus. | `hackshield-qwen-clause-embeddings` |
| [vehide_pilot](vehide_pilot) | Small Tesla T4 localization pilot on 192 training and 64 validation images. | `hackshield-vehide-gpu-pilot` |
| [freeze_photos](freeze_photos) | Create the frozen 768/128/320 train, validation and test split from VehiDE. | `hackshield-vehide-photo-freeze` |
| [train_rfdetr](train_rfdetr) | Fine-tune RF-DETR Large and select a checkpoint on the validation set. The baseline script then evaluates the pinned test split. | `hackshield-vehide-rfdetr-large/1` |

## Reproduce on your Kaggle account

From the repo root, use the virtual environment created in the [quick start](../../README.md). Install Kaggle CLI 2.2.5 and authenticate. Set `your-kaggle-username` below to the account you signed in with. Staging creates private job metadata under the ignored `artifacts/kaggle/` directory. The RF-DETR stage points to the photo-freeze job under that same account. [Kaggle CLI documentation](https://github.com/Kaggle/kaggle-cli)

```powershell
$py = '.\.venv\Scripts\python.exe'
$kaggle = '.\.venv\Scripts\kaggle.exe'
& $py -m pip install kaggle==2.2.5
& $kaggle auth login
$owner = 'your-kaggle-username'

& $py research/kaggle/stage_job.py freeze_photos --owner $owner
& $kaggle kernels push -p artifacts/kaggle/freeze_photos --timeout 600
& $kaggle kernels status "$owner/hackshield-vehide-photo-freeze"
```

After the freeze reports `COMPLETE`, run the following for a reproduction of the recorded RF-DETR baseline.

```powershell
& $py research/kaggle/stage_job.py train_rfdetr --owner $owner
& $kaggle kernels push -p artifacts/kaggle/train_rfdetr --accelerator NvidiaTeslaT4 --timeout 2100
& $kaggle kernels status "$owner/hackshield-vehide-rfdetr-large"
& $kaggle kernels output "$owner/hackshield-vehide-rfdetr-large" -p artifacts/kaggle/rfdetr-output --file-pattern 'vehide-rfdetr-metrics\.json$'
```

Stage `vehide_pilot` or `clause_embeddings` in the same way and use `--accelerator NvidiaTeslaT4` to launch either GPU job. For an updated contract or query contexts, generate a new Qwen job from the repo with `python research/build_clause_index.py <new-directory> --owner <username> --revision <model-commit>`. The model revision in the original job is `97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3`. The resulting `clause_embeddings.json` must match the checked-in corpus before installing it in `src/vericlaim/`.

The raw photos come from the [VehiDE Kaggle dataset](https://www.kaggle.com/datasets/hendrichscullen/vehide-dataset-automatic-vehicle-damage-detection). The photo freezer emits `vehide-photo-freeze.json`. The trainer verifies its SHA-256 against the [frozen summary](train_rfdetr/photo-freeze-summary.json). If a later dataset version produces a different digest, use the team’s pinned freeze artifact or treat the new split as a separate evaluation protocol.

## Recorded baseline and next experiments

The [RF-DETR run metrics](train_rfdetr/baseline-metrics.json) cover RF-DETR 1.13.0, three epochs and a single Tesla T4. It reached 10.49% COCO test mAP and 41.34% mean average recall. The checkpoint `vehide-rfdetr-large.pth` is available in the private Kaggle output for authorized teammates. The detector is a research baseline and is currently too weak to drive automatic decisions.

For tuning, use training and validation only and skip the test materialization and evaluation in the baseline script. Record the selected checkpoint, dataset freeze and configuration. Use an untouched test set for the next generalization measurement.
