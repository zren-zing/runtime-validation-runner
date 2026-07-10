from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

import yaml


@dataclass(frozen=True, slots=True)
class LoadedSource:
    path: Path
    relative_path: str
    text: str


ErrorFactory = Callable[[str, str], dict[str, str]]
JsonTextFactory = Callable[[Mapping[str, object]], str]


def load_json_object(
    path: Path,
    label: str,
    *,
    error_factory: ErrorFactory,
) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, error_factory(str(path), f"{label} file is missing")
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {}, error_factory(str(path), f"invalid {label}: {exc}")
    if not isinstance(loaded, Mapping):
        return {}, error_factory(str(path), f"{label} root must be a JSON object")
    return loaded, None


def load_yaml_mapping(
    path: Path,
    label: str,
    *,
    error_factory: ErrorFactory,
) -> tuple[dict[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, error_factory(path.name, f"missing required file: {path.name}")
    try:
        loaded = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        return {}, error_factory(path.name, f"invalid {label}: {exc}")
    if not isinstance(loaded, dict):
        return {}, error_factory(path.name, f"{label} root must be a mapping")
    return loaded, None


def write_yaml_mapping(
    path: Path,
    payload: Mapping[str, object],
    *,
    error_factory: ErrorFactory,
) -> dict[str, str] | None:
    try:
        path.write_text(yaml.safe_dump(dict(payload), sort_keys=False, allow_unicode=False), encoding="utf-8")
    except OSError as exc:
        return error_factory(path.name, f"failed to write file: {exc}")
    return None


def write_json_file(
    path: Path,
    payload: Mapping[str, object],
    *,
    error_factory: ErrorFactory,
    json_text_factory: JsonTextFactory,
) -> dict[str, str] | None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json_text_factory(payload), encoding="utf-8")
    except OSError as exc:
        return error_factory(str(path), f"failed to write file: {exc}")
    return None


def write_bytes_file(path: Path, payload: bytes, *, error_factory: ErrorFactory) -> dict[str, str] | None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(payload)
    except OSError as exc:
        return error_factory(str(path), f"failed to write file: {exc}")
    return None


def read_required(
    root: Path,
    relative_path: str,
    *,
    error_factory: ErrorFactory,
) -> tuple[LoadedSource | None, dict[str, str] | None]:
    path = root / relative_path
    if not path.is_file():
        return None, error_factory(relative_path, f"missing required file: {relative_path}")
    return try_read_source(root, path, error_factory=error_factory)


def selected_scenarios(
    root: Path,
    scenario: str | None,
    all_scenarios: bool,
    *,
    error_factory: ErrorFactory,
) -> tuple[list[LoadedSource], list[dict[str, str]]]:
    if scenario and all_scenarios:
        return [], [error_factory("scenario", "choose --scenario or --all, not both")]
    if scenario:
        path = Path(scenario)
        path = path if path.is_absolute() else root / path
        if not path.is_file():
            return [], [error_factory(relative_name(root, path), "scenario file is missing")]
        source, error = try_read_source(root, path, error_factory=error_factory)
        return ([source] if source is not None else []), ([error] if error is not None else [])
    if not all_scenarios:
        return [], [error_factory("scenario", "choose --scenario or --all")]
    scenario_root = root / "scenarios"
    paths = sorted(scenario_root.glob("*.yaml")) if scenario_root.is_dir() else []
    if not paths:
        return [], [error_factory("scenarios", "no scenario YAML files found")]
    sources: list[LoadedSource] = []
    errors: list[dict[str, str]] = []
    for path in paths:
        source, error = try_read_source(root, path, error_factory=error_factory)
        if source is not None:
            sources.append(source)
        if error is not None:
            errors.append(error)
    return sources, errors


def read_source(root: Path, path: Path) -> LoadedSource:
    return LoadedSource(path=path, relative_path=relative_name(root, path), text=path.read_text(encoding="utf-8"))


def try_read_source(
    root: Path,
    path: Path,
    *,
    error_factory: ErrorFactory,
) -> tuple[LoadedSource | None, dict[str, str] | None]:
    try:
        return read_source(root, path), None
    except (OSError, UnicodeDecodeError) as exc:
        return None, error_factory(relative_name(root, path), f"failed to read file: {exc}")


def relative_name(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()
