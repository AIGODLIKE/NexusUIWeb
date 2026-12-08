"""Optional, sequence-bound failure details; never transaction authority."""

from __future__ import annotations

import errno
import json
import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from ..contracts.json import is_object_mapping
from ..runtime.availability.package.install_model import PublicRuntimeInstallError
from .model import ErrorCode, JobState, write_json_text_atomic
from .prepared_package import PackageError
from .transfer import TransferError


@dataclass(frozen=True, slots=True)
class FailureFacts:
    reason: str
    detail: str
    location: str | None = None
    remaining: int | None = None


def redact_detail(detail: str) -> str:
    def replace_url(match: re.Match[str]) -> str:
        try:
            value = urlsplit(match.group())
        except ValueError:
            return "[invalid URL]"
        return urlunsplit((value.scheme, value.netloc.rsplit("@", 1)[-1], value.path, "", ""))

    return re.sub(r"https?://[^\s\"'<>]+", replace_url, detail, flags=re.IGNORECASE)


def failure_facts(error: Exception) -> FailureFacts:
    reason = error.code.value if isinstance(error, (TransferError, PackageError)) else "install"
    facts = FailureFacts(reason, redact_detail(str(error)))
    cause: BaseException | None = error
    for _ in range(12):
        if cause is None:
            break
        classified = _classified_facts(cause)
        if classified is not None:
            return replace(classified, detail=facts.detail)
        if isinstance(cause, OSError):
            reason, location = _os_failure(cause)
            facts = replace(facts, reason=reason, location=location)
        cause = cause.__cause__
    return facts


def _classified_facts(error: BaseException) -> FailureFacts | None:
    if isinstance(error, PublicRuntimeInstallError) and error.reason is not None:
        location = None if error.path is None else redact_detail(str(error.path))
        return FailureFacts(error.reason, "", location, error.remaining)
    if isinstance(error, PackageError) and error.reason is not None:
        return FailureFacts(error.reason, "")
    if not isinstance(error, (TransferError, PackageError)) or error.code in {ErrorCode.INSTALL, ErrorCode.SPACE}:
        return None
    reason = error.code.value
    if isinstance(error, TransferError):
        reason = {403: "access_denied", 404: "not_found", 416: "range"}.get(error.http_status or 0, reason)
    return FailureFacts(reason, "")


def _os_failure(error: OSError) -> tuple[str, str | None]:
    reason = "space" if error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1)) else "write"
    return reason, redact_detail(str(error.filename)) if error.filename else None


def write_failure(path: Path, state: JobState, facts: FailureFacts) -> None:
    payload = {"job_id": path.parent.name, "sequence": state.sequence, "stage": state.stage.value, **asdict(facts)}
    try:
        write_json_text_atomic(path, json.dumps(payload, ensure_ascii=True) + "\n", durable=True)
    except OSError:
        pass  # Optional diagnostics cannot erase the authoritative error state.


def read_failure(job_dir: Path, sequence: int, stage: str) -> FailureFacts | None:
    try:
        with (job_dir / "failure.json").open("rb") as handle:
            encoded = handle.read(128 * 1024 + 1)
        if len(encoded) > 128 * 1024:
            return None
        value: object = json.loads(encoded)
    except (OSError, ValueError):
        return None
    if not is_object_mapping(value) or (
        value.get("job_id") != job_dir.name
        or type(value.get("sequence")) is not int
        or value.get("sequence") != sequence
        or value.get("stage") != stage
    ):
        return None
    return _parse_failure(value)


def _parse_failure(value: Mapping[object, object]) -> FailureFacts | None:
    reason, detail, location, remaining = (value.get(key) for key in ("reason", "detail", "location", "remaining"))
    if not isinstance(reason, str) or not isinstance(detail, str):
        return None
    if location is not None and not isinstance(location, str):
        return None
    if remaining is not None and (type(remaining) is not int or remaining < 0):
        return None
    return FailureFacts(reason, redact_detail(detail), None if location is None else redact_detail(location), remaining)
