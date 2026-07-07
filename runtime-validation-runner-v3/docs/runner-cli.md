# Runner CLI

Status: Draft
Date: 2026-07-06

## Purpose

This document defines the first `runtime-validation-runner-v3` Python runner
CLI shape.

The CLI is intentionally small. It provides enough surface to validate the
bridge contract, support observe-plan-act exploration, run deterministic
scenarios, and export reviewed artifacts.

## Command Set

The first CLI has seven commands:

```text
validate
observe
act
explore
run
export
review
```

## validate

Validate scenario YAML, locator YAML, runtime config, evidence policy, and
review metadata.

Responsibilities:

- Validate schema and `apiVersion`.
- Reject inline secrets.
- Reject unreviewed mutating locators for reviewed scenarios.
- Reject destructive or unrecoverable MVP actions.
- Require cleanup or final-state assertions for write scenarios.
- Validate bridge locator page scope.

## observe

Connect to the local bridge and print the current reduced state.

Responsibilities:

- Authenticate to the local WebSocket + JSON-RPC bridge.
- Call `state` and optionally `tree`.
- Write a local observation artifact.
- Redact restricted values.

## act

Execute one allowlisted action against the bridge.

Responsibilities:

- Resolve exactly one target.
- Check page, visibility, enabled state, bounds, and action allowlist.
- Execute the action.
- Verify the declared postcondition.
- Write a single-step trace.

`act` is the debugging surface for the observe-plan-act loop. It should not run
multi-step scenarios.

## explore

Run a natural-language scenario through the skill/SubAgent observe-plan-act
workflow.

Responsibilities:

- Observe current state.
- Ask the model or SubAgent for one next action.
- Execute through the runner safety gates.
- Observe again and verify.
- Stop on ambiguity, policy violation, failed postcondition, or completion.
- Write a full action trace.

Exploration output is generated draft material, not reviewed CI truth.

## run

Run a deterministic reviewed scenario.

Responsibilities:

- Load scenario, locators, and runtime config.
- Validate before execution.
- Execute step-by-step through the bridge.
- Record result JSON, action trace, and evidence.
- Run cleanup or final-state assertions for write scenarios.

## export

Convert a successful exploration trace into deterministic YAML drafts.

Responsibilities:

- Generate scenario YAML.
- Generate locator YAML suggestions.
- Preserve action reasons and postconditions.
- Mark generated artifacts as `generated`, not `reviewed`.
- Reference restricted evidence without copying raw content into committed
  files.

## review

Promote generated scenario and locator artifacts to reviewed state after both
semantic and deterministic gates pass.

Responsibilities:

- Require a safety-reviewer report with no blocking findings.
- Require a successful trace from `explore` or `run`.
- Require fixture or live bridge proof that every reviewed locator resolves
  uniquely in its declared page scope.
- Validate schema and review metadata.
- Reject inline secrets.
- Verify generated trace provenance.
- Require postconditions for every mutating action.
- Require cleanup or final-state assertions for write scenarios.
- Verify bridge locator page scope.
- Verify locator uniqueness against fixture or live bridge evidence.
- Write `review.state: reviewed`, `reviewer`, and `reviewedAt`.

`review` is the only command that may promote generated artifacts to reviewed
state. Manual YAML edits to `review.state` should fail validation unless the
expected review metadata and deterministic evidence are present.

## Common Options

Expected common options:

```text
--automation-root <path>
--bridge-url ws://127.0.0.1:<port>
--token-env <ENV_NAME>
--scenario <path>
--locators <path>
--runtime-config <path>
--output-dir <path>
--fixture <path>
--json
```

Fixture mode is required for CI before live Qt validation is added.

`--automation-root` points to the consuming application's
`runtime-validation/` directory, not to the v3 runner directory.

Fixture-reviewed scenarios may run in fixture CI. Release or live acceptance
requires a successful live Qt run record for the same reviewed scenario.
