import hashlib
import json
import os
import tempfile
from pathlib import Path
from uuid import uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    field_validator,
    model_validator,
)

from app.core.config import get_settings


class TranscriptSegmentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    start_ms: StrictInt = Field(ge=0)
    end_ms: StrictInt = Field(gt=0)
    text: str = Field(min_length=1, max_length=12_000)

    @model_validator(mode="after")
    def validate_interval(self):
        if self.end_ms <= self.start_ms:
            raise ValueError("end_ms must be greater than start_ms")
        return self


class TranscriptFixtureInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    schema_version: StrictInt = Field(ge=1, le=1)
    language: str | None = Field(default=None, max_length=35)
    segments: list[TranscriptSegmentInput] = Field(min_length=1)

    @field_validator("language")
    @classmethod
    def normalize_language(cls, value: str | None) -> str | None:
        return value or None

    @model_validator(mode="after")
    def validate_segments(self):
        maximum = get_settings().transcript_fixture_max_segments
        if len(self.segments) > maximum:
            raise ValueError(f"Transcript exceeds the {maximum} segment limit.")
        previous_end = -1
        for index, segment in enumerate(self.segments):
            if segment.start_ms < previous_end:
                raise ValueError(
                    f"Segment {index} overlaps or is out of chronological order."
                )
            previous_end = segment.end_ms
        return self


class TranscriptFixtureError(ValueError):
    pass


def _reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise TranscriptFixtureError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def resolve_fixture_path(relative_path: str) -> Path:
    from pathlib import PurePosixPath, PureWindowsPath

    if not isinstance(relative_path, str) or not relative_path or "\\\\" in relative_path:
        raise TranscriptFixtureError("fixture_path must use safe relative forward-slash paths.")
    if any(part in {"", ".", ".."} for part in relative_path.split("/")):
        raise TranscriptFixtureError("fixture_path contains an invalid path component.")
    posix = PurePosixPath(relative_path)
    windows = PureWindowsPath(relative_path)
    if posix.is_absolute() or windows.is_absolute() or windows.drive:
        raise TranscriptFixtureError("fixture_path must be a safe relative path.")
    raw = Path(relative_path)
    if (
        raw.is_absolute()
        or not raw.parts
        or any(part in {"..", ""} for part in raw.parts)
    ):
        raise TranscriptFixtureError("fixture_path must be a safe relative path.")
    if any(part in {".", ""} for part in raw.parts):
        raise TranscriptFixtureError("fixture_path contains an invalid path component.")

    root = Path(get_settings().transcript_fixture_root).expanduser().resolve()
    try:
        candidate = (root / raw).resolve(strict=True)
    except OSError as exc:
        raise TranscriptFixtureError("Fixture file does not exist or cannot be accessed.") from exc
    if not candidate.is_relative_to(root):
        raise TranscriptFixtureError(
            "Fixture path escapes the configured fixture root."
        )
    if not candidate.is_file():
        raise TranscriptFixtureError("Fixture path must identify a regular file.")
    return candidate


def load_transcript_fixture(
    relative_path: str,
) -> tuple[TranscriptFixtureInput, bytes, str]:
    path = resolve_fixture_path(relative_path)
    maximum = get_settings().transcript_fixture_max_bytes
    size = path.stat().st_size
    if size <= 0 or size > maximum:
        raise TranscriptFixtureError(
            f"Fixture size must be between 1 and {maximum} bytes."
        )
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise TranscriptFixtureError("Fixture must be valid UTF-8.") from exc
    try:
        decoded = json.loads(text, object_pairs_hook=_reject_duplicate_keys)
        fixture = TranscriptFixtureInput.model_validate(decoded)
    except TranscriptFixtureError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise TranscriptFixtureError(f"Invalid transcript fixture: {exc}") from exc
    digest = hashlib.sha256(raw).hexdigest()
    return fixture, raw, digest


def store_artifact_bytes(raw: bytes, suffix: str = ".json") -> tuple[str, str]:
    root = Path(get_settings().artifact_storage_root).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    artifact_id = uuid4().hex
    relative_uri = f"transcripts/{artifact_id}{suffix}"
    destination = (root / relative_uri).resolve()
    if not destination.is_relative_to(root):
        raise TranscriptFixtureError("Generated artifact path escaped storage root.")
    destination.parent.mkdir(parents=True, exist_ok=True)

    fd, temporary_name = tempfile.mkstemp(prefix=".staging-", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        # Hard-link publication is atomic and refuses to overwrite an existing path.
        os.link(temporary, destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    temporary.unlink(missing_ok=True)
    return relative_uri, hashlib.sha256(raw).hexdigest()


def resolve_artifact_path(storage_uri: str) -> Path:
    raw = Path(storage_uri)
    if raw.is_absolute() or any(part in {"..", ".", ""} for part in raw.parts):
        raise TranscriptFixtureError("Stored artifact URI is invalid.")
    root = Path(get_settings().artifact_storage_root).expanduser().resolve()
    try:
        candidate = (root / raw).resolve(strict=True)
    except OSError as exc:
        raise TranscriptFixtureError("Stored artifact is missing or inaccessible.") from exc
    if not candidate.is_relative_to(root) or not candidate.is_file():
        raise TranscriptFixtureError("Stored artifact is outside the storage root.")
    return candidate


def remove_artifact_file(storage_uri: str) -> bool:
    """Remove only a confined artifact file; missing files count as removed."""
    raw = Path(storage_uri)
    if raw.is_absolute() or any(part in {"..", ".", ""} for part in raw.parts):
        raise TranscriptFixtureError("Stored artifact URI is invalid.")
    root = Path(get_settings().artifact_storage_root).expanduser().resolve()
    candidate = (root / raw).resolve()
    if not candidate.is_relative_to(root):
        raise TranscriptFixtureError("Stored artifact is outside the storage root.")
    candidate.unlink(missing_ok=True)
    return not candidate.exists()
