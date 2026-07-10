from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Mapping

from scripts.testing.common import LoadedSource, read_source


SENSITIVE_KEY_RE = re.compile(r"(password|token|secret|apikey)", re.IGNORECASE)
TOKEN_LITERAL_RE = re.compile(
    r"(Bearer\s+[A-Za-z0-9._~+/=-]{20,}|[A-Za-z0-9._~+/=-]{32,})",
    re.IGNORECASE,
)
PLACEHOLDER_RE = re.compile(r"^(\$\{[^}]+\}|<[^>]+>|\{\{[^}]+\}\}|ENV_[A-Z0-9_]+|[A-Z][A-Z0-9_]{4,})$")
SCAN_FILENAMES = (
    "locators.yaml",
    "flows.yaml",
    "variants.yaml",
    "fallback-baseline.yaml",
    "waivers.yaml",
)


def scan_sources(root: Path) -> Iterable[LoadedSource]:
    for name in SCAN_FILENAMES:
        path = root / name
        if path.is_file():
            yield read_source(root, path)
    scenario_root = root / "scenarios"
    if scenario_root.is_dir():
        for path in sorted(scenario_root.glob("*.yaml")):
            yield read_source(root, path)


def secret_findings(relative_path: str, value: object) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    _collect_secret_findings(relative_path, value, (), findings)
    return findings


def _collect_secret_findings(
    relative_path: str,
    value: object,
    key_path: tuple[str, ...],
    findings: list[dict[str, object]],
) -> None:
    if isinstance(value, Mapping):
        if _is_secret_ref(value):
            return
        for key, nested in value.items():
            _collect_secret_findings(relative_path, nested, (*key_path, str(key)), findings)
        return
    if isinstance(value, list):
        for index, nested in enumerate(value):
            _collect_secret_findings(relative_path, nested, (*key_path, str(index)), findings)
        return
    if not isinstance(value, str):
        return

    key = ".".join(key_path)
    if _is_placeholder(value):
        return
    if key_path and SENSITIVE_KEY_RE.search(key_path[-1]):
        findings.append(_finding(relative_path, key, "sensitive key contains inline scalar"))
        return
    if TOKEN_LITERAL_RE.search(value):
        findings.append(_finding(relative_path, key, "secret-looking literal"))


def _is_secret_ref(value: Mapping[object, object]) -> bool:
    return set(value.keys()) == {"secretRef"} and isinstance(value.get("secretRef"), str)


def _is_placeholder(value: str) -> bool:
    stripped = value.strip()
    return not stripped or bool(PLACEHOLDER_RE.match(stripped))


def _finding(relative_path: str, key: str, reason: str) -> dict[str, object]:
    return {"path": relative_path, "key": key, "reason": reason}
