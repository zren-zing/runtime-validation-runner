# Runtime Validation Runner

This repository contains three automation areas:

- `runtime-validation-runner-v2`: legacy Windows UIA runtime validation runner.
- `runtime-validation-runner-v3`: Qt/QML Testability Bridge runner.
- `client-automation/`: shared client automation test scheme containing mapper,
  testing, and design documents.

Do not use older `.claude/skills/...` paths with this checkout.

## Repository Layout

```text
runtime-validation-runner-v2/
runtime-validation-runner-v3/
client-automation/
  client-automation-mapper/
  client-automation-testing/
  docs/
```

## Runtime Validation Runner V2

`runtime-validation-runner-v2` is the legacy Windows UIA runtime validation
runner. It owns scenario execution through `scripts/run.py`, optional cdb
debug-output capture, captcha handling, and evidence capture.

Preflight for Windows UIA runs:

```powershell
python --version
python -c "import yaml, pytest"
python -c "import uiautomation; from PIL import ImageGrab"
python -c "import cv2"
```

Copy a scenario template and a config template, then replace paths, window
titles, credentials, endpoint, and accessible selectors with project-owned
values.

Templates:

```text
runtime-validation-runner-v2/references/scenarios/login-template.yaml
runtime-validation-runner-v2/references/scenarios/work-template.yaml
runtime-validation-runner-v2/references/config/runtime-validation.example.yaml
```

Run a scenario:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml>
```

Run with cdb debug-output capture:

```powershell
python runtime-validation-runner-v2\scripts\run.py `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml> `
  --debug-capture cdb `
  --fail-on-debug-warnings
```

Use the cdb wrapper when attaching to an already running process, or when
launching under cdb outside the normal scenario `launch_app` flow:

```powershell
python runtime-validation-runner-v2\scripts\cdb_capture.py `
  --mode attach `
  --process-name <process-name> `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml>

python runtime-validation-runner-v2\scripts\cdb_capture.py `
  --mode launch `
  --exe <client-executable> `
  --scenario <scenario-yaml> `
  --config <runtime-config-yaml>
```

Useful cdb switches:

- `--cdb-path`: override cdb executable discovery.
- `--debug-warning-pattern`: add warning regexes for direct `run.py` cdb capture.
- `--warning-pattern`: add warning regexes for `cdb_capture.py`.
- `--fail-on-debug-warnings`: fail direct `run.py` runs when debug warnings are detected.
- `--allow-warnings`: keep `cdb_capture.py` green when warning patterns match.

Scenario runs write evidence under:

```text
build/runtime-validation/<timestamp>-<scenario-id>/
```

The cdb wrapper writes evidence under:

```text
build/runtime-validation-cdb/<timestamp>-<scenario-id>/
```

For the accessible selector contract, see
`runtime-validation-runner-v2/references/ACCESSIBLE.md`.

## Runtime Validation Runner V3

`runtime-validation-runner-v3` is independent from `client-automation/`. It is
the Qt/QML Testability Bridge path and uses the bundled runner script instead
of an installed Python package.

Useful entry points:

- [runtime-validation-runner-v3 skill](./runtime-validation-runner-v3/SKILL.md)
- [v3 runner CLI](./runtime-validation-runner-v3/docs/runner-cli.md)
- [v3 bridge contract](./runtime-validation-runner-v3/docs/bridge-contract.md)
- [v3 scenario contract](./runtime-validation-runner-v3/docs/scenario-contract.md)

Example:

```powershell
python runtime-validation-runner-v3\scripts\rvr_v3.py validate `
  --automation-root <runtime-validation-root> `
  --scenario <scenario-yaml> `
  --locators <locators-yaml> `
  --runtime-config <runtime-config-yaml>
```

## Client Automation

`client-automation/` groups two related skills and their shared design
documents because they belong to one application-neutral desktop automation
test scheme:

- `client-automation/client-automation-mapper`: map discovery, map review,
  UIA coverage, target-window vision evidence, and map feedback workflows.
- `client-automation/client-automation-testing`: scenario validation,
  compilation, fixture execution, live execution, and secret scanning.
- `client-automation/docs`: design notes, implementation plans, issue logs,
  and cross-skill strategy documents.

`client-automation-mapper` and `client-automation-testing` are not complete
product surfaces. They have partial implementation and test coverage for the
current design, but not every planned feature has been built or validated.
Future work may complete these skills or remove them if this approach is
superseded.

Both client automation skills are configured for manual invocation only through
`agents/openai.yaml`:

```yaml
policy:
  allow_implicit_invocation: false
```

Useful entry points:

- [mapper skill](./client-automation/client-automation-mapper/SKILL.md)
- [testing skill](./client-automation/client-automation-testing/SKILL.md)
- [testing strategy](./client-automation/docs/client-automation-testing-strategy.md)
- [mapper design](./client-automation/docs/client-automation-mapper-design.md)
- [testing design](./client-automation/docs/client-automation-testing-design.md)

Example commands from the repository root:

```powershell
python client-automation\client-automation-testing\scripts\client_automation_testing.py validate --automation-root <root> --all
python client-automation\client-automation-mapper\scripts\client_automation_mapper.py validate --automation-root <root> --all --ci
```

## Tests

```powershell
python -m pytest runtime-validation-runner-v2\tests -q
python -m pytest runtime-validation-runner-v3\tests -q
python -m pytest client-automation\client-automation-mapper\tests -q
python -m pytest client-automation\client-automation-testing\tests -q
```
