# Client Automation Testing Design

Status: Draft
Date: 2026-07-01
Related: [client-automation-testing-strategy.md](./client-automation-testing-strategy.md)

## Purpose

`client-automation-testing` is the execution skill for client automation tests.
It consumes consumer-owned automation maps, compiles scenarios into a typed
execution plan, runs the plan through supported drivers, and writes structured
evidence.

This document is application-neutral. It must not contain product names,
repository names, executable names, window titles, or consumer-specific business
terms.

## Target Shape

The skill is a full-scope execution engine. It keeps the
main multi-driver framework design, but the supported driver set is deliberately
limited to two lanes:

- `uia`: primary driver for locating, acting, waiting, and asserting through
  Windows UI Automation.
- `vision`: fallback driver for visual recognition and visible-proof assertions
  when UIA exposure is missing, weak, or unobservable.

No additional automation lane is part of this design.

The primary goal is:

> Execute reviewed business scenarios through UIA first, use vision as the
> explicit fallback when UIA cannot provide sufficient coverage, and make every
> coverage gap visible in validation, CI, result JSON, and evidence.

## Scope

In scope:

- Consumer-owned `locators.yaml`, `flows.yaml`, and `scenarios/*.yaml`.
- Business-domain scenario selection based on mapper-reviewed domain metadata.
- Shared contract/compiler layer used by both testing and mapper.
- Schema validation and dry-run compilation before execution.
- UIA execution for click, fill, invoke, drag, wait, read, screenshot, and
  visible-state assertions.
- Vision fallback for visual target recognition and visible-proof assertions.
- Explicit UIA-to-vision fallback policy.
- UIA and vision coverage gap reporting for authored scenarios and flows.
- Target-window screenshots and versioned `result.json`.
- Secret reference validation and artifact redaction.
- CI gates for schema, dry-run compilation, UIA/vision coverage, secret scan,
  and evidence hygiene.

Out of scope:

- Hidden application test endpoints.
- Additional automation channels beyond UIA and vision.
- Network-submitted recognition services.
- Implicit runtime fallback that is not declared in maps.
- Replacing application-specific test design with generated guesses.

## Adoption Workflows

### Starter Workflow

Use this when a consumer wants the first useful run.

Required files:

```text
scripts/client-automation/
  locators.yaml
  flows.yaml
  scenarios/smoke.yaml
```

Starter workflow uses UIA only.

### Coverage Workflow

Use mapper coverage assessment to decide whether UIA can cover the authored
flow. If UIA is incomplete, the map must declare the visual fallback target or
assertion explicitly.

Optional files:

```text
scripts/client-automation/
  evidence/
    uia-discovery.json
    vision-discovery.json
```

### Visual Fallback Workflow

Use vision only for visual waits and assertions that cannot be covered by UIA.
Vision is not an unbounded second automation system; it is a reviewed fallback
path with scoped regions, stable text/template anchors, and restricted evidence.

## Quickstart

1. Create `scripts/client-automation/locators.yaml`:

   ```yaml
   apiVersion: client-automation/v1
   kind: LocatorSet
   metadata:
     app: <app-id>
     owner: <owner-team>
   locators:
     login.username.input:
       intent: Login username field.
       uia:
         automation_id: login.username.input
         role: edit
     login.submit.button:
       intent: Login submit button.
       uia:
         automation_id: login.submit.button
         role: button
       vision:
         text: Sign in
         region: login.form
   ```

2. Create `scripts/client-automation/scenarios/smoke.yaml`:

   ```yaml
   apiVersion: client-automation/v1
   kind: Scenario
   metadata:
     id: SMOKE-001
     app: <app-id>
     owner: <owner-team>
     risk: read_only
     allowedEnvironments: [local]
   steps:
     - action: wait_visible
       target: login.username.input
       via: uia
   assertions:
     - type: visible
       target: login.username.input
       via: uia
   ```

3. Validate:

   ```powershell
   python client-automation/client-automation-testing/scripts/client_automation_testing.py validate `
     --automation-root scripts/client-automation `
     --scenario scripts/client-automation/scenarios/smoke.yaml
   ```

4. Run:

   ```powershell
   python client-automation/client-automation-testing/scripts/client_automation_testing.py run `
     --automation-root scripts/client-automation `
     --scenario scripts/client-automation/scenarios/smoke.yaml `
     --environment local
   ```

Expected stdout:

```json
{
  "scenario_id": "SMOKE-001",
  "status": "passed",
  "result_path": "build/client-automation/<run-id>/result.json",
  "artifact_count": 1,
  "error": null
}
```

## Shared Contract Layer

Testing and mapper share one contract/compiler package. The split is not real
without this layer.

The shared package owns:

- Pydantic models as the source of truth.
- Generated JSON Schema for editor and CI use.
- `apiVersion` compatibility policy.
- Scenario, flow, locator, variant, result, coverage, and review-state schemas.
- Secret reference model.
- Compiler from scenario + flows + locators into execution IR.
- Static validator and dry-run planner.
- Driver capability declarations for `uia` and `vision`.
- UIA-to-vision fallback validation.
- `WindowBinding` schema.
- `CoverageSnapshot` schema with source hashes and discovery fingerprints.

Mapper must not implement a separate schema interpretation, and drivers do not
parse YAML directly.

## Consumer-Owned Inputs

Required layout:

```text
scripts/client-automation/
  locators.yaml
  flows.yaml
  scenarios/
    smoke.yaml
  local.example.yaml
```

Optional local evidence:

```text
scripts/client-automation/
  evidence/
    uia-discovery.json
    vision-discovery.json
```

CI artifacts:

```text
build/client-automation/<run-id>/
  window-binding.json
  coverage-snapshot.json
  result.json
  artifacts/
```

`local.yaml`, secrets, screenshots, discovery dumps, CI artifacts, and
environment-specific overlays must be untracked.

Every committed YAML file includes:

```yaml
apiVersion: client-automation/v1
kind: Scenario | FlowSet | LocatorSet | VariantProfile | AutomationConfig
metadata:
  app: <app-id>
  owner: <owner-team>
```

## Scenario Contract

Scenarios describe intent and risk.

```yaml
apiVersion: client-automation/v1
kind: Scenario
metadata:
  id: RECORDS-SMOKE-001
  app: <app-id>
  owner: <owner-team>
  businessDomain: <business-domain>
  risk: read_only
  allowedEnvironments: [local, qa]
  variantProfile: windows-default

defaults:
  via: uia
  fallbackVia: vision

steps:
  - action: run_flow
    flow: authenticate
  - action: wait_visible
    target: records.main.content

assertions:
  - type: visible
    target: records.main.content
```

Rules:

- `via` is explicit for every step or inherited from scenario defaults.
- `metadata.businessDomain` or `policy.businessDomain` links the scenario to
  mapper-reviewed business inference. Testing uses this field when the user asks
  to test a business area rather than a specific scenario file.
- `fallbackVia` is allowed only when the target locator has a reviewed vision
  fallback.
- No implicit fallback is allowed.
- Destructive scenarios are out of scope.
- Unresolved `${...}` placeholders are validation errors.
- Variant profile must be declared for visual assertions and optional-dialog
  behavior.

Scenario policy fields:

```yaml
policy:
  blocking: true
  allowVisualFallback: true
  weakCoverage: warn   # warn | block
  failOnNewFallback: true
```

`failOnNewFallback` means a newly introduced UIA gap cannot pass PR/release CI
only because vision still sees the expected pixels. It requires an updated
reviewed baseline.

## Canonical Map Grammar

The compiler accepts one normalized YAML grammar. Shorthand action syntax is
not part of the contract.

Flow example:

```yaml
apiVersion: client-automation/v1
kind: FlowSet
metadata:
  app: <app-id>
  owner: <owner-team>
flows:
  authenticate:
    review:
      state: reviewed
      reviewer: <reviewer-id>
    steps:
      - action: fill
        target: login.username.input
        value: ${username}
      - action: click
        target: login.submit.button
      - action: wait_visible
        target: records.main.content
```

Locator example:

```yaml
apiVersion: client-automation/v1
kind: LocatorSet
metadata:
  app: <app-id>
  owner: <owner-team>
locators:
  records.main.content:
    intent: Main records content.
    uia:
      automation_id: records.main.content
      role: pane
      review:
        state: reviewed
        reviewer: <reviewer-id>
    vision:
      text: Records
      region: main.content
      minConfidence: 0.90
      review:
        state: reviewed
        reviewer: <reviewer-id>
        privacy:
          dataClassification: internal
          captureJustification: visible page title proof
          maxRegion: main.content.header
          ocrAllowed: false
          retentionClass: restricted
```

Review metadata is lane-specific. A reviewed UIA locator does not imply a
reviewed vision fallback.

## Window Binding

Every discovery, coverage assessment, execution, screenshot, and result artifact
uses a shared `WindowBinding` resolved at the start of the run.

```json
{
  "apiVersion": "client-automation/v1",
  "bindingId": "20260701-120000-window-1",
  "processId": 1234,
  "windowHandle": "0x000A12BC",
  "windowTitle": "<target-window-title>",
  "rootAutomationFingerprint": "sha256:<hash>",
  "bounds": {"x": 0, "y": 0, "width": 1280, "height": 800},
  "capturedAt": "2026-07-01T04:00:00Z"
}
```

UIA and vision drivers reject evidence or candidates whose process, window
handle, root fingerprint, bounds, or capture timestamp do not match the active
binding.

## Compiled Execution IR

The engine compiles maps into a typed intermediate representation.

Example compiled step:

```json
{
  "apiVersion": "client-automation/v1",
  "stepId": "RECORDS-SMOKE-001:2",
  "source": {
    "file": "scripts/client-automation/scenarios/records.yaml",
    "index": 2
  },
  "command": "wait_visible",
  "driver": "uia",
  "fallbackDriver": "vision",
  "windowBindingId": "20260701-120000-window-1",
  "target": {
    "key": "records.main.content",
    "locator": {
      "kind": "uia",
      "automation_id": "records.main.content",
      "role": "pane"
    },
    "fallbackLocator": {
      "kind": "vision",
      "text": "Records",
      "region": "main.content"
    }
  },
  "authority": "ui-visible",
  "wait": {
    "condition": "visible",
    "timeout_s": 30,
    "poll_interval_ms": 200
  },
  "retry": {
    "max_attempts": 1
  },
  "evidencePlan": {
    "on_pass": ["step-summary"],
    "on_fallback": ["target-window-screenshot", "vision-match"],
    "on_fail": ["target-window-screenshot", "locator-candidates"]
  }
}
```

## Driver Model

Core phases:

1. `resolve`: locate a target and return candidate metadata.
2. `act`: perform a UI operation when the driver supports action.
3. `observe`: read UI state, screenshots, text, templates, or visual regions.
4. `assert`: compare observed state with expected state.
5. `wait`: poll a typed condition until ready or timed out.
6. `capture`: write evidence with redaction and provenance.

Supported driver capabilities:

```yaml
driverCapabilities:
  uia:
    actions: [click, fill, invoke, drag, wait_visible, read_text, screenshot_region]
    assertions: [visible, enabled, exists, text_equals, value_equals, selected]
    locatorKinds: [automation_id, name, role, scope]

  vision:
    actions: [wait_visible, assert_text, assert_template, screenshot_region]
    assertions: [visible, text_visible, template_visible]
    locatorKinds: [text, template, region, near_text]
```

Vision may be used for visible recognition and proof. UIA remains the preferred
actuation lane. Vision cannot click, fill, invoke, drag, type, or mutate UI
state. Interactive action gaps are blocking UIA coverage gaps.

## UIA-To-Vision Fallback Policy

Fallback exists to prevent coverage loss when UIA exposure is insufficient.
Fallback is explicit, reviewed, and evidence-producing.

Fallback is allowed when:

- The scenario or target declares `fallbackVia: vision`.
- The target locator has a reviewed `vision` locator.
- Mapper coverage assessment reports one of:
  - `uia-not-exposed`
  - `assertion-unobservable`
  - `weak-coverage`
- The vision driver supports the requested action or assertion.
- The visual locator is scoped to a target-window region.

Fallback is not allowed when:

- UIA succeeds and the step does not request visual proof.
- The vision locator is generated but not reviewed for a blocking scenario.
- The target would require hidden state validation.
- The step is an interactive action such as click, fill, invoke, drag, or type.
- The visual match is outside the target window.
- The fallback would hide a real UIA regression without recording it.

Fallback verdicts:

| UIA result | Vision result | Verdict |
| --- | --- | --- |
| pass | not required | passed |
| pass | pass | passed-with-visual-proof |
| pass | fail | failed-visible-proof |
| coverage-gap | pass | passed-with-visual-fallback |
| coverage-gap | fail | failed-coverage |
| interactive-gap | any | failed-uia-action-required |
| fail | pass | failed-uia-path |
| fail | fail | failed |

Every fallback result records the original UIA status, the vision match, the
fallback reason, and the evidence artifact paths.

Functional status and automation-health status are separate:

- `execution_status`: functional result of the scenario.
- `automation_health`: `healthy`, `known-fallback`, `regressed`, or `blocked`.
- `ci_verdict`: `pass`, `warn`, or `fail`.

New fallback introduction, fallback-count increase, or a new UIA gap sets
`automation_health: regressed` and fails PR/release CI unless an approved
baseline or waiver is updated.

## Vision Evidence Policy

Vision evidence is local and target-window scoped. Raw screenshots, OCR text,
template crops, and UIA dumps are `restricted` by default.

Rules:

- Full desktop capture is forbidden.
- Raw screenshots, OCR text, template crops, and UIA dumps are never uploaded
  by default.
- Artifacts can be downgraded to `safe` only after redaction succeeds and the
  sanitized derivative is written separately.
- CI deletes raw restricted artifacts at the end of the run.
- Local runs delete raw restricted artifacts by default unless explicit debug
  retention is enabled.
- OCR runs in memory by default. Persisted OCR artifacts store only minimized
  derivatives: bounding boxes, normalized anchors, confidence, and
  non-reversible token hashes.
- Network-submitted recognition services are out of scope.
- Visual locators must declare a region or stable relative anchor.
- Generated vision suggestions must be reviewed before blocking CI use.
- Screenshot or OCR persistence for unreviewed vision locators is blocked
  unless explicit local debug mode is enabled.

## Secret Model

Committed files use typed secret references, not inline values.

```yaml
params:
  username:
    secretRef: CLIENT_AUTOMATION_USERNAME
  password:
    secretRef: CLIENT_AUTOMATION_PASSWORD
```

Rules:

- Secret values are never written to maps, result JSON, stdout, screenshots,
  log excerpts, exception messages, or locator evidence.
- Secret-typed values are tainted through expansion and redaction.
- Validation rejects likely inline secrets and any literal value under a
  secret-typed field.
- Secure-edit/password controls are never read through UIA value patterns.
- Auth, account, token, and customer-detail screens default to no-persist
  evidence mode.
- Secret-typed regions are masked before screenshots are written.
- Expanded secret values are zeroized after use.

## Variant Model

Variant profiles describe UI conditions that affect locators and evidence.

```yaml
apiVersion: client-automation/v1
kind: VariantProfile
metadata:
  id: windows-default
locale: en-US
theme: light
dpiScale: 100
windowSize: 1280x800
featureFlags: []
optionalDialogs:
  upgrade.remind_later.button:
    behavior: dismiss_if_visible
```

Locators inherit from a default profile unless they override a variant.

## Result And Evidence Contract

`result.json` is versioned.

Stdout summary fields:

- `scenario_id`
- `status`
- `result_path`
- `artifact_count`
- `interface_error_count`
- `coverage_gap_count`
- `fallback_count`
- `error`

Result JSON:

```json
{
  "apiVersion": "client-automation/v1",
  "runId": "20260701-120000-RECORDS-SMOKE-001",
  "scenarioId": "RECORDS-SMOKE-001",
  "status": "passed-with-visual-fallback",
  "executionStatus": "passed",
  "automationHealth": "known-fallback",
  "ciVerdict": "pass",
  "environment": "local",
  "windowBindingId": "20260701-120000-window-1",
  "startedAt": "2026-07-01T04:00:00Z",
  "finishedAt": "2026-07-01T04:00:15Z",
  "steps": [],
  "assertions": [],
  "fallbacks": [],
  "coverageGaps": [],
  "artifacts": [],
  "diagnostics": {},
  "coverageSnapshot": {
    "path": "build/client-automation/<run-id>/coverage-snapshot.json",
    "fresh": true
  },
  "redaction": {
    "enabled": true,
    "ruleset": "client-automation/v1"
  }
}
```

Every step includes driver, fallback driver, resolved locator, candidate count,
retry history, wait history, source location, fallback reason, and sanitized
error.

Artifact classes:

| Class | May enter result JSON | CI upload default | Retention |
| --- | --- | --- | --- |
| safe | sanitized metadata and path | yes | 14 days |
| sensitive-local | metadata only | no | delete after run unless debug retention is enabled |
| restricted | metadata only | no | delete after run; debug retention requires explicit opt-in |

## Coverage Snapshot Contract

`CoverageSnapshot` is the canonical mapper-to-runner coverage artifact.
Testing may also recompute coverage through the shared package, but it must not
trust stale snapshots.

```json
{
  "apiVersion": "client-automation/v1",
  "snapshotId": "20260701-120000-coverage",
  "windowBindingId": "20260701-120000-window-1",
  "sourceHashes": {
    "locators.yaml": "sha256:<hash>",
    "flows.yaml": "sha256:<hash>",
    "scenarios/records.yaml": "sha256:<hash>",
    "variants.yaml": "sha256:<hash>"
  },
  "discoveryFingerprint": "sha256:<hash>",
  "createdAt": "2026-07-01T04:00:00Z",
  "entries": []
}
```

Validation rejects a snapshot when source hashes, window binding,
discovery fingerprint, or schema version do not match the current run.

## Validation Command

`client-automation-testing validate` checks:

- Schema and `apiVersion`.
- Dry-run compilation to execution IR.
- No unresolved placeholders.
- No inline secrets.
- Scenario references existing flows and locators.
- Selected drivers support required actions and assertions.
- UIA locators are present for primary targets.
- Vision fallback locators are present when `fallbackVia: vision` is declared.
- Vision fallback is reviewed before blocking CI use.
- Coverage snapshot is fresh or coverage is recomputed.
- Variant profile exists.
- Interactive UI actions have UIA coverage.
- Coverage gaps reported by mapper are acknowledged or remediated.
- Result/evidence schemas are current.

Validation does not launch the real client.

Example failure:

```text
E_UIA_ACTION_REQUIRED records.submit.button action=click cannot be remediated by vision.
Fix: improve UIA exposure or change the authored flow.
```

## Coverage Loss Policy

Automation coverage must not disappear silently when UIA exposure is incomplete.
If an authored scenario or flow cannot be located, acted on, or verified through
UIA, the runner records an explicit coverage gap. If a reviewed vision fallback
exists, the runner may continue through the fallback path while preserving the
UIA gap in evidence.

Coverage gap classes:

| Gap | Meaning | Required response |
| --- | --- | --- |
| `locator-missing` | Scenario or flow references a target with no locator. | Add locator or change the flow. |
| `uia-not-exposed` | Locator exists, but the client exposes no stable UIA candidate. | Improve UIA exposure or add reviewed vision fallback. |
| `uia-ambiguous` | Locator matches multiple controls. | Add role, scope, variant, or stronger locator fields. |
| `action-unsupported` | UIA cannot perform the requested action on the resolved control. | Change the UI action model or improve UIA exposure. |
| `assertion-unobservable` | UIA can perform the action but cannot verify the expected result. | Add UIA observable state or reviewed vision proof. |
| `weak-coverage` | UIA works but relies on weak anchors such as name-only matching. | Warn, then tighten locator or add reviewed vision proof for blocking scenarios. |

Required behavior:

- Blocking scenarios fail validation when a coverage gap has no reviewed
  remediation.
- Result JSON records coverage gaps with scenario, flow, step, target, action,
  driver, fallback driver, and assertion authority.
- CI reports coverage gaps separately from test failures and flakes.
- A scenario cannot be deleted or quarantined only because UIA exposure is
  missing; the gap must have an owner and remediation path.
- Approved remediation paths are improving UIA exposure or adding reviewed
  vision fallback for visual waits/assertions.

## CLI Contract

| Command | Required args | Optional args | Machine output | Exit codes |
| --- | --- | --- | --- | --- |
| `client-automation-testing validate` | `--automation-root` | `--scenario`, `--all`, `--ci`, `--coverage-snapshot` | validation JSON | `0` pass, `1` validation error, `2` stale coverage |
| `client-automation-testing compile` | `--automation-root` | `--scenario`, `--all`, `--business-domain`, `--output` | execution IR JSON | `0` pass, `1` compile error |
| `client-automation-testing run` | `--automation-root`, `--environment`, and one of `--scenario` or `--business-domain` | `--runtime-config`, `--output-dir` | result JSON | `0` pass, `1` failed, `2` invalid config |
| `client-automation-testing scan-secrets` | `--automation-root` | `--all` | scan JSON | `0` pass, `1` finding |

Evidence hygiene is owned by `client-automation-mapper scrub-evidence --check`.
Testing CI calls that command instead of defining a separate scrub
implementation.

## Execution Command

```powershell
python client-automation/client-automation-testing/scripts/client_automation_testing.py `
  --automation-root scripts/client-automation `
  --scenario scripts/client-automation/scenarios/records.yaml `
  --environment local `
  --runtime-config scripts/client-automation/local.yaml
```

When a user asks to test a business area, the runner filters scenarios by
reviewed domain metadata instead of guessing from visible UIA state:

```powershell
python client-automation/client-automation-testing/scripts/client_automation_testing.py compile `
  --automation-root scripts/client-automation `
  --all `
  --business-domain <business-domain>
```

If no scenario matches the domain, testing fails with a structured compile
error. It must not silently pick a different business area.

When `run` receives `--business-domain` without `--scenario`, it compiles all
scenarios in the automation root, filters by reviewed business-domain metadata,
and proceeds only when exactly one scenario matches. Multiple matches fail
closed with a structured scenario-selection error.

## Implementation Structure

- `scripts/client_automation_testing.py`: stable CLI entry point and command
  dispatch.
- `scripts/testing/selection/scenarios.py`: scenario loading, structural
  validation, compilation, and business-domain filtering.
- `scripts/testing/execution/fixture.py`: deterministic fixture execution and
  run-result envelopes.
- `scripts/testing/execution/live.py`: live-driver binding by window/process
  metadata.
- `scripts/testing/hygiene/secrets.py`: automation map secret scanning.
- `scripts/testing/common.py`: shared JSON, error, and source-file helpers.

## CI Gates

| Gate | Command | Cadence | Blocks | Owner |
| --- | --- | --- | --- | --- |
| Schema validation | `client-automation-testing validate --all` | every PR | yes | automation owner |
| Dry-run compile | `client-automation-testing compile --all` | every PR | yes | automation owner |
| Secret scan | `client-automation-testing scan-secrets` | every PR | yes | security |
| UIA coverage assessment | `client-automation-mapper assess-uia-coverage --all` | every PR | yes for blocking scenarios | application owner |
| Vision fallback validation | `client-automation-mapper validate-vision --all` | every PR | yes for declared fallback | automation owner |
| Evidence hygiene | `client-automation-mapper scrub-evidence --check` | every PR | yes | automation owner |
| Smoke run | run smoke scenarios | nightly and pre-release | yes for release | application owner |
| Flake report | repeat smoke 3 times | nightly | report, then block if over threshold | automation owner |
| Automation regression baseline | compare fallback/gap counts against baseline | every PR | yes for new unapproved gaps | application owner |

## Real-Client Smoke Matrix

Minimum smoke set:

1. Initial screen reachability through UIA.
2. Authentication plus primary screen reachability through UIA.
3. UIA coverage gap reporting scenario.
4. Vision fallback scenario with target-window evidence.
5. Failure evidence and redaction scenario.

## Anti-Flake Policy

- No arbitrary sleeps in new flows.
- Max action retries: 2, only for declared transient driver failures.
- CI rerun count: 3 for flake classification, not for hiding failure.
- Quarantine TTL: 14 days.
- Quarantined scenario must still run nightly and report.
- Exit quarantine after 10 consecutive clean runs.
- Flake rate over 2 percent for a blocking lane fails release readiness.
- Vision fallback flake rate is tracked separately from UIA flake rate.

## Compatibility From Existing Runners

Compatibility is manual classification plus tooling, not a mechanical
conversion. Existing low-level actions should map to generic UIA actions or
explicit vision fallback.

| Existing action pattern | Destination | Notes |
| --- | --- | --- |
| `launch_app` | core built-in | Retain process launch behavior. |
| `wait_for_window` | core built-in | UIA driver. |
| `wait_for_control` | core built-in | Uses locator map. |
| `click_control` | core built-in | Uses locator map. |
| `set_control_value` | core built-in | Uses locator map. |
| `screenshot` | core built-in | Target-window only. |
| form fill helper | flow | Decompose into UIA steps. |
| visual assertion | vision fallback | Use reviewed region/text/template locator. |
| page-ready helper | flow plus UIA/vision wait | Optional-dialog recovery must be explicit in flow. |
| diagnostic capture | evidence capture | Raw artifacts are restricted by default; sanitized derivatives may be safe. |

Migration steps:

1. Extract hardcoded accessible names into `locators.yaml`.
2. Create `flows.yaml` for smoke and primary reachability.
3. Run `assess-uia-coverage`.
4. Improve UIA exposure where feasible.
5. Add reviewed vision fallback where UIA is not feasible.
6. Run equivalent scenarios through the new contract and compare against the
   existing validation baseline where applicable.
7. Compare result status, artifacts, coverage gaps, fallbacks, and failure
   evidence.
8. Retire superseded validation paths only after documentation points to the
   new contract.

## Completion Criteria

Both skills are considered complete only when the full target shape is
available, not when only a subset is available.

Completion requires:

- Shared schema and compiler are implemented once and used by both skills.
- UIA execution is available for all supported core actions.
- Vision fallback is available for declared visual waits and assertions.
- Mapper can discover UIA anchors, discover vision candidates, validate maps,
  diagnose failures, assess coverage, and validate fallback readiness.
- CI can block unreviewed or unresolved coverage gaps.
- Result JSON and artifacts expose UIA status, fallback status, evidence, and
  redaction state.
- Documentation and quickstart describe UIA-first plus vision-fallback behavior.
- Every documented CLI command has golden tests for success and failure exit
  codes.
- Every coverage status has a fixture.
- Every CI gate has a deterministic exit-code test.

## Support Model

| Area | Owner | Default SLA |
| --- | --- | --- |
| Schema evolution | automation platform | review within 2 working days |
| Consumer maps | application team | same day for blocking CI |
| UIA coverage gaps | application team first, automation platform second | same day for release blockers |
| Vision fallback evidence policy | automation platform + security | quarterly review |
| CI triage | application team first, automation platform second | same day for release blockers |
| Artifact retention | automation platform + security | quarterly review |

## Success Metrics

- Time to externalize first scenario: under 1 day.
- Percent of scenario changes requiring runner edits: under 10 percent.
- UIA coverage gap diagnosis time: under 15 minutes.
- Median vision fallback review time: under 15 minutes.
- Flake rate: under 2 percent for blocking scenarios.
- Median failure diagnosis time: under 30 minutes.
- Successful smoke runs per week: at least 10 before cutover.

## Required Decisions

1. Confirm Pydantic as source of truth with generated JSON Schema.
2. Confirm supported drivers are only `uia` and `vision`.
3. Confirm UIA-first and explicit vision-fallback policy.
4. Confirm vision evidence privacy and artifact retention rules.
5. Confirm UIA coverage gap classes and blocking policy.
6. Confirm initial smoke scenarios and owner.

## Application-Neutral Documentation Policy

Reusable design docs must use placeholders for consumer-specific details:

- `<app-id>`
- `<owner-team>`
- `<client-executable>`
- `<target-window-title>`
- `<environment-name>`

Do not include real product names, repository names, executable names, window
titles, internal endpoints, tenant names, or consumer adoption status.
