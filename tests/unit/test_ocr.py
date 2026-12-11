import hashlib
import io
from shutil import which

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
import pypdfium2 as pdfium
import pytest

from vericlaim import ocr
from vericlaim.pipeline import QUOTE_TOTAL, parse_quote, process


ENGLISH = ("Repair estimate", "Estimate date: 2025-07-18", "Repair front bumper.",
           "Net total: 800.00 EUR", "VAT: 160.00 EUR", "Grand Total: 960.00 EUR")
FRENCH = ("Devis de réparation", "Date du devis: 2025-07-18", "Réparer le pare-chocs avant.",
          "Total HT: 800,00 EUR", "TVA: 160,00 EUR", "Total TTC: 960,00 EUR")
TABLE_QUOTES = [
    ("Repair estimate", "Repair front bumper.", ("Estimate date", "2025-07-18"),
     ("Net total", "800.00 EUR"), ("VAT", "160.00 EUR"), ("Grand Total", "960.00 EUR")),
    ("Devis de réparation", "Réparer le pare-chocs avant.", ("Date du devis", "2025-07-18"),
     ("Total HT", "800,00 EUR"), ("TVA", "160,00 EUR"), ("Total TTC", "960,00 EUR")),
]


def text_pdf(lines):
    writer = PdfWriter()
    page = writer.add_blank_page(width=576, height=360)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                             NameObject("/Subtype"): NameObject("/Type1"),
                             NameObject("/BaseFont"): NameObject("/Helvetica"),
                             NameObject("/Encoding"): NameObject("/WinAnsiEncoding")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    commands = []
    for index, line in enumerate(lines):
        row = 308 - index * 35
        if isinstance(line, tuple):
            label, value = line
            commands.extend((f"1 0 0 1 420 {row + 1} Tm ({value}) Tj", f"1 0 0 1 49 {row} Tm ({label}) Tj"))
        else:
            commands.append(f"1 0 0 1 49 {row} Tm ({line}) Tj")
    stream.set_data(("BT /F1 20 Tf " + " ".join(commands) + " ET").encode("cp1252"))
    page.replace_contents(stream)
    with io.BytesIO() as output:
        writer.write(output)
        return output.getvalue()


def scanned_pdf(lines):
    with pdfium.PdfDocument(text_pdf(lines)) as document, io.BytesIO() as output:
        page = document[0]
        bitmap = page.render(scale=2)
        try:
            with bitmap.to_pil().convert("RGB") as image:
                image.save(output, format="PDF", resolution=144)
        finally:
            bitmap.close()
            page.close()
        return output.getvalue()


@pytest.fixture
def cpu_ocr(monkeypatch):
    if which("tesseract") is None:
        pytest.skip("Tesseract is required for the scanned-PDF integration tests")
    monkeypatch.setenv("VERICLAIM_OCR", "cpu")


def submit_scan(tmp_path, content):
    (tmp_path / "quote.pdf").write_bytes(content)
    return process({
        "claim": {"claim_id": "OCR-1", "incident": {"type": "collision", "date": "2025-07-17",
                                                   "description": "Front bumper dented."},
                  "estimated_amount_eur": "960.00"},
        "policy": {"policy_id": "OCR-AUTO", "effective_from": "2025-01-01", "effective_to": "2025-12-31",
                   "coverage": ["collision_damage"], "deductible_eur": "125"},
        "manifest": {"claim_id": "OCR-1", "attachments": [
            {"path": "quote.pdf", "type": "pdf", "role": "repair_quote", "size_bytes": len(content),
             "sha256": hashlib.sha256(content).hexdigest()},
        ]},
    }, tmp_path, require_manifest=True)


@pytest.mark.parametrize("lines", [ENGLISH, FRENCH], ids=["english", "french"])
def test_scanned_quote_uses_real_cpu_ocr_and_cites_the_page(cpu_ocr, tmp_path, lines):
    content = scanned_pdf(lines)
    assert not PdfReader(io.BytesIO(content)).pages[0].extract_text().strip()
    result = submit_scan(tmp_path, content)
    decision = result["decision"]
    assert decision["route"] == "automatic"
    assert decision["eligible_amount_eur"] == "835.00"
    assert {"ev-quote-amount", "ev-quote-net", "ev-quote-tax", "ev-quote-date"} <= set(decision["citations"])
    entries = {entry["evidence_id"]: entry for entry in result["evidence_store"]["evidences"]}
    assert entries["ev-quote-date"]["attributes"]["value"] == "2025-07-18"
    assert entries["ev-quote-net"]["attributes"]["value"] == "800.00"
    assert entries["ev-quote-tax"]["attributes"]["value"] == "160.00"
    assert entries["ev-quote-damage-1"]["attributes"]["value"] == [["bumper", "", "front"]]
    assert entries["ev-quote-amount"]["source_ref"] == "quote.pdf#page=1"
    assert entries["ev-quote-amount"]["attributes"]["ocr_backend"] == "tesseract_cpu"
    assert ocr.MIN_CONFIDENCE <= entries["ev-quote-amount"]["confidence"] <= 1


def test_scan_with_unconfirmed_amount_or_unreadable_page_routes_to_review(cpu_ocr, tmp_path):
    unconfirmed = submit_scan(tmp_path, scanned_pdf(ENGLISH[:3] + ENGLISH[-1:]))
    assert unconfirmed["decision"]["route"] == "human_review"
    assert unconfirmed["decision"]["eligible_amount_eur"] is None
    assert "unverified_ocr_quote" in unconfirmed["input_issues"]
    unreadable = submit_scan(tmp_path, scanned_pdf(()))
    assert unreadable["decision"]["route"] == "human_review"
    assert unreadable["decision"]["eligible_amount_eur"] is None
    assert "extraction_failed" in unreadable["input_issues"]


@pytest.mark.parametrize("lines", TABLE_QUOTES, ids=["english", "french"])
def test_scanned_quote_with_separate_label_and_amount_columns(cpu_ocr, tmp_path, lines):
    result = submit_scan(tmp_path, scanned_pdf(lines))
    decision = result["decision"]
    assert decision["route"] == "automatic", result["attachment_failures"]
    assert decision["eligible_amount_eur"] == "835.00"
    assert {"ev-quote-amount", "ev-quote-date", "ev-quote-net", "ev-quote-tax"} <= set(decision["citations"])


def test_ocr_quote_rows_use_geometry_and_preserve_confidence():
    label = ocr.Fragment("Total TTC", .99, 40, 52, 115, 68)
    value = ocr.Fragment("960,00 EUR", .83, 220, 50, 290, 66)
    assert ocr.quote_rows([value, label], (QUOTE_TOTAL,)) == [("Total TTC: 960,00 EUR", .83)]


def test_ocr_quote_rows_keep_ambiguous_values_and_other_rows_separate():
    label = ocr.Fragment("Total TTC", .99, 40, 52, 115, 68)
    value = ocr.Fragment("960,00 EUR", .90, 220, 50, 290, 66)
    competing_value = ocr.Fragment("9600,00 EUR", .94, 350, 51, 430, 67)
    unrelated_value = ocr.Fragment("960,00 EUR", .97, 220, 74, 290, 90)
    assert ocr.quote_rows([label, value, competing_value], (QUOTE_TOTAL,)) == [
        ("Total TTC", .99), ("960,00 EUR", .90), ("9600,00 EUR", .94),
    ]
    assert ocr.quote_rows([label, unrelated_value], (QUOTE_TOTAL,)) == [("Total TTC", .99), ("960,00 EUR", .97)]


def test_scanned_totals_that_do_not_reconcile_need_confirmation(cpu_ocr, tmp_path):
    result = submit_scan(tmp_path, scanned_pdf(ENGLISH[:-1] + ("Grand Total: 950.00 EUR",)))
    assert result["decision"]["route"] == "human_review"
    assert result["decision"]["eligible_amount_eur"] is None
    assert result["decision"]["fraud_signals"] == []
    assert "unverified_ocr_quote" in result["input_issues"]


def test_scan_preserves_the_original_page_number(cpu_ocr):
    writer = PdfWriter()
    # The first page has a native text layer, so it must stay on the pypdf path.
    writer.append(io.BytesIO(text_pdf(("Total TTC: 800.25 EUR", "Date du devis: 2025-03-02"))))
    writer.append(io.BytesIO(scanned_pdf(ENGLISH)))
    with io.BytesIO() as content:
        writer.write(content)
        sources = {}
        fields, ambiguous = parse_quote(content.getvalue(), ".pdf", page_sources=sources)
    assert ambiguous
    assert fields["net"] == ("800.00", "2")
    assert set(sources) == {"2"}


def test_api_accepts_a_scanned_quote(cpu_ocr):
    from test_api import claim_request, submit

    content = scanned_pdf(FRENCH)
    name = "quote.pdf"
    response = submit(claim_request(content, name), [(name, content, "application/pdf")])
    assert response.status_code == 200
    assert response.json()["decision"]["eligible_amount_eur"] == "810.00"
    assert response.json()["decision"]["route"] == "automatic"


def test_gpu_backend_failure_falls_back_to_cpu(monkeypatch):
    def unavailable():
        raise RuntimeError("CUDA initialization failed")

    monkeypatch.delenv("VERICLAIM_OCR", raising=False)
    monkeypatch.setattr(ocr, "gpu_engine", unavailable)
    monkeypatch.setattr(ocr, "recognize_cpu", lambda image: [("Total TTC: 960 EUR", 0.98)])
    assert ocr.recognize_page(None) == (
        "Total TTC: 960 EUR", {"ocr_backend": "tesseract_cpu", "confidence": 0.98},
    )
