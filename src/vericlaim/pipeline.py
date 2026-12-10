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
EURO_AMOUNT = (
    r"((?:\d+|\d{1,3}(?P<separator>[ \u00a0\u202f])\d{3}(?:(?P=separator)\d{3})*)(?:[.,]\d+)?)"
    r"[ \t\u00a0\u202f]*(?:EUR|€)(?=[\s.!]|$)"
)
QUOTE_TOTAL = re.compile(
    r"^[ \t]*(?:(?:montant[ \t]+)?total(?:[ \t]+ttc)?|total including vat|gross total)"
    r"[ \t]*:[ \t]*" + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_NET = re.compile(
    r"^[ \t]*(?:total ht|net total|subtotal before tax)[ \t]*:[ \t]*"
    + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_TAX = re.compile(
    r"^[ \t]*(?:tva|vat|tax)[ \t]*:[ \t]*" + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_MONEY_TRANSLATION = str.maketrans({",": ".", " ": None, "\u00a0": None, "\u202f": None})
QUOTE_DATE = re.compile(
    r"^[ \t]*(?:date du devis|quote date)[ \t]*:[ \t]*(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})[ \t]*$",
    re.I | re.M,
)
QUOTE_VEHICLE = re.compile(
    r"^[ \t]*(?:identifiant v[ée]hicule|vehicle id|vin)[ \t]*:[ \t]*([-\w]+)[ \t]*$", re.I | re.M,
)
QUOTE_ZONE = re.compile(r"^[ \t]*(?:zone|damage zone)[ \t]*:[ \t]*([^\r\n]+)", re.I | re.M)
QUOTE_REFERENCE = re.compile(
    r"^[ \t]*(?:r[ée]f[ée]rence|quote ref(?:erence)?)[ \t]*:?[ \t]+([A-Z0-9-]+[ \t]+V\d+)\b",
    re.I | re.M,
)
QUOTE_REPLACES = re.compile(r"\b(?:annule et remplace|cancels and replaces)[ \t]+([A-Z0-9-]+[ \t]+V\d+)\b", re.I)
QUOTE_PRELIMINARY = re.compile(
    r"\b(?:remplace l['’]estimation provisoire de|replaces the preliminary estimate of)[ \t]+"
    + EURO_AMOUNT, re.I,
)
DECLARED_AMOUNT_PHRASE = (
    r"\bdeclared(?:[ \t]+estimate)?"
    r"(?:[ \t]+(?:EUR[ \t]*|€[ \t]*)?\d(?:[\d ,.]*\d)?(?:[ \t]+EUR|[ \t]*€)?)?"
    r"[ \t]+is[ \t]+"
)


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
    if not isinstance(value, str):
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            return date.fromisoformat(value).isoformat()
        if re.fullmatch(r"\d{2}/\d{2}/\d{4}", value):
            day, month, year = map(int, value.split("/"))
            if day > 12 or day == month:
                return date(year, month, day).isoformat()
    except ValueError:
        return None
    return None


def exclusive_damage_zone(value):
    """Read a stated exclusive zone without using mentions in negated clauses."""
    first_clause = re.split(r"[,;.!]", value, maxsplit=1)[0].strip().casefold()
    if re.fullmatch(r"(?:rear (?:bumper|damage)|(?:pare-chocs|dommages?) arri[eè]re) (?:only|uniquement)",
                    first_clause):
        return "rear"
    if re.fullmatch(r"(?:front (?:bumper|damage)|(?:pare-chocs|dommages?) avant) (?:only|uniquement)",
                    first_clause):
        return "front"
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
    description = str(incident.get("description", ""))
    if kind is None and re.search(r"\bchoc\b", description, re.I) and not re.search(r"\bsans\s+choc\b", description, re.I):
        kind = "collision"
    vehicle = incident.get("vehicle_id")
    zone = incident.get("damage_zone")
    zone = zone if zone in ("front", "rear") else exclusive_damage_zone(description)
    tax_basis = incident.get("estimate_tax_basis")
    if tax_basis is None and re.search(
            DECLARED_AMOUNT_PHRASE + r"(?:the[ \t]+)?(?:net amount|amount before tax)\b",
            description, re.I):
        tax_basis = "net"
    status = incident.get("estimate_status")
    if status is None and re.search(
            DECLARED_AMOUNT_PHRASE + r"(?:a[ \t]+|the[ \t]+)?preliminary (?:amount|estimate)\b",
            description, re.I):
        status = "preliminary"
    for key, path, fact, val in (
        ("type", "/incident/type" if incident.get("type") else "/incident/description", "Declared incident type", kind),
        ("date", "/incident/date", "Declared incident date", iso(incident.get("date"))),
        ("amount", "/estimated_amount_eur", "Declared estimate EUR", money(claim.estimated_amount_eur)),
        ("vehicle", "/incident/vehicle_id", "Declared vehicle identifier",
         vehicle.strip().upper() if isinstance(vehicle, str) and vehicle.strip() else None),
        ("zone", "/incident/damage_zone" if zone == incident.get("damage_zone") else "/incident/description",
         "Declared exclusive damage zone", zone),
        ("tax-basis", "/incident/estimate_tax_basis" if "estimate_tax_basis" in incident else "/incident/description",
         "Declared amount tax basis", tax_basis if tax_basis in ("net", "gross") else None),
        ("amount-status", "/incident/estimate_status" if "estimate_status" in incident else "/incident/description",
         "Declared amount preliminary status", status if status == "preliminary" else None),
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
    extractors = (
        ("amount", QUOTE_TOTAL, quote_money), ("date", QUOTE_DATE, iso),
        ("net", QUOTE_NET, quote_money), ("tax", QUOTE_TAX, quote_money),
        ("vehicle", QUOTE_VEHICLE, str.upper), ("zone", QUOTE_ZONE, exclusive_damage_zone),
        ("reference", QUOTE_REFERENCE, lambda value: " ".join(value.upper().split())),
        ("replaces", QUOTE_REPLACES, lambda value: " ".join(value.upper().split())),
        ("prior-amount", QUOTE_PRELIMINARY, quote_money),
    )
    fields = {key: {} for key, _, _ in extractors}
    for page, text in pages:
        text = "\n".join(text.splitlines())
        for key, regex, normalize in extractors:
            for match in regex.finditer(text):
                value = normalize(match.group(1))
                if value is not None:
                    fields[key][str(value)] = page
    if not fields["amount"] and not fields["date"]:
        raise ValueError("No usable embedded quote fields")
    result = {key: (next(iter(values.items())) if len(values) == 1 else None)
              for key, values in fields.items()}
    return result, any(len(values) > 1 for values in fields.values())


def select_quote(quotes):
    if len(quotes) == 1:
        return quotes[0], None
    if len(quotes) != 2:
        return None, None
    for current, previous in (quotes, quotes[::-1]):
        ref = current[2]["reference"]
        replaces = current[2]["replaces"]
        prior = previous[2]["reference"]
        if ref is None or replaces is None or prior is None or replaces[0] != prior[0]:
            continue
        group, revision = ref[0].rsplit(" V", 1)
        prior_group, prior_revision = prior[0].rsplit(" V", 1)
        if group == prior_group and int(revision) > int(prior_revision):
            return current, previous
    return None, None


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
    selected, superseded = select_quote(quotes)
    if selected is not None:
        source, digest, fields = selected
        for key, value in fields.items():
            if value is not None:
                fact, page = value
                evidence(store, f"ev-quote-{key}", "pdf", f"{source}#page={page}",
                         f"Quote {key}", fact, sha256=digest, role="repair_quote")
        if superseded is not None:
            prior_path, prior_hash, prior_fields = superseded
            reference, page = prior_fields["reference"]
            evidence(store, "ev-quote-superseded-reference", "pdf", f"{prior_path}#page={page}",
                     "Reference of the superseded quote", reference, sha256=prior_hash, role="repair_quote")
    elif len(quotes) > 1:
        issues.append("ambiguous_quote")
    return issues


def audit_evidence(entries, issues):
    values = {key: entry["attributes"]["value"] for key, entry in entries.items()}
    if values.get("ev-form-type") == "mechanical_failure":
        return [], []
    signals, signal_refs = [], []

    def flag(message, *keys):
        signals.append(message)
        signal_refs.extend(keys)

    form_date, quote_date = values.get("ev-form-date"), values.get("ev-quote-date")
    declared, quoted = money(values.get("ev-form-amount")), money(values.get("ev-quote-amount"))
    net, tax = money(values.get("ev-quote-net")), money(values.get("ev-quote-tax"))
    if form_date and quote_date and quote_date < form_date:
        flag("Quote date predates the incident", "ev-form-date", "ev-quote-date")
    if net is not None and tax is not None and quoted is not None and abs(net + tax - quoted) > Decimal("0.01"):
        flag("Quoted net plus tax conflicts with the gross total", "ev-quote-net", "ev-quote-tax", "ev-quote-amount")
    for field, message in (
        ("vehicle", "Claim and quote identify different vehicles"),
        ("zone", "Declared damage and quoted repairs identify different exclusive zones"),
    ):
        form_key, quote_key = f"ev-form-{field}", f"ev-quote-{field}"
        if form_key in values and quote_key in values and values[form_key] != values[quote_key]:
            flag(message, form_key, quote_key)
    comparable_key = "ev-quote-net" if values.get("ev-form-tax-basis") == "net" else "ev-quote-amount"
    comparable = money(values.get(comparable_key))
    preliminary = (values.get("ev-form-amount-status") == "preliminary"
                   and declared == money(values.get("ev-quote-prior-amount")))
    if declared is not None and comparable_key == "ev-quote-net" and comparable is None and quoted is not None:
        issues.append("unverified_tax_basis")
    if declared is not None and comparable is not None and not preliminary:
        if abs(declared - comparable) > max(100, comparable * Decimal("0.20")):
            flag("Declared amount and quote materially differ", "ev-form-amount", comparable_key)
    return signals, signal_refs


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
        for paired in (
            ("ev-quote-reference", "ev-quote-replaces", "ev-quote-superseded-reference"),
            ("ev-form-amount-status", "ev-quote-prior-amount"),
            ("ev-form-tax-basis", "ev-quote-net", "ev-quote-tax"),
        ):
            if all(key in entries for key in paired):
                refs.extend(paired)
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
    signals, signal_refs = audit_evidence(entries, issues)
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
