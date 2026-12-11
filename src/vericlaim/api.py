"""HTTP entry point for the same manifest-based claim pipeline as the CLI."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated

from fastapi import FastAPI, File, UploadFile
from fastapi.responses import JSONResponse

from .intake import MAX_FILE_BYTES, resolve_attachment, validate_manifest
from .pipeline import process


app = FastAPI(title="VeriClaim", version="0.2")
MAX_BUNDLE_BYTES = 1024 * 1024
MAX_UPLOAD_BYTES = 4 * MAX_FILE_BYTES
MAX_ATTACHMENTS = 16


def invalid_input(detail, status_code=422):
    return JSONResponse({"error": "invalid_input", "detail": detail}, status_code=status_code)


@app.post("/claims")
def evaluate_claim(
    bundle: Annotated[UploadFile, File(description="JSON with claim, policy and attachment manifest")],
    attachments: Annotated[list[UploadFile] | None, File(description="Files named as in the manifest")] = None,
):
    """Evaluate a claim and return its validated evidence and decision."""
    raw = bundle.file.read(MAX_BUNDLE_BYTES + 1)
    if len(raw) > MAX_BUNDLE_BYTES:
        return invalid_input("Claim bundle exceeds the byte limit", 413)
    try:
        payload = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeError, ValueError):
        return invalid_input("Claim bundle must be valid UTF-8 JSON")
    if not isinstance(payload, dict) or not isinstance(payload.get("claim"), dict):
        return invalid_input("A claim object is required")
    uploads = attachments or []
    if len(uploads) > MAX_ATTACHMENTS:
        return invalid_input("Too many uploaded attachments", 413)

    with TemporaryDirectory(prefix="vericlaim-request-") as directory:
        root = Path(directory)
        try:
            manifest, _, _ = validate_manifest(payload, root, require_manifest=True)
            if len(manifest.attachments) > MAX_ATTACHMENTS:
                return invalid_input("Too many declared attachments", 413)
            declared = {resolve_attachment(item.path, root)[0] for item in manifest.attachments}
            received, remaining = set(), MAX_UPLOAD_BYTES
            for upload in uploads:
                name, target, _ = resolve_attachment(upload.filename or "", root)
                if name not in declared or name in received:
                    return invalid_input("Uploads must be declared once in the manifest")
                content = upload.file.read(min(MAX_FILE_BYTES, remaining) + 1)
                if len(content) > min(MAX_FILE_BYTES, remaining):
                    return invalid_input("Attachment upload exceeds the byte limit", 413)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                remaining -= len(content)
                received.add(name)
        except (KeyError, ValueError) as error:
            return invalid_input(str(error))
        except OSError:
            return JSONResponse({"error": "stage_error", "detail": "Could not stage claim uploads"}, status_code=500)
        result = process(payload, root, require_manifest=True)
    if "error" in result:
        status = {"invalid_input": 422, "stage_timeout": 504}.get(result["error"], 500)
        return JSONResponse(result, status_code=status)
    return result
