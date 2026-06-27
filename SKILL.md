---
name: runtime-validation-runner-v2
description: Use when running or maintaining project-owned UnifiedProMax runtime validation scenarios, execution scripts, or evidence capture workflows.
---

# runtime-validation-runner-v2

## Purpose
- Run UnifiedProMax runtime validation scenarios from project-owned YAML.
- Keep reusable execution code, evidence writing, and generic scenario templates inside the skill directory.

## Runtime Executable Naming
- UnifiedProMax is the product/project name used by runtime validation docs and scenario IDs.
- The Windows client executable and process name for current local runs is `UnifiedClientPro.exe`.
- Scenario `launch_app` steps should point to `out/build/ninja-debug/bin/UnifiedClientPro.exe` unless a task explicitly validates a different build output.
- cdb attach flows should use `--process-name UnifiedClientPro`.

## Current Support
- Platform: Windows only, using the UI Automation driver in `scripts/drivers/windows_uia.py`.
- Delivered scenario coverage:
  - Login page reachability flow.
  - Login form fill plus captcha handling flow.
  - Work page arrival flow for `RVA-WORK-001`.
- Captcha handling:
  - OpenCV-first target detection is implemented.
  - AI fallback is contract-only in the current version and returns `None`.
- Optional cdb debug-output capture:
  - `scripts/run.py --debug-capture cdb` launches `launch_app` steps under cdb and keeps UIA actions in the same scenario.
  - `scripts/cdb_capture.py` can attach cdb to an already running client process, or launch the client under cdb.
  - The standard scenario runner is still used for UIA actions; cdb only captures debugger console output.
  - Captured output is scanned for QML/runtime warning patterns such as native style customization, `TypeError`, `ReferenceError`, `QQmlExpression`, and non-NOTIFYable property warnings.
- Linux AT-SPI remains interface scaffolding only and is not part of the delivered runtime lane.

## Preflight
- Confirm Python 3.10+ is available:
  - `python --version`
- Confirm the loader and test dependencies import correctly:
  - `python -c "import yaml, pytest"`
- Confirm the Windows UIA dependencies import correctly:
  - `python -c "import uiautomation; from PIL import ImageGrab"`
- Confirm the captcha solver dependency imports correctly:
  - `python -c "import cv2"`
- Confirm the target executable path referenced by the scenario exists before running:
  - `out/build/ninja-debug/bin/UnifiedClientPro.exe`
- When cdb capture is needed, confirm Windows Debugging Tools are available:
  - `Test-Path "C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe"`

## Install
- Install all skill dependencies:
  - `python -m pip install -r .claude/skills/runtime-validation-runner-v2/requirements.txt`
- Minimum practical dependency set for the delivered Windows lane:
  - `pyyaml`
  - `pytest`
  - `uiautomation`
  - `Pillow`
  - `opencv-python`

## Inputs
- `--config`: unified runtime input config in YAML or JSON for credentials, service address, and log paths.
- `--scenario`: project-owned scenario YAML to execute.
- cdb capture extension:
  - `--debug-capture cdb`: enable cdb capture directly in `scripts/run.py`; YAML `launch_app` steps will launch through cdb.
  - `--fail-on-debug-warnings`: mark the run failed when captured cdb output contains warning pattern matches.
  - `--debug-warning-pattern`: add a custom regex for direct runner cdb output scanning.
  - `--cdb-output-dir`: override the direct runner cdb output directory; default is `<run-dir>/debug-capture`.
  - `--mode attach`: attach cdb to an existing process by `--pid` or `--process-name`.
  - `--mode launch`: launch the target executable under cdb with `--exe`.
  - `--warning-pattern`: add a custom regex for debugger output scanning.
  - `--allow-warnings`: keep the wrapper result green even when warning patterns match.

## Runtime Safety
- Non-essential steps must not rely on the user's physical mouse or keyboard.
- Prefer UIA patterns such as `ValuePattern` and `InvokePattern` before pointer or keyboard injection.
- Do not use full-screen screenshots as the default evidence mode.
- Screenshot evidence must target the current application window first, then a specific control or region when narrower proof is enough.
- Screenshot capture must stay on the target application window even when the app is occluded; do not fall back to desktop or foreground-window grabs.
- If pointer-style interaction is unavoidable, inject window-scoped messages instead of moving the user's real cursor.
- If keyboard-style interaction is unavoidable, use a non-intrusive control-scoped path only; otherwise fail explicitly.
- Validation output must include interface error extraction and log analysis when log paths are configured.
- Scenario YAML and business docs must not hardcode account, password, or service address values.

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

## Example Flows

### Login Page Reachability
```powershell
python .claude/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-LOGIN-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

### Login, Captcha, And Work Page Reachability
```powershell
python .claude/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-WORK-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

### cdb Debug Output Capture
Use this when Visual Studio Output-window style warnings must be collected automatically.
For normal launch flows, prefer the direct `run.py --debug-capture cdb` switch because it preserves existing scenario YAML with `launch_app`.
For captcha-heavy flows, use the attach wrapper after logging in first, then run a no-launch navigation scenario.

Run a normal scenario with built-in cdb capture:
```powershell
python .codex/skills/runtime-validation-runner-v2/scripts/run.py `
  --scenario scripts/rva/scenarios/RVA-WORK-001.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml `
  --debug-capture cdb `
  --fail-on-debug-warnings
```

Attach to an existing client process:
```powershell
python .codex/skills/runtime-validation-runner-v2/scripts/cdb_capture.py `
  --mode attach `
  --process-name UnifiedClientPro `
  --scenario out/build/ninja-debug/runtime-validation-cdb/current-nav.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

Launch the client under cdb:
```powershell
python .codex/skills/runtime-validation-runner-v2/scripts/cdb_capture.py `
  --mode launch `
  --exe out/build/ninja-debug/bin/UnifiedClientPro.exe `
  --scenario out/build/ninja-debug/runtime-validation-cdb/current-login.yaml `
  --config scripts/rva/config/runtime-validation.local.yaml
```

The cdb wrapper writes `summary.json`, `cdb.log`, `cdb.err.log`, `runner.stdout.log`, and `runner.stderr.log` under `build/runtime-validation-cdb/<run-id>/` unless `--output-dir` is supplied.
The wrapper returns failure when the scenario fails or when cdb warning patterns match, unless `--allow-warnings` is set.

## Outputs
- `build/runtime-validation/<run-id>/result.json`
- `build/runtime-validation/<run-id>/screenshots/`
- `build/runtime-validation/<run-id>/captcha-debug/`
- `build/runtime-validation-cdb/<run-id>/summary.json` when cdb capture is enabled.
- `build/runtime-validation-cdb/<run-id>/cdb.log` and `cdb.err.log` when cdb capture is enabled.
- JSON summary to stdout with:
  - `scenario_id`
  - `status`
  - `result_path`
  - `artifact_count`
  - `interface_error_count`
  - `error`
- cdb wrapper JSON summary to stdout with:
  - `scenario_id`
  - `status`
  - `runner_summary`
  - `warning_count`
  - `warnings`
  - `cdb_log`
  - `runner_stdout`

## Result Contract
- `result.json` must contain:
  - `steps`
  - `artifacts`
  - `error`
  - `diagnostics`
  - `input_profile`
- `artifacts[*]` should record capture scope metadata such as `window` or `control`.
- `diagnostics` should summarize configured log sources, interface-related error lines, and log excerpts.

## Templates And Ownership
- Project-specific scenarios belong under `scripts/rva/scenarios/`.
- Generic templates live under `references/scenarios/`:
  - `login-template.yaml`
  - `work-template.yaml`
- Copy a template into the project scenario directory and replace the example executable path, window title, and `Accessible.id` selectors with project-owned values.
