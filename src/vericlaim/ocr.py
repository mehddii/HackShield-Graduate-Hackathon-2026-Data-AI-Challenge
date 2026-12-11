"""Bounded OCR for image-only PDF pages, with CUDA preferred when available."""

import csv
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


def recognize_cpu(image):
    with io.BytesIO() as png:
        image.save(png, format="PNG")
        output = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng+fra", "--psm", "6", "-c", "tessedit_create_tsv=1"],
            input=png.getvalue(), capture_output=True, check=True, timeout=4,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        ).stdout.decode("utf-8")
    lines = {}
    reader = csv.DictReader(io.StringIO(output), delimiter="\t", quoting=csv.QUOTE_NONE)
    if not {"text", "level", "conf", "block_num", "par_num", "line_num"} <= set(reader.fieldnames or ()):
        raise ValueError("CPU OCR did not return structured text")
    for row in reader:
        token = row["text"].strip()
        if row["level"] == "5" and token:
            key = row["block_num"], row["par_num"], row["line_num"]
            lines.setdefault(key, []).append((token, float(row["conf"]) / 100))
    return [(" ".join(word for word, _ in words),
             min((score for word, score in words if any(ch.isalnum() for ch in word)), default=1.0))
            for words in lines.values()]


def checked_text(lines, backend):
    if not lines:
        raise ValueError("OCR found no readable text")
    scores = [float(score) for _, score in lines]
    text = "\n".join(line for line, _ in lines)
    if not all(MIN_CONFIDENCE <= score <= 1 for score in scores) or not any(ch.isalnum() for ch in text):
        raise ValueError("OCR text quality is too low")
    return text, {"ocr_backend": backend, "confidence": min(scores)}


def recognize_page(image):
    mode = os.environ.get("VERICLAIM_OCR", "auto").casefold()
    if mode == "auto":
        try:
            engine = gpu_engine()
            if engine is not None:
                import numpy as np

                result = engine(np.asarray(image)[:, :, ::-1], use_cls=False)
                if result.txts is not None and result.scores is not None and uses_cuda(engine):
                    lines = zip(result.txts, result.scores, strict=True)
                    return checked_text(list(lines), "rapidocr_cuda")
        except Exception as error:
            # Optional native libraries expose different error types. CPU OCR is
            # still usable if CUDA or the GPU recognizer fails.
            LOGGER.warning("GPU OCR unavailable for page (%s)", type(error).__name__)
    elif mode != "cpu":
        raise ValueError("VERICLAIM_OCR must be auto or cpu")
    try:
        return checked_text(recognize_cpu(image), "tesseract_cpu")
    except (OSError, subprocess.SubprocessError, UnicodeError) as error:
        raise ValueError("CPU OCR could not read the scanned quote") from error


def scan_pdf_pages(data, page_numbers):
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
                            scans[number] = recognize_page(image)
                    finally:
                        bitmap.close()
                finally:
                    page.close()
    except (OSError, pdfium.PdfiumError) as error:
        raise ValueError("Could not render scanned quote pages") from error
    return scans
