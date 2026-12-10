"""Validate uploads, collect evidence, and make a release-checked coverage decision."""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
from xml.etree import ElementTree

from jsonschema import Draft202012Validator
from pydantic import BaseModel, Field


REPO = Path(__file__).resolve().parents[2]
SCHEMA = REPO / "contracts/evidence-store.schema.json"
CONTRACT = REPO / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"
MAX_FILE = 20 * 1024 * 1024
QUOTE_TOTAL = re.compile(
    r"^\s*(?:montant\s+)?total(?:\s+ttc)?\s*:\s*"
    r"((?:\d+|\d{1,3}(?P<separator>[ \u00a0\u202f])\d{3}(?:(?P=separator)\d{3})*)(?:[.,]\d+)?)"
    r"\s+EUR\s*$",
    re.I | re.M,
)
QUOTE_MONEY_TRANSLATION = str.maketrans({",": ".", " ": None, "\u00a0": None, "\u202f": None})
QUOTE_DATE = re.compile(r"^\s*date du devis\s*:\s*(\d{4}-\d{2}-\d{2})\s*$", re.I | re.M)


class Attachment(BaseModel):
    path: str
    type: str
    role: str | None = None
    sha256: str | None = None


class Claim(BaseModel):
    claim_id: str = Field(min_length=1)
    incident: dict
    estimated_amount_eur: str | int | float | None = None
    attachments: list[Attachment] = Field(default_factory=list)


class Policy(BaseModel):
    policy_id: str = Field(min_length=1)
    effective_from: date
    effective_to: date
    coverage: list[str]
    deductible_eur: str | int | float
    cap_eur: str | int | float | None = None


def money(value):
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except InvalidOperation:
        return None
    return amount if amount.is_finite() and 0 <= amount <= Decimal("1000000000000") else None


def quote_money(value):
    return money(value.translate(QUOTE_MONEY_TRANSLATION))


def iso(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return None


def check_store(store):
    errors = list(Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).iter_errors(store))
    if errors:
        raise ValueError(errors[0].message)
    ids = [entry["evidence_id"] for entry in store["evidences"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Evidence IDs must be unique within a claim")
    if any(entry.get("attributes", {}).get("owner") != store["claim_id"] for entry in store["evidences"]):
        raise ValueError("Evidence belongs to another claim")


def evidence(store, key, source_type, source_ref, fact, value, **attributes):
    store["evidences"].append({
        "evidence_id": key, "source_type": source_type, "source_ref": source_ref,
        "claim": fact, "confidence": 1,
        "attributes": {"owner": store["claim_id"], "value": value, **attributes},
    })


def get_entries(store):
    return {entry["evidence_id"]: entry for entry in store["evidences"]}


def contract_sections():
    text = CONTRACT.read_text(encoding="utf-8")
    sections = re.split(r"(?m)^## Clause (C-\d+) - ", text)
    clauses = dict(zip(sections[1::2], sections[2::2]))
    if set(clauses) != {"C-01", "C-02", "C-03", "C-04", "C-05"}:
        raise ValueError("The installed policy clauses are incomplete")
    return clauses, hashlib.sha256(CONTRACT.read_bytes()).hexdigest()


def collect_form(claim, store):
    incident = claim.incident
    kind = incident.get("type")
    if kind is None and "choc" in str(incident.get("description", "")).casefold():
        kind = "collision"
    for key, path, fact, val in (
        ("type", "/incident/type" if incident.get("type") else "/incident/description", "Declared incident type", kind),
        ("date", "/incident/date", "Declared incident date", iso(incident.get("date"))),
        ("amount", "/estimated_amount_eur", "Declared estimate EUR", money(claim.estimated_amount_eur)),
    ):
        if val is not None:
            evidence(store, f"ev-form-{key}", "form", f"claim.json#{path}", fact, str(val))


def parse_quote(data, suffix):
    if suffix == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            pages = [(str(number), page.extract_text() or "")
                     for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1)]
        except (PdfReadError, ValueError) as error:
            raise ValueError("Unreadable quote PDF") from error
    elif suffix == ".txt":
        pages = [("1", data.decode("utf-8-sig"))]
    else:
        raise ValueError("Unsupported quote or image extension")
    fields = {"amount": {}, "date": {}}
    for page, text in pages:
        for key, regex, normalize in (("amount", QUOTE_TOTAL, quote_money), ("date", QUOTE_DATE, iso)):
            for match in regex.finditer(text):
                value = normalize(match.group(1))
                if value is not None:
                    fields[key][str(value)] = page
    if not any(fields.values()):
        raise ValueError("No usable embedded quote fields")
    result = {key: (next(iter(values.items())) if len(values) == 1 else None)
              for key, values in fields.items()}
    return result, any(len(values) > 1 for values in fields.values())


def collect_files(claim, root, store):
    issues, quotes, hashes = [], [], set()
    for item in claim.attachments:
        relative = PurePosixPath(item.path.replace("\\", "/"))
        path = (root / relative).resolve()
        if relative.is_absolute() or ".." in relative.parts or not path.is_relative_to(root):
            issues.append("invalid_input")
            continue
        if not path.is_file():
            issues.append("missing_attachment")
            continue
        try:
            if path.stat().st_size > MAX_FILE:
                raise ValueError("Attachment too large")
            data = path.read_bytes()
            digest = hashlib.sha256(data).hexdigest()
            if item.sha256 is not None and item.sha256.casefold() != digest:
                issues.append("invalid_input")
                continue
            if digest in hashes:
                continue
            hashes.add(digest)
            if item.type == "image" and path.suffix.casefold() == ".svg":
                if ElementTree.fromstring(data).tag.rsplit("}", 1)[-1] != "svg":
                    raise ValueError("Invalid SVG root")
                evidence(store, f"ev-image-{digest[:16]}", "image", relative.as_posix(),
                         "Readable synthetic SVG received", "readable_svg", sha256=digest,
                         role="integration_fixture")
            elif item.type in {"pdf", "text"} and item.role in {None, "repair_quote"}:
                fields, ambiguous = parse_quote(data, path.suffix.casefold())
                if ambiguous:
                    issues.append("ambiguous_quote")
                else:
                    quotes.append((relative.as_posix(), digest, fields))
            else:
                issues.append("invalid_input")
        except (OSError, ValueError, ElementTree.ParseError):
            issues.append("extraction_failed" if item.type in {"pdf", "text"} else "low_quality")
    if len(quotes) == 1:
        source, digest, fields = quotes[0]
        for key, value in fields.items():
            if value is not None:
                fact, page = value
                evidence(store, f"ev-quote-{key}", "pdf", f"{source}#page={page}",
                         f"Quote {key}", fact, sha256=digest, role="repair_quote")
    elif len(quotes) > 1:
        issues.append("ambiguous_quote")
    return issues


def arbitrate(store):
    entries = get_entries(store)

    def get(key):
        return entries.get(key, {}).get("attributes", {}).get("value")

    policy = get("ev-policy") or {}
    kind, day = get("ev-form-type"), get("ev-form-date")
    quote = money(get("ev-quote-amount"))
    payout = None
    if kind == "mechanical_failure":
        decision, route, reason = "not_covered", "automatic", "mechanical_failure"
        refs = ["ev-form-type", "ev-policy", "C-02"]
    elif kind == "collision" and day and policy and (
            "collision_damage" not in policy["coverage"] or not policy["effective_from"] <= day <= policy["effective_to"]):
        decision, route, reason = "not_covered", "automatic", "outside_coverage"
        refs = ["ev-form-type", "ev-form-date", "ev-policy", "C-01"]
    elif kind != "collision" or not day or not policy or quote is None or "invalid_input" in store["consistency"]["issues"]:
        decision, route, reason = "undetermined", "human_review", "missing_evidence"
        refs = ["ev-audit", "C-03"]
    elif store["fraud"]["signals"]:
        decision, route, reason = "undetermined", "fraud_review", "material_contradiction"
        refs = ["ev-audit", *get("ev-audit")["signal_evidence"], "C-01", "C-04"]
    elif store["consistency"]["issues"]:
        decision, route, reason = "undetermined", "human_review", "missing_evidence"
        refs = ["ev-audit", "C-03"]
    else:
        decision, route, reason = "covered", "automatic", "covered_collision"
        refs = ["ev-form-type", "ev-form-date", "ev-policy", "ev-quote-amount", "C-01", "C-05"]
        cap = money(policy.get("cap_eur"))
        eligible = quote if cap is None else min(quote, cap)
        payout = str(max(Decimal(0), eligible - money(policy["deductible_eur"])).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP))
    return {
        "claim_id": store["claim_id"], "decision": decision, "route": route,
        "fraud_score": store["fraud"]["score"], "fraud_signals": store["fraud"]["signals"],
        "eligible_amount_eur": payout, "citations": list(dict.fromkeys(refs)),
        "confidence": 1 if route == "automatic" else 0.5, "needs_human_review": route != "automatic",
        "explanation": reason,
    }


def release(store, draft):
    if not isinstance(draft, dict):
        return {"error": "citation_invalid", "claim_id": store["claim_id"]}
    expected = arbitrate(store)
    entries = get_entries(store)
    refs = draft.get("citations")
    if not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs):
        return {"error": "citation_invalid", "claim_id": store["claim_id"]}
    if (draft != {**expected, "citations": refs}
            or sorted(refs) != sorted(expected["citations"])
            or any((f"ev-contract-{ref.lower()}" if ref.startswith("C-") else ref) not in entries for ref in refs)):
        return {"error": "citation_invalid", "claim_id": store["claim_id"]}
    policy = entries["ev-policy"]["attributes"]
    for ref in refs:
        if ref.startswith("C-"):
            clause = entries[f"ev-contract-{ref.lower()}"]["attributes"]
            if clause.get("version") != policy["version"] or clause.get("value") != ref:
                return {"error": "citation_invalid", "claim_id": store["claim_id"]}
    return {"decision": draft, "letter": letter(store, draft)}


def letter(store, decision):
    reason = decision["explanation"]
    if reason == "covered_collision":
        policy = get_entries(store)["ev-policy"]["attributes"]["value"]
        return {"kind": "approval", "amount_eur": decision["eligible_amount_eur"],
                "deductible_eur": str(policy["deductible_eur"]),
                "text": f"Covered collision. Eligible amount: EUR {decision['eligible_amount_eur']}. "
                        f"Deductible: EUR {policy['deductible_eur']}."}
    if decision["decision"] == "not_covered":
        clause = "C-02" if reason == "mechanical_failure" else "C-01"
        return {"kind": "decline", "clause": clause, "text": f"Coverage declined under {clause}."}
    if reason == "missing_evidence":
        missing = get_entries(store)["ev-audit"]["attributes"]["value"]["missing"]
        if missing:
            return {"kind": "document_request", "missing": missing,
                    "text": "Please supply: " + ", ".join(missing) + "."}
    return {"kind": "review_notice", "text": "Your claim needs further review."}


def process(payload, root):
    if not isinstance(payload, dict):
        raise ValueError("Expected a bundle object")
    claim = Claim.model_validate(payload.get("claim"))
    policy = Policy.model_validate(payload.get("policy"))
    if (policy.effective_from > policy.effective_to or money(policy.deductible_eur) is None
            or (policy.cap_eur is not None and money(policy.cap_eur) is None)
            or payload["claim"].get("policy_id", policy.policy_id) != policy.policy_id):
        raise ValueError("Invalid or mismatched policy")
    clauses, version = contract_sections()
    store = {"claim_id": claim.claim_id, "domain": "auto", "evidences": []}
    collect_form(claim, store)
    issues = collect_files(claim, root, store)
    evidence(store, "ev-policy", "contract", f"policy.json#{policy.policy_id}",
             "Applicable policy", policy.model_dump(mode="json"), version=version)
    for clause, text in clauses.items():
        evidence(store, f"ev-contract-{clause.lower()}", "contract", f"auto-policy-synthetic.md#{clause}",
                 text.strip(), clause, version=version)
    entries = get_entries(store)
    values = {key: entry["attributes"]["value"] for key, entry in entries.items()}
    signals, signal_refs = [], []
    form_date, quote_date = values.get("ev-form-date"), values.get("ev-quote-date")
    declared, quoted = money(values.get("ev-form-amount")), money(values.get("ev-quote-amount"))
    if form_date and quote_date and quote_date < form_date:
        signals.append("Quote date predates the incident")
        signal_refs.extend(["ev-form-date", "ev-quote-date"])
    if declared is not None and quoted is not None and abs(declared - quoted) > max(100, quoted * Decimal("0.20")):
        signals.append("Declared amount and quote materially differ")
        signal_refs.extend(["ev-form-amount", "ev-quote-amount"])
    missing = [name for key, name in (("ev-form-date", "incident date"),
                                      ("ev-form-type", "incident type"), ("ev-quote-amount", "repair quote"))
               if key not in entries]
    evidence(store, "ev-audit", "form", "audit#material-facts", "Consistency and completeness review",
             {"missing": missing, "signal_evidence": signal_refs, "issues": issues})
    store["fraud"] = {"score": 0.12 if not signals else min(0.95, 0.65 + 0.1 * len(signals)),
                      "signals": signals}
    store["consistency"] = {"status": "inconsistent" if signals else "ambiguous" if missing or issues else "consistent",
                            "issues": sorted(set(issues)) + signals}
    check_store(store)
    return {"evidence_store": store, "input_issues": sorted(set(issues)), **release(store, arbitrate(store))}
