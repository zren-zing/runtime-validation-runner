from __future__ import annotations

import json
from pathlib import Path
from typing import Any, TypeVar

import yaml

from rvr_v3.models import LocatorSet, RuntimeConfig, Scenario


class LoadError(ValueError):
    """Stable loading failure for user-facing validation errors."""


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """YAML safe loader that rejects duplicate mapping keys."""


ModelT = TypeVar("ModelT", Scenario, LocatorSet, RuntimeConfig)


def _reject_duplicate_json_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    loaded: dict[str, Any] = {}
    for key, value in pairs:
        if key in loaded:
            raise ValueError(f"Duplicate key: {key}")
        loaded[key] = value
    return loaded


def _construct_unique_mapping(loader: yaml.Loader, node: yaml.nodes.MappingNode) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    seen: set[Any] = set()
    pairs: list[tuple[Any, Any]] = []
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=True)
        if key in seen:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key ({key})",
                key_node.start_mark,
            )
        seen.add(key)
        value = loader.construct_object(value_node, deep=True)
        pairs.append((key, value))
    return dict(pairs)


_UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def load_scenario(automation_root: str | Path, path: str | Path) -> Scenario:
    return _load_model(automation_root, path, Scenario)


def load_locators(automation_root: str | Path, path: str | Path) -> LocatorSet:
    return _load_model(automation_root, path, LocatorSet)


def load_runtime_config(automation_root: str | Path, path: str | Path) -> RuntimeConfig:
    return _load_model(automation_root, path, RuntimeConfig)


def load_mapping_file(path: str | Path, display_path: str | Path | None = None) -> dict[str, Any]:
    target = Path(path)
    return _load_document(target, _display_path(Path(display_path)) if display_path is not None else _display_path(target))


def _load_model(automation_root: str | Path, path: str | Path, model_type: type[ModelT]) -> ModelT:
    requested = Path(path)
    target = _resolve_inside_root(automation_root, requested)
    raw = _load_document(target, _display_path(requested))
    display_path = _display_path(requested)
    return model_type(
        path=target,
        api_version=str(raw.get("apiVersion", "")),
        kind=str(raw.get("kind", "")),
        metadata=_metadata(raw, display_path),
        raw=raw,
    )


def _resolve_inside_root(automation_root: str | Path, path: Path) -> Path:
    root = Path(automation_root).resolve()
    target = path.resolve() if path.is_absolute() else (root / path).resolve()

    if not target.is_relative_to(root):
        raise LoadError(f"Path escapes automation root: {_display_path(path)}")
    if not target.is_file():
        raise LoadError(f"File not found: {_display_path(path)}")
    return target


def _load_document(path: Path, display_path: str) -> dict[str, Any]:
    try:
        content = path.read_text(encoding="utf-8-sig")
    except OSError as error:
        raise LoadError(f"Could not read file: {display_path}") from error

    try:
        if path.suffix.lower() == ".json":
            loaded = json.loads(content, object_pairs_hook=_reject_duplicate_json_keys) if content.strip() else {}
        else:
            loaded = yaml.load(content, Loader=_UniqueKeySafeLoader)
    except ValueError as error:
        if str(error).startswith("Duplicate key:"):
            raise LoadError(f"Duplicate key in file: {display_path}") from error
        raise LoadError(f"Could not parse file: {display_path}") from error
    except yaml.constructor.ConstructorError as error:
        if "found duplicate key" in str(error):
            raise LoadError(f"Duplicate key in file: {display_path}") from error
        raise LoadError(f"Could not parse file: {display_path}") from error
    except (json.JSONDecodeError, yaml.YAMLError) as error:
        raise LoadError(f"Could not parse file: {display_path}") from error

    if loaded is None:
        return {}
    if not isinstance(loaded, dict):
        raise LoadError(f"Expected mapping document: {display_path}")
    return loaded


def _metadata(raw: dict[str, Any], display_path: str) -> dict[str, Any]:
    metadata = raw.get("metadata", {})
    if metadata is None:
        return {}
    if not isinstance(metadata, dict):
        raise LoadError(f"Expected metadata mapping: {display_path}")
    return metadata


def _display_path(path: Path) -> str:
    return path.as_posix()
