import hashlib
import io

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from vericlaim.pipeline import parse_quote, process, release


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
