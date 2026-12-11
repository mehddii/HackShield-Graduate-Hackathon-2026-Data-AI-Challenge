"""Prepare and score labeled OCR regions from the public SROIE/CORD test splits."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import statistics
from time import perf_counter
import unicodedata
from urllib.parse import urlencode
from urllib.request import urlopen
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image, ImageDraw


DATASETS = {"sroie": "jsdnrs/ICDAR2019-SROIE", "cord": "naver-clova-ix/cord-v2"}
CORD_FIELDS = {"sub_total.subtotal_price": "net", "sub_total.tax_price": "tax", "total.total_price": "amount"}
LABEL = re.compile(r"^(?:grand total|total|amount due|receipt date|invoice date|date|subtotal|tax)\s*:?\s*")
CURRENCY = re.compile(r"^(?:rm|myr|rp|idr)\.?\s*|\s*(?:rm|myr|rp|idr)$")


def text_form(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def field_value(value, field, dataset):
    value = LABEL.sub("", text_form(value), count=1)
    value = CURRENCY.sub("", value)
    if field == "date":
        for pattern in ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%Y-%m-%d"):
            try:
                return datetime.strptime(value, pattern).date().isoformat()
            except ValueError:
                continue
        return None
    if dataset == "cord" and re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", value):
        value = value.replace(".", "").replace(",", "")
    elif dataset == "cord" and re.fullmatch(r"\d{1,3}(?:\.\d{3})*,\d{1,2}", value):
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?", value):
        value = value.replace(",", "")
    return Decimal(value) if re.fullmatch(r"\d+(?:\.\d{1,2})?", value) else None


def sroie_fields(row):
    for field, key in (("date", "date"), ("amount", "total")):
        wanted = field_value(row["entities"][key], field, "sroie")
        if wanted is None:
            continue
        for word, (left, top, right, bottom) in zip(row["words"], row["bboxes"], strict=True):
            if field_value(word, field, "sroie") == wanted:
                yield field, word, [[(left, top), (right, top), (right, bottom), (left, bottom)]]
                break


def cord_fields(row):
    hits = defaultdict(dict)
    for line in json.loads(row["ground_truth"])["valid_line"]:
        field = CORD_FIELDS.get(line["category"])
        if field is None:
            continue
        words = line["words"]
        reference = " ".join(word["text"] for word in words)
        value = field_value(reference, field, "cord")
        if value is not None:
            polygons = [[(word["quad"][f"x{i}"], word["quad"][f"y{i}"]) for i in range(1, 5)] for word in words]
            hits[field].setdefault(value, (reference, polygons))
    for field, values in hits.items():
        if len(values) == 1:
            reference, polygons = next(iter(values.values()))
            yield field, reference, polygons


def masked_region(image, polygons):
    xs, ys = zip(*(point for polygon in polygons for point in polygon))
    left, top, right, bottom = min(xs), min(ys), max(xs), max(ys)
    if not (0 <= left < right <= image.width and 0 <= top < bottom <= image.height):
        raise ValueError("Field box is outside its source image")
    source = image.crop((left, top, right, bottom))
    mask = Image.new("L", source.size)
    draw = ImageDraw.Draw(mask)
    for polygon in polygons:
        draw.polygon([(x - left, y - top) for x, y in polygon], fill=255)
    padding = max(12, source.height // 4)
    result = Image.new("RGB", (source.width + 2 * padding, source.height + 2 * padding), "white")
    result.paste(source, (padding, padding), mask)
    if result.height < 64:
        scale = 64 / result.height
        result = result.resize((round(result.width * scale), 64), Image.Resampling.LANCZOS)
    with BytesIO() as output:
        result.save(output, format="PNG")
        return output.getvalue()


def prepare(output, offset, rows):
    output.mkdir()
    labels, counts = {}, {}
    with ZipFile(output / "regions.zip", "x", ZIP_DEFLATED) as regions:
        for dataset, url_name in DATASETS.items():
            query = urlencode({"dataset": url_name, "config": "default", "split": "test", "offset": offset, "length": rows})
            with urlopen(f"https://datasets-server.huggingface.co/rows?{query}", timeout=45) as response:
                records = json.load(response)["rows"]
            count = Counter({"rows_returned": len(records)})
            extract = sroie_fields if dataset == "sroie" else cord_fields
            for record in records:
                row = record["row"]
                fields = list(extract(row))
                if not fields:
                    continue
                with urlopen(row["image"]["src"], timeout=30) as response, Image.open(BytesIO(response.read())) as image:
                    retained = 0
                    for field, reference, polygons in fields:
                        try:
                            data = masked_region(image, polygons)
                        except ValueError:
                            count["invalid_regions"] += 1
                            continue
                        name = f"{dataset}-{record['row_idx']:04d}-{field}.png"
                        regions.writestr(name, data)
                        labels[name] = {"dataset": dataset, "field": field, "reference": reference,
                                        "sha256": hashlib.sha256(data).hexdigest()}
                        retained += 1
                        count[field] += 1
                    count["receipts_with_regions"] += bool(retained)
            counts[dataset] = dict(count)
    manifest = {"split": "test", "offset": offset, "rows_requested_per_dataset": rows, "datasets": DATASETS,
                "counts": counts, "labels": labels}
    save_json(output / "labels.json", manifest)


def cuda_lines(result, left_to_right):
    if result.txts is None:
        return []
    if left_to_right and result.boxes is not None:
        # Each benchmark crop contains one labeled receipt row. Small baseline
        # differences between its columns should not reverse their reading order.
        positioned = sorted(zip(result.boxes, result.txts, result.scores, strict=True),
                            key=lambda row: min(point[0] for point in row[0]))
        return [(text, score) for _, text, score in positioned]
    return list(zip(result.txts, result.scores, strict=True))


def recognize(regions, backend, output, region_layout="original", *, field_syntax_gate=False):
    from vericlaim import ocr

    engine = None
    if backend == "gpu":
        import numpy as np

        engine = ocr.gpu_engine()
        if engine is None:
            raise RuntimeError("CUDA OCR sessions are unavailable")
    rows = {}
    with ZipFile(regions) as pack:
        for name in pack.namelist():
            data = pack.read(name)
            with Image.open(BytesIO(data)) as image:
                started = perf_counter()
                if engine is not None:
                    result = engine(np.asarray(image)[:, :, ::-1], use_cls=False)
                    if not ocr.uses_cuda(engine):
                        raise RuntimeError("OCR sessions switched away from CUDA")
                    lines = cuda_lines(result, region_layout == "left-to-right")
                else:
                    lines = ocr.recognize_cpu(image)
                elapsed_ms = (perf_counter() - started) * 1000
            try:
                ocr.checked_text(lines, backend)
                accepted = True
            except ValueError:
                accepted = False
            recognized = " ".join(text for text, _ in lines)
            if field_syntax_gate and accepted:
                dataset, _, field = Path(name).stem.split("-")
                accepted = field_value(recognized, field, dataset) is not None
            rows[name] = {"text": recognized, "accepted": accepted,
                          "latency_ms": elapsed_ms, "sha256": hashlib.sha256(data).hexdigest()}
    save_json(output, {"backend": "rapidocr_cuda" if engine is not None else "tesseract_cpu",
                       "region_layout": region_layout, "field_syntax_gate": field_syntax_gate, "rows": rows})


def distance(reference, observed):
    previous = list(range(len(observed) + 1))
    for i, left in enumerate(reference, 1):
        current = [i]
        for j, right in enumerate(observed, 1):
            current.append(min(current[-1] + 1, previous[j] + 1, previous[j - 1] + (left != right)))
        previous = current
    return previous[-1]


def score(labels, predictions):
    raw = labels.read_bytes()
    manifest = json.loads(raw)
    gold = manifest["labels"]
    prediction = json.loads(predictions.read_text(encoding="utf-8"))
    if set(gold) != set(prediction["rows"]):
        raise ValueError("Predictions and labeled regions do not match")
    scores = defaultdict(lambda: defaultdict(Counter))
    latency = defaultdict(list)
    for name, label in gold.items():
        row = prediction["rows"][name]
        if row["sha256"] != label["sha256"]:
            raise ValueError(f"Different image bytes for {name}")
        dataset, field = label["dataset"], label["field"]
        reference, observed = text_form(label["reference"]), text_form(row["text"])
        expected_value = field_value(reference, field, dataset)
        if expected_value is None:
            raise ValueError(f"Invalid field label for {name}")
        exact = expected_value == field_value(observed, field, dataset)
        changes = {"regions": 1, "field_exact": int(exact), "rejected": int(not row["accepted"]),
                   "accepted_wrong": int(row["accepted"] and not exact),
                   "char_edits": distance(reference, observed), "characters": len(reference),
                   "word_edits": distance(reference.split(), observed.split()), "words": len(reference.split())}
        scores[dataset][field].update(changes)
        scores[dataset]["all"].update(changes)
        latency[dataset].append(row["latency_ms"])
    for dataset, groups in scores.items():
        for counts in groups.values():
            counts["cer"] = counts["char_edits"] / counts["characters"]
            counts["wer"] = counts["word_edits"] / counts["words"]
            counts["field_exact_rate"] = counts["field_exact"] / counts["regions"]
        groups["all"]["mean_region_ms"] = round(statistics.mean(latency[dataset]), 2)
    return {"backend": prediction["backend"], "region_layout": prediction.get("region_layout", "original"),
            "field_syntax_gate": prediction.get("field_syntax_gate", False),
            "labels_sha256": hashlib.sha256(raw).hexdigest(),
            "sample": manifest["counts"], "scores": scores}


def save_json(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, indent=2)
        stream.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    prepare_cli = commands.add_parser("prepare")
    prepare_cli.add_argument("--out", type=Path, required=True)
    prepare_cli.add_argument("--offset", type=int, default=0)
    prepare_cli.add_argument("--rows", type=int, default=24)
    recognize_cli = commands.add_parser("recognize")
    recognize_cli.add_argument("--regions", type=Path, required=True)
    recognize_cli.add_argument("--out", type=Path, required=True)
    recognize_cli.add_argument("--backend", choices=("cpu", "gpu"), required=True)
    recognize_cli.add_argument("--region-layout", choices=("original", "left-to-right"), default="original")
    recognize_cli.add_argument("--field-syntax-gate", action="store_true")
    score_cli = commands.add_parser("score")
    score_cli.add_argument("--labels", type=Path, required=True)
    score_cli.add_argument("--predictions", type=Path, required=True)
    score_cli.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        prepare(args.out, args.offset, args.rows)
    elif args.action == "recognize":
        if args.backend == "cpu" and args.region_layout != "original":
            parser.error("Left-to-right region ordering requires GPU detection boxes.")
        recognize(args.regions, args.backend, args.out, args.region_layout, field_syntax_gate=args.field_syntax_gate)
    else:
        save_json(args.out, score(args.labels, args.predictions))


if __name__ == "__main__":
    main()
