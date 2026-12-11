"""Rank complete contract clauses using an offline Qwen3 embedding index."""

import hashlib
import json
import math
from pathlib import Path


MODEL = "Qwen/Qwen3-Embedding-0.6B"
DIMENSIONS = 128
INDEX = Path(__file__).with_name("clause_embeddings.json")
CONTEXTS = {
    "collision": "Coverage for a vehicle collision during the insurance policy period.",
    "mechanical": "Engine breakdown or mechanical failure without an insured collision.",
    "coverage_period": "Incident outside the effective insurance policy period and collision coverage.",
    "evidence": "Missing, unreadable or uncertain claim evidence that requires human review.",
    "contradiction": "Material contradictions among the incident date, description, vehicle or repair quote that need fraud review.",
    "payment": "Repair reimbursement amount after subtracting the insurance deductible from eligible costs.",
}


def corpus_hash(clauses):
    canonical = json.dumps({key: val.strip() for key, val in clauses.items()}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def embedding(value):
    if (not isinstance(value, list) or len(value) != DIMENSIONS
            or any(type(x) not in (int, float) or not math.isfinite(x) for x in value)):
        raise ValueError("Invalid Qwen3 embedding vector")
    norm = math.sqrt(sum(x * x for x in value))
    if not norm:
        raise ValueError("Empty Qwen3 embedding vector")
    return [x / norm for x in value]


def rank_clauses(clauses, contexts):
    """Use the exact frozen corpus and rank against an average of supported claim contexts."""
    index = json.loads(INDEX.read_text(encoding="utf-8"))
    if (index["model"] != MODEL or index["corpus_sha256"] != corpus_hash(clauses)
            or index["contexts"] != CONTEXTS or index["dimensions"] != DIMENSIONS
            or set(index["clause_vectors"]) != set(clauses)):
        raise ValueError("The Qwen3 index does not match the policy corpus and query contexts")
    queries = [embedding(index["query_vectors"][item]) for item in contexts]
    query = embedding([sum(column) / len(queries) for column in zip(*queries)])
    ranked = []
    for clause_id, raw in index["clause_vectors"].items():
        score = sum(a * b for a, b in zip(query, embedding(raw)))
        ranked.append({"clause": clause_id, "score": round(score, 6)})
    ranked.sort(key=lambda row: (-row["score"], row["clause"]))
    return {"model": MODEL, "revision": index["revision"], "contexts": list(contexts), "clauses": ranked}
