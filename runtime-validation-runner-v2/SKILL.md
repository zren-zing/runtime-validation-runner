---
name: runtime-validation-runner-v2
description: Run or maintain legacy runtime validation scenarios, execution scripts, UIA driver workflows, cdb debug-output capture, captcha handling, and evidence capture for project-owned runtime validation YAML. Use when working with launch_app, wait_for_window, wait_for_control, click_control, set_control_value, screenshot, cdb_capture.py, run.py, or legacy scenario templates.
---

# Runtime Validation Runner V2

Use this skill for the legacy runtime validation runner. It is separate from
the newer `client-automation-testing` and `client-automation-mapper` skills.

## Current Support

- Platform: Windows UI Automation through `scripts/drivers/windows_uia.py`.
- Scenario execution through `scripts/run.py`.
- Optional cdb debug-output capture through `scripts/cdb_capture.py`.
- Captcha target detection through OpenCV-first helpers.
- Linux AT-SPI remains scaffold-only and is not a delivered runtime lane.

## Preflight

Check local Python and dependencies before running scenarios:

```powershell
python --version
python -c "import yaml, pytest"
python -c "import uiautomation; from PIL import ImageGrab"
python -c "import cv2"
```

When cdb capture is needed, verify Windows Debugging Tools:

```powershell
Test-Path "C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe"
```

## Commands

Run a scenario:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml>
```

Run a scenario with cdb capture:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml> `
  --debug-capture cdb `
  --fail-on-debug-warnings
```

Attach cdb to an existing process and run a scenario:

```powershell
python runtime-validation-runner-v2\scripts\cdb_capture.py `
  --mode attach `
  --process-name <process-name> `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml>
```

Launch under cdb and run a scenario:

```powershell
python runtime-validation-runner-v2\scripts\cdb_capture.py `
  --mode launch `
  --exe <client-executable> `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml>
```

## Runtime Config

Start from `references/config/runtime-validation.example.yaml` and keep local
copies outside committed source when they contain credentials:

```yaml
username: ""
password: ""
endpoint: "http://127.0.0.1:8080"

accessible_names:
  login.username.input: "Login username input"
  login.password.input: "Login password input"
  login.submit.button: "Login submit button"
  work.main.content: "Work main content"
```

The Windows driver resolves controls by exact `AutomationId` first, then by
exact UIA `Name` from `accessible_names`. Prefer stable `AutomationId` in the
client whenever possible.

## Runtime Safety

- Prefer UIA patterns such as `ValuePattern` and `InvokePattern` before pointer
  or keyboard injection.
- Do not rely on the user's physical mouse or keyboard for non-essential steps.
- Keep screenshot evidence scoped to the target application window or a narrower
  control/region when possible.
- Do not use full-screen screenshots as the default evidence mode.
- Do not hardcode account, password, service address, or machine-specific values
  in scenario YAML or templates.
- Treat cdb output, screenshots, captcha debug output, and runtime logs as local
  evidence unless explicitly sanitized.

## Supported Actions

- `launch_app`
- `wait_for_window`
- `wait_for_control`
- `wait_for_control_regex`
- `click_control`
- `right_click_control`
- `right_click_control_regex`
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

Top-level scenario `timeout_s` is enforced as the global run deadline. Step
timeouts still define local wait windows.

## Accessible Contract

Read `references/ACCESSIBLE.md` before adding or changing project scenarios. It
documents how the client should expose accessible anchors, which UIA fields are
used, all supported actions, and all supported assertions.

## Outputs

Scenario runs write under `build/runtime-validation/<run-id>/` by default:

- `result.json`
- screenshots
- captcha debug artifacts when enabled
- diagnostics and configured log excerpts

cdb wrapper runs write under `build/runtime-validation-cdb/<run-id>/` by
default:

- `summary.json`
- `cdb.log`
- `cdb.err.log`
- `runner.stdout.log`
- `runner.stderr.log`

## Resources

- `scripts/run.py`: legacy scenario runner.
- `scripts/cdb_capture.py`: cdb attach/launch wrapper.
- `scripts/executor.py`: action execution.
- `scripts/drivers/windows_uia.py`: Windows UIA driver.
- `references/scenarios/`: neutral scenario templates.
- `references/config/runtime-validation.example.yaml`: runtime config template.
- `references/ACCESSIBLE.md`: accessible selector and action contract.

Copy templates from `references/scenarios/` and replace executable paths, window
selectors, and accessible selectors with project-owned values outside this skill.
