---
name: client-automation-testing
description: Use when validating, compiling, running, or secret-scanning client automation scenarios; when working with locators.yaml, flows.yaml, scenarios/*.yaml, coverage snapshots, runtime config, result JSON, CI validation gates, fixture runs, live runs, UIA-first execution, reviewed vision proof fallback, or reviewed pointer fallback.
---

# Client Automation Testing

Use this skill to operate the execution side of the client automation contract.
It consumes authored maps and scenarios, compiles them to an execution IR, runs
fixture-driven validation, and emits deterministic JSON for CI.

## Rules

- Support only `uia`, `vision`, and reviewed `pointer` fallback.
- Do not use bridge drivers, hidden application endpoints, hidden protocols,
  debug-only hooks, or source inspection to infer business paths or locators.
- Treat UIA as the primary interactive lane for click, fill, invoke, drag,
  type, and read operations.
- For every executable action, try UIA capabilities and target-window message
  execution before reporting an input coverage gap.
- Do not call UIA wrapper mouse helpers such as `Click`, `RightClick`, or
  `DoubleClick` as a safe path; even with `simulateMove=false`, they may still
  operate the user's real mouse.
- Do not perform real physical mouse or keyboard input from this skill. When
  UIA/window-message execution is unavailable, record `physicalInput.required`
  or use a reviewed `fallbackVia: pointer` lane that is bound to the target
  window, backed by reviewed vision recognition, and fail-closed.
- Use vision only for visual waits, target-window screenshots, and
  visible-proof assertions, or as the reviewed recognition source for pointer
  fallback.
- Use pointer only as an explicit `fallbackVia: pointer` lane for click, fill,
  drag, type, right_click, and double_click. Never use `via: pointer`, never use
  pointer for invoke/read/assert/wait/screenshot, and never bypass review gates.
- Scope every live vision screenshot, crop, OCR source, and target match to the
  bound application window. Never capture the full desktop or active screen.
- Do not introduce any automation lane beyond UIA, vision, and pointer.
- Keep all maps, examples, and diagnostics application-neutral.
- Do not write secrets, runtime config values, OCR text, screenshots, or raw
  evidence into stdout or committed files.
- Do not silently infer a business path from the currently visible UI. Use
  mapper-reviewed metadata, or fail closed and hand the gap to mapper.

## Do Not Use This Skill When

- The task is to discover new UIA locators, visual fallback candidates, dynamic
  states, or business-domain ownership. Use `client-automation-mapper`.
- The user asks from the testing surface to generate, build, map, or refresh a
  map for an already-running client. Handoff to `client-automation-mapper` and
  make `capture-session --ready-confirm --capture-unchanged --capture-visual`
  the first-priority workflow; do not substitute a one-shot `discover-uia`
  capture unless the user explicitly confirms single-state scope.
- The requested strategy requires bridge hooks, hidden endpoints, protocol
  drivers, source scanning, full-desktop screenshots, or physical input as the
  default path. Those are outside this skill.
- The map is not reviewed enough to mutate application state reliably. Ask
  mapper to repair or capture the missing state first.

## Commands

Run commands from this skill directory or pass the script path explicitly.

```powershell
python scripts/client_automation_testing.py validate --automation-root <root> --all
python scripts/client_automation_testing.py compile --automation-root <root> --scenario <scenario-yaml>
python scripts/client_automation_testing.py compile --automation-root <root> --all --business-domain <domain>
python scripts/client_automation_testing.py run --automation-root <root> --scenario <scenario-yaml> --environment local
python scripts/client_automation_testing.py run --automation-root <root> --business-domain <domain> --environment local
python scripts/client_automation_testing.py run --automation-root <root> --scenario <scenario-yaml> --environment local --live --window-binding-id <binding-id> --feedback-output <map-feedback.json>
python scripts/client_automation_testing.py scan-secrets --automation-root <root> --all
```

Use `validate --ci --coverage-snapshot <snapshot.json>` for CI freshness gates.
The snapshot must match current source hashes and variant identity. Single
scenario snapshots may use top-level `variantProfile`; multi-scenario snapshots
must use `scenarios[]` entries with `scenarioId` and `variantProfile`.

Use `run --fixture '<json>'` for deterministic execution facts. The CLI expects
inline JSON text, not a file path. `examples/fixture-run.json` shows the JSON
shape.

```json
{
  "steps": {
    "wait-main": { "uia": "coverage-gap", "vision": "pass" },
    "press-submit": {
      "uia": "interactive-gap",
      "pointer": {
        "status": "pass",
        "uniqueMatch": true,
        "confidence": 0.95,
        "preActionRecapture": "pass",
        "postcondition": "pass"
      }
    }
  }
}
```

Supported UIA fixture statuses are `pass`, `fail`, `coverage-gap`, and
`interactive-gap`. Vision statuses are `pass` and `fail`. A vision pass can only
recover an explicit `fallbackVia: vision` step when the action is visual-proof
safe. Pointer facts can only recover an explicit `fallbackVia: pointer` step
when the UIA status is `coverage-gap` or `interactive-gap`, the pointer lane is
reviewed by contract, the match is unique, confidence is at least `0.9`, the
pre-action recapture passes, and the postcondition passes.

Use `--business-domain <domain>` when the request names a business area instead
of a specific scenario. The domain must come from mapper-reviewed scenario
metadata or policy. If nothing matches, fail with a structured compile error
rather than guessing from the current UI.

Use `run --live` only when executing a compiled scenario against a bound local
target window. Live mode uses UIA for interaction and writes
`map-feedback.json` when a locator, dynamic state, assertion, or path is not
reliable enough for automation. When a step declares reviewed
`fallbackVia: pointer`, live mode may use a pointer driver only after UIA
reports `physical-input-required` and the pointer driver proves the same
fail-closed gates as fixture mode.

Testing-to-mapper handoff rules:

- If the user asks testing to generate a map for an already-running client,
  stop testing execution and ask mapper to run an operator-confirmed
  `capture-session`. Keep asking for the next prepared state until the operator
  says the map is complete.
- If `--business-domain` has no unique mapper-reviewed scenario match, stop and
  ask mapper to run `infer-business`.
- If CI freshness needs proof, use mapper `assess-uia-coverage`, then feed the
  resulting snapshot into `validate --ci --coverage-snapshot <snapshot.json>`.
- If live feedback contains `requestedMapperAction: "capture-state"`, ask
  mapper to capture that dynamic state. Otherwise use mapper `apply-feedback`
  to generate a reviewable map patch.
- If live execution reports physical input required and no reviewed pointer
  fallback is available, treat it as a coverage gap for mapper or the
  application owner, not as permission to operate the user's mouse or keyboard
  out of band.

Live mode must not guess a business path silently. If the authored flow is
ambiguous, prefer reviewed flows and locators first, then generated candidates;
stop with a coverage gap when the next step mutates state and the selected path
is not reliable.

Physical mouse and keyboard operations are outside this skill's execution path.
For every executable step, live mode must first attempt UIA Pattern execution
or target-window message execution. Only when that layer is unavailable may a
reviewed pointer fallback run. If the pointer contract is missing or fails its
gates, results record `physicalInput.used: false` and
`physicalInput.required: true`. That metadata is a coverage signal for map
repair or UIA exposure work; it is not permission to operate real external
input.

## Resources

- `scripts/client_automation_testing.py`: CLI entry point.
- `scripts/testing/selection/`: scenario loading, compilation, and
  business-domain filtering.
- `scripts/testing/execution/`: fixture and live execution.
- `scripts/testing/hygiene/`: secret scanning.
- `scripts/testing/common.py`: shared I/O and error helpers.
- `scripts/client_automation_contracts.py`: shared YAML contract and compiler.
- `scripts/client_automation_coverage.py`: coverage and baseline helpers.
- `scripts/client_automation_boundary.py`: window binding and evidence boundary
  helpers.
- `references/execution-boundaries.md`: durable execution boundary reference.
- `checklists/live-run-readiness.md`: operator checklist for live runs.
- `examples/minimal-scenario.yaml`: UIA-only scenario example.
- `examples/fixture-run.json`: deterministic fixture facts for `run --fixture`.
- `templates/scenario.yaml`: UIA-only starter scenario.
- `templates/vision-fallback-scenario.yaml`: opt-in reviewed vision fallback
  scenario shape.
- `templates/local.example.yaml`: local runtime config example.

Use the local reference, checklist, example, and template files for repeated
operational guidance.
