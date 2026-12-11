from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

from PIL import Image
import pytest

from research.ocr.receipt_benchmark import cuda_lines, field_value, masked_region, recognize, score
from vericlaim import ocr


def test_receipt_field_comparison_preserves_source_number_formats():
    assert field_value("RM 12.30", "amount", "sroie") == Decimal("12.30")
    assert field_value("Rp 12.300", "tax", "cord") == Decimal("12300")
    assert field_value("18-07-2025", "date", "sroie") == "2025-07-18"
    assert field_value("1.300", "amount", "sroie") is None
    assert field_value("Vendor XYZ 12.30", "amount", "sroie") is None


def test_region_masks_pixels_outside_the_labeled_shape():
    image = Image.new("RGB", (100, 100), "black")
    crop = masked_region(image, [[(20, 20), (90, 20), (20, 90)]])
    with Image.open(BytesIO(crop)) as region:
        assert region.getpixel((0, 0)) == (255, 255, 255)
        assert region.getpixel((20, 20)) == (0, 0, 0)
        assert region.getpixel((75, 75)) == (255, 255, 255)


def test_cuda_sort_restores_left_to_right_order_inside_single_row():
    result = SimpleNamespace(boxes=[[(80, 0)], [(10, 3)]], txts=["11,000", "SUBTOTAL"], scores=[0.94, 0.99])
    assert cuda_lines(result, left_to_right=True) == [("SUBTOTAL", 0.99), ("11,000", 0.94)]
    assert cuda_lines(result, left_to_right=False) == [("11,000", 0.94), ("SUBTOTAL", 0.99)]


def test_field_syntax_gate_rejects_ambiguous_numbers_at_high_confidence(tmp_path, monkeypatch):
    regions = tmp_path / "regions.zip"
    output = tmp_path / "results.json"
    image = BytesIO()
    Image.new("RGB", (100, 30), "white").save(image, format="PNG")
    with ZipFile(regions, "w") as pack:
        pack.writestr("cord-0000-amount.png", image.getvalue())
    monkeypatch.setattr(ocr, "recognize_cpu", lambda _: [("TOTAL 46 5,000", .99)])
    recognize(regions, "cpu", output, field_syntax_gate=True)
    row = json.loads(output.read_text())["rows"]["cord-0000-amount.png"]
    assert row["text"] == "TOTAL 46 5,000"
    assert row["accepted"] is False


def test_scoring_requires_identical_image_bytes_and_separates_transcription(tmp_path):
    label_path = tmp_path / "labels.json"
    results_path = tmp_path / "predictions.json"
    digest = sha256(b"example region").hexdigest()
    name = "sroie-0000-amount.png"
    label_path.write_text(json.dumps({"counts": {}, "labels": {
        name: {"dataset": "sroie", "field": "amount", "reference": "RM 12.30", "sha256": digest},
    }}))
    row = {"text": "12.30", "accepted": True, "latency_ms": 10, "sha256": digest}
    prediction = {"backend": "test", "rows": {name: row}}
    results_path.write_text(json.dumps(prediction))
    values = score(label_path, results_path)["scores"]["sroie"]["amount"]
    assert values["field_exact"] == 1
    assert values["cer"] == 3 / 8
    assert values["wer"] == 1 / 2
    row["sha256"] = "different"
    results_path.write_text(json.dumps(prediction))
    with pytest.raises(ValueError, match="Different image bytes"):
        score(label_path, results_path)
