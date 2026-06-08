# runtime-validation-runner

`runtime-validation-runner` is a project-owned runtime validation runner for desktop client applications. It executes YAML scenarios, drives the target application through UI Automation, and writes structured evidence for manual review or CI-style validation.

The runner was extracted from the UnifiedProMax `runtime-validation-runner-v2` skill and is currently focused on Windows UIA validation.

## What It Provides

- YAML scenario loading and parameter binding.
- Windows UI Automation driver.
- Login page reachability validation.
- Login form fill plus captcha handling flow.
- Work page reachability validation.
- Target-window screenshot evidence.
- Structured `result.json` output.
- Runtime diagnostics from configured log files or log globs.

Current limitations:

- Windows is the only implemented runtime lane.
- Linux AT-SPI is interface scaffolding only.
- OpenCV captcha detection is implemented; external AI captcha solving is only a placeholder contract.

## Repository Layout

```text
.
|-- SKILL.md
|-- README.md
|-- requirements.txt
|-- references/
|   `-- scenarios/
|       |-- login-template.yaml
|       `-- work-template.yaml
|-- scripts/
|   |-- run.py
|   |-- scenario_loader.py
|   |-- models.py
|   |-- evidence.py
|   |-- executor.py
|   |-- captcha_solver.py
|   |-- ui_driver.py
|   `-- drivers/
|       |-- windows_uia.py
|       `-- linux_atspi.py
`-- tests/
```

## Requirements

- Python 3.10 or newer.
- Windows for real UIA runtime execution.
- A built desktop application executable referenced by the scenario YAML.

Install dependencies:

```powershell
python -m pip install -r requirements.txt
```

Optional preflight checks:

```powershell
python --version
python -c "import yaml, pytest"
python -c "import uiautomation; from PIL import ImageGrab"
python -c "import cv2"
```

## Running A Scenario

The runner accepts a scenario file and an optional runtime config file:

```powershell
python scripts/run.py `
  --scenario path/to/scenario.yaml `
  --config path/to/runtime-validation.local.yaml
```

For UnifiedProMax-style usage, copy one of the templates from `references/scenarios/` into the host project's scenario directory, then update:

- executable path
- window title
- `Accessible.id` or `Accessible.name` selectors
- page readiness selectors

Do not hardcode account, password, or service address values in scenario YAML. Put environment-specific values in a local config file that is not committed.

## Runtime Config

The config file may be YAML or JSON. Common keys:

```yaml
username: "${RUNTIME_USERNAME}"
password: "${RUNTIME_PASSWORD}"
endpoint: "https://example.test"
log_files:
  - build/logs/app.log
log_globs:
  - build/**/*.log
log_tail_lines: 400
interface_error_patterns:
  - /api/
  - request failed
  - response failed
  - timeout
```

The runner binds `username`, `password`, and `endpoint` into scenario parameters as:

- `${USERNAME}`
- `${PASSWORD}`
- `${ENDPOINT}`

It also provides `${TIMESTAMP}` at runtime.

## Supported Actions

- `launch_app`
- `wait_for_window`
- `wait_for_control`
- `click_control`
- `double_click_control`
- `set_control_value`
- `drag_control_by_offset`
- `wheel_control`
- `hover_control`
- `fill_login_form`
- `solve_captcha`
- `wait_for_page`
- `screenshot`
- `wait`

## Evidence Output

Each run writes artifacts under the host project's `build/runtime-validation/<run-id>/` directory:

```text
build/runtime-validation/<run-id>/
|-- result.json
|-- screenshots/
|-- diagnostics/
`-- captcha-debug/
```

The command prints a compact JSON summary to stdout:

```json
{
  "scenario_id": "RVA-WORK-001",
  "status": "passed",
  "result_path": "build/runtime-validation/<run-id>/result.json",
  "artifact_count": 3,
  "interface_error_count": 0,
  "error": null
}
```

`result.json` contains:

- `run_id`
- `scenario_id`
- `platform`
- `status`
- `started_at`
- `finished_at`
- `steps`
- `artifacts`
- `error`
- `assertions`
- `diagnostics`
- `input_profile`

## Runtime Safety

- Prefer UIA `ValuePattern` and `InvokePattern` before pointer or keyboard injection.
- Screenshot evidence should target the application window first, not the full desktop.
- Do not depend on the user's physical mouse or keyboard for non-essential steps.
- If pointer-style interaction is unavoidable, use window-scoped messages instead of moving the real cursor.
- If keyboard-style interaction cannot be implemented through a non-intrusive control-scoped path, fail explicitly.
- Keep scenario selectors explicit. Prefer `Accessible.id`; use `Accessible.name` only when IDs are unavailable.

## Development

Run the unit tests:

```powershell
python -m pytest tests -q
```

Check text encoding when working inside the UnifiedProMax source tree:

```powershell
python tools/check_text_encoding.py .codex/skills/runtime-validation-runner-v2
```

When extending the runner:

- Add new scenarios by copying templates first.
- Add a new action in `scripts/executor.py` only when existing actions cannot express the workflow.
- Add driver capabilities to `scripts/ui_driver.py` before implementing platform-specific behavior.
- Keep platform details inside `scripts/drivers/`.
- Update `SKILL.md`, this README, and tests together.
