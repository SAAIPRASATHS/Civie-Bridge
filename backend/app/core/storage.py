"""Safe disk persistence for validated complaint evidence images."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings
from app.core.uploads import ValidatedUpload

_MIME_TO_EXTENSION: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


@dataclass(frozen=True)
class StoredEvidence:
    """Metadata returned after safely persisting validated bytes to disk."""

    storage_path: str
    sha256_digest: str


def save_evidence_bytes(
    complaint_id: uuid.UUID | str,
    upload: ValidatedUpload,
) -> StoredEvidence:
    """Persist validated image bytes under a UUID filename and compute SHA-256."""
    digest = hashlib.sha256(upload.content).hexdigest()
    extension = _MIME_TO_EXTENSION.get(upload.mime_type, ".bin")
    folder_name = str(complaint_id)
    file_key = f"{uuid.uuid4().hex}{extension}"

    root = settings.evidence_storage_root
    target_dir = (root / folder_name).resolve()
    if not target_dir.is_relative_to(root.resolve()):
        raise ValueError("Resolved evidence directory escaped configured storage root.")

    target_dir.mkdir(parents=True, exist_ok=True)
    target_file = target_dir / file_key
    target_file.write_bytes(upload.content)
    return StoredEvidence(
        storage_path=f"{folder_name}/{file_key}",
        sha256_digest=digest,
    )


def resolve_evidence_path(storage_path: str | None) -> Path | None:
    """Resolve a stored relative evidence key safely inside the upload root."""
    if not storage_path or storage_path.startswith("/") or "\\" in storage_path:
        return None
    if Path(storage_path).is_absolute():
        return None

    root = settings.evidence_storage_root.resolve()
    candidate = (root / storage_path).resolve()
    if not candidate.is_relative_to(root):
        return None
    if not candidate.is_file():
        return None
    return candidate
