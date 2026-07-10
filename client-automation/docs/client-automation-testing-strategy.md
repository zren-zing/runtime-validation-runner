# Client Automation Testing Strategy

This document defines a reusable strategy for client-side automation testing.
It is intentionally application-neutral: no product names, executable names,
window titles, repository names, or consumer-specific business terms belong in
this document.

## Problem Statement

Client automation becomes hard to reuse when the runner contains application
selectors, business flows, labels, or special-case behavior. That coupling makes
each new application require runner code changes instead of configuration and
reviewed automation maps.

Coverage can also be lost when the client UI does not expose enough stable UIA
properties. The strategy must make those gaps visible and provide a reviewed
fallback path instead of silently dropping scenarios.

The reusable model separates:

- Scenario intent.
- Flow definitions.
- Locator maps.
- Driver implementations.
- Coverage assessment.
- Evidence and result contracts.

## Direction

Provide two separate skills:

1. `client-automation-testing`
2. `client-automation-mapper`

`client-automation-testing` executes scenarios. `client-automation-mapper`
helps consumers generate, validate, and maintain the automation maps consumed
by the testing skill.

The main framework remains multi-driver in shape: scenarios compile into a
typed execution IR, and drivers declare capabilities. The supported driver
lanes are deliberately limited to:

- `uia`: primary driver.
- `vision`: reviewed recognition and visible-proof driver.
- `pointer`: reviewed OS-input fallback driver.

No other automation channel is part of this strategy.

## Skill Responsibilities

### client-automation-testing

This skill is the execution engine. It should remain generic and reusable.

Responsibilities:

- Load consumer-owned automation maps.
- Execute scenarios and flows.
- Compile scenario + flow + locator maps into typed execution IR.
- Route UI actions to `uia`, visual waits/assertions to reviewed `vision`,
  and reviewed pointer fallback only when strict preconditions are met.
- Capture target-window screenshots, result JSON, diagnostics, and redacted
  evidence.
- Report UIA coverage gaps, fallback usage, and UIA remediation requirements.
- Keep scenario contracts stable when locator implementations change.

It must not contain application-specific business flows, locator names, UI
labels, product terminology, executable paths, window titles, or hidden
application protocols.

### client-automation-mapper

This skill helps consumers create and update maps used by the testing skill.

Responsibilities:

- Discover UI structure through UIA.
- Discover target-window visual fallback candidates.
- Generate candidate `locators.yaml` entries.
- Validate authored `locators.yaml`, `flows.yaml`, and `scenarios/*.yaml`.
- Assess whether UIA can cover authored flows and scenarios.
- Validate whether vision and pointer fallback are reviewed, scoped, and
  evidence-safe.
- Explain missing, ambiguous, weak, or fallback-needed locators.
- Produce UIA remediation requirements so consumers can choose to improve UIA
  instead of relying on fallback.
- Keep generated maps editable, reviewable, and version-controlled by the
  consuming application.

The mapper produces maps and coverage reports. The testing skill consumes maps
and executes tests.

## Consumer-Owned Automation Map

Each consuming application owns its adaptation files. A recommended layout is:

```text
scripts/client-automation/
  locators.yaml
  flows.yaml
  variants.yaml
  scenarios/
    login.yaml
    create-record.yaml
  README.md
```

The reusable skills provide the runner, contract, compiler, validation, and
driver protocols. The consuming application provides the maps.

## Scenario, Flow, Locator Separation

Scenarios express business intent, not low-level UI selectors.

Example scenario:

```yaml
apiVersion: client-automation/v1
kind: Scenario
metadata:
  id: RECORDS-CREATE-001
  app: <app-id>
  owner: <owner-team>
defaults:
  via: uia

steps:
  - action: run_flow
    flow: create_record
    params:
      name: automation-test-record

assertions:
  - type: text_visible
    target: records.created.label
    fallbackVia: vision
```

The flow defines how the operation is performed:

```yaml
apiVersion: client-automation/v1
kind: FlowSet
metadata:
  app: <app-id>
  owner: <owner-team>
flows:
  create_record:
    review:
      state: reviewed
      reviewer: <reviewer-id>
    steps:
      - action: click
        target: records.create.button
        fallbackVia: pointer
      - action: fill
        target: records.name.input
        value: ${name}
        fallbackVia: pointer
      - action: click
        target: records.submit.button
      - action: wait_visible
        target: records.created.toast
```

The locator file defines how each target is resolved by supported drivers:

```yaml
apiVersion: client-automation/v1
kind: LocatorSet
metadata:
  app: <app-id>
  owner: <owner-team>
locators:
  records.create.button:
    uia:
      automation_id: records.create.button
      role: button
    vision:
      text: Create
      region: top-toolbar
      minConfidence: 0.94
    pointer:
      operation: click
      source: vision
      reviewState: generated
      preconditions:
        requireReviewedVision: true
        requireUniqueMatch: true
        recaptureBeforeAction: true
      postconditions:
        target: records.name.input
        assertion: visible
    uiaRemediation:
      required:
        AutomationId: records.create.button
        ControlType: Button
        Name: Create
        enabled: true
        visible: true
        bounds: non-empty target-window bounds
        patterns:
          - InvokePattern

  records.name.input:
    uia:
      automation_id: records.name.input
      role: edit
    vision:
      near_text: Name
      region: records.form
      minConfidence: 0.94
    pointer:
      operation: fill
      source: vision
      reviewState: generated
      preconditions:
        requireReviewedVision: true
        requireUniqueMatch: true
        recaptureBeforeAction: true
      postconditions:
        target: records.name.input
        assertion: value_equals
    uiaRemediation:
      required:
        AutomationId: records.name.input
        ControlType: Edit
        Name: Name
        enabled: true
        visible: true
        bounds: non-empty target-window bounds
        patterns:
          - ValuePattern
          - TextPattern
```

This keeps business scenarios stable. UI changes should usually require updates
to flows or locators, not every scenario.

## Driver Strategy

The testing skill supports three driver lanes: `uia`, `vision`, and `pointer`.
UIA remains primary. Fallback lanes do not promise perfect correctness when UIA
is absent; they are reviewed, evidence-backed ways to keep specific targets
operable while the UIA gap remains visible.

### UIA Primary Lane

Use `uia` for real UI interaction when the client exposes stable accessibility
properties.

UIA is preferred because it can provide stable control identity, roles,
visibility, enabled state, values, and text where those properties are exposed.

### Vision Recognition And Proof Lane

Use `vision` when UIA cannot provide enough coverage for a reviewed target or
assertion.

Vision is allowed only when:

- UIA coverage assessment reports a gap.
- The target has a reviewed vision locator.
- The visual locator is scoped to the target window and a stable region.
- The visual match is unique within the scoped region.
- The match meets the configured minimum confidence.
- The fallback records evidence and does not hide the UIA gap.

Vision is recognition and proof. It may support visual waits, assertions, and
pointer targeting, but it is not by itself an OS-input action lane.

### Pointer Fallback Workflow

Use `pointer` only when UIA is absent for a reviewed target/action and reviewed
vision recognition can identify a unique target-window match. Pointer fallback
uses OS input to operate the UI at the recognized point; it is never silent and
must be visible in validation, CI, result JSON, and evidence.

Pointer fallback is allowed only when all of these are true:

- UIA coverage assessment reports the target/action gap.
- The target has reviewed or `ci-approved` fallback metadata.
- The target window binding is present and matches the current capture.
- Reviewed vision recognition finds exactly one scoped match.
- The match meets the configured minimum confidence.
- The runner recaptures immediately before the pointer action.
- The postcondition is verified after the action.
- Failure at any precondition or postcondition fails closed.

Pointer fallback must not operate against the full desktop, an active screen, an
unbound window, multiple candidate matches, stale evidence, or an unreviewed
generated locator.

## UIA Coverage And Fallback

The mapper assesses whether UIA can locate, act, and verify each authored flow
or scenario step.

If UIA coverage is sufficient, the testing skill executes through UIA.

If UIA coverage is incomplete, the system must do one of two things:

1. Improve UIA exposure and keep the step in the UIA lane.
2. Add reviewed `vision` recognition and, only where needed, reviewed `pointer`
   operation fallback and record the fallback in results.

If an interactive action cannot be performed through UIA and the strict pointer
fallback contract is not satisfied, the scenario is blocked until UIA exposure
or the authored flow is fixed.

The system must not delete, quarantine, or silently skip a scenario only because
UIA exposure is missing.

The mapper also produces a UIA remediation report for every target/action that
needs fallback. The report must list the UIA contract required to remove the
fallback:

- `AutomationId`
- `ControlType`
- `Name`
- Enabled state
- Visible state
- Non-empty target-window bounds
- Required patterns such as `InvokePattern`, `ValuePattern`, `TextPattern`,
  `SelectionItem`, `ExpandCollapse`, `Grid`, and `Table` where applicable

Coverage states include:

- `covered`
- `covered-by-vision-fallback`
- `covered-by-pointer-fallback`
- `locator-missing`
- `uia-not-exposed`
- `uia-ambiguous`
- `action-unsupported`
- `assertion-unobservable`
- `weak-coverage`
- `vision-fallback-missing`
- `pointer-fallback-missing`
- `uia-remediation-required`

## Mapper Workflow

The mapper skill should support workflows like:

```powershell
client-automation-mapper discover-uia `
  --exe <client-executable> `
  --window-title <target-window-title> `
  --output scripts/client-automation/evidence/uia-discovery.json
```

```powershell
client-automation-mapper assess-uia-coverage `
  --automation-root scripts/client-automation `
  --scenario scripts/client-automation/scenarios/create-record.yaml `
  --window-binding build/client-automation/<run-id>/window-binding.json `
  --output build/client-automation/<run-id>/coverage-snapshot.json
```

```powershell
client-automation-mapper discover-vision `
  --automation-root scripts/client-automation `
  --window-binding build/client-automation/<run-id>/window-binding.json `
  --output build/client-automation/<run-id>/vision-discovery.json
```

```powershell
client-automation-mapper validate `
  --automation-root scripts/client-automation `
  --scenario scripts/client-automation/scenarios/create-record.yaml
```

Generated files are source artifacts: reviewed, edited, committed, and
maintained by the consuming application.

## Why This Split

Keeping execution and mapping separate avoids turning one skill into an
application-specific automation system.

Benefits:

- The testing engine remains reusable.
- Consumer differences stay in consumer-owned maps.
- UIA is the primary automation lane.
- Vision provides reviewed recognition and proof when UIA exposure is
  insufficient.
- Pointer provides a reviewed, fail-closed OS-input fallback only when scoped
  vision recognition and postcondition verification make the action reviewable.
- Generated locator and fallback drafts become reviewable YAML instead of
  hidden runtime guesses.
- Coverage gaps are visible in validation, CI, result JSON, and evidence.

## Application-Neutral Documentation Policy

Reusable skill documents must not include:

- Real product or consumer names.
- Repository names.
- Executable names.
- Window titles.
- Real business entity names.
- Internal endpoints or tenant names.
- Consumer adoption or rollout status.

Use placeholders such as `<client-executable>`, `<target-window-title>`,
`<app-id>`, and generic examples such as `records.create.button`.
