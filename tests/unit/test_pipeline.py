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
