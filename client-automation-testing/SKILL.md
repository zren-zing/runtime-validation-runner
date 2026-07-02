---
name: client-automation-testing
description: Validate, compile, run, and scan application-neutral client automation scenarios that use UIA as the primary lane and reviewed vision as a proof-only fallback. Use when working with locators.yaml, flows.yaml, scenarios/*.yaml, coverage snapshots, runtime config, result JSON, CI validation gates, or client automation test execution.
---

# Client Automation Testing

Use this skill to operate the execution side of the client automation contract.
It consumes authored maps and scenarios, compiles them to an execution IR, runs
fixture-driven validation, and emits deterministic JSON for CI.

## Rules

- Support only `uia` and `vision`.
- Treat UIA as the only interactive lane for click, fill, invoke, drag, type,
  and read operations.
- Use vision only for visual waits, screenshots, and visible-proof assertions.
- Do not introduce any automation lane beyond UIA and vision.
- Keep all maps, examples, and diagnostics application-neutral.
- Do not write secrets, runtime config values, OCR text, screenshots, or raw
  evidence into stdout or committed files.

## Commands

Run commands from this skill directory or pass the script path explicitly.

```powershell
python scripts/client_automation_testing.py validate --automation-root <root> --all
python scripts/client_automation_testing.py compile --automation-root <root> --scenario <scenario-yaml>
python scripts/client_automation_testing.py run --automation-root <root> --scenario <scenario-yaml> --environment local
python scripts/client_automation_testing.py run --automation-root <root> --scenario <scenario-yaml> --environment local --live --window-binding-id <binding-id> --feedback-output <map-feedback.json>
python scripts/client_automation_testing.py scan-secrets --automation-root <root> --all
```

Use `validate --ci --coverage-snapshot <snapshot.json>` for CI freshness gates.
The snapshot must match current source hashes and variant identity. Single
scenario snapshots may use top-level `variantProfile`; multi-scenario snapshots
must use `scenarios[]` entries with `scenarioId` and `variantProfile`.

Use `run --fixture <json>` for deterministic execution facts. The fixture is a
JSON object such as:

```json
{
  "steps": {
    "wait-main": { "uia": "coverage-gap", "vision": "pass" }
  }
}
```

Supported UIA fixture statuses are `pass`, `fail`, `coverage-gap`, and
`interactive-gap`. Vision statuses are `pass` and `fail`. A vision pass can only
recover an explicit `fallbackVia: vision` step when the action is visual-proof
safe.

Use `run --live` only when executing a compiled scenario against a bound local
target window. Live mode uses UIA for interaction and writes
`map-feedback.json` when a locator, dynamic state, assertion, or path is not
reliable enough for automation. Mapper consumes that feedback with
`apply-feedback`.

Live mode must not guess a business path silently. If the authored flow is
ambiguous, prefer reviewed flows and locators first, then generated candidates;
stop with a coverage gap when the next step mutates state and the selected path
is not reliable.

Physical mouse and keyboard operations are not performed by this skill. For
declared `right_click`, `double_click`, or `drag` steps, live results may record
that physical input would be required with `physicalInput.used: false` and
`physicalInput.required: true`. That metadata is a coverage signal for map
repair and UIA exposure work, not permission to operate real external input.

## Resources

- `scripts/client_automation_testing.py`: CLI entry point.
- `scripts/client_automation_contracts.py`: shared YAML contract and compiler.
- `scripts/client_automation_coverage.py`: coverage and baseline helpers.
- `scripts/client_automation_boundary.py`: window binding and evidence boundary
  helpers.
- `references/client-automation-testing-design.md`: detailed design.
- `references/client-automation-implementation-plan.md`: implementation plan.

Read the reference design only when changing behavior or resolving an ambiguity.
