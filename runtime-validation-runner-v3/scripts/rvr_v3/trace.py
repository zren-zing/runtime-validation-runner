from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

from rvr_v3.sanitizer import sanitize_artifact

API_VERSION = "runtime-validation-runner-v3/v1"
REDACTED_SECRET_MARKER = "[REDACTED_SECRET]"

_SENSITIVE_FIELD_NAMES = {"password", "pin", "secretvalue", "token", "api_key", "apikey"}
_SECRET_VALUE_FIELD_NAMES = {"value", "text", "input"}
_SAFE_SECRET_CONTEXT_FIELDS = {"action", "reason", "target"}


def write_trace(
    path: str | Path,
    *,
    run_id: str,
    scenario_id: str,
    status: str,
    proof_mode: str,
    entries: list[dict[str, Any]],
    artifact_hashes: dict[Path, str] | None = None,
    evidence_root: str | Path | None = None,
) -> dict[str, Any]:
    trace = {
        "apiVersion": API_VERSION,
        "kind": "ActionTrace",
        "runId": run_id,
        "scenarioId": scenario_id,
        "status": status,
        "proofMode": proof_mode,
        "entries": [_redact_entry(entry) for entry in entries],
        "artifactHashes": _artifact_hash_refs(artifact_hashes, evidence_root),
    }
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(trace, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return trace


def read_trace(path: str | Path) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _redact_entry(entry: dict[str, Any]) -> dict[str, Any]:
    return sanitize_artifact(
        _redact_value(deepcopy(entry), secret_context=entry.get("secret") is True),
        redact_common_fields=True,
    )


def _artifact_hash_refs(
    artifact_hashes: dict[Path, str] | None,
    evidence_root: str | Path | None,
) -> dict[str, str]:
    if not artifact_hashes:
        return {}
    for key, digest in artifact_hashes.items():
        if not isinstance(key, Path) or not key.is_file():
            raise ValueError("Artifact hash key must be an existing Path")

    if evidence_root is None:
        raise ValueError("evidence_root is required for artifact hashes")

    root = Path(evidence_root).resolve()
    refs: dict[str, str] = {}
    for key, digest in artifact_hashes.items():
        resolved = key.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError("Artifact hash path must be under evidence root")
        relative = resolved.relative_to(root).as_posix()
        if not (relative.startswith("sanitized/") or relative.startswith("restricted/")):
            raise ValueError("Artifact hash path must be under sanitized or restricted")
        refs[relative] = digest
    return refs


def _redact_value(value: Any, *, secret_context: bool = False, field_name: str = "") -> Any:
    if isinstance(value, dict):
        current_secret = secret_context or value.get("secret") is True
        return {
            key: _redact_value(
                item,
                secret_context=current_secret and str(key) not in {"condition", "postcondition"},
                field_name=str(key),
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _redact_value(item, secret_context=secret_context, field_name=field_name)
            for item in value
        ]

    normalized = field_name.replace("-", "_").lower()
    if _is_secret_marker_field(normalized):
        return value
    if normalized in _SENSITIVE_FIELD_NAMES or normalized.endswith("_secret"):
        return REDACTED_SECRET_MARKER
    if secret_context and isinstance(value, str) and normalized not in _SAFE_SECRET_CONTEXT_FIELDS:
        return REDACTED_SECRET_MARKER
    if secret_context and normalized in _SECRET_VALUE_FIELD_NAMES:
        return REDACTED_SECRET_MARKER
    return value


def _is_secret_marker_field(field_name: str) -> bool:
    return field_name in {"secret", "secretref", "secret_ref"}
