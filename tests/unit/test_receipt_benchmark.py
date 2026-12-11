from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json

from PIL import Image
import pytest

from research.ocr.receipt_benchmark import field_value, masked_region, score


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
