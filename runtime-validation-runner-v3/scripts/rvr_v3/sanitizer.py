from __future__ import annotations

import re
from typing import Any



REDACTED_SECRET_MARKER = "[REDACTED_SECRET]"


_SENSITIVE_FIELD_PARTS = (
    "password",
    "passphrase",
    "pin",
    "secret",
    "token",
    "api_key",
    "apikey",
    "authorization",
    "cookie",
    "credential",
    "session",
    "endpoint",
    "url",
    "host",
    "address",
    "path",
    "mac",
    "hardware",
    "machine",
    "camera",
    "favorite",
    "trace",
    "device",
    "service",
    "qobject",
)
_SAFE_TEXT_FIELDS = {
    "action",
    "api_version",
    "category",
    "current_page",
    "dispatch_mode",
    "equals",
    "failed_command",
    "focused_target",
    "kind",
    "object_name",
    "owner",
    "page",
    "proof_mode",
    "property",
    "recommended_command",
    "role",
    "scenario_id",
    "secret_ref",
    "status",
    "target",
    "test_id",
}
_SAFE_BOOLEAN_FIELDS = {
    "checked",
    "enabled",
    "equals",
    "focused",
    "loading",
    "matched",
    "not_found",
    "not_found_ok",
    "ok",
    "release_ready",
    "registry_configured",
    "safe_to_rerun",
    "satisfied",
    "secret",
    "visible",
}
_SAFE_NUMBER_FIELDS = {
    "active_instance_count",
    "confidence",
    "current_index",
    "delta_x",
    "delta_y",
    "height",
    "row_count",
    "status_code",
    "timeout_ms",
    "width",
    "x",
    "y",
}
_SAFE_LIST_FIELDS = {"evidence_paths"}
_SAFE_ACTION_RESULT_MESSAGES = {"accepted", "completed", "ok", "success", "succeeded"}
_ABSOLUTE_PATH_PATTERN = re.compile(r"(?i)(?:[A-Z]:[\\/]|(?<![A-Za-z0-9_.-])/)[^\s\"'<>|]*")
_ENDPOINT_PATTERN = re.compile(r"(?i)\b(?:https?|wss?)://[^\s\"'<>]+")
_MAC_PATTERN = re.compile(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b")
_QOBJECT_PATTERN = re.compile(r"\b[A-Za-z_][A-Za-z0-9_:]*\s*\(0x[0-9A-Fa-f]+\)")
_BUSINESS_IDENTIFIER_PATTERN = re.compile(
    r"(?i)\b(?:camera|favorite|trace|device|hardware|machine|service)[_-][A-Za-z0-9][A-Za-z0-9_-]*\b"
)
_INLINE_SECRET_PATTERN = re.compile(
    r"(?i)(?P<prefix>\b(?:password|passphrase|token|access[_-]?token|"
    r"refresh[_-]?token|id[_-]?token|secret|api[_-]?key|apikey|pin|camera(?:[_-]?id)?|"
    r"favorite(?:[_-]?id)?|trace(?:[_-]?id)?|hardware(?:[_-]?id)?|service(?:[_-]?address)?)"
    r"\b\s*[\"']?\s*[:=]\s*)"
    r"(?P<value>\[REDACTED_SECRET\]|\"[^\"]*\"|'[^']*'|[^\s,;}\]]+)"
)
_AUTHORIZATION_PATTERN = re.compile(
    r"(?i)(\bauthorization\b\s*[\"']?\s*[:=]\s*[\"']?(?:(?:bearer|basic)\s+))"
    r"(\[REDACTED_SECRET\]|[^\s,;}\"']+)"
)
_COOKIE_HEADER_PATTERN = re.compile(
    r"(?i)(\bcookie\b\s*[\"']?\s*[:=]\s*(?:[^\s;=]+)=)"
    r"(\[REDACTED_SECRET\]|[^\s,;}\"']+)"
)


def sanitize_artifact(value: Any, *, redact_common_fields: bool = False) -> Any:
    """Return a schema-preserving artifact with unclassified scalar values redacted."""

    return _sanitize(value, field_name="", parent_field_name="", redact_common_fields=redact_common_fields)


def redact_inline_text(value: str) -> str:
    """Redact recognizable secrets and machine identifiers embedded in free text."""

    def replace_key_value(match: re.Match[str]) -> str:
        raw_value = match.group("value")
        quote = raw_value[0] if len(raw_value) >= 2 and raw_value[0] == raw_value[-1] and raw_value[0] in {"'", '"'} else ""
        return f"{match.group('prefix')}{quote}{REDACTED_SECRET_MARKER}{quote}"

    redacted = _AUTHORIZATION_PATTERN.sub(
        lambda match: f"{match.group(1)}{REDACTED_SECRET_MARKER}",
        value,
    )
    redacted = _COOKIE_HEADER_PATTERN.sub(
        lambda match: f"{match.group(1)}{REDACTED_SECRET_MARKER}",
        redacted,
    )
    redacted = _INLINE_SECRET_PATTERN.sub(replace_key_value, redacted)
    for pattern in (
        _ENDPOINT_PATTERN,
        _ABSOLUTE_PATH_PATTERN,
        _MAC_PATTERN,
        _QOBJECT_PATTERN,
        _BUSINESS_IDENTIFIER_PATTERN,
    ):
        redacted = pattern.sub(REDACTED_SECRET_MARKER, redacted)
    return redacted


def _sanitize(value: Any, *, field_name: str, parent_field_name: str, redact_common_fields: bool) -> Any:
    normalized = _normalize_field_name(field_name)
    if isinstance(value, dict):
        return {
            str(key): _sanitize(
                item,
                field_name=str(key),
                parent_field_name=normalized,
                redact_common_fields=redact_common_fields,
            )
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _sanitize(
                item,
                field_name=field_name,
                parent_field_name=parent_field_name,
                redact_common_fields=redact_common_fields,
            )
            for item in value
        ]
    if isinstance(value, str):
        return _sanitize_text(value, normalized, parent_field_name, redact_common_fields)
    if isinstance(value, bool):
        return value if normalized in _SAFE_BOOLEAN_FIELDS else REDACTED_SECRET_MARKER
    if _is_sensitive_field(normalized) or (redact_common_fields and normalized in {"actual", "expected", "input", "text", "value"}):
        return REDACTED_SECRET_MARKER
    if isinstance(value, (int, float)):
        return value if normalized in _SAFE_NUMBER_FIELDS else REDACTED_SECRET_MARKER
    if value is None:
        return None
    return REDACTED_SECRET_MARKER


def _sanitize_text(value: str, field_name: str, parent_field_name: str, redact_common_fields: bool) -> str:
    redacted = redact_inline_text(value)
    if redacted != value:
        return REDACTED_SECRET_MARKER if field_name in _SAFE_LIST_FIELDS else redacted
    if field_name in _SAFE_TEXT_FIELDS:
        return value
    if (
        field_name == "message"
        and parent_field_name in {"action_result", "result"}
        and value.lower() in _SAFE_ACTION_RESULT_MESSAGES
    ):
        return value
    if field_name == "name" and parent_field_name == "sources":
        return value
    if field_name in {"glob_env", "path_env", "root"} and parent_field_name == "sources":
        return value
    if field_name == "path" and parent_field_name == "files" and _is_safe_evidence_path(value):
        return value
    if field_name in _SAFE_LIST_FIELDS and _is_safe_evidence_path(value):
        return value
    if _is_sensitive_field(field_name) or (redact_common_fields and field_name in {"actual", "expected", "input", "text", "value"}):
        return REDACTED_SECRET_MARKER
    return REDACTED_SECRET_MARKER


def _is_sensitive_field(field_name: str) -> bool:
    return any(part in field_name for part in _SENSITIVE_FIELD_PARTS)


def _is_safe_evidence_path(value: str) -> bool:
    return not _has_sensitive_text(value) and not value.startswith("/") and not value.startswith("\\") and ".." not in value.replace("\\", "/").split("/")


def _has_sensitive_text(value: str) -> bool:
    return any(
        pattern.search(value)
        for pattern in (
            _ENDPOINT_PATTERN,
            _ABSOLUTE_PATH_PATTERN,
            _MAC_PATTERN,
            _QOBJECT_PATTERN,
            _BUSINESS_IDENTIFIER_PATTERN,
        )
    )


def _normalize_field_name(value: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", value).replace("-", "_").lower()
