from __future__ import annotations

import os
import re
import shutil
import uuid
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
    root.mkdir(parents=True, exist_ok=True)
    _assert_safe_destination(root, config_dir)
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
    files = _default_files(runtime_config)
    runtime_missing: list[str] = []
    env_missing: list[str] = []
    try:
        runtime_doc = load_runtime_config(root, runtime_config)
    except LoadError:
        runtime_missing.append(Path(runtime_config).as_posix())
        return _result(files, runtime_missing, env_missing)

    raw = runtime_doc.raw
    files = _default_files(runtime_config, raw)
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
    _append_runtime_value(runtime_missing, logs, "root", "evidence.logs.root")
    _append_runtime_env_reference(runtime_missing, env_names, logs, "rootEnv", "evidence.logs.rootEnv")
    for index, source in enumerate(_sequence(logs.get("sources"))):
        if not isinstance(source, dict):
            continue
        for key in ("path", "glob"):
            _append_runtime_value(
                runtime_missing,
                source,
                key,
                f"evidence.logs.sources[{index}].{key}",
            )
        for key in ("pathEnv", "globEnv"):
            if key in source:
                _append_runtime_env_reference(
                    runtime_missing,
                    env_names,
                    source,
                    key,
                    f"evidence.logs.sources[{index}].{key}",
                )

    env_path = _resolve_configured_env_file(root, raw, runtime_missing)
    env_values = _read_env_values(env_path) if env_path is not None else {}
    for env_name in sorted(set(env_names)):
        if not _ENV_NAME_PATTERN.fullmatch(env_name):
            runtime_missing.append(f"env:{env_name}")
            continue
        value = os.environ.get(env_name, env_values.get(env_name, ""))
        if _is_missing_value(value):
            env_missing.append(env_name)
    return _result(files, runtime_missing, env_missing)


def require_live_run_config(
    *,
    automation_root: str | Path,
    runtime_config: dict[str, Any],
    runtime_config_path: str | Path,
    scenario: dict[str, Any],
    bridge_url: str | None,
    token_env: str | None,
    bridge_session_id: str | None,
    window_binding: str | None,
) -> None:
    del automation_root
    runtime_missing: list[str] = []
    env_missing: list[str] = []
    effective_bridge = {
        "bridge.url": bridge_url,
        "bridge.tokenEnv": token_env,
        "bridge.bridgeSessionId": bridge_session_id,
        "bridge.windowBinding": window_binding,
    }
    for label, value in effective_bridge.items():
        if _is_missing_value(value):
            runtime_missing.append(label)

    if isinstance(token_env, str) and not _is_missing_value(token_env):
        _require_env_value(token_env, runtime_missing, env_missing, "bridge.tokenEnv")

    secrets = _mapping(runtime_config.get("secrets"))
    for secret_ref in _scenario_secret_refs(scenario):
        secret = _mapping(secrets.get(secret_ref))
        env_name = secret.get("env")
        label = f"secrets.{secret_ref}.env"
        if _is_missing_value(env_name):
            runtime_missing.append(label)
        elif isinstance(env_name, str):
            _require_env_value(env_name, runtime_missing, env_missing, label)

    logs = _mapping(_mapping(runtime_config.get("evidence")).get("logs"))
    _require_container_value(logs, "root", "evidence.logs.root", runtime_missing)
    _require_container_env(logs, "rootEnv", "evidence.logs.rootEnv", runtime_missing, env_missing)
    for index, source in enumerate(_sequence(logs.get("sources"))):
        if not isinstance(source, dict):
            continue
        for key in ("path", "glob"):
            _require_container_value(
                source,
                key,
                f"evidence.logs.sources[{index}].{key}",
                runtime_missing,
            )
        for key in ("pathEnv", "globEnv"):
            _require_container_env(
                source,
                key,
                f"evidence.logs.sources[{index}].{key}",
                runtime_missing,
                env_missing,
            )

    result = _result(
        _default_files(runtime_config_path, runtime_config),
        runtime_missing,
        env_missing,
    )
    if not result.ready:
        raise ConfigPreflightError(_incomplete_message(result), result=result, status=2)


def require_secret_ref(
    *,
    automation_root: str | Path,
    runtime_config: dict[str, Any],
    secret_ref: str,
) -> str:
    runtime_missing: list[str] = []
    env_missing: list[str] = []
    secret = _mapping(_mapping(runtime_config.get("secrets")).get(secret_ref))
    env_name = secret.get("env")
    label = f"secrets.{secret_ref}.env"
    if _is_missing_value(env_name):
        runtime_missing.append(label)
    elif isinstance(env_name, str):
        _require_env_value(env_name, runtime_missing, env_missing, label)
    result = _result(_default_files(runtime_config_document=runtime_config), runtime_missing, env_missing)
    if not result.ready:
        raise ConfigPreflightError(_incomplete_message(result), result=result, status=2)
    return os.environ[str(env_name)]


def _copy_if_missing(
    source: Path,
    destination: Path,
    root: Path,
    created: list[str],
    existing: list[str],
) -> None:
    _assert_safe_destination(root, destination)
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
    try:
        file_descriptor = os.open(
            destination,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL,
            0o600,
        )
    except FileExistsError:
        existing.append(relative)
        return
    try:
        with source.open("rb") as source_stream, os.fdopen(file_descriptor, "wb") as destination_stream:
            shutil.copyfileobj(source_stream, destination_stream)
    except BaseException:
        destination.unlink(missing_ok=True)
        raise
    created.append(relative)


def _ensure_gitignore(root: Path, created: list[str], existing: list[str]) -> None:
    path = root / ".gitignore"
    _assert_safe_destination(root, path)
    existed = path.exists()
    lines = path.read_text(encoding="utf-8").splitlines() if existed else []
    changed = False
    for entry in _IGNORE_ENTRIES:
        if entry not in lines:
            lines.append(entry)
            changed = True
    if changed or not existed:
        temporary = root / f".gitignore.{uuid.uuid4().hex}.tmp"
        _assert_safe_destination(root, temporary)
        temporary.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.replace(temporary, path)
    (existing if existed else created).append(".gitignore")


def _assert_safe_destination(root: Path, destination: Path) -> None:
    resolved_root = root.resolve()
    if destination.is_symlink():
        raise ConfigPreflightError(
            f"Runtime configuration destination must not be a symbolic link: {destination.name}",
            result=_result(_default_files(), [destination.name], []),
            status=1,
        )
    resolved_destination = destination.resolve(strict=False)
    if not resolved_destination.is_relative_to(resolved_root):
        raise ConfigPreflightError(
            f"Runtime configuration destination escapes automation root: {destination.name}",
            result=_result(_default_files(), [destination.name], []),
            status=1,
        )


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


def _append_runtime_value(
    runtime_missing: list[str],
    container: dict[str, Any],
    key: str,
    label: str,
) -> None:
    if key in container and _is_missing_value(container.get(key)):
        runtime_missing.append(label)


def _append_env_reference(env_names: list[str], value: Any) -> None:
    if isinstance(value, str) and value:
        env_names.append(value)


def _require_container_env(
    container: dict[str, Any],
    key: str,
    label: str,
    runtime_missing: list[str],
    env_missing: list[str],
) -> None:
    if key not in container:
        return
    env_name = container.get(key)
    if _is_missing_value(env_name):
        runtime_missing.append(label)
    elif isinstance(env_name, str):
        _require_env_value(env_name, runtime_missing, env_missing, label)


def _require_container_value(
    container: dict[str, Any],
    key: str,
    label: str,
    runtime_missing: list[str],
) -> None:
    if key in container and _is_missing_value(container.get(key)):
        runtime_missing.append(label)


def _resolve_configured_env_file(
    root: Path,
    runtime_config: dict[str, Any],
    runtime_missing: list[str],
) -> Path | None:
    value = runtime_config.get("envFile", _ENV_FILE_PATH.as_posix())
    if _is_missing_value(value):
        runtime_missing.append("envFile")
        return None
    requested = Path(str(value))
    resolved = requested.resolve() if requested.is_absolute() else (root / requested).resolve()
    if not resolved.is_relative_to(root):
        runtime_missing.append("envFile")
        return None
    return resolved


def _require_env_value(
    env_name: str,
    runtime_missing: list[str],
    env_missing: list[str],
    label: str,
) -> None:
    if not _ENV_NAME_PATTERN.fullmatch(env_name):
        runtime_missing.append(label)
        return
    if _is_missing_value(os.environ.get(env_name)):
        env_missing.append(env_name)


def _scenario_secret_refs(scenario: dict[str, Any]) -> tuple[str, ...]:
    references: set[str] = set()
    for block_name in ("steps", "cleanup"):
        for step in _sequence(scenario.get(block_name)):
            if not isinstance(step, dict):
                continue
            value = step.get("value")
            if isinstance(value, dict):
                secret_ref = value.get("secretRef")
                if isinstance(secret_ref, str) and secret_ref:
                    references.add(secret_ref)
    return tuple(sorted(references))


def _incomplete_message(result: ConfigPreflightResult) -> str:
    destinations = {
        "runtimeConfig": result.files["runtimeConfig"],
        "env": result.files["envFile"],
    }
    groups = [
        f"{destinations[group]}: {', '.join(names)}"
        for group, names in result.missing.items()
        if names
    ]
    return f"Runtime configuration is incomplete ({'; '.join(groups)})"


def _is_missing_value(value: Any) -> bool:
    if not isinstance(value, str):
        return True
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


def _default_files(
    runtime_config: str | Path = _RUNTIME_CONFIG_PATH,
    runtime_config_document: dict[str, Any] | None = None,
) -> dict[str, str]:
    env_file: Any = _ENV_FILE_PATH.as_posix()
    if runtime_config_document is not None:
        configured_env_file = runtime_config_document.get("envFile", env_file)
        if isinstance(configured_env_file, str) and configured_env_file:
            env_file = configured_env_file
    return {
        "runtimeConfig": Path(runtime_config).as_posix(),
        "envFile": Path(env_file).as_posix(),
        "runtimeExample": _RUNTIME_EXAMPLE_PATH.as_posix(),
        "envExample": _ENV_EXAMPLE_PATH.as_posix(),
    }


def _mapping(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _sequence(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []
