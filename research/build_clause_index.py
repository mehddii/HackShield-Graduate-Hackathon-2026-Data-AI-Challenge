"""Stage a private Kaggle job that embeds the public synthetic contract with Qwen3."""

import argparse
import inspect
import json
from pathlib import Path
import re
import sys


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


def prepare():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    if not re.fullmatch("[a-f0-9]{40}", args.revision):
        parser.error("--revision must be the immutable Hugging Face model commit")
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root / "src"))
    from vericlaim.pipeline import contract_sections
    from vericlaim.ranking import CONTEXTS, DIMENSIONS, MODEL, corpus_hash

    clauses, _ = contract_sections()
    payload = dict(model=MODEL, revision=args.revision, dimensions=DIMENSIONS,
                   contexts=CONTEXTS, clauses=clauses, corpus_sha256=corpus_hash(clauses))
    args.directory.mkdir(parents=True, exist_ok=True)
    source = "import json\nfrom pathlib import Path\n\n" + inspect.getsource(build_index)
    script = args.directory / "build_clause_index.py"
    program = f"{source}\nbuild_index({payload!r})\n"
    compile(program, str(script), "exec")
    script.write_text(program, encoding="utf-8")
    metadata = dict(id=f"{args.owner}/hackshield-qwen-clause-embeddings", title="HackShield Qwen Clause Embeddings",
                    code_file=script.name, language="python", kernel_type="script",
                    is_private="true", enable_gpu="true", enable_internet="true", dataset_sources=[],
                    competition_sources=[], kernel_sources=[], model_sources=[])
    (args.directory / "kernel-metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")


if __name__ == "__main__":
    prepare()
