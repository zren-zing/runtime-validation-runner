from __future__ import annotations

import argparse
from collections import deque
from datetime import datetime
import json
from pathlib import Path
import platform
import re
import sys
from typing import Any, cast

import yaml

if __package__:
    from .evidence import build_result_document, utc_now_iso
    from .executor import run_scenario
    from .models import ScenarioDefinition, ScenarioStep
    from .scenario_loader import load_scenario
    from .drivers.windows_uia import WindowsUIADriver
else:
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from evidence import build_result_document, utc_now_iso
    from executor import run_scenario
    from models import ScenarioDefinition, ScenarioStep
    from scenario_loader import load_scenario
    from drivers.windows_uia import WindowsUIADriver


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--scenario", required=True)
    parser.add_argument("--config")
    parser.add_argument("--debug-capture", choices=["none", "cdb"], default="none")
    parser.add_argument("--cdb-path")
    parser.add_argument("--cdb-output-dir")
    parser.add_argument("--debug-warning-pattern", action="append", default=[])
    parser.add_argument("--fail-on-debug-warnings", action="store_true")
    return parser


_DEFAULT_INTERFACE_ERROR_PATTERNS = [
    r"/api/",
    r"http status",
    r"request failed",
    r"response failed",
    r"network error",
    r"timeout",
    r"接口",
    r"请求失败",
    r"响应失败",
]


def _resolve_input_path(raw_path: str, *, base_dir: Path, project_root: Path) -> Path:
    candidate = Path(raw_path).expanduser()
    if candidate.is_absolute():
        return candidate.resolve()

    base_candidate = (base_dir / candidate).resolve()
    if base_candidate.exists():
        return base_candidate

    project_candidate = (project_root / candidate).resolve()
    if project_candidate.exists():
        return project_candidate

    return project_candidate


def _load_runtime_config(config_path: Path | None) -> dict[str, object]:
    if config_path is None:
        return {}

    if not config_path.is_file():
        raise FileNotFoundError(f"runtime config not found: {config_path}")

    raw_text = config_path.read_text(encoding="utf-8")
    raw_text_stripped = raw_text.lstrip()
    if config_path.suffix.lower() == ".json" or raw_text_stripped.startswith(("{", "[")):
        loaded = json.loads(raw_text)
    else:
        loaded = yaml.safe_load(raw_text) or {}
    if not isinstance(loaded, dict):
        raise ValueError("runtime config must be a mapping object")
    return cast(dict[str, object], loaded)


def _read_accessible_names_config(runtime_config: dict[str, object]) -> dict[str, str]:
    raw_names = runtime_config.get("accessible_names", {})
    if raw_names in (None, ""):
        return {}
    if not isinstance(raw_names, dict):
        raise ValueError("runtime config 'accessible_names' must be a mapping object")
    return {str(key): str(value) for key, value in raw_names.items()}


def _read_int_config(runtime_config: dict[str, object], key: str, default: int) -> int:
    raw_value = runtime_config.get(key, default)
    try:
        return int(raw_value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"runtime config '{key}' must be an integer") from exc


def _resolve_value(value: object, runtime_params: dict[str, str]) -> object:
    if isinstance(value, str):
        return re.sub(
            r"\$\{([^}]+)\}",
            lambda match: runtime_params.get(match.group(1), match.group(0)),
            value,
        )
    if isinstance(value, list):
        return [_resolve_value(item, runtime_params) for item in value]
    if isinstance(value, dict):
        return {
            str(key): _resolve_value(item, runtime_params)
            for key, item in value.items()
        }
    return value


def _bind_runtime_params(
    scenario: ScenarioDefinition,
    cli_params: dict[str, str],
) -> ScenarioDefinition:
    cli_params = {
        **cli_params,
        "TIMESTAMP": datetime.now().strftime("%Y%m%d%H%M%S"),
    }
    resolved_scenario_params = {
        key: str(_resolve_value(value, cli_params))
        for key, value in scenario.params.items()
    }
    runtime_params = {**cli_params, **resolved_scenario_params}
    resolved_steps = [
        ScenarioStep(
            action=step.action,
            params=cast(dict[str, object], _resolve_value(step.params, runtime_params)),
        )
        for step in scenario.steps
    ]
    resolved_assertions = cast(
        list[dict[str, object]],
        _resolve_value(scenario.assertions, runtime_params),
    )
    return ScenarioDefinition(
        scenario_id=scenario.scenario_id,
        name=scenario.name,
        timeout_s=scenario.timeout_s,
        params=resolved_scenario_params,
        steps=resolved_steps,
        assertions=resolved_assertions,
    )


def _resolve_project_path(raw_path: str, *, scenario_path: Path) -> str:
    candidate = Path(raw_path).expanduser()
    if candidate.is_absolute():
        return str(candidate.resolve())

    for ancestor in [scenario_path.parent, *scenario_path.parents]:
        ancestor_candidate = (ancestor / candidate).resolve()
        if ancestor_candidate.exists():
            return str(ancestor_candidate)

    cwd_candidate = (Path.cwd() / candidate).resolve()
    if cwd_candidate.exists():
        return str(cwd_candidate)

    return str(cwd_candidate)


def _normalize_step_paths(
    scenario: ScenarioDefinition,
    *,
    scenario_path: Path,
) -> ScenarioDefinition:
    normalized_steps: list[ScenarioStep] = []
    for step in scenario.steps:
        params = dict(step.params)
        if step.action == "launch_app" and "exe" in params:
            params["exe"] = _resolve_project_path(str(params["exe"]), scenario_path=scenario_path)
        normalized_steps.append(ScenarioStep(action=step.action, params=params))

    return ScenarioDefinition(
        scenario_id=scenario.scenario_id,
        name=scenario.name,
        timeout_s=scenario.timeout_s,
        params=dict(scenario.params),
        steps=normalized_steps,
        assertions=[dict(item) for item in scenario.assertions],
    )


def _resolve_project_root(*, scenario_path: Path) -> Path:
    for ancestor in [scenario_path.parent, *scenario_path.parents]:
        if (ancestor / ".git").exists() or (ancestor / "build").exists():
            return ancestor
    return Path.cwd()


def _build_run_dir(scenario_id: str, *, scenario_path: Path) -> Path:
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scenario_id).strip("-") or "scenario"
    project_root = _resolve_project_root(scenario_path=scenario_path)
    return project_root / "build" / "runtime-validation" / f"{timestamp}-{safe_id}"


def _build_driver(
    *,
    debug_capture: str = "none",
    cdb_path: str | None = None,
    cdb_output_dir: Path | None = None,
    accessible_names: dict[str, str] | None = None,
) -> WindowsUIADriver:
    if platform.system().lower() != "windows":
        raise RuntimeError("only the Windows UIA driver is implemented in Task 4")
    return WindowsUIADriver(
        debug_capture=debug_capture,
        cdb_path=cdb_path,
        cdb_output_dir=cdb_output_dir,
        accessible_names=accessible_names or {},
    )


def _write_result(run_dir: Path, result: dict[str, object]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)
    result_path = run_dir / "result.json"
    result_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return result_path


def _fallback_scenario_id(*, scenario_path: Path) -> str:
    """在场景尚未成功加载前，使用文件名提供稳定的兜底场景标识。"""

    return scenario_path.stem.strip() or "scenario"


def _fallback_run_dir(*, scenario_id: str, scenario_path: Path) -> Path:
    """确保前置阶段失败时也能构造稳定的运行目录。"""

    try:
        return _build_run_dir(scenario_id, scenario_path=scenario_path)
    except Exception:
        timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scenario_id).strip("-") or "scenario"
        return Path.cwd() / "build" / "runtime-validation" / f"{timestamp}-{safe_id}"


def _build_stdout_summary(
    *,
    scenario_id: str,
    result: dict[str, object],
    result_path: Path | None,
) -> dict[str, object]:
    """向 stdout 输出稳定的结构化摘要，便于调用方统一消费。"""

    diagnostics = result.get("diagnostics", {})
    debug_capture = (
        cast(dict[str, object], diagnostics).get("debug_capture", {})
        if isinstance(diagnostics, dict)
        else {}
    )
    debug_warning_count = (
        cast(dict[str, object], debug_capture).get("warning_count")
        if isinstance(debug_capture, dict)
        else None
    )
    summary = {
        "scenario_id": scenario_id,
        "status": result["status"],
        "result_path": None if result_path is None else str(result_path),
        "artifact_count": len(result.get("artifacts", [])),
        "interface_error_count": len(
            cast(dict[str, object], result.get("diagnostics", {})).get("interface_errors", [])
        )
        if isinstance(result.get("diagnostics", {}), dict)
        else 0,
        "error": result.get("error"),
    }
    if debug_warning_count is not None:
        summary["debug_warning_count"] = debug_warning_count
    return summary


def _read_tail_lines(path: Path, limit: int) -> list[tuple[int, str]]:
    tail: deque[tuple[int, str]] = deque(maxlen=max(1, limit))
    with path.open("r", encoding="utf-8", errors="ignore") as handle:
        for line_number, line in enumerate(handle, start=1):
            tail.append((line_number, line.rstrip()))
    return list(tail)


def _collect_runtime_diagnostics(
    *,
    runtime_config: dict[str, object],
    project_root: Path,
    config_path: Path | None,
) -> dict[str, object]:
    config_dir = config_path.parent if config_path is not None else project_root
    explicit_files = runtime_config.get("log_files", [])
    log_globs = runtime_config.get("log_globs", [])
    tail_limit = _read_int_config(runtime_config, "log_tail_lines", 400)
    pattern_values = runtime_config.get("interface_error_patterns", _DEFAULT_INTERFACE_ERROR_PATTERNS)

    log_paths: list[Path] = []
    missing_log_sources: list[str] = []
    if isinstance(explicit_files, list):
        for raw_path in explicit_files:
            if raw_path in (None, ""):
                continue
            resolved_path = _resolve_input_path(
                str(raw_path),
                base_dir=config_dir,
                project_root=project_root,
            )
            if resolved_path.is_file():
                log_paths.append(resolved_path)
            else:
                missing_log_sources.append(str(resolved_path))
    if isinstance(log_globs, list):
        for raw_glob in log_globs:
            if raw_glob in (None, ""):
                continue
            glob_pattern = str(raw_glob)
            log_paths.extend(project_root.glob(glob_pattern))

    unique_log_paths: list[Path] = []
    seen_paths: set[Path] = set()
    for log_path in log_paths:
        resolved_path = log_path.resolve()
        if resolved_path in seen_paths:
            continue
        seen_paths.add(resolved_path)
        unique_log_paths.append(resolved_path)

    if isinstance(pattern_values, list) and pattern_values:
        interface_patterns = [
            re.compile(str(pattern), flags=re.IGNORECASE) for pattern in pattern_values
        ]
    else:
        interface_patterns = [
            re.compile(pattern, flags=re.IGNORECASE)
            for pattern in _DEFAULT_INTERFACE_ERROR_PATTERNS
        ]

    error_pattern = re.compile(r"\b(error|fatal|critical)\b", flags=re.IGNORECASE)
    warning_pattern = re.compile(r"\bwarn(ing)?\b", flags=re.IGNORECASE)

    error_count = 0
    warning_count = 0
    analyzed_line_count = 0
    interface_errors: list[dict[str, object]] = []
    log_excerpt: list[dict[str, object]] = []

    for log_path in unique_log_paths:
        tail_lines = _read_tail_lines(log_path, tail_limit)
        analyzed_line_count += len(tail_lines)
        for line_number, line_text in tail_lines:
            if error_pattern.search(line_text):
                error_count += 1
            elif warning_pattern.search(line_text):
                warning_count += 1

            matched_pattern = next(
                (
                    pattern.pattern
                    for pattern in interface_patterns
                    if pattern.search(line_text)
                ),
                None,
            )
            if matched_pattern is not None:
                interface_errors.append(
                    {
                        "file": str(log_path),
                        "line": line_number,
                        "pattern": matched_pattern,
                        "message": line_text,
                    }
                )
            if (error_pattern.search(line_text) or warning_pattern.search(line_text)) and len(log_excerpt) < 20:
                log_excerpt.append(
                    {
                        "file": str(log_path),
                        "line": line_number,
                        "message": line_text,
                    }
                )

    return {
        "status": "configured" if unique_log_paths else "not-configured",
        "log_sources": [str(path) for path in unique_log_paths],
        "missing_log_sources": missing_log_sources,
        "tail_lines_analyzed": analyzed_line_count,
        "error_count": error_count,
        "warning_count": warning_count,
        "interface_error_count": len(interface_errors),
        "interface_errors": interface_errors,
        "log_excerpt": log_excerpt,
    }


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    scenario_path = Path(args.scenario).resolve()
    scenario_id = _fallback_scenario_id(scenario_path=scenario_path)
    run_dir = _fallback_run_dir(scenario_id=scenario_id, scenario_path=scenario_path)
    project_root = _resolve_project_root(scenario_path=scenario_path)
    config_path = None if args.config in (None, "") else Path(args.config).expanduser().resolve()
    runtime_config = _load_runtime_config(config_path)
    accessible_names = _read_accessible_names_config(runtime_config)
    cli_params = {
        "USERNAME": "" if runtime_config.get("username") is None else str(runtime_config.get("username")),
        "PASSWORD": "" if runtime_config.get("password") is None else str(runtime_config.get("password")),
        "ENDPOINT": "" if runtime_config.get("endpoint") is None else str(runtime_config.get("endpoint")),
    }
    input_profile = {
        "config_path": None if config_path is None else str(config_path),
        "credentials_source": "external-config-or-cli",
        "secrets_inlined": False,
        "log_sources_configured": bool(runtime_config.get("log_files") or runtime_config.get("log_globs")),
    }
    driver = None
    result_path: Path | None = None
    try:
        scenario = load_scenario(scenario_path)
        bound_scenario = _normalize_step_paths(
            _bind_runtime_params(scenario, cli_params),
            scenario_path=scenario_path,
        )
        scenario_id = bound_scenario.scenario_id
        run_dir = _fallback_run_dir(scenario_id=scenario_id, scenario_path=scenario_path)
        cdb_output_dir = (
            None
            if args.cdb_output_dir in (None, "")
            else Path(args.cdb_output_dir).expanduser().resolve()
        )
        if cdb_output_dir is None and args.debug_capture == "cdb":
            cdb_output_dir = run_dir / "debug-capture"
        driver = _build_driver(
            debug_capture=args.debug_capture,
            cdb_path=args.cdb_path,
            cdb_output_dir=cdb_output_dir,
            accessible_names=accessible_names,
        )
        result = run_scenario(bound_scenario, driver, run_dir)
    except Exception as exc:
        result = build_result_document(
            run_id=run_dir.name,
            scenario_id=scenario_id,
            platform=platform.system().lower(),
            status="failed",
            started_at=utc_now_iso(),
            finished_at=utc_now_iso(),
            steps=[],
            artifacts=[],
            error={
                "type": exc.__class__.__name__,
                "message": str(exc),
            },
            assertions=[],
            diagnostics={},
            input_profile=input_profile,
        )
    finally:
        debug_capture_diagnostics: dict[str, object] | None = None
        if driver is not None:
            driver.close()
            collector = getattr(driver, "collect_debug_capture_diagnostics", None)
            if callable(collector):
                debug_capture_diagnostics = collector(list(args.debug_warning_pattern or []))

    existing_diagnostics = result.get("diagnostics")
    merged_diagnostics = (
        dict(existing_diagnostics)
        if isinstance(existing_diagnostics, dict)
        else {}
    )
    merged_diagnostics.update(
        _collect_runtime_diagnostics(
            runtime_config=runtime_config,
            project_root=project_root,
            config_path=config_path,
        )
    )
    if debug_capture_diagnostics is not None:
        merged_diagnostics["debug_capture"] = debug_capture_diagnostics
    result["diagnostics"] = merged_diagnostics
    existing_input_profile = result.get("input_profile")
    merged_input_profile = (
        dict(existing_input_profile)
        if isinstance(existing_input_profile, dict)
        else {}
    )
    merged_input_profile.update(input_profile)
    merged_input_profile["debug_capture"] = args.debug_capture
    result["input_profile"] = merged_input_profile

    debug_capture = merged_diagnostics.get("debug_capture")
    if (
        args.fail_on_debug_warnings
        and isinstance(debug_capture, dict)
        and int(debug_capture.get("warning_count", 0)) > 0
    ):
        result["status"] = "failed"
        result["error"] = {
            "type": "DebugCaptureWarningError",
            "message": f"cdb captured {debug_capture.get('warning_count')} warning line(s)",
        }

    try:
        result_path = _write_result(run_dir, result)
    except Exception:
        result_path = None

    print(json.dumps(_build_stdout_summary(scenario_id=scenario_id, result=result, result_path=result_path), ensure_ascii=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
