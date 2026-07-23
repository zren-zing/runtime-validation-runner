from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import yaml

from rvr_v3.loader import LoadError
from rvr_v3.trace import API_VERSION, read_trace


GENERATED_REVIEW = {"state": "generated", "reviewer": "generator"}
SCENARIO_EXPORT = "generated-scenario.yaml"
LOCATOR_EXPORT = "generated-locators.yaml"
MANIFEST_EXPORT = "export-manifest.json"

_ACTION_KEYS_TO_PRESERVE = (
    "action",
    "target",
    "reason",
    "value",
    "writes",
    "match",
    "notFoundOk",
    "deltaX",
    "deltaY",
    "postcondition",
)
_AUTHORING_ACTIONS = {
    "click",
    "doubleClick",
    "drag",
    "focus",
    "rightClick",
    "select",
    "toggle",
    "type",
}
_LOCATOR_CONTEXT_KEYS = ("role", "page", "name")


class ExportError(ValueError):
    def __init__(self, message: str, *, status: int = 1):
        super().__init__(message)
        self.status = status


def export_drafts(
    *,
    automation_root: str | Path,
    trace: str | Path,
    output_dir: str | Path,
) -> dict[str, Any]:
    trace_path = _resolve_path_under_root(automation_root, trace, must_exist=True)
    destination = _resolve_path_under_root(automation_root, output_dir, must_exist=False)
    trace_doc = read_trace(trace_path)
    _validate_trace(trace_doc, trace)

    scenario = _scenario_from_trace(trace_doc, trace_path)
    locators = _locators_from_trace(trace_doc)
    manifest = _manifest_from_trace(trace_doc, trace_path)

    destination.mkdir(parents=True, exist_ok=True)
    scenario_path = destination / SCENARIO_EXPORT
    locators_path = destination / LOCATOR_EXPORT
    manifest_path = destination / MANIFEST_EXPORT
    _write_yaml(scenario_path, scenario)
    _write_yaml(locators_path, locators)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    return {
        "scenarioPath": str(scenario_path),
        "locatorPath": str(locators_path),
        "manifestPath": str(manifest_path),
        "traceHash": manifest["traceHash"],
    }


def _scenario_from_trace(trace: dict[str, Any], trace_path: Path) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "Scenario",
        "metadata": {
            "id": str(trace.get("scenarioId", "generated:trace")),
            "review": deepcopy(GENERATED_REVIEW),
            "proofMode": str(trace.get("proofMode", "")),
            "traceHash": _sha256_file(trace_path),
        },
        "defaults": {"via": "bridge"},
        "steps": _scenario_steps(trace),
    }


def _scenario_steps(trace: dict[str, Any]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    entries = trace.get("entries")
    if not isinstance(entries, list):
        return steps

    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        action = entry.get("action")
        if not isinstance(action, str) or action == "observe":
            continue
        if action == "wait":
            if entry.get("explicit") is True:
                steps.append(
                    {
                        key: deepcopy(entry[key])
                        for key in ("action", "target", "property", "equals", "reason")
                        if key in entry
                    }
                )
            continue
        if action not in _AUTHORING_ACTIONS:
            raise ExportError(f"Trace contains non-authoring action: {action}", status=2)
        step = {
            key: deepcopy(entry[key])
            for key in _ACTION_KEYS_TO_PRESERVE
            if key in entry
        }
        secret_ref = entry.get("secretRef")
        if isinstance(secret_ref, str) and secret_ref:
            step["value"] = {"secretRef": secret_ref}
        if "postcondition" not in step:
            condition = _next_wait_condition(entries, index)
            if condition is not None:
                step["postcondition"] = condition
        steps.append(step)
    return steps


def _next_wait_condition(entries: list[Any], action_index: int) -> dict[str, Any] | None:
    for entry in entries[action_index + 1 :]:
        if not isinstance(entry, dict):
            continue
        if entry.get("action") != "wait":
            if entry.get("action") in {"observe"}:
                continue
            return None
        condition = entry.get("condition")
        if isinstance(condition, dict):
            return deepcopy(condition)
        return None
    return None


def _locators_from_trace(trace: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "LocatorSet",
        "metadata": {
            "sourceScenario": str(trace.get("scenarioId", "generated:trace")),
        },
        "locators": _locator_suggestions(trace),
    }


def _locator_suggestions(trace: dict[str, Any]) -> dict[str, Any]:
    suggestions: dict[str, Any] = {}
    entries = trace.get("entries")
    if not isinstance(entries, list):
        return suggestions

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        for target, source in _referenced_targets(entry):
            bridge: dict[str, Any] = {"testId": target}
            for key in _LOCATOR_CONTEXT_KEYS:
                value = source.get(key)
                if isinstance(value, (str, bool, int, float)):
                    bridge[key] = value
            bridge["review"] = deepcopy(GENERATED_REVIEW)
            suggestion = suggestions.setdefault(target, {"bridge": bridge})
            suggested_bridge = suggestion["bridge"]
            if isinstance(suggested_bridge, dict):
                for key in _LOCATOR_CONTEXT_KEYS:
                    value = bridge.get(key)
                    if key not in suggested_bridge and isinstance(value, (str, bool, int, float)):
                        suggested_bridge[key] = value
    return suggestions


def _referenced_targets(entry: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    refs: list[tuple[str, dict[str, Any]]] = []
    target = entry.get("target")
    if isinstance(target, str) and target:
        refs.append((target, entry))
    for key in ("postcondition", "condition"):
        condition = entry.get(key)
        if not isinstance(condition, dict):
            continue
        condition_target = condition.get("target")
        if isinstance(condition_target, str) and condition_target:
            refs.append((condition_target, condition))
    return refs


def _manifest_from_trace(trace: dict[str, Any], trace_path: Path) -> dict[str, Any]:
    return {
        "apiVersion": API_VERSION,
        "kind": "ExportManifest",
        "runId": str(trace.get("runId", "")),
        "scenarioId": str(trace.get("scenarioId", "")),
        "proofMode": str(trace.get("proofMode", "")),
        "trace": _relative_to_run_root(trace_path),
        "traceHash": _sha256_file(trace_path),
        "evidenceReferences": _evidence_references(trace, trace_path),
        "outputs": {
            "scenario": SCENARIO_EXPORT,
            "locators": LOCATOR_EXPORT,
        },
    }


def _evidence_references(trace: dict[str, Any], trace_path: Path) -> list[dict[str, Any]]:
    artifact_hashes = trace.get("artifactHashes")
    if not isinstance(artifact_hashes, dict):
        return []

    refs: list[dict[str, Any]] = []
    for relative, digest in sorted(artifact_hashes.items(), key=_evidence_sort_key):
        if not isinstance(relative, str) or not isinstance(digest, str):
            continue
        reference = _evidence_reference(relative)
        refs.append(
            {
                "path": reference,
                "hash": digest,
                "restricted": reference.startswith("restricted/"),
            }
        )
    return refs


def _evidence_sort_key(item: tuple[Any, Any]) -> tuple[int, str]:
    relative = item[0] if isinstance(item[0], str) else ""
    return (1 if relative.startswith("restricted/") else 0, relative)


def _evidence_reference(relative: str) -> str:
    requested = Path(relative)
    if requested.is_absolute():
        raise ExportError(f"Evidence artifact path escapes trace root: {relative}", status=2)
    if ".." in requested.parts:
        raise ExportError(f"Evidence artifact path escapes trace root: {relative}", status=2)
    reference = requested.as_posix()
    if not (reference.startswith("sanitized/") or reference.startswith("restricted/")):
        raise ExportError(f"Evidence artifact must be under sanitized or restricted: {relative}", status=2)
    return reference


def _validate_trace(trace: dict[str, Any], display_path: str | Path) -> None:
    if trace.get("apiVersion") != API_VERSION:
        raise ExportError(f"Invalid trace apiVersion: {trace.get('apiVersion')}", status=2)
    if trace.get("kind") != "ActionTrace":
        raise ExportError(f"Invalid trace kind: {trace.get('kind')}", status=2)
    if trace.get("status") != "passed":
        raise ExportError(f"Trace must have passed status: {Path(display_path).as_posix()}", status=2)
    scenario_id = trace.get("scenarioId")
    if not isinstance(scenario_id, str) or not scenario_id.startswith("generated:"):
        raise ExportError(f"Trace must be generated by explore: {Path(display_path).as_posix()}", status=2)
    if not isinstance(trace.get("entries"), list):
        raise ExportError(f"Expected trace entries list: {Path(display_path).as_posix()}", status=2)


def _resolve_path_under_root(
    automation_root: str | Path,
    path: str | Path,
    *,
    must_exist: bool,
) -> Path:
    root = Path(automation_root).resolve()
    requested = Path(path)
    target = requested.resolve() if requested.is_absolute() else (root / requested).resolve()
    if not target.is_relative_to(root):
        raise LoadError(f"Path escapes automation root: {requested.as_posix()}")
    if must_exist and not target.is_file():
        raise LoadError(f"File not found: {requested.as_posix()}")
    return target


def _relative_to_run_root(path: Path) -> str:
    return path.resolve().relative_to(path.parent.resolve()).as_posix()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    return f"sha256:{digest}"


def _write_yaml(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(yaml.safe_dump(payload, sort_keys=False), encoding="utf-8")
