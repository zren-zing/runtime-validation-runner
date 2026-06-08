---
name: runtime-validation-runner-v2
description: Use when running or maintaining project-owned UnifiedProMax runtime validation scenarios, execution scripts, or evidence capture workflows.
---

# runtime-validation-runner-v2

## Purpose
- Run UnifiedProMax runtime validation scenarios from project-owned YAML.
- Keep reusable execution code, evidence writing, and generic scenario templates inside the skill directory.

## Current Support
- Platform: Windows only, using the UI Automation driver in `scripts/drivers/windows_uia.py`.
- Delivered scenario coverage:
  - Login page reachability flow.
  - Login form fill plus captcha handling flow.
  - Work page arrival flow for `RVA-WORK-001`.
- Captcha handling:
  - OpenCV-first target detection is implemented.
  - AI fallback is contract-only in the current version and returns `None`.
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
  - `build/bin/UnifiedProMax.exe`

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

## Outputs
- `build/runtime-validation/<run-id>/result.json`
- `build/runtime-validation/<run-id>/screenshots/`
- `build/runtime-validation/<run-id>/captcha-debug/`
- JSON summary to stdout with:
  - `scenario_id`
  - `status`
  - `result_path`
  - `artifact_count`
  - `interface_error_count`
  - `error`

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
