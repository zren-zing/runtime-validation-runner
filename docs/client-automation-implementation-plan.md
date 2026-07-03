# Client Automation Implementation Plan

Status: Draft
Date: 2026-07-01
Related:
- [client-automation-testing-strategy.md](./client-automation-testing-strategy.md)
- [client-automation-testing-design.md](./client-automation-testing-design.md)
- [client-automation-mapper-design.md](./client-automation-mapper-design.md)

## Purpose

This implementation plan turns the UIA-first, vision-fallback design into
concrete work packages. The goal is to complete both skills as full-scope
target-state tools, not as a staged roadmap with partial product behavior.

The plan is application-neutral and must not include product names, executable
names, real window titles, internal endpoints, or consumer rollout status.

## Target Outcome

Completion means the following is implemented and verified:

- One shared schema/compiler package used by both skills.
- Shared coverage engine and baseline comparison used by both skills.
- `client-automation-testing` can validate, compile, and run scenarios through
  UIA with explicit reviewed vision fallback for visual waits/assertions.
- `client-automation-mapper` can discover UIA candidates, discover vision
  candidates, assess UIA coverage, validate vision fallback, diagnose map
  issues, and scrub evidence.
- Mapper can infer business-domain ownership from UIA plus target-window vision
  signals and ask focused review questions instead of requiring manual map
  authoring.
- Testing can select scenarios by mapper-reviewed business domain metadata
  instead of guessing from the current UI.
- CI gates are deterministic and do not depend on gitignored local evidence.
- Raw screenshots, OCR text, UIA dumps, and template crops are restricted by
  default and deleted after runs unless explicit debug retention is enabled.
- Every coverage status, command, and result status has fixture coverage.
- Fallback baseline and waiver artifacts prevent silent automation-health
  regressions.

## Work Packages

### WP1 Shared Contract And Compiler

Owns:

- Pydantic models.
- Generated JSON Schema.
- Scenario, flow, locator, variant, review, coverage, fallback, result,
  `WindowBinding`, `CoverageSnapshot`, `FallbackBaseline`, and `Waiver` schemas.
- Normalized YAML grammar.
- Dry-run compiler from maps to execution IR.
- Driver capability declarations for `uia` and `vision`.
- Shared coverage engine.
- Variant profile resolver.
- Fallback baseline comparator.

Key tasks:

1. Define schema models and generated JSON Schema.
2. Implement schema validation and normalized YAML parsing.
3. Implement dry-run compiler.
4. Implement source hashing for maps.
5. Implement stale `CoverageSnapshot` rejection.
6. Implement variant inheritance and override resolution.
7. Implement coverage evaluation as shared infrastructure.
8. Implement fallback baseline and waiver schemas.
9. Implement per-scenario/per-step fallback identity.

Acceptance tests:

- Golden schema generation tests.
- Valid and invalid YAML fixture tests.
- Dry-run IR golden tests.
- Stale snapshot tests for changed locator, flow, scenario, variant, and window
  binding.
- Variant fixture tests for locale, theme, DPI, and window-size differences.
- Baseline comparison tests for added, removed, moved, reclassified, and renamed
  gaps/fallbacks.

### WP2 Window Binding And Evidence Boundary

Owns:

- `WindowBinding` resolution.
- Target selector resolution.
- Target-window scoping.
- Artifact classes.
- Evidence redaction and deletion policy.
- Secret-safe capture rules.

Key tasks:

1. Resolve and persist `WindowBinding` at run/discovery start.
2. Implement target selector exclusivity for `--exe`, `--process-name`, and
   `--window-binding`.
3. Implement launch and attach resolution.
4. Fail clearly on no-window, multi-window, stale-window, and retitled-window
   ambiguity.
5. Require UIA, vision, screenshots, and result artifacts to reference the same
   binding.
6. Mark raw screenshots, OCR text, template crops, and UIA dumps `restricted`
   by default.
7. Implement sanitized derivative artifact writing.
8. Delete restricted artifacts after CI and normal local runs.
9. Block UIA value capture for password and secure-edit controls.
10. Mask secret-typed regions before screenshots are written.

Acceptance tests:

- Mismatched window binding rejection.
- Selector exclusivity tests.
- Launch and attach success tests.
- No-window and multi-window failure tests.
- Full-desktop capture rejection.
- No secret in UIA dump fixture.
- No secret in screenshot fixture.
- No secret in OCR output fixture.
- CI deletion test for restricted artifacts.

### WP3 Testing Skill

Owns:

- `client-automation-testing validate`.
- `client-automation-testing compile`.
- `client-automation-testing run`.
- `client-automation-testing scan-secrets`.
- Result JSON and stdout summary.
- UIA execution.
- Vision proof fallback execution.
- Runtime config and environment loading.
- Secret reference expansion and zeroization.

Key tasks:

1. Implement command contracts and exit codes.
2. Implement validation using shared schema and coverage snapshot freshness.
3. Implement compile to typed execution IR.
4. Implement UIA driver actions and assertions.
5. Implement vision driver visual waits and assertions only.
6. Reject vision fallback for click, fill, invoke, drag, and type.
7. Implement fallback verdicts, `executionStatus`, `automationHealth`, and
   `ciVerdict`.
8. Emit result JSON with coverage gaps, fallbacks, artifacts, and redaction
   metadata.
9. Load runtime config and resolve `secretRef` values.
10. Zeroize expanded secrets after use.
11. Enforce environment allowlists from scenario and runtime config.
12. Resolve variant profile for validate, compile, and run commands.
13. Include variant profile identity in execution IR, result JSON, coverage
    snapshot validation, and baseline comparison.
14. Implement `scan-secrets` over committed maps, runtime config examples,
    generated summaries, sanitized artifacts, and local evidence when present.

Acceptance tests:

- Each command has success and failure exit-code tests.
- UIA action fixture tests for click, fill, wait, read, screenshot.
- Vision assertion fixture tests for text/template visibility.
- Interactive UIA gap cannot be remediated by vision.
- New fallback introduction fails CI without updated baseline.
- Existing reviewed fallback passes with `automationHealth: known-fallback`.
- Runtime config schema tests.
- Missing secret and inline secret tests.
- Secret zeroization lifecycle tests.
- Environment mismatch tests.
- Variant selection tests for validate, compile, and run.
- Coverage snapshot rejected when variant identity differs.
- `scan-secrets` tests for inline secrets, leaked `secretRef` values,
  restricted artifacts, sanitized artifacts, and clean maps.
- Result/verdict fixture tests for every documented verdict.

### WP4 Mapper Skill

Owns:

- `client-automation-mapper discover-uia`.
- `client-automation-mapper discover-vision`.
- `client-automation-mapper infer-business`.
- `client-automation-mapper validate`.
- `client-automation-mapper assess-uia-coverage`.
- `client-automation-mapper validate-vision`.
- `client-automation-mapper mark-reviewed`.
- `client-automation-mapper doctor`.
- `client-automation-mapper scrub-evidence`.
- Suggestion summary and reviewable diff output.

Key tasks:

1. Implement UIA discovery against `WindowBinding`.
2. Implement target-window visual candidate discovery with local in-memory
   recognition.
3. Persist only minimized vision derivatives by default.
4. Implement business-domain inference from UIA candidates, target-window
   vision candidates, existing map fingerprints, and focused review questions.
5. Implement lane-specific review metadata mutation.
6. Implement UIA coverage assessment and `CoverageSnapshot`.
7. Implement vision fallback validation.
8. Implement doctor recommendations for UIA, vision, review, privacy, and
   stale snapshot failures.
9. Implement evidence hygiene check and delete modes.
10. Implement candidate suggestion summaries.
11. Implement reviewable map diffs that preserve manual edits.
12. Enforce regeneration rules: never delete reviewed locators and never replace
    reviewed UIA locators with vision fallback automatically.
13. Implement variant-aware discovery and validation.

Acceptance tests:

- UIA discovery fixture tests from fake UIA trees.
- Vision discovery fixture tests from target-window screenshots.
- Business inference fixture tests for high-confidence review and
  disambiguation-required states.
- Review mutation tests for `uia`, `vision`, and `flow`.
- Coverage status fixture tests for every status.
- Vision privacy validation tests.
- Evidence scrub check/delete tests.
- Suggestion summary golden tests.
- Manual-edit preservation tests.
- Reviewed locator non-deletion tests.
- Variant-conditioned validation tests.

### WP5 CI And Fixtures

Owns:

- Deterministic CI commands.
- Sanitized committed fixtures.
- Required smoke command definitions, with live-client execution enabled where
  an environment is available.
- Baseline comparison.
- Waiver handling.

Key tasks:

1. Add sanitized fixture format under `scripts/client-automation/fixtures/`.
2. Make PR CI use either regenerated live discovery or sanitized fixtures.
3. Block CI from reading gitignored evidence paths as required inputs.
4. Implement `fallback-baseline.yaml` with per-scenario, per-step, and
   per-variant identity.
5. Implement `waivers.yaml` with owner, reason, expiry, and approved scope.
6. Compare fallback/gap identity, not only counts.
7. Add smoke and flake jobs matching the design smoke matrix.
8. Add sanitized fixture jobs for environments without live clients.

Acceptance tests:

- PR CI passes without local evidence directory.
- CI fails on stale coverage snapshot.
- CI fails on new unapproved fallback.
- CI fails on moved or reclassified fallback even when counts do not change.
- CI fails on expired waiver.
- CI fails when restricted artifacts would be uploaded.
- Smoke matrix asserts expected `executionStatus`, `automationHealth`, and
  `ciVerdict` for all five required scenarios.
- Flake job repeats smoke scenarios and fails when UIA or vision fallback flake
  rate exceeds 2 percent for blocking scenarios.

### WP7 Mapper And Testing Business-Domain Loop

Owns:

- Automatic business-domain inference after manual or automated navigation.
- Human review as confirmation/disambiguation only.
- Scenario selection by business domain.
- Feedback from testing failures back into mapper review questions.

Key tasks:

1. Add `businessDomain` to scenario metadata or policy.
2. Add mapper `infer-business` output with candidates, confidence, evidence,
   alternatives, proposed targets, and review questions.
3. Keep `infer-business` generated until a human confirms or chooses an
   alternative.
4. Add testing `--business-domain` filtering for `validate`, `compile`, and
   `run`.
5. Fail when no scenarios match the requested business domain.
6. Ensure testing never chooses a different business domain from current UI
   state alone.

Acceptance tests:

- Mapper high-confidence inference outputs `review-required`.
- Mapper conflicting signals output `needs-disambiguation`.
- Testing compile filters scenarios by `metadata.businessDomain`.
- Testing compile fails with a structured error when no scenario matches.

### WP6 Documentation And Operator UX

Owns:

- Quickstart.
- Command reference.
- Map authoring guide.
- Review workflow guide.
- CI troubleshooting guide.

Key tasks:

1. Document canonical YAML grammar.
2. Document all command arguments, outputs, and exit codes.
3. Document UIA coverage gap remediation.
4. Document vision fallback review and privacy requirements.
5. Document CI artifact and evidence handling.
6. Document fallback baseline and waiver update process.

Acceptance tests:

- A new user can create a minimal UIA scenario from docs.
- A new user can add a reviewed vision fallback from docs.
- A CI failure can be mapped to a documented remediation.
- A fallback baseline update can be reviewed using documented criteria.

## Dependency Order

1. WP1 shared contract, compiler, coverage engine, variant resolver, and
   baseline comparator.
2. WP2 window binding and evidence boundary.
3. WP4 mapper validation, discovery commands, and coverage snapshot generation.
4. WP3 testing validation and compile commands.
5. WP3 UIA run and vision proof fallback.
6. WP4 doctor, review mutation, suggestion diffs, variant validation, and scrub
   evidence.
7. WP5 CI gates and fixture workflow.
8. WP6 final documentation.

## Required Command Matrix

| Skill | Command | Required before completion |
| --- | --- | --- |
| testing | `validate` | yes |
| testing | `compile` | yes |
| testing | `run` | yes |
| testing | `scan-secrets` | yes |
| mapper | `discover-uia` | yes |
| mapper | `discover-vision` | yes |
| mapper | `infer-business` | yes |
| mapper | `validate` | yes |
| mapper | `assess-uia-coverage` | yes |
| mapper | `validate-vision` | yes |
| mapper | `mark-reviewed` | yes |
| mapper | `doctor` | yes |
| mapper | `scrub-evidence` | yes |

## Baseline And Waiver Artifacts

`fallback-baseline.yaml` is committed with automation maps when visual fallback
is allowed in blocking scenarios.

```yaml
apiVersion: client-automation/v1
kind: FallbackBaseline
metadata:
  app: <app-id>
  owner: <owner-team>
entries:
  RECORDS-SMOKE-001:2:
    scenario: RECORDS-SMOKE-001
    stepId: RECORDS-SMOKE-001:2
    variantProfile: windows-default
    target: records.main.content
    gap: assertion-unobservable
    fallback: vision
    locatorHash: sha256:<hash>
    approvedBy: <reviewer-id>
    approvedAt: 2026-07-01T04:00:00Z
```

`waivers.yaml` is optional and must be time-bound.

```yaml
apiVersion: client-automation/v1
kind: WaiverSet
metadata:
  app: <app-id>
  owner: <owner-team>
waivers:
  WAIVER-001:
    scope:
      scenario: RECORDS-SMOKE-001
      stepId: RECORDS-SMOKE-001:2
      variantProfile: windows-default
    reason: temporary UIA exposure gap
    owner: <owner-team>
    expiresAt: 2026-08-01T00:00:00Z
```

CI fails when a fallback is added, removed, moved, reclassified, renamed, or
applied to an unapproved variant, or covered by an expired waiver without an
approved baseline update.

## Secret Scan Contract

`client-automation-testing scan-secrets` checks:

- Committed maps: `locators.yaml`, `flows.yaml`, `scenarios/*.yaml`,
  `variants.yaml`, `fallback-baseline.yaml`, and `waivers.yaml`.
- Runtime config examples.
- Generated summaries and sanitized artifacts.
- Local evidence when the path exists.

It fails on:

- Inline secret-looking literals.
- Expanded `secretRef` values in any output.
- Secrets in screenshots, OCR derivatives, UIA dumps, or logs.
- Restricted artifacts that would be uploaded.

Exit codes:

- `0`: no findings.
- `1`: secret or restricted-artifact finding.
- `2`: scan configuration error.

## Risk Controls

| Risk | Control |
| --- | --- |
| Vision hides UIA regressions | Separate `executionStatus`, `automationHealth`, and `ciVerdict`; fail new fallback without baseline update. |
| CI depends on local evidence | CI uses live regeneration or sanitized committed fixtures; gitignored evidence is never required. |
| Stale coverage approval | `CoverageSnapshot` includes source hashes, discovery fingerprint, and `WindowBinding`. |
| Screenshot or OCR leakage | Raw evidence is `restricted`, deleted after run, and never uploaded by default. |
| Secret capture | Secure controls are not read, secret regions are masked before capture, secrets are zeroized. |
| Window drift | `WindowBinding` is required across discovery, execution, and artifacts. |
| Review ambiguity | Review metadata is lane-specific: UIA, vision, and flow reviews are separate. |

## Completion Gate

The work is complete only when:

- All commands in the command matrix exist and pass success/failure tests.
- Every coverage status has a fixture.
- Every result status has a fixture.
- Every CI gate has a deterministic exit-code test.
- Restricted artifact deletion is verified.
- No command requires gitignored local evidence for blocking CI.
- The three design docs and this implementation plan agree on scope: only UIA
  and vision are supported.
