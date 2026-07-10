# Implementation Plan Adversarial Review

Status: Blocking findings found
Date: 2026-07-06

## Summary

Three read-only SubAgents reviewed `runtime-validation-runner-v3` from
architecture, security, and test-plan perspectives. The current
`implementation-plan.md` is not ready for execution.

The main issue is that the plan describes the right target architecture, but
several tasks only implement happy-path stubs. Those stubs do not enforce the
review, safety, evidence, live-validation, and action-gating decisions recorded
in `decisions.md`.

## Blocking Findings

### 1. `explore` and `run` are not implemented

The CLI contract lists `explore` and `run` as core commands, but the plan never
adds work packages that implement them. Without those commands, v3 cannot
produce a real observe-plan-act trace, execute reviewed scenarios, or create
the live Qt success record required by the acceptance model.

Required fix:

- Add explicit `explore` task with trace output, ambiguity handling, one-step
  planning, policy checks, and fixture tests.
- Add explicit `run` task that loads reviewed scenario + locator + runtime
  config, executes steps, records result JSON, runs cleanup/final assertions,
  and supports fixture/live backend selection.

### 2. Review promotion is bypassable

The planned `review` implementation only checks whether files exist. It does
not parse structured safety reports, verify successful traces, validate locator
uniqueness proof, stamp `reviewedAt`, or rewrite scenario/locator metadata.

Required fix:

- Define structured safety-reviewer report schema.
- Define structured trace schema with `status: passed`, run id, scenario id,
  and artifact hashes.
- Define structured uniqueness proof with `proofMode: fixture | live`.
- Require report, trace, and proof hashes to match the scenario/locator content.
- Reject empty, forged, failed, or mismatched artifacts.
- Write `review.state: reviewed`, `reviewer`, `reviewedAt`, proof mode, and
  evidence hashes only from the runner `review` command.
- Add tests for missing individual gates, failed traces, forged reports, manual
  YAML promotion, and fixture evidence used as release proof.

### 3. Validation scope is too small

The plan validates only API version, kind, inline-secret heuristics, and page
scope. It does not enforce the documented contract for reviewed mutating
locators, write cleanup/final-state assertions, scenario-owned test data,
runtime config, evidence policy, or review metadata.

Required fix:

- Make `validate` accept `--automation-root`, `--scenario`, `--locators`, and
  `--runtime-config`.
- Cross-validate scenario, locators, runtime config, and evidence policy.
- Add tests for generated locator used in reviewed mutating scenario, missing
  test data ownership, missing cleanup/final-state assertion, invalid review
  metadata, missing secretRef resolution, and unsafe evidence policy.

### 4. `act` does not really execute an action

The planned `Runner.act()` only finds an element by treating the logical target
as a raw `testId`, checks visible/enabled, and records success. It does not load
locator YAML, dispatch bridge action methods, enforce per-role action
allowlists, or verify postconditions.

Required fix:

- Resolve logical target through locator YAML.
- Add explicit fixture/live bridge action methods: `click`, `type`, `focus`,
  `select`, `toggle`.
- Require expected page, unique target, visible/enabled state, bounds, role
  action allowlist, and explicit postcondition.
- Add tests for invisible, disabled, ambiguous, wrong-page, disallowed action,
  missing postcondition, and failed postcondition.

### 5. Cleanup policy contradicts validation

The scenario contract uses `delete_if_exists` in cleanup, while the plan
globally forbids `delete_if_exists`. That makes compliant write scenarios
impossible.

Required fix:

- Separate normal business steps from cleanup steps.
- Allow `delete_if_exists` only inside `cleanup` blocks.
- Require scenario-owned test data predicates for cleanup deletes.
- Add tests for blocked unowned cleanup and allowed owned cleanup.

### 6. Secret handling is heuristic

The plan treats fields as secret only when target names contain tokens such as
`password`, `token`, `secret`, or `key`. This misses non-obvious sensitive
fields and does not verify runtime config references.

Required fix:

- Mark sensitive locators structurally in locator metadata.
- Require secret values to use `secretRef` when target locator is sensitive.
- Resolve `secretRef` against runtime config.
- Ensure resolved secrets never enter trace, evidence, logs, screenshots, or
  exported YAML.
- Add tests for non-obvious sensitive fields, missing secret refs, and
  redaction.

### 7. Evidence policy is aspirational

The plan only creates directories and writes trace entries verbatim. It does not
define sanitized vs restricted artifacts, retention, purge, or redaction.

Required fix:

- Define an evidence bundle format:
  - `summary.json` sanitized
  - `restricted/` local-only raw artifacts
  - `sanitized/` uploadable derivatives
- Add retention and purge behavior.
- Ensure exported/reviewed artifacts reference restricted evidence without
  embedding raw content.
- Add tests proving raw screenshots, tree dumps, property dumps, and logs do not
  enter committed YAML or review output.

### 8. Bridge security requirements are not testable

The C++ skeleton ignores token and port. The live client accepts arbitrary URLs.
There are no tests for token, loopback binding, stale session, wrong window, or
release-build exclusion.

Required fix:

- Require exact loopback hosts: `127.0.0.1` and `::1`.
- Reject non-loopback bridge URLs in the Python client.
- Require server-side auth before any JSON-RPC method.
- Include bridge session and window binding in every action.
- Add token/session expiry requirements.
- Add release-build checks proving bridge symbols are absent or disabled.

### 9. CLI contract and plan diverge

Docs say commands use consumer-owned `--automation-root`, but plan commands use
ad hoc paths and do not consistently resolve scenarios, locators, runtime
config, output directories, fixture backend, or live backend from that root.

Required fix:

- Normalize CLI early:
  - `--automation-root`
  - `--scenario`
  - `--locators`
  - `--runtime-config`
  - `--output-dir`
  - `--fixture`
  - `--bridge-url`
  - `--token-env`
- Update all tests and commands to use the normalized contract.

### 10. Packaging relies on `PYTHONPATH`

The plan relies on setting `PYTHONPATH` manually. That is fragile for CI,
skills, and SubAgents.

Required fix:

- Add `pyproject.toml`.
- Add console script entry point, for example `rvr-v3`.
- Run tests against the installable package instead of ambient `PYTHONPATH`.

## Required Plan Revision

Before implementation starts, replace the current task list with a revised plan
that includes these additional work packages:

1. Packaging and console entry point.
2. Normalized `--automation-root` command surface.
3. Structured schema for traces, safety reports, uniqueness proofs, result
   JSON, and evidence bundles.
4. Full validation policy before runner execution depends on it.
5. Fixture bridge with action dispatch and negative safety tests.
6. Runner `observe`, `act`, `explore`, and `run` with postcondition checks.
7. Export of scenario and locator drafts from rich traces.
8. Deterministic `review` promotion with structured evidence verification.
9. Live bridge client with loopback/auth/session/window checks.
10. C++/Qt bridge skeleton with enforceable test-build/release-build boundary.
11. Final fixture CI and required live Qt validation gates.

## Current Recommendation

Do not execute `implementation-plan.md` yet. Revise it first using the blocking
findings above.
