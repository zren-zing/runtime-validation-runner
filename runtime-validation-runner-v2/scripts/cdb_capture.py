from __future__ import annotations

import argparse
import csv
from datetime import datetime
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Sequence

if __package__:
    from .scenario_loader import load_scenario
else:
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from scenario_loader import load_scenario


DEFAULT_WARNING_PATTERNS = [
    "QQmlExpression",
    "non-NOTIFYable",
    "The current style does not support customization",
    "ReferenceError",
    "TypeError",
    "Cannot assign",
    "Unable to assign",
    "Non-existent attached object",
    "Context2D: The font families specified are invalid",
]

DEFAULT_CDB_PATHS = [
    Path("C:/Program Files (x86)/Windows Kits/10/Debuggers/x64/cdb.exe"),
    Path("C:/Program Files/Windows Kits/10/Debuggers/x64/cdb.exe"),
]


def build_cdb_attach_command(cdb_path: Path, pid: int) -> list[str]:
    """Build a cdb command that attaches to an already running process."""

    if pid <= 0:
        raise ValueError("pid must be positive")
    return [str(cdb_path), "-o", "-p", str(pid), "-c", "g"]


def build_cdb_launch_command(cdb_path: Path, exe_path: Path, app_args: Sequence[str]) -> list[str]:
    """Build a cdb command that launches the target process under cdb."""

    command = [str(cdb_path), "-o", "-g", "-G", str(exe_path)]
    command.extend(str(item) for item in app_args)
    return command


def build_runner_command(
    *,
    python_executable: Path,
    run_script: Path,
    scenario_path: Path,
    config_path: Path | None,
) -> list[str]:
    """Build the existing runtime validation runner command."""

    command = [
        str(python_executable),
        str(run_script),
        "--scenario",
        str(scenario_path),
    ]
    if config_path is not None:
        command.extend(["--config", str(config_path)])
    return command


def collect_warning_matches(log_paths: Sequence[Path], patterns: Sequence[str]) -> list[str]:
    """Collect cdb output lines that match configured warning patterns."""

    compiled_patterns = [re.compile(pattern, flags=re.IGNORECASE) for pattern in patterns]
    matches: list[str] = []

    # cdb stdout and stderr can be large; stream line-by-line instead of loading whole files.
    for log_path in log_paths:
        if not log_path.is_file():
            continue
        with log_path.open("r", encoding="utf-8", errors="ignore") as handle:
            for raw_line in handle:
                line = raw_line.rstrip()
                if any(pattern.search(line) for pattern in compiled_patterns):
                    matches.append(line)
    return matches


def find_pid_by_process_name(process_name: str) -> int:
    """Resolve a Windows process id by image name using built-in tasklist."""

    image_name = process_name if process_name.lower().endswith(".exe") else f"{process_name}.exe"
    result = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {image_name}", "/FO", "CSV", "/NH"],
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    rows = list(csv.reader(result.stdout.splitlines()))
    for row in rows:
        if len(row) >= 2 and row[0].lower() == image_name.lower():
            return int(row[1])
    raise RuntimeError(f"process not found: {image_name}")


def resolve_cdb_path(raw_path: str | None) -> Path:
    """Resolve cdb.exe from an explicit path or common Windows SDK locations."""

    if raw_path:
        candidate = Path(raw_path).expanduser().resolve()
        if candidate.is_file():
            return candidate
        raise FileNotFoundError(f"cdb not found: {candidate}")

    for candidate in DEFAULT_CDB_PATHS:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError("cdb.exe not found; pass --cdb-path explicitly")


def resolve_project_root(scenario_path: Path) -> Path:
    """Find the project root used for default cdb evidence output."""

    for ancestor in [scenario_path.parent, *scenario_path.parents]:
        if (ancestor / ".git").exists() or (ancestor / "build").exists():
            return ancestor
    return Path.cwd()


def build_default_output_dir(*, project_root: Path, scenario_id: str) -> Path:
    """Build a timestamped output directory for cdb capture artifacts."""

    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe_id = re.sub(r"[^A-Za-z0-9._-]+", "-", scenario_id).strip("-") or "scenario"
    return project_root / "build" / "runtime-validation-cdb" / f"{timestamp}-{safe_id}"


def load_scenario_id(scenario_path: Path) -> str:
    """Read the scenario id, falling back to the file stem before loader errors escape."""

    try:
        return load_scenario(scenario_path).scenario_id
    except Exception:
        return scenario_path.stem.strip() or "scenario"


def _write_json(path: Path, payload: dict[str, object]) -> None:
    """Write a UTF-8 JSON document with stable formatting."""

    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _stop_process(process: subprocess.Popen[object], timeout_s: float = 5.0) -> None:
    """Stop a helper process without assuming it has already exited."""

    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=timeout_s)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for optional cdb-backed validation."""

    parser = argparse.ArgumentParser(description="Run a runtime validation scenario while capturing cdb output.")
    parser.add_argument("--scenario", required=True, help="Scenario YAML path.")
    parser.add_argument("--config", help="Runtime validation config YAML or JSON path.")
    parser.add_argument("--mode", choices=["attach", "launch"], default="attach")
    parser.add_argument("--pid", type=int, help="Process id for attach mode.")
    parser.add_argument("--process-name", help="Process image name for attach mode.")
    parser.add_argument("--exe", help="Executable path for launch mode.")
    parser.add_argument("--app-arg", action="append", default=[], help="Argument passed to the launched app.")
    parser.add_argument("--cdb-path", help="Explicit cdb.exe path.")
    parser.add_argument("--output-dir", help="Directory for cdb and runner artifacts.")
    parser.add_argument("--run-script", help="Override the runtime validation run.py path.")
    parser.add_argument("--python", default=sys.executable, help="Python executable used to run run.py.")
    parser.add_argument(
        "--warning-pattern",
        action="append",
        default=[],
        help="Additional warning regex scanned from cdb output.",
    )
    parser.add_argument(
        "--allow-warnings",
        action="store_true",
        help="Return success when the scenario passes even if warning patterns match.",
    )
    return parser


def main() -> int:
    """Run cdb capture around the existing runtime validation runner."""

    args = build_parser().parse_args()
    scenario_path = Path(args.scenario).expanduser().resolve()
    config_path = None if not args.config else Path(args.config).expanduser().resolve()
    run_script = (
        Path(args.run_script).expanduser().resolve()
        if args.run_script
        else Path(__file__).resolve().parent / "run.py"
    )
    python_executable = Path(args.python).expanduser().resolve()
    scenario_id = load_scenario_id(scenario_path)
    project_root = resolve_project_root(scenario_path)
    output_dir = (
        Path(args.output_dir).expanduser().resolve()
        if args.output_dir
        else build_default_output_dir(project_root=project_root, scenario_id=scenario_id)
    )
    output_dir.mkdir(parents=True, exist_ok=True)

    cdb_path = resolve_cdb_path(args.cdb_path)
    cdb_stdout = output_dir / "cdb.log"
    cdb_stderr = output_dir / "cdb.err.log"
    runner_stdout = output_dir / "runner.stdout.log"
    runner_stderr = output_dir / "runner.stderr.log"
    summary_path = output_dir / "summary.json"

    if args.mode == "attach":
        if args.pid is None and not args.process_name:
            raise ValueError("--pid or --process-name is required in attach mode")
        target_pid = args.pid if args.pid is not None else find_pid_by_process_name(args.process_name)
        cdb_command = build_cdb_attach_command(cdb_path, target_pid)
    else:
        if not args.exe:
            raise ValueError("--exe is required in launch mode")
        exe_path = Path(args.exe).expanduser().resolve()
        cdb_command = build_cdb_launch_command(cdb_path, exe_path, args.app_arg)

    runner_command = build_runner_command(
        python_executable=python_executable,
        run_script=run_script,
        scenario_path=scenario_path,
        config_path=config_path,
    )

    runner_return_code = 1
    runner_summary: dict[str, object] | None = None
    cdb_process: subprocess.Popen[object] | None = None
    try:
        with cdb_stdout.open("w", encoding="utf-8", errors="ignore") as out_handle, cdb_stderr.open(
            "w", encoding="utf-8", errors="ignore"
        ) as err_handle:
            cdb_process = subprocess.Popen(cdb_command, stdout=out_handle, stderr=err_handle)

            # Give cdb a short window to attach or launch before UIA starts looking for controls.
            time.sleep(3.0)
            runner_result = subprocess.run(
                runner_command,
                check=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
            )
            runner_return_code = runner_result.returncode
            runner_stdout.write_text(runner_result.stdout, encoding="utf-8")
            runner_stderr.write_text(runner_result.stderr, encoding="utf-8")
            try:
                runner_summary = json.loads(runner_result.stdout.splitlines()[-1])
            except Exception:
                runner_summary = None
    finally:
        if cdb_process is not None:
            _stop_process(cdb_process)

    warning_patterns = [*DEFAULT_WARNING_PATTERNS, *args.warning_pattern]
    warning_matches = collect_warning_matches([cdb_stdout, cdb_stderr], warning_patterns)
    summary: dict[str, object] = {
        "scenario_id": scenario_id,
        "status": "passed"
        if runner_return_code == 0 and (args.allow_warnings or not warning_matches)
        else "failed",
        "runner_return_code": runner_return_code,
        "runner_summary": runner_summary,
        "warning_count": len(warning_matches),
        "warnings": warning_matches,
        "cdb_log": str(cdb_stdout),
        "cdb_error_log": str(cdb_stderr),
        "runner_stdout": str(runner_stdout),
        "runner_stderr": str(runner_stderr),
    }
    _write_json(summary_path, summary)
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if summary["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
