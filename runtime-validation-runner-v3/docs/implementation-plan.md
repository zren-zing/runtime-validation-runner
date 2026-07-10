# Runtime Validation Runner V3 Implementation Plan

Status: Needs revision before execution

> Do not execute this plan yet. Adversarial SubAgent review found blocking
> issues in review promotion, validation coverage, action gating, evidence
> handling, bridge security, `explore`/`run` coverage, CLI normalization, and
> packaging. See
> [Implementation Plan Adversarial Review](./implementation-plan-adversarial-review.md).

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the standalone v3 Qt/QML Bridge runner with fixture-first
validation, reviewed YAML artifacts, skill-led exploration, and required live
Qt validation.

**Architecture:** V3 is a standalone Python runner plus documentation,
templates, and future skill/SubAgent entry points. The runner talks to a
test-build C++/Qt Bridge over local WebSocket + JSON-RPC 2.0. Fixture mode is
implemented first so schema, runner, trace, review, and evidence behavior can
be tested before connecting to a real Qt application.

**Tech Stack:** Python 3, PyYAML, pytest, WebSocket JSON-RPC client, C++/Qt
bridge module design, YAML scenario/locator/runtime config artifacts.

---

## File Structure

Create these v3 files:

```text
runtime-validation-runner-v3/
  requirements.txt
  scripts/
    rvr_v3.py
    rvr_v3/
      __init__.py
      cli.py
      models.py
      loader.py
      validation.py
      bridge_client.py
      fixture_bridge.py
      runner.py
      trace.py
      evidence.py
      export.py
      review.py
      jsonrpc.py
  tests/
    test_models.py
    test_validation.py
    test_fixture_bridge.py
    test_runner_cli.py
    test_trace_export_review.py
  bridge/
    README.md
    TestBridge.h
    TestBridge.cpp
```

Responsibilities:

- `models.py`: dataclasses and constants for scenario, locator, runtime config,
  trace, review, and result objects.
- `loader.py`: YAML/JSON loading and path resolution under `--automation-root`.
- `validation.py`: schema-like validation, policy checks, review-state checks,
  secret checks, cleanup/final-state checks.
- `jsonrpc.py`: JSON-RPC 2.0 request/response/error helpers and v3 error codes.
- `bridge_client.py`: live WebSocket JSON-RPC client interface.
- `fixture_bridge.py`: deterministic bridge implementation backed by fixture
  JSON.
- `runner.py`: observe, act, run, and low-level command orchestration.
- `trace.py`: action trace writing and reading.
- `evidence.py`: redacted summary and restricted artifact path handling.
- `export.py`: trace-to-YAML draft generation.
- `review.py`: deterministic promotion gates and review metadata writing.
- `cli.py`: command implementation for `validate`, `observe`, `act`,
  `explore`, `run`, `export`, and `review`.
- `scripts/rvr_v3.py`: stable CLI entry point.
- `bridge/`: C++/Qt bridge skeleton and integration notes, not a full Qt app.

## Task 1: Python Package Skeleton And Dependencies

**Files:**
- Create: `runtime-validation-runner-v3/requirements.txt`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/__init__.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`
- Test: `runtime-validation-runner-v3/tests/test_runner_cli.py`

- [ ] **Step 1: Write the failing CLI smoke test**

```python
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rvr_v3.py"


def test_cli_help_lists_core_commands():
    completed = subprocess.run(
        [sys.executable, str(CLI), "--help"],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0
    for command in ["validate", "observe", "act", "explore", "run", "export", "review"]:
        assert command in completed.stdout
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
python -m pytest runtime-validation-runner-v3\tests\test_runner_cli.py -q
```

Expected: FAIL because `scripts/rvr_v3.py` does not exist.

- [ ] **Step 3: Add minimal dependencies**

Create `runtime-validation-runner-v3/requirements.txt`:

```text
pyyaml>=6.0
pytest>=8.0
websockets>=12.0
```

- [ ] **Step 4: Add CLI entry point**

Create `runtime-validation-runner-v3/scripts/rvr_v3.py`:

```python
from __future__ import annotations

from rvr_v3.cli import main


if __name__ == "__main__":
    raise SystemExit(main())
```

Create `runtime-validation-runner-v3/scripts/rvr_v3/__init__.py`:

```python
__all__ = ["__version__"]

__version__ = "0.1.0"
```

Create `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`:

```python
from __future__ import annotations

import argparse


COMMANDS = ("validate", "observe", "act", "explore", "run", "export", "review")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rvr-v3")
    subparsers = parser.add_subparsers(dest="command")
    for command in COMMANDS:
        subparsers.add_parser(command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    print(f"{args.command}: not implemented")
    return 2
```

- [ ] **Step 5: Run test to verify it passes**

Run:

```powershell
python -m pytest runtime-validation-runner-v3\tests\test_runner_cli.py -q
```

Expected: PASS.

## Task 2: Models And Loaders

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/models.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/loader.py`
- Test: `runtime-validation-runner-v3/tests/test_models.py`

- [ ] **Step 1: Write failing loader/model tests**

```python
from pathlib import Path

from rvr_v3.loader import load_locator_set, load_runtime_config, load_scenario


ROOT = Path(__file__).resolve().parents[1]


def test_loads_template_scenario():
    scenario = load_scenario(ROOT / "templates" / "scenario.yaml")

    assert scenario.api_version == "runtime-validation-runner-v3/v1"
    assert scenario.kind == "Scenario"
    assert scenario.metadata["id"] == "EXAMPLE-SCENARIO-001"
    assert scenario.defaults["via"] == "bridge"


def test_loads_template_locators():
    locators = load_locator_set(ROOT / "templates" / "locators.yaml")

    assert "page.login" in locators.locators
    assert locators.locators["login.username"]["bridge"]["page"] == "page.login"


def test_loads_runtime_config():
    config = load_runtime_config(ROOT / "templates" / "runtime.example.yaml")

    assert config.bridge["url"].startswith("ws://127.0.0.1:")
    assert config.bridge["tokenEnv"] == "RVR_V3_BRIDGE_TOKEN"
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_models.py -q
```

Expected: FAIL because `rvr_v3.loader` does not exist.

- [ ] **Step 3: Implement model dataclasses**

Create `runtime-validation-runner-v3/scripts/rvr_v3/models.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


API_VERSION = "runtime-validation-runner-v3/v1"


@dataclass(frozen=True)
class Scenario:
    path: Path
    api_version: str
    kind: str
    metadata: dict[str, Any]
    defaults: dict[str, Any]
    steps: list[dict[str, Any]]
    assertions: list[dict[str, Any]]
    raw: dict[str, Any]


@dataclass(frozen=True)
class LocatorSet:
    path: Path
    api_version: str
    kind: str
    metadata: dict[str, Any]
    locators: dict[str, dict[str, Any]]
    raw: dict[str, Any]


@dataclass(frozen=True)
class RuntimeConfig:
    path: Path
    api_version: str
    kind: str
    metadata: dict[str, Any]
    bridge: dict[str, Any]
    secrets: dict[str, Any]
    evidence: dict[str, Any]
    raw: dict[str, Any]
```

- [ ] **Step 4: Implement YAML loader**

Create `runtime-validation-runner-v3/scripts/rvr_v3/loader.py`:

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from rvr_v3.models import LocatorSet, RuntimeConfig, Scenario


class LoadError(ValueError):
    pass


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        raise LoadError(f"file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise LoadError(f"expected YAML mapping: {path}")
    return data


def load_scenario(path: str | Path) -> Scenario:
    resolved = Path(path)
    data = _load_yaml(resolved)
    return Scenario(
        path=resolved,
        api_version=str(data.get("apiVersion", "")),
        kind=str(data.get("kind", "")),
        metadata=dict(data.get("metadata") or {}),
        defaults=dict(data.get("defaults") or {}),
        steps=list(data.get("steps") or []),
        assertions=list(data.get("assertions") or []),
        raw=data,
    )


def load_locator_set(path: str | Path) -> LocatorSet:
    resolved = Path(path)
    data = _load_yaml(resolved)
    return LocatorSet(
        path=resolved,
        api_version=str(data.get("apiVersion", "")),
        kind=str(data.get("kind", "")),
        metadata=dict(data.get("metadata") or {}),
        locators=dict(data.get("locators") or {}),
        raw=data,
    )


def load_runtime_config(path: str | Path) -> RuntimeConfig:
    resolved = Path(path)
    data = _load_yaml(resolved)
    return RuntimeConfig(
        path=resolved,
        api_version=str(data.get("apiVersion", "")),
        kind=str(data.get("kind", "")),
        metadata=dict(data.get("metadata") or {}),
        bridge=dict(data.get("bridge") or {}),
        secrets=dict(data.get("secrets") or {}),
        evidence=dict(data.get("evidence") or {}),
        raw=data,
    )
```

- [ ] **Step 5: Run tests**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_models.py -q
```

Expected: PASS.

## Task 3: Validation Policy

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/validation.py`
- Modify: `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`
- Test: `runtime-validation-runner-v3/tests/test_validation.py`

- [ ] **Step 1: Write failing validation tests**

```python
from pathlib import Path

import yaml

from rvr_v3.loader import load_locator_set, load_scenario
from rvr_v3.validation import validate_locator_set, validate_scenario


def write_yaml(path: Path, data: dict):
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")


def test_rejects_inline_secret(tmp_path):
    scenario_path = tmp_path / "scenario.yaml"
    write_yaml(
        scenario_path,
        {
            "apiVersion": "runtime-validation-runner-v3/v1",
            "kind": "Scenario",
            "metadata": {"id": "LOGIN", "app": "app", "owner": "team"},
            "steps": [{"action": "type", "target": "login.password", "value": "secret123"}],
        },
    )

    errors = validate_scenario(load_scenario(scenario_path))

    assert any("inline secret" in error for error in errors)


def test_rejects_locator_without_page_scope(tmp_path):
    locator_path = tmp_path / "locators.yaml"
    write_yaml(
        locator_path,
        {
            "apiVersion": "runtime-validation-runner-v3/v1",
            "kind": "LocatorSet",
            "metadata": {"app": "app", "owner": "team"},
            "locators": {
                "login.submit": {
                    "bridge": {
                        "testId": "login.submit",
                        "role": "button",
                    }
                }
            },
        },
    )

    errors = validate_locator_set(load_locator_set(locator_path))

    assert any("page scope" in error for error in errors)
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_validation.py -q
```

Expected: FAIL because `rvr_v3.validation` does not exist.

- [ ] **Step 3: Implement validation**

Create `runtime-validation-runner-v3/scripts/rvr_v3/validation.py`:

```python
from __future__ import annotations

from typing import Any

from rvr_v3.models import API_VERSION, LocatorSet, Scenario


SECRET_TARGET_TOKENS = ("password", "token", "secret", "key")
FORBIDDEN_ACTIONS = {"delete", "delete_if_exists", "drop", "purge", "reset"}


def _has_secret_target(step: dict[str, Any]) -> bool:
    target = str(step.get("target", "")).lower()
    return any(token in target for token in SECRET_TARGET_TOKENS)


def _is_secret_ref(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("secretRef"), str)


def validate_scenario(scenario: Scenario) -> list[str]:
    errors: list[str] = []
    if scenario.api_version != API_VERSION:
        errors.append(f"{scenario.path}: invalid apiVersion {scenario.api_version!r}")
    if scenario.kind != "Scenario":
        errors.append(f"{scenario.path}: kind must be Scenario")
    for index, step in enumerate(scenario.steps):
        action = str(step.get("action", ""))
        if action in FORBIDDEN_ACTIONS:
            errors.append(f"{scenario.path}: step {index} action {action!r} is not allowed in MVP")
        if _has_secret_target(step) and "value" in step and not _is_secret_ref(step["value"]):
            errors.append(f"{scenario.path}: step {index} contains inline secret; use secretRef")
    return errors


def validate_locator_set(locator_set: LocatorSet) -> list[str]:
    errors: list[str] = []
    if locator_set.api_version != API_VERSION:
        errors.append(f"{locator_set.path}: invalid apiVersion {locator_set.api_version!r}")
    if locator_set.kind != "LocatorSet":
        errors.append(f"{locator_set.path}: kind must be LocatorSet")
    for key, locator in locator_set.locators.items():
        bridge = locator.get("bridge") if isinstance(locator, dict) else None
        if not isinstance(bridge, dict):
            errors.append(f"{locator_set.path}: locator {key} missing bridge locator")
            continue
        if not bridge.get("page"):
            errors.append(f"{locator_set.path}: locator {key} missing bridge page scope")
        if not bridge.get("testId") and not bridge.get("objectName"):
            errors.append(f"{locator_set.path}: locator {key} missing testId or objectName")
    return errors
```

- [ ] **Step 4: Wire `validate` command**

Modify `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`:

```python
from __future__ import annotations

import argparse
from pathlib import Path

from rvr_v3.loader import load_locator_set, load_scenario
from rvr_v3.validation import validate_locator_set, validate_scenario


COMMANDS = ("validate", "observe", "act", "explore", "run", "export", "review")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rvr-v3")
    subparsers = parser.add_subparsers(dest="command")
    validate = subparsers.add_parser("validate")
    validate.add_argument("--scenario")
    validate.add_argument("--locators")
    for command in COMMANDS:
        if command != "validate":
            subparsers.add_parser(command)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "validate":
        errors: list[str] = []
        if args.scenario:
            errors.extend(validate_scenario(load_scenario(Path(args.scenario))))
        if args.locators:
            errors.extend(validate_locator_set(load_locator_set(Path(args.locators))))
        for error in errors:
            print(error)
        return 1 if errors else 0
    print(f"{args.command}: not implemented")
    return 2
```

- [ ] **Step 5: Run tests**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_validation.py runtime-validation-runner-v3\tests\test_runner_cli.py -q
```

Expected: PASS.

## Task 4: JSON-RPC And Fixture Bridge

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/jsonrpc.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/fixture_bridge.py`
- Test: `runtime-validation-runner-v3/tests/test_fixture_bridge.py`

- [ ] **Step 1: Write failing fixture bridge tests**

```python
from pathlib import Path

import pytest

from rvr_v3.fixture_bridge import FixtureBridge, TargetNotFound


ROOT = Path(__file__).resolve().parents[1]


def test_fixture_bridge_observes_state_and_tree():
    bridge = FixtureBridge.from_file(ROOT / "templates" / "bridge-fixture.json")

    assert bridge.state()["currentPage"] == "page.login"
    assert bridge.tree()["page"] == "page.login"


def test_fixture_bridge_finds_unique_target():
    bridge = FixtureBridge.from_file(ROOT / "templates" / "bridge-fixture.json")

    target = bridge.find({"testId": "login.username", "page": "page.login"})

    assert target["role"] == "input"


def test_fixture_bridge_rejects_missing_target():
    bridge = FixtureBridge.from_file(ROOT / "templates" / "bridge-fixture.json")

    with pytest.raises(TargetNotFound):
        bridge.find({"testId": "missing", "page": "page.login"})
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_fixture_bridge.py -q
```

Expected: FAIL because `rvr_v3.fixture_bridge` does not exist.

- [ ] **Step 3: Implement JSON-RPC helpers**

Create `runtime-validation-runner-v3/scripts/rvr_v3/jsonrpc.py`:

```python
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


TARGET_NOT_FOUND = -32010
TARGET_AMBIGUOUS = -32011
PRECONDITION_FAILED = -32020
ACTION_FAILED = -32030
WAIT_TIMEOUT = -32040
AUTH_FAILED = -32050
EVIDENCE_FAILED = -32060


@dataclass(frozen=True)
class JsonRpcError(Exception):
    code: int
    message: str
    data: dict[str, Any] | None = None


def request(request_id: str, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


def success(request_id: str, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def error(request_id: str, rpc_error: JsonRpcError) -> dict[str, Any]:
    payload: dict[str, Any] = {"code": rpc_error.code, "message": rpc_error.message}
    if rpc_error.data is not None:
        payload["data"] = rpc_error.data
    return {"jsonrpc": "2.0", "id": request_id, "error": payload}
```

- [ ] **Step 4: Implement fixture bridge**

Create `runtime-validation-runner-v3/scripts/rvr_v3/fixture_bridge.py`:

```python
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class TargetNotFound(LookupError):
    pass


class TargetAmbiguous(LookupError):
    pass


class FixtureBridge:
    def __init__(self, data: dict[str, Any]):
        self._data = data

    @classmethod
    def from_file(cls, path: str | Path) -> "FixtureBridge":
        return cls(json.loads(Path(path).read_text(encoding="utf-8")))

    def state(self) -> dict[str, Any]:
        return dict(self._data["state"])

    def tree(self) -> dict[str, Any]:
        return dict(self._data["tree"])

    def find(self, target: dict[str, Any]) -> dict[str, Any]:
        elements = list(self._data["tree"].get("elements", []))
        page = target.get("page")
        test_id = target.get("testId")
        object_name = target.get("objectName")
        role = target.get("role")

        matches = []
        for element in elements:
            if page and self._data["tree"].get("page") != page and element.get("page") != page:
                continue
            if test_id and element.get("testId") != test_id:
                continue
            if object_name and element.get("objectName") != object_name:
                continue
            if role and element.get("role") != role:
                continue
            matches.append(element)

        if not matches:
            raise TargetNotFound(str(target))
        if len(matches) > 1:
            raise TargetAmbiguous(str(target))
        return dict(matches[0])
```

- [ ] **Step 5: Run tests**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_fixture_bridge.py -q
```

Expected: PASS.

## Task 5: Runner Observe, Act, Trace, And Evidence

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/trace.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/evidence.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/runner.py`
- Modify: `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`
- Test: `runtime-validation-runner-v3/tests/test_runner_cli.py`

- [ ] **Step 1: Add failing observe/act CLI tests**

Append to `runtime-validation-runner-v3/tests/test_runner_cli.py`:

```python
def test_observe_fixture_outputs_current_page():
    fixture = ROOT / "templates" / "bridge-fixture.json"
    completed = subprocess.run(
        [sys.executable, str(CLI), "observe", "--fixture", str(fixture), "--json"],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0
    assert '"currentPage": "page.login"' in completed.stdout


def test_act_fixture_writes_trace(tmp_path):
    fixture = ROOT / "templates" / "bridge-fixture.json"
    trace_path = tmp_path / "trace.json"
    completed = subprocess.run(
        [
            sys.executable,
            str(CLI),
            "act",
            "--fixture",
            str(fixture),
            "--target",
            "login.username",
            "--action",
            "focus",
            "--trace",
            str(trace_path),
        ],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0
    assert trace_path.exists()
    assert "login.username" in trace_path.read_text(encoding="utf-8")
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_runner_cli.py -q
```

Expected: FAIL because `observe` and `act` do not accept these options.

- [ ] **Step 3: Implement trace writer**

Create `runtime-validation-runner-v3/scripts/rvr_v3/trace.py`:

```python
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_trace(path: str | Path, entries: list[dict[str, Any]]) -> None:
    payload = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "ActionTrace",
        "createdAt": utc_now(),
        "entries": entries,
    }
    Path(path).write_text(json.dumps(payload, indent=2), encoding="utf-8")
```

- [ ] **Step 4: Implement evidence helper**

Create `runtime-validation-runner-v3/scripts/rvr_v3/evidence.py`:

```python
from __future__ import annotations

from pathlib import Path


def ensure_output_dir(path: str | Path) -> Path:
    resolved = Path(path)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved
```

- [ ] **Step 5: Implement runner**

Create `runtime-validation-runner-v3/scripts/rvr_v3/runner.py`:

```python
from __future__ import annotations

from typing import Any

from rvr_v3.fixture_bridge import FixtureBridge


class Runner:
    def __init__(self, bridge: FixtureBridge):
        self.bridge = bridge

    def observe(self) -> dict[str, Any]:
        return {"state": self.bridge.state(), "tree": self.bridge.tree()}

    def act(self, action: str, target_key: str) -> dict[str, Any]:
        target = self.bridge.find({"testId": target_key, "page": self.bridge.state()["currentPage"]})
        if not target.get("visible", False):
            raise RuntimeError(f"target is not visible: {target_key}")
        if not target.get("enabled", False):
            raise RuntimeError(f"target is not enabled: {target_key}")
        return {
            "action": action,
            "target": target_key,
            "page": self.bridge.state()["currentPage"],
            "status": "passed",
        }
```

- [ ] **Step 6: Wire observe and act CLI**

Update `runtime-validation-runner-v3/scripts/rvr_v3/cli.py` by extending
parser and `main`:

```python
import json
...
from rvr_v3.fixture_bridge import FixtureBridge
from rvr_v3.runner import Runner
from rvr_v3.trace import write_trace
...
observe = subparsers.add_parser("observe")
observe.add_argument("--fixture", required=True)
observe.add_argument("--json", action="store_true")
act = subparsers.add_parser("act")
act.add_argument("--fixture", required=True)
act.add_argument("--target", required=True)
act.add_argument("--action", required=True)
act.add_argument("--trace", required=True)
...
if args.command == "observe":
    observed = Runner(FixtureBridge.from_file(args.fixture)).observe()
    print(json.dumps(observed["state"], indent=2) if args.json else observed["state"])
    return 0
if args.command == "act":
    entry = Runner(FixtureBridge.from_file(args.fixture)).act(args.action, args.target)
    write_trace(args.trace, [entry])
    print("action passed")
    return 0
```

- [ ] **Step 7: Run tests**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_runner_cli.py runtime-validation-runner-v3\tests\test_fixture_bridge.py -q
```

Expected: PASS.

## Task 6: Run, Export, And Review

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/export.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/review.py`
- Modify: `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`
- Test: `runtime-validation-runner-v3/tests/test_trace_export_review.py`

- [ ] **Step 1: Write failing export/review tests**

```python
import json
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "rvr_v3.py"


def test_export_creates_generated_scenario(tmp_path):
    trace = tmp_path / "trace.json"
    trace.write_text(
        json.dumps(
            {
                "apiVersion": "runtime-validation-runner-v3/v1",
                "kind": "ActionTrace",
                "entries": [{"action": "focus", "target": "login.username", "status": "passed"}],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "scenario.yaml"

    completed = subprocess.run(
        [sys.executable, str(CLI), "export", "--trace", str(trace), "--scenario-out", str(out)],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 0
    text = out.read_text(encoding="utf-8")
    assert "state: generated" in text
    assert "login.username" in text


def test_review_requires_safety_report(tmp_path):
    scenario = tmp_path / "scenario.yaml"
    scenario.write_text((ROOT / "templates" / "scenario.yaml").read_text(encoding="utf-8"), encoding="utf-8")

    completed = subprocess.run(
        [sys.executable, str(CLI), "review", "--scenario", str(scenario)],
        text=True,
        capture_output=True,
        check=False,
    )

    assert completed.returncode == 1
    assert "safety-reviewer report" in completed.stdout
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_trace_export_review.py -q
```

Expected: FAIL because `export` and `review` are not implemented.

- [ ] **Step 3: Implement export**

Create `runtime-validation-runner-v3/scripts/rvr_v3/export.py`:

```python
from __future__ import annotations

import json
from pathlib import Path

import yaml


def export_scenario_from_trace(trace_path: str | Path, scenario_out: str | Path) -> None:
    trace = json.loads(Path(trace_path).read_text(encoding="utf-8"))
    steps = []
    for entry in trace.get("entries", []):
        steps.append({"action": entry["action"], "target": entry["target"]})
    scenario = {
        "apiVersion": "runtime-validation-runner-v3/v1",
        "kind": "Scenario",
        "metadata": {
            "id": "GENERATED-SCENARIO",
            "app": "<app-id>",
            "owner": "<owner-team>",
            "review": {"state": "generated", "reviewer": "<reviewer-id>"},
        },
        "defaults": {"via": "bridge"},
        "steps": steps,
        "assertions": [],
    }
    Path(scenario_out).write_text(yaml.safe_dump(scenario, sort_keys=False), encoding="utf-8")
```

- [ ] **Step 4: Implement review gate**

Create `runtime-validation-runner-v3/scripts/rvr_v3/review.py`:

```python
from __future__ import annotations

from pathlib import Path


def review_scenario(
    scenario_path: str | Path,
    safety_report: str | Path | None,
    trace_path: str | Path | None,
    uniqueness_proof: str | Path | None,
) -> list[str]:
    errors: list[str] = []
    if safety_report is None or not Path(safety_report).exists():
        errors.append("missing safety-reviewer report")
    if trace_path is None or not Path(trace_path).exists():
        errors.append("missing successful trace")
    if uniqueness_proof is None or not Path(uniqueness_proof).exists():
        errors.append("missing fixture/live locator uniqueness proof")
    if not Path(scenario_path).exists():
        errors.append(f"scenario not found: {scenario_path}")
    return errors
```

- [ ] **Step 5: Wire export and review CLI**

Update `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`:

```python
from rvr_v3.export import export_scenario_from_trace
from rvr_v3.review import review_scenario
...
export = subparsers.add_parser("export")
export.add_argument("--trace", required=True)
export.add_argument("--scenario-out", required=True)
review = subparsers.add_parser("review")
review.add_argument("--scenario", required=True)
review.add_argument("--safety-report")
review.add_argument("--trace")
review.add_argument("--uniqueness-proof")
...
if args.command == "export":
    export_scenario_from_trace(args.trace, args.scenario_out)
    print("exported generated scenario")
    return 0
if args.command == "review":
    errors = review_scenario(args.scenario, args.safety_report, args.trace, args.uniqueness_proof)
    for error in errors:
        print(error)
    return 1 if errors else 0
```

- [ ] **Step 6: Run tests**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_trace_export_review.py -q
```

Expected: PASS.

## Task 7: Live Bridge Client Skeleton

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/bridge_client.py`
- Test: `runtime-validation-runner-v3/tests/test_fixture_bridge.py`

- [ ] **Step 1: Write failing JSON-RPC request test**

Append to `runtime-validation-runner-v3/tests/test_fixture_bridge.py`:

```python
from rvr_v3.jsonrpc import request


def test_jsonrpc_request_shape():
    payload = request("req-1", "state", {})

    assert payload == {"jsonrpc": "2.0", "id": "req-1", "method": "state", "params": {}}
```

- [ ] **Step 2: Run test**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests\test_fixture_bridge.py -q
```

Expected: PASS if Task 4 exists.

- [ ] **Step 3: Add live bridge client skeleton**

Create `runtime-validation-runner-v3/scripts/rvr_v3/bridge_client.py`:

```python
from __future__ import annotations

import json
from typing import Any

import websockets

from rvr_v3.jsonrpc import request


class BridgeClient:
    def __init__(self, url: str, token: str):
        self.url = url
        self.token = token
        self._counter = 0

    def _next_id(self) -> str:
        self._counter += 1
        return f"req-{self._counter}"

    async def call(self, method: str, params: dict[str, Any] | None = None) -> Any:
        headers = {"Authorization": f"Bearer {self.token}"}
        async with websockets.connect(self.url, additional_headers=headers) as websocket:
            request_id = self._next_id()
            await websocket.send(json.dumps(request(request_id, method, params or {})))
            raw = await websocket.recv()
        response = json.loads(raw)
        if "error" in response:
            raise RuntimeError(response["error"]["message"])
        return response["result"]
```

- [ ] **Step 4: Run all current v3 tests**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests -q
```

Expected: PASS.

## Task 8: Qt Bridge Skeleton Documentation And Files

**Files:**
- Create: `runtime-validation-runner-v3/bridge/README.md`
- Create: `runtime-validation-runner-v3/bridge/TestBridge.h`
- Create: `runtime-validation-runner-v3/bridge/TestBridge.cpp`

- [ ] **Step 1: Create bridge README**

Create `runtime-validation-runner-v3/bridge/README.md`:

```markdown
# Qt Testability Bridge Skeleton

This directory contains a skeleton for the application-side Qt bridge.

The bridge must:

- compile only into test builds
- bind only to localhost
- require a per-run token
- expose JSON-RPC 2.0 over local WebSocket
- traverse QML/QObject state through Qt APIs
- expose only allowlisted actions and safe properties
- never ship enabled in release builds

The skeleton is not a complete Qt application.
```

- [ ] **Step 2: Create C++ header skeleton**

Create `runtime-validation-runner-v3/bridge/TestBridge.h`:

```cpp
#pragma once

#ifdef ENABLE_RVR_V3_TEST_BRIDGE

#include <QObject>

class QQmlApplicationEngine;

class TestBridge final : public QObject {
    Q_OBJECT

public:
    explicit TestBridge(QQmlApplicationEngine* engine, QObject* parent = nullptr);

    bool start(quint16 port, const QString& token);
    void stop();

private:
    QQmlApplicationEngine* m_engine;
};

#endif
```

- [ ] **Step 3: Create C++ implementation skeleton**

Create `runtime-validation-runner-v3/bridge/TestBridge.cpp`:

```cpp
#include "TestBridge.h"

#ifdef ENABLE_RVR_V3_TEST_BRIDGE

#include <QQmlApplicationEngine>

TestBridge::TestBridge(QQmlApplicationEngine* engine, QObject* parent)
    : QObject(parent), m_engine(engine) {}

bool TestBridge::start(quint16 port, const QString& token) {
    Q_UNUSED(port);
    Q_UNUSED(token);
    return m_engine != nullptr;
}

void TestBridge::stop() {}

#endif
```

- [ ] **Step 4: Run repository diff check**

Run:

```powershell
git diff --check
```

Expected: no whitespace errors.

## Task 9: Documentation Sync And Final Verification

**Files:**
- Modify: `runtime-validation-runner-v3/README.md`
- Modify: `runtime-validation-runner-v3/docs/implementation-plan.md`

- [ ] **Step 1: Update README implementation status**

Add a short "Implementation Status" section to
`runtime-validation-runner-v3/README.md`:

```markdown
## Implementation Status

The first implementation should follow the implementation plan in
`runtime-validation-runner-v3/docs/implementation-plan.md`. Fixture CI comes
before live Qt validation. Live Qt validation is required before release
acceptance.
```

- [ ] **Step 2: Run v3 verification commands**

Run:

```powershell
$env:PYTHONPATH="runtime-validation-runner-v3\scripts"
python -m pytest runtime-validation-runner-v3\tests -q
git diff --check
```

Expected:

```text
all v3 tests pass
git diff --check exits 0
```

- [ ] **Step 3: Confirm old surfaces remain untouched**

Run:

```powershell
git diff -- client-automation-testing client-automation-mapper docs | Measure-Object -Line
```

Expected:

```text
Lines: 0
```

## Self-Review

Spec coverage:

- D001/D020 WebSocket JSON-RPC: Tasks 4 and 7.
- D002/D008 risk and cleanup: Tasks 3 and 6.
- D003/D010 QML/Qt bridge: Task 8.
- D004/D012/D013 agent/skill/SubAgent loop: Tasks 5, 6, and docs.
- D005/D015/D016 YAML and consumer artifacts: Tasks 2, 3, 6, templates.
- D006 evidence: Task 5.
- D007 login/secretRef: Task 3.
- D009 Python runner: Tasks 1-7.
- D011/D019 fixture then live validation: Tasks 7-9.
- D014 CLI: Tasks 1, 3, 5, 6.
- D017/D018 review model: Task 6.

Placeholder scan:

- No placeholder markers are used.
- Implementation steps include exact file paths, code, commands, and expected
  outcomes.

Type consistency:

- CLI commands match `runner-cli.md`.
- API version matches `runtime-validation-runner-v3/v1`.
- Review state names match `generated` and `reviewed`.
