# Runtime Configuration Preflight Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add executable first-use configuration materialization, sanitized status reporting, and pre-mutation enforcement to Runtime Validation Runner v3.

**Architecture:** A new `rvr_v3.runtime_config_preflight` module owns template materialization, env parsing, placeholder checks, required-key discovery, and sanitized reports. The existing CLI exposes this through a flat `config` command, while `runner.run` and `runner.act` call operation-specific checks before constructing a live backend or dispatching an action.

**Tech Stack:** Python 3.11+, argparse, pathlib, PyYAML through the existing loader, pytest.

---

### Task 1: Configuration Materialization And Status

**Files:**
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/runtime_config_preflight.py`
- Create: `runtime-validation-runner-v3/tests/test_runtime_config_preflight.py`
- Modify: `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`
- Modify: `runtime-validation-runner-v3/docs/runner-cli.md`

- [ ] **Step 1: Write failing materialization tests**

Add tests that call `main(["config", "--automation-root", str(root), "--init", "--json"])` and assert:

```python
assert status == 0
assert (root / "config/runtime.yaml").is_file()
assert (root / ".env").is_file()
assert (root / "config/runtime.example.yaml").is_file()
assert (root / "config/runtime.env.example").is_file()
assert ".env" in (root / ".gitignore").read_text(encoding="utf-8")
assert "config/runtime.yaml" in (root / ".gitignore").read_text(encoding="utf-8")
```

Add an idempotency test that edits all four files, reruns `--init`, and asserts the edited bytes are unchanged.

- [ ] **Step 2: Run the materialization tests and verify RED**

Run:

```powershell
python -m pytest tests/test_runtime_config_preflight.py -q
```

Expected: failure because `config` is not a known command.

- [ ] **Step 3: Implement the preflight module and CLI command**

Create these public boundaries:

```python
@dataclass(frozen=True)
class ConfigPreflightResult:
    ready: bool
    files: dict[str, str]
    created: tuple[str, ...]
    existing: tuple[str, ...]
    missing: dict[str, tuple[str, ...]]

class ConfigPreflightError(ValueError):
    def __init__(self, message: str, *, result: ConfigPreflightResult, status: int = 2) -> None: ...

def materialize_runtime_config(automation_root: str | Path) -> ConfigPreflightResult: ...
def inspect_runtime_config(automation_root: str | Path, runtime_config: str | Path) -> ConfigPreflightResult: ...
```

Add `config` to `COMMANDS`, add `--automation-root`, `--runtime-config` with default `config/runtime.yaml`, `--init`, and `--json`, then route to `handle_config`. `--init` returns status 0 after successful writes even when `ready` is false. Read-only status returns 1 when required inventory is missing.

- [ ] **Step 4: Add sanitized status tests**

Write `.env` with unique secret markers and assert JSON output contains key names but none of the markers. Cover missing, empty, `<placeholder>`, process environment precedence, malformed env names, and an existing `.gitignore` without duplicate entries.

- [ ] **Step 5: Run Task 1 tests and commit**

Run:

```powershell
python -m pytest tests/test_runtime_config_preflight.py tests/test_cli_smoke.py tests/test_skill_architecture.py -q
```

Commit:

```text
feat: add runtime configuration command
```

### Task 2: Operation-Specific Pre-Mutation Enforcement

**Files:**
- Modify: `runtime-validation-runner-v3/scripts/rvr_v3/runtime_config_preflight.py`
- Modify: `runtime-validation-runner-v3/scripts/rvr_v3/runner.py`
- Modify: `runtime-validation-runner-v3/tests/test_runtime_config_preflight.py`
- Modify: `runtime-validation-runner-v3/tests/test_live_bridge_runner.py`
- Modify: `runtime-validation-runner-v3/tests/test_explore_run_export.py`

- [ ] **Step 1: Write failing live-run tests**

Add a fake-bridge test with placeholder `bridgeSessionId`, a missing scenario secret environment value, and a missing log environment value. For every case assert:

```python
assert main(run_args) == 2
assert server.requests == []
assert not output_dir.exists()
```

JSON or stderr must name only the missing key and destination file.

- [ ] **Step 2: Write failing act tests**

Add live and fixture `act --secret-ref` cases where the referenced env value is absent or `<test-password>`. Assert no bridge request or fixture action is dispatched.

- [ ] **Step 3: Run enforcement tests and verify RED**

Run:

```powershell
python -m pytest tests/test_live_bridge_runner.py tests/test_explore_run_export.py -q -k "preflight or placeholder"
```

Expected: current runner accepts placeholders or reaches backend creation.

- [ ] **Step 4: Implement contextual required-key discovery**

Add:

```python
def require_live_run_config(
    *, automation_root: str | Path, runtime_config: dict[str, Any], scenario: dict[str, Any],
    bridge_url: str | None, token_env: str | None,
    bridge_session_id: str | None, window_binding: str | None,
) -> None: ...

def require_secret_ref(
    *, automation_root: str | Path, runtime_config: dict[str, Any], secret_ref: str,
) -> str: ...
```

The live check resolves CLI overrides first, walks scenario steps and cleanup for `secretRef`, collects enabled log env references, and raises `ConfigPreflightError` before `_create_backend`. `require_secret_ref` returns the value only after missing and placeholder checks, allowing `_resolve_value_action_input` to stop duplicating env lookup behavior.

- [ ] **Step 5: Verify CLI override and fixture author behavior**

Add tests proving complete CLI bridge overrides satisfy live bridge fields and fixture authoring remains valid when live-only placeholders remain.

- [ ] **Step 6: Run Task 2 tests and commit**

Run:

```powershell
python -m pytest tests/test_runtime_config_preflight.py tests/test_live_bridge_runner.py tests/test_explore_run_export.py tests/test_author_e2e.py -q
```

Commit:

```text
feat: enforce runtime preflight before actions
```

### Task 3: Skill And Reference Alignment

**Files:**
- Modify: `runtime-validation-runner-v3/SKILL.md`
- Modify: `runtime-validation-runner-v3/docs/consumer-artifact-layout.md`
- Modify: `runtime-validation-runner-v3/docs/runner-cli.md`
- Modify: `runtime-validation-runner-v3/tests/test_skill_architecture.py`

- [ ] **Step 1: Write the failing documentation contract test**

Assert the skill names the executable command and both modes:

```python
assert "rvr-v3 config --init" in skill_text
assert "rvr-v3 config --automation-root" in skill_text
```

- [ ] **Step 2: Update the operator workflow**

Replace narrative-only materialization language with the exact `config --init`
and read-only `config` commands. Document exit status, sanitized output,
non-overwrite behavior, and automatic live enforcement.

- [ ] **Step 3: Run packaging tests and commit**

Run:

```powershell
python scripts/quick_validate.py .
python -m pytest tests/test_skill_architecture.py tests/test_subagent_contracts.py -q
```

Commit:

```text
docs: document executable runtime preflight
```

### Task 4: Final Verification And Local Skill Sync

**Files:**
- Mechanically synchronize tracked `runtime-validation-runner-v3/` files to the ignored `.codex/skills/runtime-validation-runner-v3/` runtime copy.

- [ ] **Step 1: Run full verification**

```powershell
python scripts/quick_validate.py .
python -m pytest tests/test_skill_architecture.py -q
python -m pytest tests/test_subagent_contracts.py -q
python -m pytest tests -q
python -m compileall -q scripts/rvr_v3
git diff --check
```

- [ ] **Step 2: Run a CLI smoke interaction**

Use a temporary automation root, invoke `config --init --json`, then invoke
read-only `config --json`. Confirm the first response creates files, the second
reports only missing key names, and neither response contains an env value.

- [ ] **Step 3: Synchronize and verify the local runtime copy**

Copy only canonical tracked files, then compare hashes for every tracked path.
Do not commit `.codex/skills` because it is an ignored local deployment copy.

