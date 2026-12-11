from hashlib import sha256
import json

from fastapi.testclient import TestClient

from vericlaim.api import app


QUOTE = b"Total TTC: 950 EUR\nEstimate date: 2025-07-18\n"


def claim_request(quote=QUOTE, path="shop/quote.txt"):
    return {
        "claim": {"claim_id": "API-1", "incident": {"date": "2025-07-17", "type": "collision"}},
        "policy": {"policy_id": "API-AUTO", "effective_from": "2025-01-01", "effective_to": "2025-12-31",
                   "coverage": ["collision_damage"], "deductible_eur": "150"},
        "manifest": {"claim_id": "API-1", "attachments": [
            {"path": path, "type": "text", "role": "repair_quote",
             "size_bytes": len(quote), "sha256": sha256(quote).hexdigest()},
        ]},
    }


def submit(client, payload, uploads=()):
    files = [("bundle", ("bundle.json", json.dumps(payload), "application/json"))]
    files.extend(("attachments", upload) for upload in uploads)
    return client.post("/claims", files=files)


def test_api_returns_pipeline_decision_and_evidence():
    response = submit(TestClient(app), claim_request(), [("shop/quote.txt", QUOTE, "text/plain")])
    assert response.status_code == 200
    result = response.json()
    assert result["decision"]["eligible_amount_eur"] == "800.00"
    assert result["decision"]["route"] == "automatic"
    assert "ev-quote-amount" in result["decision"]["citations"]
    assert result["letter"]["amount_eur"] == "800.00"
    assert result["evidence_store"]["claim_id"] == "API-1"


def test_api_reports_missing_or_mismatched_attachment_without_releasing_payout():
    client = TestClient(app)
    for uploads, expected in [((), "missing_attachment"),
                              ([("shop/quote.txt", QUOTE.replace(b"950", b"960"), "text/plain")], "invalid_input")]:
        response = submit(client, claim_request(), uploads)
        assert response.status_code == 200
        result = response.json()
        assert result["decision"]["route"] == "human_review"
        assert result["decision"]["eligible_amount_eur"] is None
        assert expected in result["input_issues"]


def test_api_rejects_invalid_manifest_and_upload_names():
    client = TestClient(app)
    for payload, uploads in [
        (claim_request(path="../quote.txt"), ()),
        (claim_request(), [("other.txt", QUOTE, "text/plain")]),
        (claim_request(), [("../quote.txt", QUOTE, "text/plain")]),
        ({"claim": {}}, ()),
    ]:
        response = submit(client, payload, uploads)
        assert response.status_code == 422
        assert response.json()["error"] == "invalid_input"
