"""Validate uploads, collect evidence, and make a release-checked coverage decision."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import hashlib
import io
import json
from pathlib import Path
import re
from xml.etree import ElementTree

from pydantic import BaseModel, Field

from .damage import claim_damage, compare_damage, quote_repairs
from .intake import IntakeFailure, validate_manifest, verified_attachment
from .ocr import scan_pdf_pages
from .ranking import rank_clauses
from .stages import StageWorker


REPO = Path(__file__).resolve().parents[2]
SCHEMA = REPO / "contracts/evidence-store.schema.json"
CONTRACT = REPO / "data/synthetic-dataset/contracts/auto-policy-synthetic.md"
EURO_AMOUNT = (
    r"((?:\d+|\d{1,3}(?P<separator>[ \u00a0\u202f])\d{3}(?:(?P=separator)\d{3})*)(?:[.,]\d+)?)"
    r"[ \t\u00a0\u202f]*(?:EUR|€)(?=[\s.!]|$)"
)
QUOTE_TOTAL = re.compile(
    r"^[ \t]*(?:(?:montant[ \t]+)?total(?:[ \t]+ttc)?|"
    r"(?:grand[ \t]+|gross[ \t]+)?total(?:[ \t]+payable)?"
    r"(?:[ \t]+(?:including|incl\.?)[ \t]+(?:vat|tax)|"
    r"[ \t]*\((?:vat|tax)[ \t]+(?:incl\.?|included)\))?)"
    r"[ \t]*:[ \t]*" + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_BALANCE = re.compile(
    r"^[ \t]*(?:amount due|balance payable)[ \t]*:[ \t]*" + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_NET = re.compile(
    r"^[ \t]*(?:total ht|net(?: total)?|subtotal(?: before tax)?)[ \t]*:[ \t]*"
    + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_TAX = re.compile(
    r"^[ \t]*(?:tva|vat|tax)[ \t]*:[ \t]*" + EURO_AMOUNT + r"[ \t]*$", re.I | re.M,
)
QUOTE_MONEY_TRANSLATION = str.maketrans({",": ".", " ": None, "\u00a0": None, "\u202f": None})
QUOTE_DATE = re.compile(
    r"^[ \t]*(?:date du devis|quote date|estimate date|date of estimate)"
    r"[ \t]*:[ \t]*(\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})[ \t]*$",
    re.I | re.M,
)
QUOTE_VEHICLE = re.compile(
    r"^[ \t]*(?:identifiant v[ée]hicule|vehicle id|vin)[ \t]*:[ \t]*([-\w]+)[ \t]*$", re.I | re.M,
)
QUOTE_ZONE = re.compile(r"^[ \t]*(?:zone|damage zone)[ \t]*:[ \t]*([^\r\n]+)", re.I | re.M)
QUOTE_CLAIM = re.compile(
    r"^[ \t]*(?:claim[ \t]+(?:id|number|reference)|num[eé]ro de sinistre)[ \t]*:[ \t]*([-\w]+)[ \t]*$",
    re.I | re.M,
)
QUOTE_REFERENCE = re.compile(
    r"^[ \t]*(?:r[ée]f[ée]rence|quote ref(?:erence)?)[ \t]*:?[ \t]+([A-Z0-9-]+[ \t]+V\d+)\b",
    re.I | re.M,
)
QUOTE_REPLACES = re.compile(
    r"\b(?:annule et remplace|cancels and replaces|supersedes|replaces)"
    r"[ \t]*:?[ \t]+([A-Z0-9-]+[ \t]+V\d+)\b", re.I,
)
QUOTE_PRELIMINARY = re.compile(
    r"\b(?:remplace l['’]estimation provisoire de|replaces the preliminary estimate of)[ \t]+"
    + EURO_AMOUNT, re.I,
)
DECLARED_AMOUNT_PHRASE = (
    r"\bdeclared(?:[ \t]+estimate)?"
    r"(?:[ \t]+(?:EUR[ \t]*|€[ \t]*)?\d(?:[\d ,.]*\d)?(?:[ \t]+EUR|[ \t]*€)?)?"
    r"[ \t]+is[ \t]+"
)


class Claim(BaseModel):
    claim_id: str = Field(min_length=1)
    incident: dict
    estimated_amount_eur: str | int | float | None = None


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
    from jsonschema import Draft202012Validator

    errors = list(Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).iter_errors(store))
    if errors:
        raise ValueError(errors[0].message)
    ids = [entry["evidence_id"] for entry in store["evidences"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Evidence IDs must be unique within a claim")
    if any(entry.get("attributes", {}).get("owner") != store["claim_id"] for entry in store["evidences"]):
        raise ValueError("Evidence belongs to another claim")


def evidence(store, key, source_type, source_ref, fact, value, *, confidence=1, **attributes):
    store["evidences"].append({
        "evidence_id": key, "source_type": source_type, "source_ref": source_ref,
        "claim": fact, "confidence": confidence,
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
    damage = claim_damage(description)
    if damage is not None:
        evidence(store, "ev-form-damage", "form", "claim.json#/incident/description",
                 "Damage described in the claim", damage)


def parse_quote(data, suffix, *, page_sources=None):
    if suffix == ".pdf":
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError

        try:
            pages = [(str(number), page.extract_text() or "")
                     for number, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1)]
        except (PdfReadError, ValueError) as error:
            raise ValueError("Unreadable quote PDF") from error
        missing_text = [page for page, text in pages if not text.strip()]
        if missing_text:
            scans = scan_pdf_pages(data, missing_text, (QUOTE_TOTAL, QUOTE_NET, QUOTE_TAX, QUOTE_BALANCE, QUOTE_DATE))
            pages = [(page, scans[page][0] if page in scans else text) for page, text in pages]
            if page_sources is not None:
                page_sources.update({page: source for page, (_, source) in scans.items()})
    elif suffix == ".txt":
        pages = [("1", data.decode("utf-8-sig"))]
    else:
        raise ValueError("Unsupported quote or image extension")
    extractors = (
        ("amount", QUOTE_TOTAL, quote_money), ("date", QUOTE_DATE, iso),
        ("balance", QUOTE_BALANCE, quote_money),
        ("net", QUOTE_NET, quote_money), ("tax", QUOTE_TAX, quote_money),
        ("vehicle", QUOTE_VEHICLE, str.upper), ("zone", QUOTE_ZONE, exclusive_damage_zone),
        ("claim", QUOTE_CLAIM, str.upper),
        ("reference", QUOTE_REFERENCE, lambda value: " ".join(value.upper().split())),
        ("replaces", QUOTE_REPLACES, lambda value: " ".join(value.upper().split())),
        ("prior-amount", QUOTE_PRELIMINARY, quote_money),
    )
    fields = {key: {} for key, _, _ in extractors}
    repairs = {}
    for page, text in pages:
        text = "\n".join(text.splitlines())
        parts = quote_repairs(text)
        if parts:
            repairs[f"damage-{page}"] = (parts, page)
        for key, regex, normalize in extractors:
            for match in regex.finditer(text):
                value = normalize(match.group(1))
                if value is not None:
                    fields[key][str(value)] = page
    # A balance can reflect payments already made. Use it only as a fallback when
    # a single net amount and tax independently confirm the full repair total.
    balances = fields.pop("balance")
    if not fields["amount"] and all(len(values) == 1 for values in (balances, fields["net"], fields["tax"])):
        balance, net, tax = (Decimal(next(iter(values))) for values in (balances, fields["net"], fields["tax"]))
        if balance == net + tax:
            fields["amount"] = balances
    if not fields["amount"] and not fields["date"]:
        raise ValueError("No usable embedded quote fields")
    result = {key: (next(iter(values.items())) if len(values) == 1 else None)
              for key, values in fields.items()}
    result.update(repairs)
    return result, any(len(values) > 1 for values in fields.values())


def select_quote(quotes, claim_id):
    if not quotes:
        return None, []
    vehicles = {fields["vehicle"][0] for _, _, fields, _ in quotes if fields["vehicle"]}
    if len(vehicles) > 1 or any(fields["claim"] and fields["claim"][0] != claim_id.upper()
                                for _, _, fields, _ in quotes):
        return None, []
    if len(quotes) == 1 and quotes[0][2]["replaces"] is None:
        return quotes[0], []

    by_reference = {}
    predecessors = {}
    for quote in quotes:
        reference, replaces = quote[2]["reference"], quote[2]["replaces"]
        if reference is None or reference[0] in by_reference:
            return None, []
        current = reference[0]
        by_reference[current] = quote
        if replaces is not None:
            previous = replaces[0]
            group, revision = current.rsplit(" V", 1)
            prior_group, prior_revision = previous.rsplit(" V", 1)
            if group != prior_group or int(revision) <= int(prior_revision):
                return None, []
            predecessors[current] = previous

    replaced = set(predecessors.values())
    heads = by_reference.keys() - replaced
    if not replaced <= by_reference.keys() or len(heads) != 1:
        return None, []
    head = current = heads.pop()
    history = []
    while current in predecessors:
        current = predecessors[current]
        history.append(by_reference[current])
    if len(history) + 1 != len(quotes):
        return None, []
    return by_reference[head], history


def collect_files(attachments, root, claim_id):
    store = {"claim_id": claim_id, "evidences": []}
    issues, quotes, hashes = [], [], set()
    ocr_sources = {}
    for item in attachments:
        try:
            relative, suffix, digest, data = verified_attachment(item, root)
            if digest in hashes:
                continue
            hashes.add(digest)
            if item.role == "damage_photo":
                if ElementTree.fromstring(data).tag.rsplit("}", 1)[-1] != "svg":
                    raise ValueError("Invalid SVG root")
                evidence(store, f"ev-image-{digest[:16]}", "image", relative,
                         "Readable synthetic SVG received", "readable_svg", sha256=digest,
                         role=item.role, size_bytes=item.size_bytes, scope="integration_fixture")
            else:
                page_sources = {}
                fields, ambiguous = parse_quote(data, suffix, page_sources=page_sources)
                if ambiguous:
                    issues.append({"path": relative, "code": "ambiguous_quote", "detail": "Competing quote fields"})
                else:
                    quotes.append((relative, digest, fields, item.size_bytes))
                    ocr_sources[relative] = page_sources
        except IntakeFailure as error:
            issues.append({"path": item.path, "code": error.code, "detail": str(error)})
        except (OSError, ValueError, ElementTree.ParseError) as error:
            code = "extraction_failed" if item.role == "repair_quote" else "low_quality"
            issues.append({"path": item.path, "code": code, "detail": str(error)})
    selected, superseded = select_quote(quotes, claim_id)
    if selected is not None:
        source, digest, fields, size = selected
        for key, value in fields.items():
            if value is not None:
                fact, page = value
                evidence(store, f"ev-quote-{key}", "pdf", f"{source}#page={page}",
                         f"Quote {key}", fact, sha256=digest, role="repair_quote", size_bytes=size,
                         **ocr_sources[source].get(page, {}))
        for index, (prior_path, prior_hash, prior_fields, prior_size) in enumerate(superseded, 1):
            for key in ("reference", "replaces"):
                if prior_fields[key] is not None:
                    value, page = prior_fields[key]
                    suffix = "" if index == 1 else f"-{index}"
                    evidence(store, f"ev-quote-superseded-{key}{suffix}", "pdf", f"{prior_path}#page={page}",
                             f"Superseded quote {key}", value, sha256=prior_hash, role="repair_quote",
                             size_bytes=prior_size)
    elif quotes:
        issues.append({"code": "ambiguous_quote", "detail": "Quote identity or revision history is unresolved"})
    return store["evidences"], issues


def audit_evidence(entries, issues):
    values = {key: entry["attributes"]["value"] for key, entry in entries.items()}
    if values.get("ev-form-type") == "mechanical_failure":
        return [], [], []
    signals, signal_refs, review_refs = [], [], []

    def flag(message, *keys):
        signals.append(message)
        signal_refs.extend(keys)

    form_date, quote_date = values.get("ev-form-date"), values.get("ev-quote-date")
    declared, quoted = money(values.get("ev-form-amount")), money(values.get("ev-quote-amount"))
    net, tax = money(values.get("ev-quote-net")), money(values.get("ev-quote-tax"))
    total_key, net_key, tax_key = "ev-quote-amount", "ev-quote-net", "ev-quote-tax"
    ocr_total = entries.get(total_key, {}).get("attributes", {}).get("ocr_backend")
    tax_mismatch = net is not None and tax is not None and quoted is not None and abs(net + tax - quoted) > Decimal("0.01")
    uncertain_ocr_tax = tax_mismatch and any(
        entries[key]["attributes"].get("ocr_backend") for key in (total_key, net_key, tax_key)
    )
    if form_date and quote_date and quote_date < form_date:
        flag("Quote date predates the incident", "ev-form-date", "ev-quote-date")
    if tax_mismatch and not uncertain_ocr_tax:
        flag("Quoted net plus tax conflicts with the gross total", net_key, tax_key, total_key)
    for field, message in (
        ("vehicle", "Claim and quote identify different vehicles"),
        ("zone", "Declared damage and quoted repairs identify different exclusive zones"),
    ):
        form_key, quote_key = f"ev-form-{field}", f"ev-quote-{field}"
        if form_key in values and quote_key in values and values[form_key] != values[quote_key]:
            flag(message, form_key, quote_key)
    reported = values.get("ev-form-damage")
    repair_pages = [key for key in values if key.startswith("ev-quote-damage-")]
    if reported and repair_pages:
        comparison = compare_damage(reported, [part for key in repair_pages for part in values[key]])
        if comparison == "contradiction":
            flag("Declared damage conflicts with quoted repairs", "ev-form-damage", *repair_pages)
        elif comparison == "unverified":
            issues.append("unverified_damage_scope")
            review_refs.extend(("ev-form-damage", *repair_pages))
    comparable_key = "ev-quote-net" if values.get("ev-form-tax-basis") == "net" else "ev-quote-amount"
    comparable = money(values.get(comparable_key))
    preliminary = (values.get("ev-form-amount-status") == "preliminary"
                   and declared == money(values.get("ev-quote-prior-amount")))
    if (ocr_total and (quote_date is None or net is None or tax is None or net + tax != quoted
                       or (declared is not None and declared != comparable and not preliminary))
            or uncertain_ocr_tax):
        issues.append("unverified_ocr_quote")
        review_refs.extend(key for key in (total_key, net_key, tax_key, "ev-quote-date", "ev-form-amount")
                           if key in entries)
    if declared is not None and comparable_key == "ev-quote-net" and comparable is None and quoted is not None:
        issues.append("unverified_tax_basis")
    if declared is not None and comparable is not None and not preliminary:
        if abs(declared - comparable) > max(100, comparable * Decimal("0.20")):
            flag("Declared amount and quote materially differ", "ev-form-amount", comparable_key)
    return signals, signal_refs, review_refs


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
        refs = ["ev-audit", *get("ev-audit").get("review_evidence", []), "C-03"]
    else:
        decision, route, reason = "covered", "automatic", "covered_collision"
        refs = ["ev-form-type", "ev-form-date", "ev-policy", "ev-quote-amount", "C-01", "C-05"]
        if entries["ev-quote-amount"]["attributes"].get("ocr_backend"):
            refs.extend(("ev-quote-date", "ev-quote-net", "ev-quote-tax"))
        for paired in (
            ("ev-form-amount-status", "ev-quote-prior-amount"),
            ("ev-form-tax-basis", "ev-quote-net", "ev-quote-tax"),
        ):
            if all(key in entries for key in paired):
                refs.extend(paired)
        if "ev-quote-superseded-reference" in entries:
            refs.extend(("ev-quote-reference", "ev-quote-replaces"))
            refs.extend(key for key in entries if key.startswith("ev-quote-superseded-"))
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


def intake_claim(payload, root, require_manifest):
    if not isinstance(payload, dict):
        raise ValueError("Expected a bundle object")
    claim = Claim.model_validate(payload.get("claim"))
    policy = Policy.model_validate(payload.get("policy"))
    if (policy.effective_from > policy.effective_to or money(policy.deductible_eur) is None
            or (policy.cap_eur is not None and money(policy.cap_eur) is None)
            or payload["claim"].get("policy_id", policy.policy_id) != policy.policy_id):
        raise ValueError("Invalid or mismatched policy")
    manifest, issues, origin = validate_manifest(payload, root, require_manifest)
    return claim, policy, manifest, issues, origin


def prepare_bundle(payload, root):
    _, _, manifest, issues, _ = intake_claim(payload, root.resolve(), False)
    if issues:
        return {"error": "invalid_input", "detail": "Could not build an attachment manifest",
                "attachment_failures": issues}
    claim = {key: value for key, value in payload["claim"].items() if key != "attachments"}
    return {"claim": claim, "policy": payload["policy"], "manifest": manifest.model_dump(mode="json")}


def form_fragment(claim):
    store = {"claim_id": claim.claim_id, "evidences": []}
    collect_form(claim, store)
    return store["evidences"]


def build_policy_evidence(policy, store):
    clauses, version = contract_sections()
    evidence(store, "ev-policy", "contract", f"policy.json#{policy.policy_id}",
             "Applicable policy", policy.model_dump(mode="json"), version=version)
    for clause, text in clauses.items():
        evidence(store, f"ev-contract-{clause.lower()}", "contract", f"auto-policy-synthetic.md#{clause}",
                 text.strip(), clause, version=version)
    values = get_entries(store)
    kind = values.get("ev-form-type", {}).get("attributes", {}).get("value")
    day = values.get("ev-form-date", {}).get("attributes", {}).get("value")
    if kind == "mechanical_failure":
        contexts = ["mechanical"]
    elif kind == "collision" and day and ("collision_damage" not in policy.coverage
            or not policy.effective_from.isoformat() <= day <= policy.effective_to.isoformat()):
        contexts = ["coverage_period", "collision"]
    elif store["fraud"]["signals"]:
        contexts = ["contradiction", "collision"]
    elif store["consistency"]["issues"] or values["ev-audit"]["attributes"]["value"]["missing"]:
        contexts = ["evidence"]
    else:
        contexts = ["collision", "payment"]
    try:
        ranking = rank_clauses(clauses, contexts)
    except (OSError, ValueError, KeyError, TypeError) as error:
        ranking = {"code": "embedding_index_unavailable", "detail": str(error)}
        store["consistency"]["issues"].append("embedding_index_unavailable")
        if store["consistency"]["status"] == "consistent":
            store["consistency"]["status"] = "ambiguous"
    return store, ranking


def finalize_audit(store, issues):
    entries = get_entries(store)
    issues = list(issues)
    signals, signal_refs, review_refs = audit_evidence(entries, issues)
    missing = [name for key, name in (("ev-form-date", "incident date"),
                                      ("ev-form-type", "incident type"), ("ev-quote-amount", "repair quote"))
               if key not in entries]
    evidence(store, "ev-audit", "form", "audit#material-facts", "Consistency and completeness review",
             {"missing": missing, "signal_evidence": signal_refs, "review_evidence": review_refs, "issues": issues})
    store["fraud"] = {"score": 0.12 if not signals else min(0.95, 0.65 + 0.1 * len(signals)),
                      "signals": signals}
    store["consistency"] = {"status": "inconsistent" if signals else "ambiguous" if missing or issues else "consistent",
                            "issues": sorted(set(issues)) + signals}
    return store, sorted(set(issues))


def isolated_decision(store):
    check_store(store)
    return arbitrate(store)


def process(payload, root, *, require_manifest=False, timeouts=None):
    """Validate, extract independent evidence concurrently, and release via a blind worker."""
    diagnostics = []

    def note(result):
        diagnostics.append(result.diagnostic())
        return result

    def failed(result):
        return {"error": result.code, "detail": result.detail, "stages": diagnostics}

    with StageWorker(timeouts) as control:
        intake = note(control.run("intake", intake_claim, payload, root.resolve(), require_manifest))
        if intake.code:
            return failed(intake)
        claim, policy, manifest, intake_failures, origin = intake.value
        attachment_failures = list(intake_failures)
        if intake_failures:
            diagnostics[0].update(status="degraded", issues=intake_failures)
        store = {"claim_id": claim.claim_id, "domain": "auto", "evidences": []}
        with ExitStack() as stack, ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(control.run, "form", form_fragment, claim)]
            for role, stage in (("repair_quote", "repair_quote"), ("damage_photo", "damage_image")):
                files = [item for item in manifest.attachments if item.role == role]
                if files:
                    specialist = stack.enter_context(StageWorker(timeouts))
                    jobs.append(pool.submit(specialist.run, stage, collect_files, files, root.resolve(), claim.claim_id))
            for job in jobs:
                fragment = job.result()
                diagnostic = fragment.diagnostic()
                diagnostics.append(diagnostic)
                if fragment.code:
                    attachment_failures.append({"stage": fragment.stage, "code": fragment.code, "detail": fragment.detail})
                elif fragment.stage == "form":
                    store["evidences"].extend(fragment.value)
                else:
                    records, issues = fragment.value
                    store["evidences"].extend(records)
                    attachment_failures.extend(issues)
                    if issues:
                        diagnostic.update(status="degraded", issues=issues)
        issues = sorted({item["code"] for item in attachment_failures})
        audit = note(control.run("audit", finalize_audit, store, issues))
        if audit.code:
            return failed(audit)
        audited_store, issues = audit.value
        policy_result = note(control.run("policy_retrieval", build_policy_evidence, policy, audited_store))
        if policy_result.code:
            return failed(policy_result)
        store, ranking = policy_result.value
        if "code" in ranking:
            diagnostics[-1].update(status="degraded", **ranking)

    with StageWorker(timeouts) as blind:
        draft = note(blind.run("arbiter", isolated_decision, store))
        if draft.code:
            return failed(draft)
        result = note(blind.run("release", release, store, draft.value))
        if result.code:
            return failed(result)
        if result.value.get("error"):
            diagnostics[-1].update(status="failed", code=result.value["error"])
    return {"evidence_store": store, "input_issues": issues, "attachment_failures": attachment_failures,
            "manifest": manifest.model_dump(mode="json"), "manifest_origin": origin, "policy_ranking": ranking,
            "stages": diagnostics, **result.value}
