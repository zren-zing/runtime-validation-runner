# Client Automation Mapper Design

Status: Draft
Date: 2026-07-01
Related:
- [client-automation-testing-strategy.md](./client-automation-testing-strategy.md)
- [client-automation-testing-design.md](./client-automation-testing-design.md)

## Purpose

`client-automation-mapper` helps consumers create and maintain the maps consumed
by `client-automation-testing`.

The skill is a full-scope map generation and governance assistant for a
UIA-first, vision-fallback automation strategy. It discovers UIA candidates,
discovers visual fallback candidates, validates authored maps, explains coverage
gaps, and prevents silent coverage loss.

This document is application-neutral. It must not contain product names,
repository names, executable names, window titles, or consumer-specific business
terms.

## Target Shape

The mapper supports exactly three automation lanes:

- `uia`: primary lane for stable automation properties.
- `vision`: fallback lane for target-window visual recognition and visible
  proof.
- `pointer`: reviewed OS-input fallback lane for operating a reviewed unique
  vision match when UIA is absent.

The primary goal is:

> Generate and maintain reviewed UIA, vision, and pointer fallback maps so
> authored scenarios can run UIA-first, use vision for visible proof, use
> reviewed pointer only when UIA is absent and fallback safety gates pass, and
> report every missing or weak coverage point with an actionable remediation.

## Scope

In scope:

- `discover-uia`: collect candidate UIA anchors from the target window.
- `discover-vision`: collect target-window visual candidates, text regions, and
  template candidates.
- `infer-business`: infer the business domain of a captured state from UIA
  signals plus target-window vision signals, then emit review questions for
  human confirmation or disambiguation.
- `validate`: schema, semantic, uniqueness, secret, review-state, and fallback
  checks.
- `doctor`: explain why a locator is missing, ambiguous, weak, visually
  unstable, or not fallback-ready.
- `assess-uia-coverage`: evaluate whether authored flows and scenarios can be
  executed and verified through current UIA exposure.
- `validate-vision`: evaluate whether declared vision fallbacks are scoped,
  reviewed, stable, and evidence-safe.
- Local-only target-window evidence.
- Shared contract/compiler package with the testing skill.

Out of scope:

- Hidden application protocol mapping.
- Additional automation channels beyond UIA, vision, and reviewed pointer.
- Network-submitted recognition services.
- Automatic commit or automatic review approval.
- Runtime-only locator guessing that is not written back as reviewable map
  data.
- Unreviewed pointer input as an automatic exploration fallback.

## Workflows

### Starter Workflow

A team writes `locators.yaml`, `flows.yaml`, and at least one scenario by hand.
Mapper validates the maps.

### Assisted Workflow

Mapper discovers UIA anchors, diagnoses locator quality, and assesses UIA
coverage.

### Fallback Workflow

Mapper discovers visual candidates and validates reviewed vision fallback for
targets that UIA cannot cover.

All lanes are part of the target skill, not separate future versions.

## Quickstart

1. Launch the client or provide an executable.

2. Discover UIA candidates:

   ```powershell
   python client-automation/client-automation-mapper/scripts/client_automation_mapper.py discover-uia `
     --exe <client-executable> `
     --window-title <target-window-title> `
     --output scripts/client-automation/evidence/uia-discovery.json
   ```

3. Inspect candidates:

   ```powershell
   python client-automation/client-automation-mapper/scripts/client_automation_mapper.py doctor `
     --discovery scripts/client-automation/evidence/uia-discovery.json `
     --query login
   ```

4. Copy stable anchors into `locators.yaml`.

5. Assess UIA coverage:

   ```powershell
  python client-automation/client-automation-mapper/scripts/client_automation_mapper.py assess-uia-coverage `
     --automation-root scripts/client-automation `
     --scenario scripts/client-automation/scenarios/smoke.yaml `
     --window-binding build/client-automation/<run-id>/window-binding.json `
     --output build/client-automation/<run-id>/coverage-snapshot.json
   ```

6. If UIA coverage is incomplete, discover visual fallback candidates:

   ```powershell
   python client-automation/client-automation-mapper/scripts/client_automation_mapper.py discover-vision `
     --automation-root scripts/client-automation `
     --window-binding build/client-automation/<run-id>/window-binding.json `
     --output build/client-automation/<run-id>/vision-discovery.json
   ```

7. Validate maps and fallbacks:

   ```powershell
   python client-automation/client-automation-mapper/scripts/client_automation_mapper.py validate `
     --automation-root scripts/client-automation
   ```

Expected success:

```text
OK client-automation/v1
locators: 9 checked, 9 unique, 0 weak, 0 unreviewed-blocking
flows: 2 checked
scenarios: 2 checked
uiaCoverage: 8 covered, 1 covered-by-vision-fallback, 0 unresolved
visionFallbacks: 1 reviewed, 0 unsafe
```

## Shared Contract Layer

Mapper and testing share one contract/compiler package.

The shared package owns:

- Pydantic source models.
- Generated JSON Schema.
- `apiVersion` compatibility.
- Locator, flow, scenario, variant, result, coverage, fallback, and
  review-state schemas.
- Dry-run compiler used by mapper validation and testing execution.
- Secret reference model.
- Review-state model.
- Driver capability declarations for `uia` and `vision`.

Mapper must not implement a separate schema interpretation.

## Inputs

Accepted inputs:

- Application executable or attach target.
- Target window title or process name.
- Automation root.
- Authored scenarios, flows, and locators.
- UIA discovery JSON or live target.
- Target-window screenshots for vision discovery.
- Optional existing vision discovery JSON.

The mapper does not accept full-desktop screenshots, network-submitted
recognition output, or hidden application protocol metadata.

## Outputs

Output layout:

```text
scripts/client-automation/
  locators.yaml
  flows.yaml
  scenarios/
    smoke.yaml
  variants.yaml
  evidence/
    uia-discovery.json
    vision-discovery.json
    locator-discovery-summary.json
    coverage-report.json
  fixtures/
    sanitized-uia-discovery.json
    sanitized-vision-discovery.json
```

Required and local files:

| Path | Status | Notes |
| --- | --- | --- |
| `locators.yaml` | required | consumer-owned stable anchors and fallback locators |
| `scenarios/*.yaml` | required | at least one scenario |
| `flows.yaml` | required once `run_flow` is used | authored or assisted |
| `variants.yaml` | optional | required when visual fallback depends on variant |
| `evidence/*.json` | optional local | ignored, not committed |
| `evidence/*.png` | optional local | ignored, not committed |
| `fixtures/*.json` | optional committed | sanitized deterministic CI fixtures |

## Discovery Evidence Storage

Discovery evidence is local by default. Blocking PR CI must either launch the
client and regenerate discovery for the run, or use sanitized committed fixtures
under `scripts/client-automation/fixtures/`. Blocking CI must not depend on
gitignored `scripts/client-automation/evidence/` files.

Rules:

- Stored under `scripts/client-automation/evidence/`.
- Directory must be gitignored before mapper writes evidence.
- Target-window scope only.
- Full desktop capture is forbidden.
- Raw screenshots, OCR text, template crops, and UIA dumps are `restricted` by
  default.
- CI deletes raw restricted artifacts at the end of the run.
- Local runs delete raw restricted artifacts by default unless explicit debug
  retention is enabled.
- `mapper scrub-evidence` deletes discovery evidence, screenshots, OCR text,
  and template candidates.
- Evidence paths may be referenced in review summaries, but raw content is not
  copied into committed YAML.

## Discover UIA

Command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py discover-uia `
  --automation-root scripts/client-automation `
  --exe <client-executable> `
  --window-title <target-window-title>
```

Discovery collects:

- Automation ID.
- Name.
- Role/control type.
- Bounds.
- Visibility.
- Enabled state.
- Text/value where available.
- Parent path.
- Child count.
- Process ID and window title.
- Window handle.
- Root automation fingerprint.
- Window bounds.
- Capture timestamp.

Discovery does not infer business intent. It produces candidates for review.
Secure-edit/password controls are never read through UIA value patterns, and
auth, account, token, and customer-detail screens default to no-persist evidence
mode.

## Discover Vision

Command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py discover-vision `
  --automation-root scripts/client-automation `
  --window-binding build/client-automation/<run-id>/window-binding.json `
  --output scripts/client-automation/evidence/vision-discovery.json
```

Discovery collects target-window scoped candidates:

- Text-region hashes from local in-memory recognition.
- Template candidates.
- Bounding boxes.
- Relative region names.
- Nearby text anchors.
- Confidence score.
- Variant profile context.

Vision discovery does not create trusted locators automatically. It produces
candidate fallback locators that require review.
Raw OCR text is not persisted by default. Persisted discovery output stores only
minimized derivatives: bounding boxes, normalized anchors, confidence, and
non-reversible token hashes. Raw text or crops require explicit debug mode,
`restricted` classification, encryption at rest, and short-lived retention.

## Business Inference

Mapper must minimize manual authoring. After a user or automation navigates to a
client state, mapper combines UIA discovery and target-window vision discovery
to infer which business domain the state belongs to. UIA provides structural
signals such as automation IDs, names, roles, hierarchy, bounds, and selected
navigation controls. Vision provides target-window-only visible text, icon,
region, and layout signals. Neither signal is trusted alone.

Command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py infer-business `
  --automation-root scripts/client-automation `
  --fixture scripts/client-automation/evidence/captured-state.json `
  --output scripts/client-automation/evidence/business-inference.json
```

The command outputs generated candidates, confidence, evidence, proposed
targets, alternatives, and review questions:

```json
{
  "command": "infer-business",
  "status": "review-required",
  "primary": {
    "businessDomain": "<business-domain>",
    "confidence": 0.86,
    "reviewState": "generated",
    "targets": ["<target-key>"],
    "evidence": ["UIA matched <token>", "vision matched <token>"],
    "alternatives": []
  },
  "reviewQuestions": [
    {
      "question": "Confirm captured state belongs to business domain '<business-domain>'.",
      "defaultAnswer": "confirm",
      "options": ["confirm", "choose-alternative", "reject"]
    }
  ]
}
```

When signals conflict or confidence is low, mapper must ask a focused question
instead of guessing:

```json
{
  "status": "needs-disambiguation",
  "reviewQuestions": [
    {
      "question": "Captured state has competing business-domain signals; choose the intended domain.",
      "options": ["<domain-a>", "<domain-b>", "reject"]
    }
  ]
}
```

Review is a confirmation gate, not manual map authoring. The user confirms the
business domain or chooses an alternative; mapper remains responsible for
merging the inferred state into reviewable `pages.yaml`, `locators.yaml`,
`flows.yaml`, and scenario suggestions.

## Locator Quality Model

Each locator receives a stability score from 0 to 100. The score warns locally
and blocks CI only when policy marks the locator as required for a blocking
scenario.

UIA score inputs:

| Signal | Weight |
| --- | --- |
| Unique automation ID | +45 |
| Stable role/control type | +15 |
| Scoped to target window | +10 |
| Visible and non-zero bounds | +10 |
| Stable name fallback | +10 |
| Duplicate candidates | -40 |
| Name-only locator | -20 |
| Regex locator | -15 |

Vision score inputs:

| Signal | Weight |
| --- | --- |
| Stable bounded region | +25 |
| Unique text or template match | +25 |
| Nearby reviewed anchor | +15 |
| Variant profile declared | +10 |
| Stable confidence across captures | +15 |
| Full-window unscoped match | -30 |
| Low contrast or unstable text | -20 |
| Duplicate visual candidates | -40 |

Thresholds:

- `80+`: strong.
- `60-79`: usable with warning.
- `40-59`: weak, local warning.
- `<40`: invalid unless explicitly marked diagnostic-only.

Example locator:

```yaml
apiVersion: client-automation/v1
kind: LocatorSet
metadata:
  app: <app-id>
  owner: <owner-team>

locators:
  login.submit.button:
    intent: Submit the login form.
    uia:
      automation_id: login.submit.button
      role: button
      review:
        state: reviewed
        reviewer: <reviewer-id>
        reviewedAt: 2026-07-01T04:00:00Z
    vision:
      text: Sign in
      region: login.form
      minConfidence: 0.90
      review:
        state: reviewed
        reviewer: <reviewer-id>
        reviewedAt: 2026-07-01T04:00:00Z
        privacy:
          dataClassification: internal
          captureJustification: visible button label proof
          maxRegion: login.form
          ocrAllowed: false
          retentionClass: restricted
```

## Review State

Review state is lane-specific and flow-specific.

Canonical paths:

- `locators.<key>.uia.review`
- `locators.<key>.vision.review`
- `flows.<name>.review`

States:

- `generated`: produced by mapper, not trusted.
- `validated`: schema and semantic checks pass.
- `reviewed`: a human confirmed the locator intent.
- `ci-approved`: allowed in unattended CI.

Policy:

- Local runs may use `generated` and `validated` UIA locators with warnings.
- Screenshot or OCR persistence for unreviewed vision locators is blocked
  unless explicit local debug mode is enabled.
- Blocking CI requires `reviewed` UIA locators.
- Blocking CI requires `reviewed` vision fallback locators when fallback is
  declared.
- `ci-approved` is used only after ownership and SLA are defined.

Review command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py mark-reviewed `
  --automation-root scripts/client-automation `
  --target login.submit.button `
  --lane uia
```

The command prints the target, evidence summary, candidate count, stability
reason, and fallback readiness before modifying metadata.

## Validate

Validation checks:

- Schema and `apiVersion`.
- No inline secrets.
- Secret values use `secretRef` in runtime config.
- No unresolved placeholders.
- Flows reference existing locators.
- Scenarios reference existing flows.
- UIA locators have required fields.
- Vision fallback locators have required region, text/template, confidence, and
  lane-specific review fields.
- Locator uniqueness against discovery data or a live target.
- Duplicate matches fail unless disambiguated.
- Weak scores warn locally.
- `reviewed` state is present for CI-blocking scenarios and fallbacks.

Example output:

```text
WARN_LOCATOR_WEAK login.forgot-password.link score=55 reason="name-only locator"
E_FLOW_TARGET_MISSING flow=authenticate target=login.password.input
E_VISION_FALLBACK_UNREVIEWED target=records.submit.button state=generated
E_SECRET_INLINE scenarios/login.yaml params.password contains literal value; use secretRef.
```

## UIA Coverage Assessment

UIA coverage assessment prevents silent coverage loss when the current client UI
does not expose enough stable automation properties for a flow or scenario.

Command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py assess-uia-coverage `
  --automation-root scripts/client-automation `
  --scenario scripts/client-automation/scenarios/records.yaml `
  --window-binding build/client-automation/<run-id>/window-binding.json `
  --output build/client-automation/<run-id>/coverage-snapshot.json
```

Assessment inputs:

- Authored scenarios.
- Authored flows.
- Authored locators.
- UIA discovery evidence or a live target.
- Testing driver capability declarations.
- Source hashes for locators, flows, scenarios, and variants.
- Window binding and discovery fingerprint.

Assessment checks:

- Every scenario step resolves to a flow or locator.
- Every flow step resolves to a locator.
- Every UIA locator has a live, unique, visible candidate when the step requires
  visible interaction.
- The UIA driver supports the required action for the resolved control type.
- Assertions have an observable UIA proof, such as visible state, enabled state,
  text, value, selection, or existence.
- Declared vision fallback exists and is reviewed when UIA coverage is
  incomplete for a visual wait or assertion.

Coverage statuses:

| Status | Meaning | CI behavior |
| --- | --- | --- |
| `covered` | UIA can locate, act, and verify the step. | pass |
| `covered-by-vision-fallback` | UIA has an assertion/wait gap, but reviewed vision fallback is available. | pass only if baseline allows fallback |
| `locator-missing` | No locator exists for a referenced target. | block |
| `uia-not-exposed` | Locator exists, but no stable UIA candidate is exposed. | block unless reviewed vision fallback exists |
| `uia-ambiguous` | More than one candidate matches without disambiguation. | block |
| `action-unsupported` | UIA cannot perform the requested action on the control. | block |
| `assertion-unobservable` | UIA can act, but cannot verify the expected result. | block unless reviewed vision proof exists |
| `weak-coverage` | Locator is usable but below stability threshold. | warn or block by scenario policy |
| `vision-fallback-missing` | UIA has a gap and no fallback exists. | block |

Example output:

```text
Coverage: failed
Scenario: RECORDS-SMOKE-001
Flow: create_record
Step: 3
Target: records.submit.button
Status: uia-not-exposed
Reason: no unique visible UIA candidate matched locator records.submit.button
Remediation:
  1. Add a stable automation_id and role to the target control, then rerun discover-uia.
  2. If this is a visual wait/assertion and UIA exposure is not feasible, add a reviewed vision fallback with region and text/template anchor.
  3. If this is an interactive action, improve UIA exposure or change the authored flow.
```

Coverage reports must identify the missing position at scenario, flow, step,
target, action, and assertion level. A coverage gap must not be treated as a
passing test or silently removed from the scenario.

`assess-uia-coverage` writes a `CoverageSnapshot` with source hashes and window
binding. Consumers reject stale snapshots when any source hash, discovery
fingerprint, binding, or schema version changes.

## Validate Vision

Command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py validate-vision `
  --automation-root scripts/client-automation `
  --discovery build/client-automation/<run-id>/vision-discovery.json
```

Validation checks:

- Vision fallback locators are target-window scoped.
- Full desktop captures are not referenced.
- Region, text/template, and confidence thresholds are present.
- Variant profile is declared when visual output changes by locale, theme, DPI,
  or window size.
- Fallback locator is reviewed for blocking scenarios.
- Evidence artifacts are ignored by git.
- Raw evidence artifacts are `restricted` by default.
- Sanitized derivative artifacts are the only artifacts eligible for CI upload.
- Vision review metadata includes data classification, capture justification,
  max region, OCR allowance, and retention class.

## Doctor

Doctor is the primary DX surface.

Command:

```powershell
python client-automation/client-automation-mapper/scripts/client_automation_mapper.py doctor `
  --automation-root scripts/client-automation `
  --target login.submit.button
```

Output:

```text
Target: login.submit.button
Status: fallback-ready
UIA:
  AutomationId=login.submit.button Role=Button Score=90
Vision:
  Text=Sign in Region=login.form Score=86
Recommendation:
  Use UIA as primary. Keep reviewed vision fallback for visible-proof recovery.
Why:
  UIA is unique in the target window. Vision fallback is scoped and reviewed.
```

## Variant Model

Variant profiles describe UI conditions that affect locators and evidence.

Variant fields:

- Locale.
- Theme.
- DPI scale.
- Window size.
- Feature flags.
- Tenant mode.
- Optional dialogs.

Variant-scoped locators override default locators. If a locator is not
variant-scoped, it inherits from the default profile.

## Sensitive Data Boundaries

Evidence is local-only by default.

Forbidden in committed output:

- Passwords, tokens, cookies, API keys.
- Real customer identifiers.
- Production endpoints.
- Internal URLs unless approved as non-secret config.
- Raw UIA dumps.
- Raw screenshots.
- OCR text or template extracts containing restricted data.

Defaults:

- Target-window-only discovery.
- No network-submitted recognition.
- No raw screenshot commits.
- No raw OCR text persistence unless explicit debug mode is enabled.
- No UIA value capture for password or secure-edit controls.
- Secret-typed regions are masked before screenshots are written.
- Generated YAML uses placeholders and `secretRef`.

## CLI Contract

| Command | Required args | Optional args | Machine output | Exit codes |
| --- | --- | --- | --- | --- |
| `client-automation-mapper discover-uia` | `--automation-root`, target selector | `--output`, `--fixture` | UIA discovery JSON | `0` pass, `1` discovery error |
| `client-automation-mapper discover-vision` | `--automation-root`, `--window-binding` | `--output`, `--debug-retain-raw` | vision discovery JSON | `0` pass, `1` discovery error, `2` privacy violation |
| `client-automation-mapper infer-business` | `--automation-root`, `--fixture` | `--output` | business inference JSON | `0` review-ready or disambiguation-needed, `1` input error |
| `client-automation-mapper validate` | `--automation-root` | `--scenario`, `--all`, `--ci` | validation JSON | `0` pass, `1` validation error |
| `client-automation-mapper assess-uia-coverage` | `--automation-root`, `--window-binding` | `--scenario`, `--all`, `--output`, `--fixture` | coverage snapshot JSON | `0` covered, `1` unresolved gap, `2` stale input |
| `client-automation-mapper validate-vision` | `--automation-root` | `--discovery`, `--all`, `--ci` | validation JSON | `0` pass, `1` unsafe fallback |
| `client-automation-mapper mark-reviewed` | `--automation-root`, `--target`, `--lane` | `--reviewer`, `--flow` | updated map + review summary | `0` pass, `1` invalid target |
| `client-automation-mapper scrub-evidence` | `--automation-root` | `--check`, `--delete` | hygiene JSON | `0` clean, `1` evidence found |

Target selector is one of `--exe`, `--process-name`, or an existing
`--window-binding`.

## Implementation Structure

- `scripts/client_automation_mapper.py`: stable CLI entry point and command
  dispatch.
- `scripts/mapper/discovery/uia.py`: target-window UIA discovery, candidate
  walking, and selector extraction.
- `scripts/mapper/discovery/vision.py`: target-window visual capture helpers.
- `scripts/mapper/capture/session.py`: manual-navigation plus automatic
  capture-session orchestration.
- `capture-session` records runtime UIA-derived `regions[]` in `pages.yaml`
  for large pages with nested panels, tabs, trees, or detail panes. Region
  hierarchy comes from observed UIA paths and bounds only.
- `scripts/mapper/inference/business.py`: UIA + vision business-domain
  inference and review questions.
- `scripts/mapper/validation/contracts.py`: map contract loading, review-state
  checks, and coverage snapshot helpers.
- `scripts/mapper/hygiene/evidence.py`: evidence traversal and cleanup safety.
- `scripts/mapper/io/files.py`: JSON/YAML/source file helpers.

## Map Diff And Regeneration

Regeneration is limited to discovery summaries, locator suggestions, fallback
suggestions, and reviewable diffs.

Rules:

- Preserve manual edits.
- Never delete reviewed locators.
- Never replace a reviewed UIA locator with vision fallback automatically.
- Mark obsolete candidates in reports, not in committed YAML.
- Emit added, changed, weakened, and fallback-needed suggestions.
- Do not rewrite flows or scenarios without explicit review.

Example summary:

```json
{
  "addedCandidates": ["records.main.content"],
  "fallbackNeeded": [
    {
      "locator": "records.submit.button",
      "reason": "uia-not-exposed",
      "suggestedVisionRegion": "records.form.footer"
    }
  ],
  "weakenedSuggestions": [
    {
      "locator": "login.submit.button",
      "oldScore": 90,
      "newScore": 55,
      "reason": "AutomationId absent in latest discovery; only Name matched"
    }
  ]
}
```

## Compatibility Cookbook

Existing low-level scenario assets may use direct control names in actions.
Compatibility is a classification exercise.

Before:

```yaml
- action: wait_for_control
  name: login.username.input
  timeout_s: 20
```

After `locators.yaml`:

```yaml
locators:
  login.username.input:
    intent: Username field on login form.
    uia:
      automation_id: login.username.input
      role: edit
```

After scenario:

```yaml
- action: wait_visible
  target: login.username.input
  via: uia
  timeout_s: 20
```

Action classification:

| Existing action pattern | Mapper support | Compatibility path |
| --- | --- | --- |
| `wait_for_control` | assisted | convert `name` into locator key |
| `click_control` | assisted | convert `name` into locator key |
| `set_control_value` | assisted | convert `name` into locator key |
| `screenshot` | assisted | map control screenshot target |
| form fill helper | report only | decompose manually into flow |
| visual assertion | assisted | add reviewed vision fallback |
| page-ready helper | report only | flow plus UIA/vision wait |
| diagnostic capture | report only | target-window evidence only |

## CI Gates

| Gate | Command | Behavior |
| --- | --- | --- |
| Mapper validation | `client-automation-mapper validate` | blocks CI for schema/reference/secret errors |
| Locator review | `client-automation-mapper validate --ci` | blocks blocking scenarios with unreviewed locators |
| UIA coverage assessment | `client-automation-mapper assess-uia-coverage --all` | blocks unresolved UIA coverage gaps |
| Vision fallback validation | `client-automation-mapper validate-vision --all` | blocks unsafe or unreviewed fallbacks |
| Weak locator score | `client-automation-mapper validate --ci` | warns or blocks by scenario policy |
| Evidence hygiene | `client-automation-mapper scrub-evidence --check` | blocks if ignored evidence would be committed |
| Stale snapshot | `client-automation-mapper assess-uia-coverage --all --ci` | blocks stale source hashes or window binding |

## Completion Criteria

The mapper is complete only when it supports the full UIA-first plus
vision-proof and reviewed pointer-fallback target shape.

Completion requires:

- Shared schema package is used by mapper and testing.
- `discover-uia` produces stable candidate evidence.
- `discover-vision` produces target-window scoped visual candidates.
- `infer-business` produces business-domain candidates and review questions
  from UIA plus target-window vision signals.
- `validate` checks schema, references, secrets, review state, and fallback
  readiness.
- `assess-uia-coverage` reports UIA gaps with scenario, flow, step, target,
  action, and assertion level detail.
- `validate-vision` blocks unsafe or unreviewed fallback locators.
- `doctor` explains UIA, vision, and pointer fallback issues with actionable
  recommendations.
- `scrub-evidence` prevents local discovery artifacts from entering commits.
- Every documented command has golden tests for success and failure exit codes.
- Every coverage status has a fixture.
- Every CI gate has a deterministic exit-code test.

## Support Model

| Area | Owner |
| --- | --- |
| Shared schema | automation platform |
| Locator review | application team |
| Vision fallback review | application team + automation platform |
| Mapper defects | automation platform |
| Discovery evidence policy | automation platform + security |
| CI triage | application team first, automation platform second |

## Success Metrics

- Time to generate first useful UIA discovery: under 15 minutes.
- Time to produce first reviewed vision fallback: under 30 minutes.
- Time to externalize first scenario: under 1 day.
- Percent of initial locators reviewed: 100 percent before CI blocking.
- Median locator doctor time to actionable recommendation: under 30 seconds.
- Percent of scenario changes requiring runner edits: under 10 percent.
- Percent of unresolved UIA coverage gaps in blocking scenarios: 0.

## Verification Matrix

- Schema tests for locator, flow, scenario, variant, coverage, and fallback
  files.
- Golden discovery tests from fake UIA trees.
- Golden discovery tests from target-window screenshot fixtures.
- Validation tests for undefined locators, duplicate matches, unresolved params,
  inline secrets, unreviewed CI blockers, and unsafe visual fallbacks.
- Coverage report tests for `covered`, `covered-by-vision-fallback`, and
  unresolved gap statuses.
- Doctor output golden tests.
- Secret scanning tests against generated YAML.
- Evidence hygiene tests for ignored discovery files and screenshots.
- Dry-run compatibility tests against the testing shared compiler.

## Required Decisions

1. Confirm mapper supports only `uia`, `vision`, and reviewed fallback
   `pointer` lanes.
2. Confirm Pydantic models are the source of truth shared with testing.
3. Confirm evidence directory and `.gitignore` policy.
4. Confirm locator score thresholds and blocking policy.
5. Confirm UIA coverage gap statuses and CI behavior.
6. Confirm vision fallback review requirements.
7. Confirm initial locator and smoke scenario scope.

## Application-Neutral Documentation Policy

Reusable design docs must use placeholders for consumer-specific details:

- `<app-id>`
- `<owner-team>`
- `<client-executable>`
- `<target-window-title>`
- `<reviewer-id>`

Do not include real product names, repository names, executable names, window
titles, internal endpoints, tenant names, or consumer adoption status.
