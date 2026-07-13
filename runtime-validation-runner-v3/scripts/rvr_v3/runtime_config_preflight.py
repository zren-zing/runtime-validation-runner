from __future__ import annotations

import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rvr_v3.loader import LoadError, load_runtime_config


_RUNTIME_CONFIG_PATH = Path("config/runtime.yaml")
_ENV_FILE_PATH = Path(".env")
_RUNTIME_EXAMPLE_PATH = Path("config/runtime.example.yaml")
_ENV_EXAMPLE_PATH = Path("config/runtime.env.example")
_IGNORE_ENTRIES = (".env", "config/runtime.yaml")
_ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PLACEHOLDER_PATTERN = re.compile(r"^<[^<>]+>$")


@dataclass(frozen=True)
class ConfigPreflightResult:
    ready: bool
    files: dict[str, str]
    created: tuple[str, ...]
    existing: tuple[str, ...]
    missing: dict[str, tuple[str, ...]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "ready": self.ready,
            "files": dict(self.files),
            "created": list(self.created),
            "existing": list(self.existing),
            "missing": {key: list(values) for key, values in self.missing.items()},
        }


class ConfigPreflightError(ValueError):
    def __init__(
        self,
        message: str,
        *,
        result: ConfigPreflightResult,
        status: int = 2,
    ) -> None:
        super().__init__(message)
        self.result = result
        self.status = status


def materialize_runtime_config(automation_root: str | Path) -> ConfigPreflightResult:
    root = Path(automation_root).resolve()
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    template_root = Path(__file__).resolve().parents[2] / "templates"
    created: list[str] = []
    existing: list[str] = []

    _copy_if_missing(
        template_root / "runtime.example.yaml",
        root / _RUNTIME_EXAMPLE_PATH,
        root,
        created,
        existing,
    )
    _copy_if_missing(
        template_root / "runtime.env.example",
        root / _ENV_EXAMPLE_PATH,
        root,
        created,
        existing,
    )
    _copy_if_missing(
        root / _RUNTIME_EXAMPLE_PATH,
        root / _RUNTIME_CONFIG_PATH,
        root,
        created,
        existing,
    )
    _copy_if_missing(
        root / _ENV_EXAMPLE_PATH,
        root / _ENV_FILE_PATH,
        root,
        created,
        existing,
    )
    _ensure_gitignore(root, created, existing)

    inspected = inspect_runtime_config(root, _RUNTIME_CONFIG_PATH)
    return ConfigPreflightResult(
        ready=inspected.ready,
        files=inspected.files,
        created=tuple(sorted(created)),
        existing=tuple(sorted(existing)),
        missing=inspected.missing,
    )


def inspect_runtime_config(
    automation_root: str | Path,
    runtime_config: str | Path = _RUNTIME_CONFIG_PATH,
) -> ConfigPreflightResult:
    root = Path(automation_root).resolve()
    files = {
        "runtimeConfig": Path(runtime_config).as_posix(),
        "envFile": _ENV_FILE_PATH.as_posix(),
        "runtimeExample": _RUNTIME_EXAMPLE_PATH.as_posix(),
        "envExample": _ENV_EXAMPLE_PATH.as_posix(),
    }
    runtime_missing: list[str] = []
    env_missing: list[str] = []
    try:
        runtime_doc = load_runtime_config(root, runtime_config)
    except LoadError:
        runtime_missing.append(Path(runtime_config).as_posix())
        return _result(files, runtime_missing, env_missing)

    raw = runtime_doc.raw
    bridge = _mapping(raw.get("bridge"))
    for key in ("url", "tokenEnv", "bridgeSessionId", "windowBinding"):
        if _is_missing_value(bridge.get(key)):
            runtime_missing.append(f"bridge.{key}")

    env_names: list[str] = []
    _append_env_reference(env_names, bridge.get("tokenEnv"))
    for name, secret in _mapping(raw.get("secrets")).items():
        env_name = _mapping(secret).get("env")
        if _is_missing_value(env_name):
            runtime_missing.append(f"secrets.{name}.env")
        else:
            _append_env_reference(env_names, env_name)

    logs = _mapping(_mapping(raw.get("evidence")).get("logs"))
    _append_runtime_env_reference(runtime_missing, env_names, logs, "rootEnv", "evidence.logs.rootEnv")
    for index, source in enumerate(_sequence(logs.get("sources"))):
        if not isinstance(source, dict):
            continue
        for key in ("pathEnv", "globEnv"):
            if key in source:
                _append_runtime_env_reference(
                    runtime_missing,
                    env_names,
                    source,
                    key,
                    f"evidence.logs.sources[{index}].{key}",
                )

    env_values = _read_env_values(root / _ENV_FILE_PATH)
    for env_name in sorted(set(env_names)):
        if not _ENV_NAME_PATTERN.fullmatch(env_name):
            runtime_missing.append(f"env:{env_name}")
            continue
        value = os.environ.get(env_name, env_values.get(env_name, ""))
        if _is_missing_value(value):
            env_missing.append(env_name)
    return _result(files, runtime_missing, env_missing)


def _copy_if_missing(
    source: Path,
    destination: Path,
    root: Path,
    created: list[str],
    existing: list[str],
) -> None:
    relative = destination.relative_to(root).as_posix()
    if destination.exists():
        existing.append(relative)
        return
    if not source.is_file():
        raise ConfigPreflightError(
            f"Runtime configuration template is missing: {source.name}",
            result=_result(_default_files(), [source.name], []),
            status=1,
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)
    created.append(relative)


def _ensure_gitignore(root: Path, created: list[str], existing: list[str]) -> None:
    path = root / ".gitignore"
    existed = path.exists()
    lines = path.read_text(encoding="utf-8").splitlines() if existed else []
    changed = False
    for entry in _IGNORE_ENTRIES:
        if entry not in lines:
            lines.append(entry)
            changed = True
    if changed or not existed:
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    (existing if existed else created).append(".gitignore")


def _read_env_values(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        values[key] = value
    return values


def _append_runtime_env_reference(
    runtime_missing: list[str],
    env_names: list[str],
    container: dict[str, Any],
    key: str,
    label: str,
) -> None:
    if key not in container:
        return
    value = container.get(key)
    if _is_missing_value(value):
        runtime_missing.append(label)
    else:
        _append_env_reference(env_names, value)


def _append_env_reference(env_names: list[str], value: Any) -> None:
    if isinstance(value, str) and value:
        env_names.append(value)


def _is_missing_value(value: Any) -> bool:
    if not isinstance(value, str):
        return value is None
    stripped = value.strip()
    return not stripped or bool(_PLACEHOLDER_PATTERN.fullmatch(stripped))


def _result(
    files: dict[str, str],
    runtime_missing: list[str],
    env_missing: list[str],
) -> ConfigPreflightResult:
    missing = {
        "runtimeConfig": tuple(sorted(set(runtime_missing))),
        "env": tuple(sorted(set(env_missing))),
    }
    return ConfigPreflightResult(
        ready=not any(missing.values()),
        files=files,
        created=(),
        existing=(),
        missing=missing,
    )


def _default_files() -> dict[str, str]:
    return {
        "runtimeConfig": _RUNTIME_CONFIG_PATH.as_posix(),
        "envFile": _ENV_FILE_PATH.as_posix(),
        "runtimeExample": _RUNTIME_EXAMPLE_PATH.as_posix(),
        "envExample": _ENV_EXAMPLE_PATH.as_posix(),
    }


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []
