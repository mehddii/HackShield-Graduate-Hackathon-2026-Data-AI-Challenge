import hashlib
import io
from time import sleep

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from vericlaim.damage import quote_repairs
from vericlaim.pipeline import contract_sections, parse_quote, prepare_bundle, process, release
from vericlaim.ranking import rank_clauses
from vericlaim.stages import StageWorker


POLICY = {"policy_id": "LOCAL-AUTO", "effective_from": "2025-03-01", "effective_to": "2025-10-31",
          "coverage": ["collision_damage"], "deductible_eur": "120"}


def bundle(kind, attachments=()):
    return {"claim": {"claim_id": "UNIT-1", "incident": {"type": kind, "date": "2025-03-01"},
                      "estimated_amount_eur": "800.25", "attachments": list(attachments)},
            "policy": POLICY}


def text_pdf():
    writer = PdfWriter()
    page = writer.add_blank_page(width=600, height=800)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 1 0 0 1 50 700 Tm (Total TTC: 800.25 EUR) Tj "
                    b"1 0 0 1 50 675 Tm (Date du devis: 2025-03-02) Tj ET")
    page.replace_contents(stream)
    target = io.BytesIO()
    writer.write(target)
    return target.getvalue()


def test_readable_pdf_quote_and_decimal_amount(tmp_path):
    content = text_pdf()
    quote = tmp_path / "quote.pdf"
    quote.write_bytes(content)
    result = process(bundle("collision", [{"type": "pdf", "path": quote.name,
                                          "sha256": hashlib.sha256(content).hexdigest()}]), tmp_path)
    assert result["decision"]["eligible_amount_eur"] == "680.25"
    assert result["letter"]["amount_eur"] == "680.25"
    assert result["input_issues"] == []


def test_exclusion_precedes_missing_quote(tmp_path):
    result = process(bundle("mechanical_failure"), tmp_path)
    assert result["decision"]["decision"] == "not_covered"
    assert result["decision"]["route"] == "automatic"
    assert result["letter"]["clause"] == "C-02"


def test_release_rejects_existing_but_irrelevant_clause(tmp_path):
    result = process(bundle("mechanical_failure"), tmp_path)
    decision = result["decision"]
    decision["citations"].append("C-01")
    assert release(result["evidence_store"], decision)["error"] == "citation_invalid"


def test_quote_parser_keeps_distinct_amounts_ambiguous():
    text = b"Total TTC: 800.25 EUR\nTotal TTC: 900 EUR\nDate du devis: 2025-03-02\n"
    fields, ambiguous = parse_quote(text, ".txt")
    assert ambiguous
    assert fields["amount"] is None
    assert fields["date"] == ("2025-03-02", "1")


def test_grouped_comma_decimal_quote_supports_automatic_payout(tmp_path):
    quote = tmp_path / "quote.txt"
    content = "Montant total TTC: 2 345,67 EUR\r\nDate du devis: 2025-03-02\r\n"
    quote.write_bytes(content.encode("utf-8"))
    payload = bundle("collision", [{"type": "text", "path": quote.name}])
    payload["claim"]["estimated_amount_eur"] = "2345.67"

    result = process(payload, tmp_path)

    assert result["decision"]["route"] == "automatic"
    assert result["decision"]["eligible_amount_eur"] == "2225.67"
    assert "ev-quote-amount" in result["decision"]["citations"]
    amount = next(entry for entry in result["evidence_store"]["evidences"]
                  if entry["evidence_id"] == "ev-quote-amount")
    assert amount["attributes"]["value"] == "2345.67"
    assert amount["source_ref"] == "quote.txt#page=1"


@pytest.mark.parametrize("total, expected", [
    ("2345,67", "2345.67"),
    ("1\u00a0234\u00a0567,89", "1234567.89"),
    ("2\u202f345.67", "2345.67"),
    ("23 45,67", None),
    ("2345 678,90", None),
    ("1 234\u202f567,89", None),
    ("2  345,67", None),
    ("2\n345,67", None),
    ("2,345.67", None),
    ("-2 345,67", None),
    ("1 000 000 000 001,00", None),
])
def test_quote_amount_requires_valid_numeric_syntax(total, expected):
    text = f"Total TTC: {total} EUR\nDate du devis: 2025-03-02\n".encode("utf-8")
    fields, ambiguous = parse_quote(text, ".txt")
    assert fields["amount"] == (None if expected is None else (expected, "1"))
    assert not ambiguous


def test_localized_quote_totals_keep_conflicting_values_ambiguous():
    text = b"Total TTC: 2345.67 EUR\nTotal TTC: 2 346,67 EUR\n"
    fields, ambiguous = parse_quote(text, ".txt")
    assert ambiguous
    assert fields["amount"] is None


def claim_with_quotes(tmp_path, *quotes):
    attachments = []
    for index, text in enumerate(quotes, start=1):
        file = tmp_path / f"quote-{index}.txt"
        file.write_text(text, encoding="utf-8")
        attachments.append({"type": "text", "path": file.name})
    return bundle("collision", attachments)


@pytest.mark.parametrize("form_fields, quote_details, cited_fact", [
    ({}, "Total HT: 600 EUR\nTVA: 120 EUR\n", "ev-quote-tax"),
    ({"vehicle_id": "UNIT-CAR-1"}, "Vehicle ID: UNIT-CAR-2\n", "ev-quote-vehicle"),
    ({"description": "Rear bumper only, front intact."},
     "Zone: pare-chocs avant uniquement; aucun dommage arriere.\n", "ev-quote-zone"),
])
def test_material_quote_contradictions_block_automatic_approval(tmp_path, form_fields, quote_details, cited_fact):
    data = quote_details + "Total TTC: 800.25 EUR\nDate du devis: 2025-03-02\n"
    claim = claim_with_quotes(tmp_path, data)
    claim["claim"]["incident"].update(form_fields)
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "fraud_review"
    assert decision["eligible_amount_eur"] is None
    assert cited_fact in decision["citations"]


def test_net_is_compared_to_net_and_payout_uses_gross(tmp_path):
    claim = claim_with_quotes(
        tmp_path, "Total HT: 800.25 EUR\nTVA: 400 EUR\nTotal TTC: 1200.25 EUR\nDate du devis: 2025-03-02\n",
    )
    claim["claim"]["incident"]["description"] = "Declared EUR 800.25 is the net amount before tax."
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "automatic"
    assert decision["eligible_amount_eur"] == "1080.25"
    assert "ev-quote-net" in decision["citations"]


def test_explicit_preliminary_amount_matches_current_quote_history(tmp_path):
    claim = claim_with_quotes(
        tmp_path, "Devis final: remplace l'estimation provisoire de 800.25 EUR.\n"
                  "Total TTC: 1400 EUR\nDate du devis: 2025-03-02\n",
    )
    claim["claim"]["incident"]["estimate_status"] = "preliminary"
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "automatic"
    assert decision["eligible_amount_eur"] == "1280.00"
    assert "ev-quote-prior-amount" in decision["citations"]


@pytest.mark.parametrize("older_reference, expected_route", [
    ("R1 V1", "automatic"), ("R2 V1", "human_review"),
])
def test_supersession_requires_an_exact_reference_link(tmp_path, older_reference, expected_route):
    claim = claim_with_quotes(
        tmp_path,
        "Reference R1 V2. Cancels and replaces R1 V1.\nTotal TTC: 800.25 EUR\nDate du devis: 2025-03-03\n",
        f"Reference {older_reference}\nTotal TTC: 650 EUR\nDate du devis: 2025-03-02\n",
    )
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == expected_route
    if expected_route == "automatic":
        assert "ev-quote-superseded-reference" in decision["citations"]
        assert decision["eligible_amount_eur"] == "680.25"


@pytest.mark.parametrize("description, work, route", [
    ("Hail damage confined to the roof. Mirrors intact.",
     "Replace passenger-side mirror glass only.", "fraud_review"),
    ("Left door dented but the right headlight is intact.",
     "Replace right headlight.", "fraud_review"),
    ("The left door was dented.",
     "Straighten the right door.", "human_review"),
    ("The left mirror was intact.",
     "Replace mirror glass.", "human_review"),
    ("The right mirror was intact.",
     "Replace right side mirror.", "fraud_review"),
    ("The right mirror was intact.",
     "Replace right-side mirror.", "fraud_review"),
    ("The right mirror was intact.",
     "Replace left-side mirror.", "automatic"),
    ("The driver's side mirror was damaged.",
     "Replace right mirror.", "human_review"),
    ("Damage was confined to the driver's side mirror.",
     "Replace right mirror.", "human_review"),
    ("The driver's side mirror was intact.",
     "Replace right mirror.", "human_review"),
    ("Mirrors intact.",
     "Replace passenger-side mirror.", "fraud_review"),
    ("The passenger-side mirror was damaged.",
     "Replace left mirror.", "human_review"),
    ("The left mirror was damaged.",
     "Replace passenger-side mirror.", "human_review"),
    ("The driver's side mirror was damaged.",
     "Replace driver-side mirror.", "automatic"),
    ("Rétroviseur côté conducteur intact.",
     "Remplacer le rétroviseur côté conducteur.", "fraud_review"),
    ("Rétroviseur côté passager intact.",
     "Replace passenger-side mirror.", "fraud_review"),
    ("Seul le bas de caisse gauche est rayé.",
     "Remplacer le hayon.", "fraud_review"),
    ("Tailgate dented.",
     "Remplacer le hayon.", "automatic"),
    ("Damage was confined to the driver's side fender.",
     "Renew the rear bumper cover.", "fraud_review"),
    ("Seule l'aile gauche est cabossée.",
     "Remplacer la calandre.", "fraud_review"),
    ("Windshield intact. Hood dented.",
     "Inspect windshield and straighten hood. No need to replace windshield.", "automatic"),
    ("Hood dented and windshield intact.",
     "Straighten hood and no need to replace windshield.", "automatic"),
])
def test_repair_items_are_compared_with_the_claim_description(tmp_path, description, work, route):
    claim = claim_with_quotes(tmp_path, f"Work described: {work}\nTotal TTC: 800.25 EUR\n")
    claim["claim"]["incident"]["description"] = description
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == route
    if route != "automatic":
        assert decision["eligible_amount_eur"] is None
        assert {"ev-form-damage", "ev-quote-damage-1"}.issubset(decision["citations"])


@pytest.mark.parametrize("name, expected", [
    ("tailgate", ["trunk", "", ""]),
    ("hatchback", ["trunk", "", ""]),
    ("liftgate", ["trunk", "", ""]),
    ("rocker panel", ["rocker_panel", "", ""]),
    ("left side sill", ["rocker_panel", "left", ""]),
    ("right sill", ["rocker_panel", "right", ""]),
    ("bas de caisse gauche", ["rocker_panel", "left", ""]),
    ("side window", ["side_window", "", ""]),
    ("door glass", ["side_window", "", ""]),
    ("quarter glass", ["side_window", "", ""]),
    ("vitre", ["side_window", "", ""]),
    ("vitre latérale côté passager", ["side_window", "passenger-side", ""]),
    ("rear window", ["rear_window", "", ""]),
    ("passenger-side mirror glass", ["mirror", "passenger-side", ""]),
])
def test_quote_body_part_aliases(name, expected):
    assert quote_repairs(f"Replace {name}.") == [expected]


def test_grand_total_with_vat_qualifier_and_estimate_date(tmp_path):
    claim = claim_with_quotes(
        tmp_path, "Previous grand total: 690 EUR\nTotal HT: 650.25 EUR\nTVA: 150 EUR\n"
                  "Grand total (VAT incl.): 800.25 EUR\nEstimate date: 2025-03-02\n",
    )
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "automatic"
    assert decision["eligible_amount_eur"] == "680.25"


@pytest.mark.parametrize("lines, route, payout", [
    ("Amount Due: 800.25 EUR\nNet: 700 EUR\nVAT: 100.25 EUR\n", "automatic", "680.25"),
    ("Balance Payable: 800.25 EUR\nVAT: 100.25 EUR\nSubtotal: 700 EUR\n", "automatic", "680.25"),
    ("Balance Payable: 500.25 EUR\nGrand Total: 800.25 EUR\nDeposit Paid: 300 EUR\n",
     "automatic", "680.25"),
    ("Balance Payable: 800.25 EUR\n", "human_review", None),
    ("Balance Payable: 800.25 EUR\nSubtotal: 600 EUR\nVAT: 100.25 EUR\n", "human_review", None),
    ("Grand Total: 800.25 EUR\nNet: 700 EUR\nVAT: 200.25 EUR\n", "fraud_review", None),
])
def test_quote_balances_require_corroboration_and_never_override_the_gross(tmp_path, lines, route, payout):
    claim = claim_with_quotes(tmp_path, lines + "Estimate date: 2025-03-02\n")
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == route
    assert decision["eligible_amount_eur"] == payout


def test_complete_revision_chain_uses_current_quote_and_cites_history(tmp_path):
    claim = claim_with_quotes(
        tmp_path,
        "Reference G8 V3. Cancels and replaces G8 V2.\nTotal TTC: 800.25 EUR\n",
        "Reference G8 V1\nTotal TTC: 650 EUR\n",
        "Reference G8 V2. Cancels and replaces G8 V1.\nTotal TTC: 790 EUR\n",
    )
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "automatic"
    assert decision["eligible_amount_eur"] == "680.25"
    assert {"ev-quote-reference", "ev-quote-replaces", "ev-quote-superseded-reference",
            "ev-quote-superseded-replaces", "ev-quote-superseded-reference-2"}.issubset(decision["citations"])


@pytest.mark.parametrize("references", [
    ("G8 V2. Supersedes G8 V1.",),
    ("G8 V1", "G8 V2. Supersedes G8 V1.", "G8 V3. Supersedes G8 V1."),
    ("G8 V1. Supersedes G8 V2.", "G8 V2. Supersedes G8 V1."),
    ("G8 V1\nVehicle ID: UNIT-CAR-1", "G8 V2. Supersedes G8 V1.\nVehicle ID: UNIT-CAR-2"),
    ("G8 V1\nClaim ID: ANOTHER-CLAIM", "G8 V2. Supersedes G8 V1."),
])
def test_unresolved_revision_history_goes_to_review(tmp_path, references):
    claim = claim_with_quotes(tmp_path, *(f"Reference {ref}\nTotal TTC: 800.25 EUR\n" for ref in references))
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "human_review"
    assert decision["eligible_amount_eur"] is None


@pytest.mark.parametrize("quote_text, date_text, route", [
    ("Total including VAT: 800.25 EUR\nQuote date: 2025-03-16\n", "14/03/2025", "automatic"),
    ("Total TTC: 800,25 €\nDate du devis: 2025-03-16\n", "2025-03-14", "automatic"),
    ("Total TTC: 800,25 €\nDate du devis: 2025-03-16\n", "03/04/2025", "human_review"),
])
def test_quote_and_date_formats(tmp_path, quote_text, date_text, route):
    claim = claim_with_quotes(tmp_path, quote_text)
    claim["claim"]["incident"]["date"] = date_text
    assert process(claim, tmp_path)["decision"]["route"] == route


def test_mechanical_exclusion_does_not_use_irrelevant_quote_amount_for_fraud(tmp_path):
    claim = claim_with_quotes(tmp_path, "Total TTC: 320 EUR\nDate du devis: 2025-02-20\n")
    claim["claim"]["incident"]["type"] = "mechanical_failure"
    decision = process(claim, tmp_path)["decision"]
    assert decision["route"] == "automatic"
    assert "C-02" in decision["citations"]
    assert decision["fraud_signals"] == []


def test_strict_manifest_and_attachment_provenance(tmp_path):
    payload = claim_with_quotes(tmp_path, "Total TTC: 800.25 EUR\nDate du devis: 2025-03-02\n")
    assert process(payload, tmp_path, require_manifest=True)["error"] == "invalid_input"
    canonical = prepare_bundle(payload, tmp_path)
    upload = canonical["manifest"]["attachments"][0]
    assert upload["role"] == "repair_quote"
    assert upload["size_bytes"] == (tmp_path / upload["path"]).stat().st_size
    assert upload["sha256"] == hashlib.sha256((tmp_path / upload["path"]).read_bytes()).hexdigest()
    result = process(canonical, tmp_path, require_manifest=True)
    assert result["manifest_origin"] == "submitted"
    assert result["decision"]["eligible_amount_eur"] == "680.25"
    assert [stage["stage"] for stage in result["stages"]] == [
        "intake", "form", "repair_quote", "audit", "policy_retrieval", "arbiter", "release"
    ]


@pytest.mark.parametrize("field, value", [("size_bytes", 1), ("sha256", "0" * 64), ("role", "damage_photo")])
def test_manifest_integrity_failure_has_structured_diagnostics(tmp_path, field, value):
    payload = claim_with_quotes(tmp_path, "Total TTC: 800.25 EUR\nDate du devis: 2025-03-02\n")
    canonical = prepare_bundle(payload, tmp_path)
    canonical["manifest"]["attachments"][0][field] = value
    result = process(canonical, tmp_path, require_manifest=True)
    assert result["decision"]["route"] == "human_review"
    assert result["input_issues"] == ["invalid_input"]
    specialist = next(stage for stage in result["stages"] if stage["stage"] in {"repair_quote", "damage_image"})
    assert specialist["status"] == "degraded"
    assert specialist["issues"][0]["code"] == "invalid_input"


def test_manifest_field_required(tmp_path):
    payload = claim_with_quotes(tmp_path, "Total TTC: 800.25 EUR\nDate du devis: 2025-03-02\n")
    canonical = prepare_bundle(payload, tmp_path)
    del canonical["manifest"]["attachments"][0]["size_bytes"]
    result = process(canonical, tmp_path, require_manifest=True)
    assert result["error"] == "invalid_input"
    assert result["stages"][0]["attempts"] == 1


def test_stage_timeout_retries_and_reaps_each_attempt():
    with StageWorker({"form": 0.05}) as worker:
        result = worker.run("form", sleep, 5)
        assert (result.code, result.attempts) == ("stage_timeout", 2)
        assert worker.process is None
        assert worker.run("audit", len, [1, 2]).value == 2


def test_quote_worker_timeout_degrades_to_review(tmp_path):
    payload = claim_with_quotes(tmp_path, "Total TTC: 800.25 EUR\nDate du devis: 2025-03-02\n")
    result = process(prepare_bundle(payload, tmp_path), tmp_path, require_manifest=True,
                     timeouts={"repair_quote": 0.02})
    stage = next(row for row in result["stages"] if row["stage"] == "repair_quote")
    assert stage["attempts"] == 2 and stage["code"] == "stage_timeout"
    assert result["decision"]["route"] == "human_review"


def test_qwen_clause_ranking_uses_frozen_vectors():
    clauses, _ = contract_sections()
    mechanical = rank_clauses(clauses, ["mechanical"])
    collision = rank_clauses(clauses, ["collision", "payment"])
    assert mechanical["model"] == "Qwen/Qwen3-Embedding-0.6B"
    assert mechanical["clauses"][0]["clause"] == "C-02"
    assert mechanical["clauses"] != collision["clauses"]
    assert {row["clause"] for row in collision["clauses"]} == set(clauses)
    with pytest.raises(ValueError, match="does not match"):
        rank_clauses({**clauses, "C-01": "Different policy text"}, ["collision"])
