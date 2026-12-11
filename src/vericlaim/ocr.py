"""Bounded OCR for image-only PDF pages, with CUDA preferred when available."""

import csv
from collections import Counter
from dataclasses import dataclass
from functools import cache
import io
import logging
from math import isfinite
import os
import subprocess


MIN_CONFIDENCE = 0.75
MAX_SCANNED_PAGES = 4
CUDA_PROVIDER = "CUDAExecutionProvider"
LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class Fragment:
    text: str
    score: float
    left: float
    top: float
    right: float
    bottom: float


def same_row(first, second):
    first_height = first.bottom - first.top
    second_height = second.bottom - second.top
    overlap = min(first.bottom, second.bottom) - max(first.top, second.top)
    return min(first_height, second_height) > 0 and overlap >= 0.65 * max(first_height, second_height)


def quote_field_text(label, value, patterns):
    text = f"{label.rstrip(' :')}: {value}"
    return text if any(pattern.fullmatch(text) for pattern in patterns) else None


def normalize_quote_line(text, patterns):
    words = text.split()
    for index, word in enumerate(words[1:], 1):
        if word[0].isdigit():
            normalized = quote_field_text(" ".join(words[:index]), " ".join(words[index:]), patterns)
            if normalized is not None:
                return normalized
    return text


def quote_rows(fragments, patterns):
    """Join an isolated quote label and value only where their boxes agree."""
    if not patterns:
        return [(fragment.text, fragment.score) for fragment in fragments]
    pairs = []
    for i, label in enumerate(fragments):
        if not label.text or not label.text[0].isalpha():
            continue
        for j, value in enumerate(fragments):
            if not value.text or not value.text[0].isdigit():
                continue
            if label.right > value.left or not same_row(label, value):
                continue
            text = quote_field_text(label.text, value.text, patterns)
            if text is not None:
                pairs.append((i, j, text))

    counts = Counter(index for i, j, _ in pairs for index in (i, j))
    merged, used = {}, set()
    for i, j, text in pairs:
        if counts[i] != 1 or counts[j] != 1:
            continue
        label, value = fragments[i], fragments[j]
        if any(k not in (i, j) and label.right <= other.left < value.left and same_row(label, other)
               for k, other in enumerate(fragments)):
            continue
        merged[i] = (text, min(label.score, value.score))
        used.add(j)
    return [merged[i] if i in merged else (normalize_quote_line(fragment.text, patterns), fragment.score)
            for i, fragment in enumerate(fragments) if i not in used]


@cache
def gpu_engine():
    try:
        import onnxruntime
        from rapidocr import RapidOCR
    except ImportError:
        return None
    if CUDA_PROVIDER not in onnxruntime.get_available_providers():
        return None
    engine = RapidOCR(params={
        "EngineConfig.onnxruntime.use_cuda": True,
        "EngineConfig.onnxruntime.intra_op_num_threads": 2,
        "EngineConfig.onnxruntime.inter_op_num_threads": 1,
        "EngineConfig.onnxruntime.cuda_ep_cfg.cudnn_conv_algo_search": "DEFAULT",
        "Rec.rec_batch_num": 1,
        "Global.text_score": 0.0,
    })
    return engine if uses_cuda(engine) else None


def uses_cuda(engine):
    # Check the sessions, since ONNX Runtime can silently fall back at startup.
    return all(model.session.session.get_providers()[0] == CUDA_PROVIDER
               for model in (engine.text_det, engine.text_rec))


def recognize_cpu(image, row_patterns=()):
    with io.BytesIO() as png:
        image.save(png, format="PNG")
        output = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng+fra", "--psm", "6", "-c", "tessedit_create_tsv=1"],
            input=png.getvalue(), capture_output=True, check=True, timeout=4,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        ).stdout.decode("utf-8")
    lines = {}
    reader = csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE)
    required = {"text", "level", "conf", "block_num", "par_num", "line_num", "left", "top", "width", "height"}
    if not required <= set(reader.fieldnames or ()):
        raise ValueError("CPU OCR did not return structured text")
    for row in reader:
        token = row["text"].strip()
        if row["level"] == "5" and token:
            key = row["block_num"], row["par_num"], row["line_num"]
            left, top, width, height = (int(row[name]) for name in ("left", "top", "width", "height"))
            lines.setdefault(key, []).append(Fragment(token, float(row["conf"]) / 100, left, top,
                                                       left + width, top + height))
    fragments = [
        Fragment(" ".join(word.text for word in words),
                 min((word.score for word in words if any(ch.isalnum() for ch in word.text)), default=1.0),
                 min(word.left for word in words), min(word.top for word in words),
                 max(word.right for word in words), max(word.bottom for word in words))
        for words in lines.values()
    ]
    return quote_rows(fragments, row_patterns)


def checked_text(lines, backend):
    if not lines:
        raise ValueError("OCR found no readable text")
    scores = [float(score) for _, score in lines]
    text = "\n".join(line for line, _ in lines)
    if not all(MIN_CONFIDENCE <= score <= 1 for score in scores) or not any(ch.isalnum() for ch in text):
        raise ValueError("OCR text quality is too low")
    return text, {"ocr_backend": backend, "confidence": min(scores)}


def recognize_page(image, row_patterns=()):
    mode = os.environ.get("VERICLAIM_OCR", "auto").casefold()
    if mode == "auto":
        try:
            engine = gpu_engine()
            if engine is not None:
                import numpy as np

                result = engine(np.asarray(image)[:, :, ::-1], use_cls=False)
                if result.txts is not None and result.scores is not None and uses_cuda(engine):
                    if result.boxes is not None and row_patterns:
                        fragments = []
                        for text, score, box in zip(result.txts, result.scores, result.boxes, strict=True):
                            xs, ys = zip(*box, strict=True)
                            fragments.append(Fragment(text.strip(), float(score), min(xs), min(ys), max(xs), max(ys)))
                        lines = quote_rows(fragments, row_patterns)
                    else:
                        lines = [(normalize_quote_line(text, row_patterns), score)
                                 for text, score in zip(result.txts, result.scores, strict=True)]
                    return checked_text(lines, "rapidocr_cuda")
        except Exception as error:
            # Optional native libraries expose different error types. CPU OCR is
            # still usable if CUDA or the GPU recognizer fails.
            LOGGER.warning("GPU OCR unavailable for page (%s)", type(error).__name__)
    elif mode != "cpu":
        raise ValueError("VERICLAIM_OCR must be auto or cpu")
    try:
        lines = recognize_cpu(image, row_patterns) if row_patterns else recognize_cpu(image)
        return checked_text(lines, "tesseract_cpu")
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise ValueError("CPU OCR could not read the scanned quote") from error


def scan_pdf_pages(data, page_numbers, row_patterns=()):
    if len(page_numbers) > MAX_SCANNED_PAGES:
        raise ValueError("Too many scanned quote pages")
    try:
        import pypdfium2 as pdfium
    except ImportError as error:
        raise ValueError("PDF rendering is unavailable for scanned quotes") from error
    scans = {}
    try:
        with pdfium.PdfDocument(data) as document:
            for number in page_numbers:
                page = document[int(number) - 1]
                try:
                    width, height = page.get_size()
                    if not all(isfinite(size) and size > 0 for size in (width, height)):
                        raise ValueError("Invalid scanned page dimensions")
                    scale = min(2.5, 2200 / max(width, height))
                    bitmap = page.render(scale=scale)
                    try:
                        with bitmap.to_pil().convert("RGB") as image:
                            scans[number] = recognize_page(image, row_patterns)
                    finally:
                        bitmap.close()
                finally:
                    page.close()
    except (OSError, pdfium.PdfiumError) as error:
        raise ValueError("Could not render scanned quote pages") from error
    return scans
