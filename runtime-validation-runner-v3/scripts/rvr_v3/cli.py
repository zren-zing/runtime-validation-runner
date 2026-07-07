from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path


COMMANDS = (
    "validate",
    "observe",
    "act",
    "explore",
    "run",
    "export",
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
            help=f"{command} is reserved for a later implementation task.",
        )
        add_common_options(command_parser)
        command_parser.set_defaults(
            handler=handle_validate if command == "validate" else handle_not_implemented
        )

    return parser


def add_common_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--automation-root")
    parser.add_argument("--scenario")
    parser.add_argument("--locators")
    parser.add_argument("--runtime-config")
    parser.add_argument("--output-dir")
    parser.add_argument("--fixture")
    parser.add_argument("--bridge-url")
    parser.add_argument("--token-env")
    parser.add_argument("--json", action="store_true", dest="as_json")


def handle_not_implemented(args: argparse.Namespace) -> int:
    message = f"Command '{args.command}' is not implemented in Task 1."
    if args.as_json:
        print(json.dumps({"ok": False, "command": args.command, "error": message}))
    else:
        print(message, file=sys.stderr)
    return 2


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


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "handler"):
        parser.print_help(sys.stderr)
        return 2
    return args.handler(args)
