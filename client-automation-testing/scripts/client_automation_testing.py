from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Mapping, Sequence

import yaml

if __package__ in {None, ""}:
    repo_root = Path(__file__).resolve().parents[1]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))

from scripts.client_automation_contracts import ScenarioDefinitionV1
from scripts.client_automation_feedback import write_feedback
from scripts.client_automation_live import LiveRunConfig, UiaLiveDriver, execute_live_steps
from scripts.testing.common import emit, error, write_output
from scripts.testing.execution.fixture import (
    compile_failure_result,
    config_error_payload,
    emit_or_write_run_result,
    execute_fixture_run,
    load_fixture,
    load_runtime_config,
)
from scripts.testing.execution.live import live_driver_from_args, uia_root_for_pid
from scripts.testing.selection.scenarios import compile_payload, load_and_compile_selected
from scripts.testing.hygiene.secrets import scan_sources, secret_findings


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _validate_command(args)
    if args.command == "compile":
        return _compile_command(args)
    if args.command == "run":
        return _run_command(args)
    if args.command == "scan-secrets":
        return _scan_secrets_command(args)
    parser.error("missing command")
    return 2


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="client-automation-testing")
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate = subparsers.add_parser("validate")
    _add_automation_root(validate)
    _add_scenario_selection(validate)
    validate.add_argument("--ci", action="store_true")
    validate.add_argument("--coverage-snapshot")

    compile_parser = subparsers.add_parser("compile")
    _add_automation_root(compile_parser)
    _add_scenario_selection(compile_parser)
    compile_parser.add_argument("--output")

    scan_secrets = subparsers.add_parser("scan-secrets")
    _add_automation_root(scan_secrets)
    scan_secrets.add_argument("--all", action="store_true")

    run = subparsers.add_parser("run")
    _add_automation_root(run)
    run.add_argument("--scenario")
    run.add_argument("--business-domain")
    run.add_argument("--environment", required=True)
    run.add_argument("--runtime-config")
    run.add_argument("--output-dir")
    run.add_argument("--fixture")
    run.add_argument("--live", action="store_true")
    run.add_argument("--window-binding-id")
    run.add_argument("--feedback-output")
    return parser


def _add_automation_root(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root", required=True)


def _add_scenario_selection(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--scenario")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--business-domain")


def _validate_command(args: argparse.Namespace) -> int:
    result = load_and_compile_selected(
        Path(args.automation_root),
        args.scenario,
        args.all,
        business_domain=args.business_domain,
    )
    if result["errors"]:
        emit(
            {
                "status": "failed",
                "command": "validate",
                "errors": result["errors"],
                "error_count": len(result["errors"]),
            }
        )
        return 1

    if args.ci and args.coverage_snapshot is None:
        emit(_validate_freshness_error([error("coverage-snapshot", "CI validation requires coverage snapshot")]))
        return 2

    if args.coverage_snapshot is not None:
        snapshot, snapshot_error = _load_coverage_snapshot(Path(args.coverage_snapshot))
        if snapshot_error is not None:
            emit(_validate_freshness_error([snapshot_error]))
            return 2
        freshness_errors = _coverage_snapshot_freshness_errors(
            snapshot,
            compiled=result["compiled"],
            source_hashes=result["source_hashes"],
        )
        if freshness_errors:
            emit(_validate_freshness_error(freshness_errors))
            return 2

    emit(
        {
            "status": "passed",
            "command": "validate",
            "scenario_count": len(result["compiled"]),
            "error_count": 0,
        }
    )
    return 0


def _compile_command(args: argparse.Namespace) -> int:
    result = load_and_compile_selected(
        Path(args.automation_root),
        args.scenario,
        args.all,
        business_domain=args.business_domain,
    )
    if result["errors"]:
        emit(
            {
                "status": "failed",
                "command": "compile",
                "errors": result["errors"],
                "error_count": len(result["errors"]),
            }
        )
        return 1

    payload = compile_payload(result["compiled"], result["source_hashes"])
    if args.output:
        output_error = write_output(Path(args.output), payload)
        if output_error is not None:
            emit({"status": "failed", "command": "compile", "errors": [output_error], "error_count": 1})
            return 1
    else:
        emit(payload)
    return 0


def _run_command(args: argparse.Namespace) -> int:
    runtime_config, runtime_config_error = load_runtime_config(args.runtime_config)
    if runtime_config_error is not None:
        emit(
            config_error_payload(
                "run",
                runtime_config_error,
                live=args.live,
                window_binding_id=args.window_binding_id,
            )
        )
        return 2

    if not args.live:
        fixture, fixture_error = load_fixture(args.fixture)
        if fixture_error is not None:
            emit(config_error_payload("run", fixture_error))
            return 2
    else:
        fixture = None

    if args.scenario is None and args.business_domain is None:
        emit(config_error_payload("run", error("scenario", "run requires --scenario or --business-domain")))
        return 2

    run_all = args.scenario is None and args.business_domain is not None
    result = load_and_compile_selected(
        Path(args.automation_root),
        args.scenario,
        run_all,
        business_domain=args.business_domain,
    )
    if result["errors"]:
        payload = compile_failure_result(
            environment=args.environment,
            scenario=args.scenario,
            source_hashes=result["source_hashes"],
            errors=result["errors"],
            live=args.live,
            window_binding_id=args.window_binding_id,
        )
        return emit_or_write_run_result(args, payload, 1)

    compiled = result["compiled"]
    if len(compiled) != 1:
        payload = compile_failure_result(
            environment=args.environment,
            scenario=args.scenario or args.business_domain or "",
            source_hashes=result["source_hashes"],
            errors=[error("scenario", "run requires exactly one compiled scenario")],
            live=args.live,
            window_binding_id=args.window_binding_id,
        )
        return emit_or_write_run_result(args, payload, 1)

    if args.live:
        return _run_live_command(args, result, compiled[0])

    assert fixture is not None
    payload = execute_fixture_run(
        compiled[0],
        source_hashes=result["source_hashes"],
        environment=args.environment,
        runtime_config=runtime_config,
        fixture=fixture,
    )
    exit_code = 0 if payload["ciVerdict"] == "pass" else 1
    return emit_or_write_run_result(args, payload, exit_code)


def _run_live_command(
    args: argparse.Namespace,
    result: Mapping[str, object],
    compiled_item: Mapping[str, object],
) -> int:
    scenario = compiled_item["scenario"]
    steps = compiled_item["steps"]
    assert isinstance(scenario, ScenarioDefinitionV1)
    payload = execute_live_steps(
        steps=steps,
        scenario_id=scenario.scenario_id,
        environment=args.environment,
        source_hashes=result["source_hashes"],
        config=LiveRunConfig(window_binding_id=args.window_binding_id),
        driver=_live_driver_from_args(args),
    )
    feedback_events = payload.get("feedbackEvents")
    if args.feedback_output and isinstance(feedback_events, list) and feedback_events:
        try:
            write_feedback(
                Path(args.feedback_output),
                scenario_id=scenario.scenario_id,
                run_id=str(payload["runId"]),
                window_binding_id=args.window_binding_id or "",
                source_hashes=result["source_hashes"],
                events=feedback_events,
            )
        except (OSError, ValueError) as exc:
            emit(
                config_error_payload(
                    "run",
                    error(args.feedback_output, f"failed to write feedback: {exc}"),
                    live=True,
                    window_binding_id=args.window_binding_id,
                )
            )
            return 2

    exit_code = 0 if payload["ciVerdict"] == "pass" else 1
    return emit_or_write_run_result(args, payload, exit_code)


def _scan_secrets_command(args: argparse.Namespace) -> int:
    root = Path(args.automation_root)
    if not root.is_dir():
        emit(
            {
                "status": "failed",
                "command": "scan-secrets",
                "finding_count": 0,
                "findings": [],
                "config_error": {
                    "path": str(root),
                    "message": "automation root is missing or not a directory",
                },
            }
        )
        return 2

    findings: list[dict[str, object]] = []
    for source in scan_sources(root):
        try:
            loaded = yaml.safe_load(source.text)
        except yaml.YAMLError as exc:
            findings.append({"path": source.relative_path, "key": "", "reason": "invalid YAML", "message": str(exc)})
            continue
        findings.extend(secret_findings(source.relative_path, loaded))

    status = "failed" if findings else "passed"
    emit({"status": status, "command": "scan-secrets", "finding_count": len(findings), "findings": findings})
    return 1 if findings else 0


def _validate_freshness_error(errors: list[dict[str, str]]) -> dict[str, object]:
    return {
        "status": "failed",
        "command": "validate",
        "error_count": len(errors),
        "errors": errors,
    }


def _load_coverage_snapshot(path: Path) -> tuple[Mapping[str, object], dict[str, str] | None]:
    if not path.is_file():
        return {}, error(str(path), "coverage snapshot is missing")
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return {}, error(str(path), "invalid coverage snapshot encoding")
    except OSError as exc:
        return {}, error(str(path), f"failed to read coverage snapshot: {exc}")
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError as exc:
        return {}, error(str(path), f"invalid coverage snapshot JSON: {exc.msg}")
    if not isinstance(loaded, Mapping):
        return {}, error(str(path), "coverage snapshot must be a JSON object")
    return loaded, None


def _coverage_snapshot_freshness_errors(
    snapshot: Mapping[str, object],
    *,
    compiled: object,
    source_hashes: object,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    snapshot_hashes = snapshot.get("sourceHashes")
    if not isinstance(snapshot_hashes, Mapping) or dict(snapshot_hashes) != dict(source_hashes):
        errors.append(error("coverage-snapshot.sourceHashes", "coverage snapshot sourceHashes are stale"))

    if not _coverage_snapshot_variant_profiles_match(snapshot, compiled):
        errors.append(error("coverage-snapshot.variantProfile", "coverage snapshot variantProfile is stale"))
    return errors


def _coverage_snapshot_variant_profiles_match(snapshot: Mapping[str, object], compiled: object) -> bool:
    current_profiles = _compiled_variant_profiles(compiled)
    if "variantProfile" in snapshot:
        return len(current_profiles) == 1 and all(
            profile == snapshot.get("variantProfile") for profile in current_profiles.values()
        )
    snapshot_profiles = _snapshot_scenario_variant_profiles(snapshot)
    return snapshot_profiles is not None and snapshot_profiles == current_profiles


def _snapshot_scenario_variant_profiles(snapshot: Mapping[str, object]) -> dict[str, str] | None:
    scenarios = snapshot.get("scenarios")
    if not isinstance(scenarios, list):
        return None

    profiles: dict[str, str] = {}
    for scenario in scenarios:
        if not isinstance(scenario, Mapping):
            return None
        scenario_id = scenario.get("scenarioId")
        variant_profile = scenario.get("variantProfile")
        if not isinstance(scenario_id, str) or not isinstance(variant_profile, str):
            return None
        if scenario_id in profiles:
            return None
        profiles[scenario_id] = variant_profile
    return profiles


def _compiled_variant_profiles(compiled: object) -> dict[str, object]:
    profiles: dict[str, object] = {}
    if not isinstance(compiled, list):
        return profiles
    for item in compiled:
        if not isinstance(item, Mapping):
            continue
        scenario = item.get("scenario")
        if isinstance(scenario, ScenarioDefinitionV1):
            profiles[scenario.scenario_id] = scenario.variantProfile
    return profiles


_load_and_compile_selected = load_and_compile_selected
_compile_payload = compile_payload
_execute_fixture_run = execute_fixture_run
_load_fixture = load_fixture
_load_runtime_config = load_runtime_config


def _live_driver_from_args(args: argparse.Namespace) -> object:
    return live_driver_from_args(args, driver_factory=UiaLiveDriver, root_resolver=_uia_root_for_pid)


_uia_root_for_pid = uia_root_for_pid


if __name__ == "__main__":
    sys.exit(main())
