import json
from pathlib import Path

def build_index(payload):
    import torch
    from transformers import AutoModel, AutoTokenizer

    if not torch.cuda.is_available():
        raise RuntimeError("A CUDA GPU is required for the planned indexing run")
    revision = payload["revision"]
    name = payload["model"]
    tokenizer = AutoTokenizer.from_pretrained(name, revision=revision, padding_side="left")
    model = AutoModel.from_pretrained(name, revision=revision, torch_dtype=torch.float16).cuda().eval()
    contexts = payload["contexts"]
    clauses = payload.pop("clauses")
    documents = [f"{name}: {text.strip()}" for name, text in clauses.items()]
    queries = [f"Instruct: Retrieve relevant clauses of a motor insurance contract for this claim context.\nQuery: {query}"
               for query in contexts.values()]
    tokens = tokenizer(documents + queries, padding=True, truncation=True, max_length=256, return_tensors="pt").to("cuda")
    with torch.inference_mode():
        hidden = model(**tokens).last_hidden_state[:, -1, :payload["dimensions"]].float()
        normalized = torch.nn.functional.normalize(hidden, p=2, dim=1).cpu().tolist()
    split = len(clauses)
    payload["clause_vectors"] = dict(zip(clauses, normalized[:split]))
    payload["query_vectors"] = dict(zip(contexts, normalized[split:]))
    payload["index_device"] = torch.cuda.get_device_name(0)
    path = Path("/kaggle/working/clause_embeddings.json")
    path.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Embedded {len(clauses)} complete clauses and {len(contexts)} query contexts with {name} at {revision}")

build_index({'model': 'Qwen/Qwen3-Embedding-0.6B', 'revision': '97b0c614be4d77ee51c0cef4e5f07c00f9eb65b3', 'dimensions': 128, 'contexts': {'collision': 'Coverage for a vehicle collision during the insurance policy period.', 'mechanical': 'Engine breakdown or mechanical failure without an insured collision.', 'coverage_period': 'Incident outside the effective insurance policy period and collision coverage.', 'evidence': 'Missing, unreadable or uncertain claim evidence that requires human review.', 'contradiction': 'Material contradictions among the incident date, description, vehicle or repair quote that need fraud review.', 'payment': 'Repair reimbursement amount after subtracting the insurance deductible from eligible costs.'}, 'clauses': {'C-01': 'Collision damage\n\nCollision damage is covered when the incident occurs between the policy effective dates and the reported damage is consistent with the declared event.\n\n', 'C-02': 'Mechanical failure\n\nMechanical failure without an insured collision is excluded from `collision_damage` coverage.\n\n', 'C-03': 'Evidence requirement\n\nThe claimant must provide a description of the incident and reasonable evidence of the damage. Missing evidence does not prove fraud; it requires human review.\n\n', 'C-04': 'Fraud review\n\nMaterial contradictions between the declared date, the damage description, the repair estimate and available history require a fraud review. A fraud signal is not, by itself, proof of fraud.\n\n', 'C-05': 'Deductible\n\nWhen a covered claim is accepted, the deductible stated in the policy is subtracted from the eligible repair amount.'}, 'corpus_sha256': '805f9682d2b6e0f73750045b8e2942a54e165065e9664dd19748e12bc67ac6b1'})
