from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path


COMMANDS = (
    "config",
    "validate",
    "observe",
    "act",
    "bootstrap-locators",
    "author",
    "explore",
    "run",
    "export",
    "prove-locators",
    "safety-review",
    "diagnose",
    "review",
    "release-gate",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="rvr-v3",
        description="Runtime Validation Runner v3 CLI.",
    )
    subparsers = parser.add_subparsers(dest="command", metavar="command")

    for command in COMMANDS:
        command_parser = subparsers.add_parser(
            command,
            help=_help_for_command(command),
        )
        add_options_for_command(command_parser, command)
        command_parser.set_defaults(
            handler=_handler_for_command(command)
        )

    return parser


def _help_for_command(command: str) -> str:
    if command == "config":
        return "Materialize or inspect project-local runtime configuration."
    if command == "validate":
        return "Validate scenario, locator, and runtime config documents."
    if command == "observe":
        return "Observe fixture state and write sanitized evidence."
    if command == "act":
        return "Dispatch one fixture action with safety gates."
    if command == "bootstrap-locators":
        return "Generate fixture locator candidates from the current bridge tree."
    if command == "author":
        return "Author a generated scenario through a deterministic SubAgent JSONL workflow."
    if command == "explore":
        return "Explore one deterministic fixture-planned action."
    if command == "run":
        return "Run a reviewed scenario against fixture proof."
    if command == "export":
        return "Export generated scenario and locator drafts from a trace."
    if command == "prove-locators":
        return "Generate fixture locator uniqueness proof for scenario targets."
    if command == "safety-review":
        return "Validate and write a hash-bound safety-reviewer report artifact."
    if command == "diagnose":
        return "Validate and write a failure-diagnoser report artifact."
    if command == "review":
        return "Promote generated scenario and locator artifacts after structured review gates."
    if command == "release-gate":
        return "Evaluate reviewed fixture or live proof before release."
    return f"{command} is reserved for a later implementation task."


def _handler_for_command(command: str):
    if command == "config":
        return handle_config
    if command == "validate":
        return handle_validate
    if command == "observe":
        return handle_observe
    if command == "act":
        return handle_act
    if command == "bootstrap-locators":
        return handle_bootstrap_locators
    if command == "author":
        return handle_author
    if command == "explore":
        return handle_explore
    if command == "run":
        return handle_run
    if command == "export":
        return handle_export
    if command == "prove-locators":
        return handle_prove_locators
    if command == "safety-review":
        return handle_safety_review
    if command == "diagnose":
        return handle_diagnose
    if command == "review":
        return handle_review
    if command == "release-gate":
        return handle_release_gate
    return handle_not_implemented


def add_options_for_command(parser: argparse.ArgumentParser, command: str) -> None:
    if command == "config":
        add_config_options(parser)
    elif command == "validate":
        add_validate_options(parser)
    elif command == "observe":
        add_observe_options(parser)
    elif command == "act":
        add_act_options(parser)
    elif command == "bootstrap-locators":
        add_bootstrap_locators_options(parser)
    elif command == "author":
        add_author_options(parser)
    elif command == "explore":
        add_explore_options(parser)
    elif command == "run":
        add_run_options(parser)
    elif command == "export":
        add_export_options(parser)
    elif command == "prove-locators":
        add_prove_locators_options(parser)
    elif command == "safety-review":
        add_safety_review_options(parser)
    elif command == "diagnose":
        add_diagnose_options(parser)
    elif command == "review":
        add_review_options(parser)
    elif command == "release-gate":
        add_release_gate_options(parser)
    else:
        add_unimplemented_options(parser)


def add_json_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", action="store_true", dest="as_json")


def add_config_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--runtime-config", default="config/runtime.yaml")
    parser.add_argument("--init", action="store_true", dest="initialize")
    add_json_option(parser)


def add_validate_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--runtime-config")
    add_json_option(parser)


def add_observe_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--output-dir")
    parser.add_argument("--fixture")
    add_live_bridge_options(parser)
    add_json_option(parser)


def add_act_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--locators")
    parser.add_argument("--target")
    parser.add_argument("--action")
    parser.add_argument("--value")
    parser.add_argument("--secret-ref")
    parser.add_argument("--key")
    parser.add_argument("--modifier", action="append", dest="modifiers", default=[])
    parser.add_argument("--runtime-config")
    parser.add_argument("--delta-x", type=float, default=0)
    parser.add_argument("--delta-y", type=float, default=0)
    parser.add_argument("--postcondition")
    parser.add_argument("--output-dir")
    parser.add_argument("--fixture")
    add_live_bridge_options(parser)
    add_json_option(parser)


def add_bootstrap_locators_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--fixture")
    parser.add_argument("--output-dir")
    add_json_option(parser)


def add_author_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--goal")
    parser.add_argument("--locators")
    parser.add_argument("--bootstrap-locators", action="store_true")
    parser.add_argument("--runtime-config")
    parser.add_argument("--fixture")
    parser.add_argument("--output-dir")
    parser.add_argument("--generated-output-dir")
    parser.add_argument("--subagent-script")
    parser.add_argument("--max-iterations", type=int, default=8)
    add_json_option(parser)


def add_explore_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--goal")
    parser.add_argument("--locators")
    parser.add_argument("--output-dir")
    parser.add_argument("--fixture")
    add_json_option(parser)


def add_run_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--runtime-config")
    parser.add_argument("--output-dir")
    parser.add_argument("--fixture")
    add_live_bridge_options(parser)
    parser.add_argument("--proof-mode", choices=("fixture", "live"), default="fixture")
    parser.add_argument("--allow-generated-fixture", action="store_true")
    add_json_option(parser)


def add_export_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--trace")
    parser.add_argument("--output-dir")
    add_json_option(parser)


def add_prove_locators_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--fixture")
    parser.add_argument("--output-dir")
    add_json_option(parser)


def add_safety_review_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--trace")
    parser.add_argument("--subagent-report")
    parser.add_argument("--output-dir")
    add_json_option(parser)


def add_diagnose_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--failure-context")
    parser.add_argument("--subagent-report")
    parser.add_argument("--output-dir")
    add_json_option(parser)


def add_review_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--safety-report")
    parser.add_argument("--trace")
    parser.add_argument("--uniqueness-proof")
    parser.add_argument("--reviewed-at")
    add_json_option(parser)


def add_release_gate_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--runtime-config")
    parser.add_argument("--fixture")
    parser.add_argument("--output-dir")
    parser.add_argument("--latest-run-dir")
    parser.add_argument("--live-success-record")
    parser.add_argument("--require-live", action="store_true")
    add_json_option(parser)


def add_unimplemented_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--runtime-config")
    parser.add_argument("--output-dir")
    parser.add_argument("--fixture")
    parser.add_argument("--bridge-url")
    parser.add_argument("--token-env")
    parser.add_argument("--bridge-session-id")
    parser.add_argument("--window-binding")
    add_json_option(parser)


def add_live_bridge_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--bridge-url")
    parser.add_argument("--token-env")
    parser.add_argument("--bridge-session-id")
    parser.add_argument("--window-binding")


def handle_not_implemented(args: argparse.Namespace) -> int:
    message = f"Command '{args.command}' is not implemented in Task 1."
    if args.as_json:
        print(json.dumps({"ok": False, "command": args.command, "error": message}))
    else:
        print(message, file=sys.stderr)
    return 2


def handle_config(args: argparse.Namespace) -> int:
    from rvr_v3.runtime_config_preflight import (
        ConfigPreflightError,
        inspect_runtime_config,
        materialize_runtime_config,
    )

    if not args.automation_root:
        return _print_command_error(args, "Missing required option(s): --automation-root", status=2)
    if args.initialize and args.runtime_config != "config/runtime.yaml":
        return _print_command_error(
            args,
            "--runtime-config cannot be combined with --init",
            status=2,
        )
    try:
        result = (
            materialize_runtime_config(args.automation_root)
            if args.initialize
            else inspect_runtime_config(args.automation_root, args.runtime_config)
        )
    except ConfigPreflightError as error:
        if args.as_json:
            print(json.dumps({"ok": False, "command": "config", "error": str(error), **error.result.as_dict()}))
        else:
            print(f"config failed: {error}", file=sys.stderr)
        return error.status
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    status = 0 if args.initialize or result.ready else 1
    if args.as_json:
        print(json.dumps({"ok": status == 0, "command": "config", **result.as_dict()}))
    else:
        print("config initialized" if args.initialize else ("config ready" if result.ready else "config incomplete"))
        if not result.ready:
            for group, names in result.missing.items():
                if names:
                    print(f"{group}: {', '.join(names)}", file=sys.stderr)
    return status


def handle_validate(args: argparse.Namespace) -> int:
    from rvr_v3.loader import LoadError, load_locators, load_runtime_config, load_scenario
    from rvr_v3.validation import ValidationError, validate_documents

    missing = [
        name
        for name in ("automation_root", "scenario", "locators", "runtime_config")
        if not getattr(args, name)
    ]
    if missing:
        return _print_validation_result(
            args,
            ok=False,
            error=f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        automation_root = Path(args.automation_root)
        scenario = load_scenario(automation_root, args.scenario)
        locators = load_locators(automation_root, args.locators)
        runtime_config = load_runtime_config(automation_root, args.runtime_config)
        validate_documents(scenario, locators, runtime_config)
    except (LoadError, ValidationError) as error:
        return _print_validation_result(args, ok=False, error=str(error), status=1)

    return _print_validation_result(args, ok=True, error=None, status=0)


def _print_validation_result(
    args: argparse.Namespace,
    *,
    ok: bool,
    error: str | None,
    status: int,
) -> int:
    if args.as_json:
        payload = {"ok": ok, "command": "validate"}
        if error:
            payload["error"] = error
        print(json.dumps(payload))
        return status

    if ok:
        print("Validation passed")
    else:
        print(f"Validation failed: {error}", file=sys.stderr)
    return status


def handle_observe(args: argparse.Namespace) -> int:
    from rvr_v3.runner import observe, print_runner_error

    missing = [
        name
        for name in ("automation_root", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )
    backend_error = _backend_option_error(args)
    if backend_error is not None:
        return _print_command_error(args, backend_error, status=2)

    try:
        result = observe(
            automation_root=args.automation_root,
            fixture=args.fixture,
            bridge_url=args.bridge_url,
            token_env=args.token_env,
            bridge_session_id=args.bridge_session_id,
            window_binding=args.window_binding,
            output_dir=args.output_dir,
        )
    except Exception as error:
        return print_runner_error(error, as_json=args.as_json, command="observe")

    return _print_command_success(args, "observe", result)


def handle_act(args: argparse.Namespace) -> int:
    from rvr_v3.runner import act, print_runner_error

    required = ["automation_root", "locators", "action", "output_dir"]
    if args.action != "keyChord":
        required.append("target")
    missing = [name for name in required if not getattr(args, name)]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )
    backend_error = _backend_option_error(args)
    if backend_error is not None:
        return _print_command_error(args, backend_error, status=2)

    try:
        result = act(
            automation_root=args.automation_root,
            locators=args.locators,
            target=args.target,
            action=args.action,
            fixture=args.fixture,
            bridge_url=args.bridge_url,
            token_env=args.token_env,
            bridge_session_id=args.bridge_session_id,
            window_binding=args.window_binding,
            output_dir=args.output_dir,
            postcondition=args.postcondition,
            delta_x=args.delta_x,
            delta_y=args.delta_y,
            value=args.value,
            secret_ref=args.secret_ref,
            key=args.key,
            modifiers=args.modifiers,
            runtime_config=args.runtime_config,
        )
    except Exception as error:
        return print_runner_error(error, as_json=args.as_json, command="act")

    return _print_command_success(args, "act", result)


def handle_bootstrap_locators(args: argparse.Namespace) -> int:
    from rvr_v3.locator_bootstrap import LocatorBootstrapError, bootstrap_locators
    from rvr_v3.loader import LoadError

    missing = [
        name
        for name in ("automation_root", "fixture", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        result = bootstrap_locators(
            automation_root=args.automation_root,
            fixture=args.fixture,
            output_dir=args.output_dir,
        )
    except LocatorBootstrapError as error:
        return _print_command_error(args, str(error), status=error.status)
    except LoadError as error:
        return _print_command_error(args, str(error), status=1)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "bootstrap-locators", result)


def handle_author(args: argparse.Namespace) -> int:
    from rvr_v3.loader import LoadError
    from rvr_v3.subagent_workflow import JsonlSubAgentIO, WorkflowError, author

    missing = [
        name
        for name in (
            "automation_root",
            "goal",
            "runtime_config",
            "fixture",
            "output_dir",
            "subagent_script",
        )
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )
    if bool(args.locators) == bool(args.bootstrap_locators):
        return _print_command_error(
            args,
            "Specify exactly one of --locators or --bootstrap-locators",
            status=2,
        )

    try:
        script = _resolve_cli_path(args.automation_root, args.subagent_script)
        result = author(
            automation_root=args.automation_root,
            goal=args.goal,
            locators=args.locators,
            bootstrap_locators=args.bootstrap_locators,
            runtime_config=args.runtime_config,
            fixture=args.fixture,
            output_dir=args.output_dir,
            generated_output_dir=args.generated_output_dir,
            subagent_io=JsonlSubAgentIO(script),
            max_iterations=args.max_iterations,
        )
    except LoadError as error:
        return _print_command_error(args, str(error), status=2)
    except WorkflowError as error:
        return _print_command_error(args, str(error), status=error.status)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "author", result)


def handle_explore(args: argparse.Namespace) -> int:
    from rvr_v3.runner import explore, print_runner_error

    missing = [
        name
        for name in ("automation_root", "goal", "locators", "fixture", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        result = explore(
            automation_root=args.automation_root,
            goal=args.goal,
            locators=args.locators,
            fixture=args.fixture,
            output_dir=args.output_dir,
        )
    except Exception as error:
        return print_runner_error(error, as_json=args.as_json, command="explore")

    return _print_command_success(args, "explore", result)


def handle_run(args: argparse.Namespace) -> int:
    from rvr_v3.runner import print_runner_error, run

    missing = [
        name
        for name in ("automation_root", "scenario", "locators", "runtime_config", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )
    backend_error = _run_backend_option_error(args)
    if backend_error is not None:
        return _print_command_error(args, backend_error, status=2)

    try:
        result = run(
            automation_root=args.automation_root,
            scenario=args.scenario,
            locators=args.locators,
            runtime_config=args.runtime_config,
            fixture=args.fixture,
            bridge_url=args.bridge_url,
            token_env=args.token_env,
            bridge_session_id=args.bridge_session_id,
            window_binding=args.window_binding,
            output_dir=args.output_dir,
            proof_mode=args.proof_mode,
            allow_generated_fixture=args.allow_generated_fixture,
        )
    except Exception as error:
        return print_runner_error(error, as_json=args.as_json, command="run")

    return _print_command_success(args, "run", result)


def handle_export(args: argparse.Namespace) -> int:
    from rvr_v3.export import ExportError, export_drafts
    from rvr_v3.runner import print_runner_error

    missing = [
        name
        for name in ("automation_root", "trace", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        result = export_drafts(
            automation_root=args.automation_root,
            trace=args.trace,
            output_dir=args.output_dir,
        )
    except ExportError as error:
        return _print_command_error(args, str(error), status=error.status)
    except Exception as error:
        return print_runner_error(error, as_json=args.as_json, command="export")

    return _print_command_success(args, "export", result)


def handle_prove_locators(args: argparse.Namespace) -> int:
    from rvr_v3.loader import LoadError
    from rvr_v3.uniqueness import UniquenessProofError, prove_locators

    missing = [
        name
        for name in ("automation_root", "scenario", "locators", "fixture", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        result = prove_locators(
            automation_root=args.automation_root,
            scenario=args.scenario,
            locators=args.locators,
            fixture=args.fixture,
            output_dir=args.output_dir,
        )
    except UniquenessProofError as error:
        return _print_command_error(args, str(error), status=error.status)
    except LoadError as error:
        return _print_command_error(args, str(error), status=1)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "prove-locators", result)


def handle_safety_review(args: argparse.Namespace) -> int:
    from rvr_v3.loader import LoadError
    from rvr_v3.safety_review import SafetyReviewError, write_safety_review_report
    from rvr_v3.subagent_contracts import ContractError

    missing = [
        name
        for name in ("automation_root", "scenario", "locators", "trace", "subagent_report", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        report_path = _resolve_cli_path(args.automation_root, args.subagent_report)
    except LoadError as error:
        return _print_command_error(args, str(error), status=2)

    try:
        report = _load_json_mapping(report_path, args.subagent_report)
        result = write_safety_review_report(
            automation_root=args.automation_root,
            scenario=args.scenario,
            locators=args.locators,
            trace=args.trace,
            subagent_report=report,
            output_dir=args.output_dir,
        )
    except (ContractError, SafetyReviewError) as error:
        return _print_command_error(args, str(error), status=getattr(error, "status", 2))
    except LoadError as error:
        return _print_command_error(args, str(error), status=1)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "safety-review", result)


def handle_diagnose(args: argparse.Namespace) -> int:
    from rvr_v3.diagnostics import DiagnosisError, write_diagnosis
    from rvr_v3.loader import LoadError
    from rvr_v3.subagent_contracts import ContractError

    missing = [
        name
        for name in ("automation_root", "failure_context", "subagent_report", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        context_path = _resolve_cli_path(args.automation_root, args.failure_context)
        report_path = _resolve_cli_path(args.automation_root, args.subagent_report)
        for original, resolved in ((args.failure_context, context_path), (args.subagent_report, report_path)):
            if not resolved.is_file():
                return _print_command_error(args, f"File not found: {Path(original).as_posix()}", status=1)
    except LoadError as error:
        return _print_command_error(args, str(error), status=2)

    try:
        failure_context = _load_json_mapping(context_path, args.failure_context)
        report = _load_json_mapping(report_path, args.subagent_report)
        result = write_diagnosis(
            automation_root=args.automation_root,
            failure_context=failure_context,
            subagent_report=report,
            output_dir=args.output_dir,
        )
    except (ContractError, DiagnosisError) as error:
        return _print_command_error(args, str(error), status=getattr(error, "status", 2))
    except LoadError as error:
        return _print_command_error(args, str(error), status=1)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "diagnose", result)


def handle_review(args: argparse.Namespace) -> int:
    from rvr_v3.loader import LoadError
    from rvr_v3.review import ReviewError, promote_review
    from rvr_v3.validation import ValidationError

    missing = [
        name
        for name in ("automation_root", "scenario", "locators", "safety_report", "trace", "uniqueness_proof")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        result = promote_review(
            automation_root=args.automation_root,
            scenario=args.scenario,
            locators=args.locators,
            safety_report=args.safety_report,
            trace=args.trace,
            uniqueness_proof=args.uniqueness_proof,
            reviewed_at=args.reviewed_at,
        )
    except ReviewError as error:
        return _print_command_error(args, str(error), status=error.status)
    except (LoadError, ValidationError) as error:
        return _print_command_error(args, str(error), status=1)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "review", result)


def handle_release_gate(args: argparse.Namespace) -> int:
    from rvr_v3.loader import LoadError
    from rvr_v3.release_gate import ReleaseGateError, release_gate
    from rvr_v3.runner import RunnerError
    from rvr_v3.validation import ValidationError

    missing = [
        name
        for name in ("automation_root", "scenario", "locators", "runtime_config", "fixture", "output_dir")
        if not getattr(args, name)
    ]
    if missing:
        return _print_command_error(
            args,
            f"Missing required option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}",
            status=2,
        )

    try:
        result = release_gate(
            automation_root=args.automation_root,
            scenario=args.scenario,
            locators=args.locators,
            runtime_config=args.runtime_config,
            fixture=args.fixture,
            output_dir=args.output_dir,
            require_live=args.require_live,
            live_success_record=args.live_success_record,
            latest_run_dir=args.latest_run_dir,
        )
    except (ReleaseGateError, RunnerError) as error:
        return _print_command_error(args, str(error), status=error.status)
    except (LoadError, ValidationError) as error:
        return _print_command_error(args, str(error), status=1)
    except Exception as error:
        return _print_command_error(args, str(error), status=1)

    return _print_command_success(args, "release-gate", result)


def _print_command_success(args: argparse.Namespace, command: str, result: dict[str, object]) -> int:
    if args.as_json:
        print(json.dumps({"ok": True, "command": command, **result}))
    else:
        print(f"{command} passed")
    return 0


def _print_command_error(args: argparse.Namespace, message: str, *, status: int) -> int:
    if args.as_json:
        print(json.dumps({"ok": False, "command": args.command, "error": message}))
    else:
        print(f"{args.command} failed: {message}", file=sys.stderr)
    return status


def _backend_option_error(args: argparse.Namespace) -> str | None:
    if getattr(args, "fixture", None) and getattr(args, "bridge_url", None):
        return "--fixture and --bridge-url are mutually exclusive"
    if not getattr(args, "fixture", None) and not getattr(args, "bridge_url", None):
        return "Specify exactly one of --fixture or --bridge-url"
    if getattr(args, "bridge_url", None):
        missing = [
            name
            for name in ("token_env", "bridge_session_id", "window_binding")
            if getattr(args, name, None) is None
        ]
        if missing:
            return f"Missing required live option(s): {', '.join('--' + name.replace('_', '-') for name in missing)}"
    return None


def _run_backend_option_error(args: argparse.Namespace) -> str | None:
    if getattr(args, "fixture", None) and getattr(args, "bridge_url", None):
        return "--fixture and --bridge-url are mutually exclusive"
    return None


def _resolve_cli_path(automation_root: str | Path, path: str | Path) -> Path:
    from rvr_v3.loader import LoadError

    root = Path(automation_root).resolve()
    requested = Path(path)
    target = requested.resolve() if requested.is_absolute() else (root / requested).resolve()
    if not target.is_relative_to(root):
        raise LoadError(f"Path escapes automation root: {requested.as_posix()}")
    return target


def _load_json_mapping(path: Path, display_path: str | Path) -> dict[str, object]:
    from rvr_v3.loader import load_mapping_file

    return load_mapping_file(path, display_path)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "handler"):
        parser.print_help(sys.stderr)
        return 2
    return args.handler(args)
