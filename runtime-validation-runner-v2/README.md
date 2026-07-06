# Runtime Validation Runner V2

`runtime-validation-runner-v2` is the legacy runtime validation runner for
Windows desktop clients. It executes YAML scenarios through Windows UI
Automation, captures evidence, and writes a structured `result.json`.

Use this skill when maintaining legacy scenarios that need actions such as
`launch_app`, `wait_for_window`, `wait_for_control`, `click_control`,
`set_control_value`, `solve_captcha`, `screenshot`, or cdb debug-output capture.

## Current Support

- Windows UI Automation via `scripts/drivers/windows_uia.py`.
- Scenario execution via `scripts/run.py`.
- Optional cdb capture via `scripts/cdb_capture.py`.
- OpenCV-first captcha target detection.
- Window-scoped screenshots and control-region screenshots.

Linux AT-SPI exists only as scaffold code and is not a delivered runtime lane.

## Install

From the repository root:

```powershell
python -m pip install -r runtime-validation-runner-v2\requirements.txt
```

Preflight:

```powershell
python --version
python -c "import yaml, pytest"
python -c "import uiautomation; from PIL import ImageGrab"
python -c "import cv2"
```

For cdb capture:

```powershell
Test-Path "C:\Program Files (x86)\Windows Kits\10\Debuggers\x64\cdb.exe"
```

## Prepare A Scenario

Copy one of the templates:

```text
references/scenarios/login-template.yaml
references/scenarios/work-template.yaml
```

Then replace:

- `launch_app.exe`
- `wait_for_window.title_pattern`
- control anchors such as `login.username.input`
- assertions for the target page

Do not put credentials or environment-specific endpoints in scenario YAML.

## Prepare Runtime Config

Copy:

```text
references/config/runtime-validation.example.yaml
```

to a local path such as:

```text
scripts/rva/config/runtime-validation.local.yaml
```

Fill local values there:

```yaml
username: "demo"
password: "secret"
endpoint: "http://127.0.0.1:8080"

accessible_names:
  login.username.input: "Login username input"
  login.password.input: "Login password input"
  login.submit.button: "Sign in"
  work.main.content: "Work main content"
```

The driver tries exact `AutomationId` first. `accessible_names` is the fallback
for projects that expose stable UIA `Name` values instead.

## Run

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario path\to\scenario.yaml `
  --config path\to\runtime-validation.local.yaml
```

The process exits `0` when the scenario passes and `1` when it fails.

Stdout contains a one-line JSON summary:

```json
{
  "scenario_id": "RVA-LOGIN-001",
  "status": "passed",
  "result_path": "build/runtime-validation/<run-id>/result.json",
  "artifact_count": 1,
  "interface_error_count": 0,
  "error": null
}
```

## Global Timeout

The top-level scenario `timeout_s` is enforced as a global deadline for the run.
Individual step `timeout_s` values still control their local wait windows, but
the scenario fails when the global deadline is exceeded.

## cdb Capture

Run with cdb:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario path\to\scenario.yaml `
  --config path\to\runtime-validation.local.yaml `
  --debug-capture cdb `
  --fail-on-debug-warnings
```

Attach or launch through the wrapper:

```powershell
python runtime-validation-runner-v2\scripts\cdb_capture.py `
  --mode attach `
  --process-name ClientApp.exe `
  --scenario path\to\scenario.yaml `
  --config path\to\runtime-validation.local.yaml
```

## Outputs

Scenario artifacts are written under:

```text
build/runtime-validation/<timestamp>-<scenario-id>/
```

Expected files include:

- `result.json`
- `screenshots/*.png`
- `captcha-debug/*.png` when captcha solving runs
- diagnostics and configured log excerpts in `result.json`

cdb wrapper runs write under:

```text
build/runtime-validation-cdb/<timestamp>-<scenario-id>/
```

## Accessible And Actions

See `references/ACCESSIBLE.md` for:

- how clients should expose UIA accessible anchors
- how `accessible_names` works
- all supported actions
- all supported assertions

## Tests

```powershell
python -m pytest runtime-validation-runner-v2\tests -q
```
