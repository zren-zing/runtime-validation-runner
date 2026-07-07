# Runtime Validation Runner

This repository contains four automation skill surfaces:

- `runtime-validation-runner-v2`: legacy Windows UIA runtime validation runner.
- `client-automation-testing`: newer scenario validation and execution tooling.
- `client-automation-mapper`: newer automation map generation tooling.
- `runtime-validation-runner-v3`: standalone Qt/QML Testability Bridge plus
  agent observe-plan-act design.

This README documents the current `runtime-validation-runner-v2` layout in this
repository. Do not use older `.claude/skills/...` paths with this checkout.

## Install

```powershell
cd E:\AICode\runtime-validation-runner
python -m pip install -r runtime-validation-runner-v2\requirements.txt
```

Preflight for Windows UIA runs:

```powershell
python --version
python -c "import yaml, pytest"
python -c "import uiautomation; from PIL import ImageGrab"
python -c "import cv2"
```

## Run A Scenario

Copy a scenario template and a config template, then replace paths, window
titles, credentials, endpoint, and accessible selectors with project-owned
values.

Templates:

```text
runtime-validation-runner-v2/references/scenarios/login-template.yaml
runtime-validation-runner-v2/references/scenarios/work-template.yaml
runtime-validation-runner-v2/references/config/runtime-validation.example.yaml
```

Example:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario path\to\RVA-LOGIN-001.yaml `
  --config path\to\runtime-validation.local.yaml
```

With cdb debug-output capture:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario path\to\RVA-WORK-001.yaml `
  --config path\to\runtime-validation.local.yaml `
  --debug-capture cdb `
  --fail-on-debug-warnings
```

## Outputs

Scenario runs write evidence under:

```text
build/runtime-validation/<timestamp>-<scenario-id>/
```

Key files include `result.json`, screenshots, captcha debug artifacts, and
diagnostic log excerpts.

## Accessible Contract

Scenarios use logical anchors such as `login.username.input`. The Windows UIA
driver resolves anchors through exact `AutomationId` first, then exact UIA
`Name` from the runtime config `accessible_names` mapping.

See:

```text
runtime-validation-runner-v2/references/ACCESSIBLE.md
```

## V3 Bridge Runner

The v3 bridge runner is intentionally independent from `client-automation-*`.
Its design lives under:

- [runtime-validation-runner-v3](./runtime-validation-runner-v3/README.md)

## Tests

```powershell
python -m pytest runtime-validation-runner-v2\tests -q
```
