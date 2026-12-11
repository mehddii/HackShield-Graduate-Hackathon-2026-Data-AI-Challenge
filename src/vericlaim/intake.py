"""Canonical claim manifest and bounded attachment integrity checks."""

from hashlib import sha256
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


MAX_FILE_BYTES = 20 * 1024 * 1024
FORMAT = {".txt": ("text", "repair_quote"), ".pdf": ("pdf", "repair_quote"),
          ".svg": ("image", "damage_photo")}


class Attachment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(min_length=1)
    type: Literal["text", "pdf", "image"]
    role: Literal["repair_quote", "damage_photo"]
    size_bytes: int = Field(strict=True, ge=0, le=MAX_FILE_BYTES)
    sha256: str = Field(pattern="^[a-fA-F0-9]{64}$")


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    claim_id: str = Field(min_length=1)
    attachments: list[Attachment]


class IntakeFailure(ValueError):
    def __init__(self, code, detail):
        super().__init__(detail)
        self.code = code


def resolve_attachment(path, root):
    relative = PurePosixPath(path.replace("\\", "/"))
    if (relative.is_absolute() or ".." in relative.parts or not relative.parts
            or any(":" in part for part in relative.parts)):
        raise IntakeFailure("invalid_input", "Attachment path must be relative to the bundle")
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise IntakeFailure("invalid_input", "Attachment resolves outside the claim folder")
    fmt = FORMAT.get(path.suffix.casefold())
    if fmt is None:
        raise IntakeFailure("invalid_input", "Unsupported attachment extension")
    return relative.as_posix(), path, fmt


def read_attachment(path):
    try:
        with path.open("rb") as file:
            content = file.read(MAX_FILE_BYTES + 1)
    except FileNotFoundError as error:
        raise IntakeFailure("missing_attachment", "Declared attachment is unavailable") from error
    except OSError as error:
        raise IntakeFailure("unreadable_attachment", "Attachment cannot be read") from error
    if len(content) > MAX_FILE_BYTES:
        raise IntakeFailure("invalid_input", "Attachment exceeds the byte limit")
    return content


def verified_attachment(item, root):
    relative, path, expected_format = resolve_attachment(item.path, root)
    if (item.type, item.role) != expected_format:
        raise IntakeFailure("invalid_input", "Attachment type or role disagrees with the file format")
    content = read_attachment(path)
    digest = sha256(content).hexdigest()
    if len(content) != item.size_bytes or digest != item.sha256.casefold():
        raise IntakeFailure("invalid_input", "Attachment byte size or SHA-256 disagrees with the manifest")
    return relative, path.suffix.casefold(), digest, content


def legacy_manifest(claim, root):
    """Upgrade public fixtures and older bundles without overlooking supplied checksums."""
    entries, issues = [], []
    attachments = claim.get("attachments", [])
    if not isinstance(attachments, list):
        raise ValueError("Legacy claim attachments must be a list")
    for raw in attachments:
        name = raw.get("path") if isinstance(raw, dict) else None
        try:
            if not isinstance(name, str):
                raise IntakeFailure("invalid_input", "Missing attachment path")
            relative, path, (kind, role) = resolve_attachment(name, root)
            if (raw.get("type") != kind and not (raw.get("type") == "pdf" and kind == "text")
                    or raw.get("role") not in (None, role)):
                raise IntakeFailure("invalid_input", "Legacy type or role disagrees with the file format")
            content = read_attachment(path)
            digest = sha256(content).hexdigest()
            declared = raw.get("sha256")
            if declared is not None and (not isinstance(declared, str) or declared.casefold() != digest):
                raise IntakeFailure("invalid_input", "Legacy attachment SHA-256 disagrees with the file")
            entries.append(Attachment(path=relative, type=kind, role=role, size_bytes=len(content), sha256=digest))
        except IntakeFailure as error:
            issues.append({"path": name, "code": error.code, "detail": str(error)})
    return Manifest(claim_id=claim["claim_id"], attachments=entries), issues


def validate_manifest(payload, root, require_manifest):
    claim = payload["claim"]
    if "manifest" not in payload:
        if require_manifest:
            raise ValueError("A complete claim manifest is required")
        manifest, issues = legacy_manifest(claim, root)
        origin = "legacy_adapter"
    else:
        if "attachments" in claim:
            raise ValueError("Put attachments in the manifest only")
        manifest, issues = Manifest.model_validate(payload["manifest"]), []
        origin = "submitted"
    if manifest.claim_id != claim["claim_id"]:
        raise ValueError("Claim ID does not match the manifest")
    paths = [PurePosixPath(item.path.replace("\\", "/")).as_posix().casefold() for item in manifest.attachments]
    if len(paths) != len(set(paths)):
        raise ValueError("Duplicate manifest attachment path")
    return manifest, issues, origin
