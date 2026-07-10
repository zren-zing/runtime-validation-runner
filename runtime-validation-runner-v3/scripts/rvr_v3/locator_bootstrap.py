from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from rvr_v3.loader import LoadError
from rvr_v3.runner import _load_fixture_document, _normalize_fixture, _resolve_path_under_root
from rvr_v3.trace import API_VERSION


GENERATED_REVIEW = {"state": "generated", "reviewer": "locator-bootstrap"}
CANDIDATE_EXPORT = "generated-locator-candidates.yaml"
STABLE_LOCATOR_KEYS = ("testId", "objectName", "page", "role")
INPUT_LIKE_ROLES = {"combobox", "input", "password", "searchbox", "textbox"}


class LocatorBootstrapError(ValueError):
    def __init__(self, message: str, *, status: int = 2):
        super().__init__(message)
        self.status = status


def bootstrap_locators(
    *,
    automation_root: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
) -> dict[str, object]:
    fixture_doc = _normalize_fixture(_load_fixture_document(automation_root, fixture))
    output_root = _resolve_path_under_root(automation_root, output_dir, must_exist=False)
    candidates = _candidate_doc(fixture_doc)
    candidate_path = output_root / CANDIDATE_EXPORT
    _write_yaml(candidate_path, candidates)
    return {
        "candidatePath": str(candidate_path),
        "candidateCount": len(candidates["locators"]),
    }


def _candidate_doc(fixture_doc: dict[str, Any]) -> dict[str, Any]:
    locator_map: dict[str, Any] = {}
    seen_identities: set[tuple[str, str, str]] = set()
    current_page = _current_page(fixture_doc)

    for target in _visible_targets(fixture_doc, current_page):
        identity = _stable_identity(target, current_page)
        if not identity:
            continue
        for candidate_key in _candidate_identity_keys(identity):
            if candidate_key in seen_identities:
                key, value, page = candidate_key
                raise LocatorBootstrapError(
                    f"Duplicate visible locator candidate: {key}={value}, page={page}",
                    status=2,
                )
            seen_identities.add(candidate_key)
        locator_name = _locator_name(target)
        if not locator_name:
            continue
        bridge = {key: deepcopy(value) for key, value in identity}
        if _requires_sensitivity(bridge):
            bridge["sensitive"] = bool(target.get("sensitive", False))
        bridge["review"] = deepcopy(GENERATED_REVIEW)
        locator_map[locator_name] = {"bridge": bridge}

    return {
        "apiVersion": API_VERSION,
        "kind": "LocatorSet",
        "metadata": {
            "source": "locator-bootstrap",
            "proofMode": "fixture",
            "review": deepcopy(GENERATED_REVIEW),
        },
        "locators": dict(sorted(locator_map.items())),
    }


def _visible_targets(fixture_doc: dict[str, Any], current_page: str) -> list[dict[str, Any]]:
    targets = fixture_doc.get("targets")
    if not isinstance(targets, list):
        raise LoadError("Expected fixture targets or tree.elements list")
    return [
        target
        for target in targets
        if isinstance(target, dict)
        and target.get("visible", True) is True
        and (not current_page or target.get("page") == current_page)
    ]


def _stable_identity(target: dict[str, Any], current_page: str) -> tuple[tuple[str, Any], ...]:
    identity: dict[str, Any] = {}
    for key in STABLE_LOCATOR_KEYS:
        value = target.get(key)
        if isinstance(value, str) and value:
            identity[key] = value
    if "page" not in identity and current_page:
        identity["page"] = current_page
    if "testId" not in identity and "objectName" not in identity:
        return ()
    return tuple((key, identity[key]) for key in STABLE_LOCATOR_KEYS if key in identity)


def _locator_name(target: dict[str, Any]) -> str:
    for key in ("testId", "objectName"):
        value = target.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _identity_label(identity: tuple[tuple[str, Any], ...]) -> str:
    return ", ".join(f"{key}={value}" for key, value in identity)


def _candidate_identity_keys(identity: tuple[tuple[str, Any], ...]) -> list[tuple[str, str, str]]:
    values = dict(identity)
    page = str(values.get("page", ""))
    keys: list[tuple[str, str, str]] = []
    for key in ("testId", "objectName"):
        value = values.get(key)
        if isinstance(value, str) and value:
            keys.append((key, value, page))
    if not keys:
        keys.append(("identity", _identity_label(identity), page))
    return keys


def _requires_sensitivity(bridge: dict[str, Any]) -> bool:
    return str(bridge.get("role", "")) in INPUT_LIKE_ROLES


def _current_page(fixture_doc: dict[str, Any]) -> str:
    state = fixture_doc.get("state") if isinstance(fixture_doc.get("state"), dict) else {}
    for key in ("currentPage", "page"):
        value = state.get(key)
        if isinstance(value, str) and value:
            return value
    value = fixture_doc.get("page")
    return value if isinstance(value, str) else ""


def _write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.tmp")
    temp.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
    temp.replace(path)
