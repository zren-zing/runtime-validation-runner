# Runtime Validation Runner V3 Implementation Plan V2

> **For agentic workers:** REQUIRED SUB-SKILL: Use
> superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use
> checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a standalone, fixture-first Python runner for Qt/QML
Testability Bridge automation, with deterministic safety gates before live Qt
validation.

**Architecture:** The Python runner is installable and exposes `rvr-v3`. It
loads consumer-owned `runtime-validation/` artifacts, validates policy, talks to
fixture or live bridge backends, records sanitized traces/evidence, exports
generated YAML drafts, and promotes artifacts only through a deterministic
review gate. The C++/Qt bridge remains a test-build-only module that speaks
local WebSocket JSON-RPC 2.0.

**Tech Stack:** Python 3, PyYAML, pytest, pytest-asyncio, websockets, C++/Qt
bridge skeleton, YAML artifacts.

---

## Blocking Review Fixes Included

This V2 plan incorporates the blocking findings from
[implementation-plan-adversarial-review.md](./implementation-plan-adversarial-review.md):

- `explore` and `run` are implemented explicitly.
- `review` parses structured reports, traces, and uniqueness proof; file
  existence is insufficient.
- `validate` cross-checks scenario, locators, runtime config, review metadata,
  cleanup, sensitive locators, and evidence policy.
- `act` resolves logical locator keys and dispatches real backend action
  methods with postconditions.
- Cleanup actions are separated from business steps.
- Secret handling is structural, not target-name heuristic.
- Evidence uses sanitized and restricted artifact roots.
- Bridge client enforces loopback URL, token, session, and window binding.
- CLI uses `--automation-root` consistently.
- Python package is installable; tests do not require manual `PYTHONPATH`.

## File Structure

Create or modify:

```text
runtime-validation-runner-v3/
  pyproject.toml
  requirements.txt
  scripts/
    rvr_v3.py
    rvr_v3/
      __init__.py
      cli.py
      models.py
      loader.py
      validation.py
      jsonrpc.py
      fixture_bridge.py
      bridge_client.py
      bridge_protocol.py
      runner.py
      trace.py
      evidence.py
      export.py
      review.py
      release_gate.py
  tests/
    test_cli_smoke.py
    test_loading_and_validation.py
    test_jsonrpc_and_fixture_bridge.py
    test_runner_actions.py
    test_explore_run_export.py
    test_review_gate.py
    test_evidence_and_secrets.py
    test_release_gate.py
  bridge/
    README.md
    TestBridge.h
    TestBridge.cpp
```

## Shared Contracts

Use these contract names consistently:

```text
apiVersion: runtime-validation-runner-v3/v1
review.state: generated | reviewed
proofMode: fixture | live
executionStatus: passed | failed
releaseReady: true | false
```

Review promotion requires all of:

```text
successful trace status == passed
safety report status == passed
safety report blockingFindings == []
uniqueness proof status == passed
all artifact hashes match current scenario/locator content
```

Fixture proof can produce `review.state: reviewed` for fixture CI, but it must
write `releaseReady: false`. Live proof is required for `releaseReady: true`.

## Task 1: Installable Python Package And CLI Shell

**Files:**
- Create: `runtime-validation-runner-v3/pyproject.toml`
- Create: `runtime-validation-runner-v3/requirements.txt`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/__init__.py`
- Create: `runtime-validation-runner-v3/scripts/rvr_v3/cli.py`
- Test: `runtime-validation-runner-v3/tests/test_cli_smoke.py`

- [x] **Step 1: Add failing CLI package tests**

Test cases:

```text
test_console_help_lists_all_commands
test_module_entrypoint_lists_all_commands
test_unknown_command_exits_nonzero
```

Expected before implementation: `rvr-v3` command and module entrypoint do not
exist.

- [x] **Step 2: Create package config**

`pyproject.toml` must define:

```toml
[project]
name = "runtime-validation-runner-v3"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
  "pyyaml>=6.0",
  "websockets>=12.0",
]

[project.optional-dependencies]
test = [
  "pytest>=8.0",
  "pytest-asyncio>=0.23",
]

[project.scripts]
rvr-v3 = "rvr_v3.cli:main"

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["scripts"]
```

`requirements.txt` must include:

```text
-e .[test]
```

- [x] **Step 3: Create CLI shell**

`cli.py` must expose commands:

```text
validate
observe
act
explore
run
export
review
release-gate
```

Every command must accept common options where relevant:

```text
--automation-root
--scenario
--locators
--runtime-config
--output-dir
--fixture
--bridge-url
--token-env
--json
```

- [x] **Step 4: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pip install -r requirements.txt
python -m pytest tests/test_cli_smoke.py -q
rvr-v3 --help
```

Expected: tests pass; help lists all commands.

Task 1 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. The source-checkout module
entrypoint uses a package shim for normal import semantics, and smoke tests
cover help, unknown command, missing command, and isolated install entrypoints.

## Task 2: Loading, Automation Root, And Models

**Files:**
- Create: `scripts/rvr_v3/models.py`
- Create: `scripts/rvr_v3/loader.py`
- Test: `tests/test_loading_and_validation.py`

- [x] **Step 1: Add failing loading tests**

Test cases:

```text
test_loads_scenario_from_automation_root
test_loads_locators_from_automation_root
test_loads_runtime_config_from_automation_root
test_rejects_path_outside_automation_root
test_missing_file_reports_stable_error
```

- [x] **Step 2: Implement dataclasses**

Models must include:

```text
Scenario
LocatorSet
RuntimeConfig
ActionTrace
SafetyReport
UniquenessProof
RunResult
EvidenceBundle
ReviewStamp
```

Each model keeps `path`, `api_version`, `kind`, `metadata`, and `raw`.

- [x] **Step 3: Implement root-safe loader**

Loader must:

```text
resolve paths relative to --automation-root
reject traversal outside --automation-root
load YAML through yaml.safe_load
load JSON through json.loads
return stable LoadError messages
```

- [x] **Step 4: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_loading_and_validation.py -q
```

Expected: loading tests pass.

Task 2 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. Loader uses canonical
`apiVersion`, rejects malformed metadata, handles UTF-8 BOM input, and keeps
stable `LoadError` messages for path, parse, and mapping failures.

## Task 3: Full Validation Policy

**Files:**
- Create: `scripts/rvr_v3/validation.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_loading_and_validation.py`

- [x] **Step 1: Add failing policy tests**

Required tests:

```text
test_sensitive_locator_requires_secret_ref_even_when_name_is_pin
test_missing_secret_ref_in_runtime_config_fails
test_reviewed_mutating_scenario_cannot_use_generated_locator
test_write_scenario_requires_test_data_ownership
test_write_scenario_requires_cleanup_or_final_state_assertion
test_cleanup_delete_if_exists_allowed_only_in_cleanup_block
test_cleanup_delete_requires_owned_test_data_predicate
test_invalid_review_metadata_fails
test_evidence_policy_must_use_redacted_summary
test_manual_review_state_without_review_stamp_fails
```

- [x] **Step 2: Implement structural sensitivity**

Locator metadata supports:

```yaml
bridge:
  testId: login.pin
  role: input
  page: page.login
  sensitive: true
```

If `sensitive: true`, scenario values must be:

```yaml
value:
  secretRef: PIN_CODE
```

`PIN_CODE` must exist in runtime config `secrets`.

- [x] **Step 3: Implement cleanup policy**

Normal steps must not use destructive actions. Cleanup steps may use
`delete_if_exists` only when:

```text
cleanup block only
testData.ownership.prefix exists
cleanup match uses scenario-owned value
post-cleanup assertion exists or cleanup action reports not-found as success
```

- [x] **Step 4: Wire CLI validate**

`rvr-v3 validate` must cross-validate scenario, locators, runtime config, and
evidence policy from `--automation-root`.

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_loading_and_validation.py -q
rvr-v3 validate --automation-root templates --scenario scenario.yaml --locators locators.yaml --runtime-config runtime.example.yaml
```

Expected: tests pass; template validation exits 0.

Task 3 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. Validation now rejects
malformed locator, step, and cleanup structures instead of silently ignoring
them; sensitive locator values require `secretRef`; mutating reviewed
scenarios require reviewed locators; write scenarios require owned test data
plus cleanup or final-state proof; and `rvr-v3 validate` exercises the same
policy through `--automation-root`.

Task 3 hardening note: adversarial review found policy bypasses after the
initial implementation. The validator now rejects duplicate YAML/JSON keys,
requires explicit boolean sensitivity for input-like bridge roles, rejects
plaintext alongside `secretRef`, includes `select` and `toggle` in mutating
review checks, requires structured `reviewStamp` proof for reviewed state, and
requires cleanup matches to be demonstrably tied to
`testData.ownership.prefix`. A final blocker-focused adversarial re-check
reported `RESILIENT` for the accepted Task 3 policy surface.

## Task 4: JSON-RPC 2.0 And Fixture Bridge Backend

**Files:**
- Create: `scripts/rvr_v3/jsonrpc.py`
- Create: `scripts/rvr_v3/bridge_protocol.py`
- Create: `scripts/rvr_v3/fixture_bridge.py`
- Test: `tests/test_jsonrpc_and_fixture_bridge.py`

- [x] **Step 1: Add failing JSON-RPC and fixture tests**

Required tests:

```text
test_jsonrpc_request_success_error_and_event_shapes
test_error_codes_use_reserved_v3_ranges
test_find_missing_target_raises_target_not_found
test_find_duplicate_visible_targets_raises_target_ambiguous
test_find_ignores_hidden_duplicates
test_find_rejects_wrong_page
test_fixture_click_changes_declared_state
test_fixture_type_records_redacted_secret_marker_not_secret_value
test_fixture_rejects_disallowed_action_for_role
```

- [x] **Step 2: Implement JSON-RPC helpers**

Implement:

```text
make_request
make_success
make_error
make_event
JsonRpcError
v3 error constants
```

- [x] **Step 3: Implement backend protocol**

Define a Python protocol or base class with:

```text
state()
tree()
find(locator)
property(locator, name)
click(locator)
type(locator, value, secret=False)
focus(locator)
select(locator, value)
toggle(locator)
wait(condition)
```

- [x] **Step 4: Implement fixture bridge**

Fixture backend must:

```text
filter to visible candidates by default
enforce page scope
detect ambiguity
enforce role action allowlist
redact secret typed input in internal action records
support declared state transitions for tests
```

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_jsonrpc_and_fixture_bridge.py -q
```

Expected: tests pass.

Task 4 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. JSON-RPC helpers now use the
documented v3 error-code ranges; the fixture backend enforces visible/current
page target resolution, safe property access, role allowlists, enabled/window
preconditions, wait conditions, declared transitions, and target-controlled
secret redaction. Fixture state, tree, find, property, and action records are
returned or recorded as immutable snapshots to avoid caller mutation affecting
trace/audit state. Final verification passed with 32 Task 4 tests and 84 full
v3 tests.

## Task 5: Evidence Bundle And Trace Safety

**Files:**
- Create: `scripts/rvr_v3/evidence.py`
- Create: `scripts/rvr_v3/trace.py`
- Test: `tests/test_evidence_and_secrets.py`

- [x] **Step 1: Add failing evidence tests**

Required tests:

```text
test_evidence_bundle_has_summary_restricted_and_sanitized_roots
test_trace_redacts_secret_values
test_raw_tree_dump_only_written_under_restricted
test_exportable_summary_never_embeds_raw_tree_or_log_content
test_purge_deletes_restricted_artifacts
test_restricted_paths_are_relative_to_evidence_root
```

- [x] **Step 2: Implement evidence bundle**

Bundle layout:

```text
<output-dir>/<run-id>/
  summary.json
  sanitized/
  restricted/
  trace.json
```

Rules:

```text
summary.json contains no raw screenshot/tree/log content
restricted artifacts are local-only
sanitized artifacts are uploadable
trace entries contain secret markers, never secret values
```

- [x] **Step 3: Implement trace writer/reader**

Trace must include:

```text
apiVersion
kind: ActionTrace
runId
scenarioId
status
proofMode
entries[]
artifactHashes
```

- [x] **Step 4: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_evidence_and_secrets.py -q
```

Expected: tests pass.

Task 5 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. Evidence bundles now create
`summary.json`, `sanitized/`, `restricted/`, and `trace.json` under a validated
single-segment `runId`; raw tree dumps are restricted-only; summary artifact
references require existing `Path` objects in the correct bucket; and trace
artifact hashes require existing `Path` keys under an explicit evidence root.
Trace writing preserves required `ActionTrace` fields while redacting secret
contexts conservatively so raw secret strings and arbitrary artifact metadata
cannot be serialized into trace or summary output. Final verification passed
with 16 Task 5 tests and 100 full v3 tests.

## Task 6: Runner Observe And Act With Safety Gates

**Files:**
- Create: `scripts/rvr_v3/runner.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_runner_actions.py`

- [x] **Step 1: Add failing runner action tests**

Required tests:

```text
test_observe_writes_sanitized_state
test_act_resolves_logical_target_through_locator_yaml
test_act_rejects_invisible_target
test_act_rejects_disabled_target
test_act_rejects_ambiguous_target
test_act_rejects_wrong_page
test_act_rejects_disallowed_action_for_role
test_act_requires_postcondition_for_mutating_action
test_act_fails_when_postcondition_fails
test_act_writes_passed_trace_when_postcondition_passes
```

- [x] **Step 2: Implement locator resolution**

Runner must map logical target key to bridge locator:

```text
scenario target -> locators[target].bridge -> backend.find(locator)
```

- [x] **Step 3: Implement postconditions**

`act` accepts postcondition input from scenario or CLI:

```yaml
postcondition:
  target: page.home
  property: visible
  equals: true
```

Mutating actions without postcondition fail before action dispatch.

- [x] **Step 4: Wire `observe` and `act`**

CLI must support:

```powershell
rvr-v3 observe --automation-root <root> --fixture fixtures/bridge-tree-login.json --output-dir build/rvr-v3
rvr-v3 act --automation-root <root> --locators locators/controls.yaml --target login.username --action focus --postcondition postcondition.json --fixture fixtures/bridge-tree-login.json --output-dir build/rvr-v3
```

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_runner_actions.py -q
```

Expected: tests pass.

Task 6 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. `observe` now writes
sanitized fixture state evidence; `act` resolves logical targets through
`locators[target].bridge`, uses the fixture backend safety gates, requires
postconditions for mutating actions, and writes a passed fixture trace when the
postcondition succeeds. CLI options are scoped per command, runtime JSON rejects
duplicate keys, JSON error output is sanitized, and state redaction covers
common secret key variants. A later repair added explicit `type`/`select` value
plumbing through `--value` and `--secret-ref`, avoiding silent empty-input
actions while preserving redacted traces.

## Task 7: Explore And Run

**Files:**
- Modify: `scripts/rvr_v3/runner.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_explore_run_export.py`

- [x] **Step 1: Add failing explore/run tests**

Required tests:

```text
test_explore_executes_one_planned_step_at_a_time
test_explore_stops_on_ambiguous_next_action
test_explore_writes_generated_trace
test_run_requires_reviewed_scenario
test_run_executes_reviewed_scenario_steps
test_run_executes_cleanup_for_owned_write_scenario
test_run_writes_result_json_with_release_ready_false_for_fixture
```

- [x] **Step 2: Implement deterministic planner adapter**

For fixture CI, do not call a real LLM. Use a deterministic planner script or
JSON plan:

```json
{
  "goal": "focus username",
  "steps": [
    {
      "action": "focus",
      "target": "login.username",
      "reason": "Username input is visible on login page",
      "postcondition": {"target": "login.username", "property": "focused", "equals": true}
    }
  ]
}
```

- [x] **Step 3: Implement `explore`**

`explore` loops:

```text
observe
read next planned action
validate policy
act
observe
verify postcondition
append trace entry
stop on complete or blocked
```

- [x] **Step 4: Implement `run`**

`run`:

```text
validates inputs
requires reviewed scenario for regression mode
executes steps
executes cleanup/final assertions
writes result.json
sets proofMode fixture or live
sets releaseReady true only for live proof
```

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_explore_run_export.py -q
```

Expected: tests pass.

Task 7 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. `explore` uses a deterministic
fixture planner, executes one planned action through the same safety gates, and
writes generated fixture traces. `run` requires reviewed scenarios, executes
reviewed steps, verifies postconditions against bridge-safe properties, runs
verified cleanup/final assertions, and writes fixture `result.json` with
`releaseReady: false`. Task 7 deliberately rejects live proof mode until a live
bridge backend exists. Review hardening closed false-positive postconditions,
unsupported proof properties, cleanup match bypasses, not-found alias
normalization, and proof-state artifact divergence. Final verification passed
with 20 Task 7 tests and 144 full v3 tests.

## Task 8: Export Scenario And Locator Drafts

**Files:**
- Create: `scripts/rvr_v3/export.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_explore_run_export.py`

- [x] **Step 1: Add failing export tests**

Required tests:

```text
test_export_preserves_action_reason_and_postcondition
test_export_writes_generated_scenario
test_export_writes_generated_locator_suggestions
test_export_references_restricted_evidence_without_embedding_raw_content
test_export_preserves_proof_mode_and_trace_hash
```

- [x] **Step 2: Implement export**

`export` must write:

```text
generated scenario YAML
generated locator YAML suggestions
export manifest JSON with trace hash and evidence references
```

All generated review states are `generated`.

- [x] **Step 3: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_explore_run_export.py -q
```

Expected: tests pass.

Task 8 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. `export` now consumes
successful generated exploration traces and writes `generated-scenario.yaml`,
`generated-locators.yaml`, and `export-manifest.json` under an automation-root
bounded output directory. Generated scenario and locator review states remain
`generated`; action reasons, postconditions, proof mode, trace hash, and
evidence references are preserved. Restricted evidence is referenced by
relative path/hash only and is never read or embedded. Export rejects failed
traces and non-authoring cleanup/run actions so generated drafts cannot be
created from failed or regression cleanup traces.

## Task 9: Structured Review Gate

**Files:**
- Create: `scripts/rvr_v3/review.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_review_gate.py`

- [x] **Step 1: Add failing review tests**

Required tests:

```text
test_review_rejects_missing_safety_report_only
test_review_rejects_missing_trace_only
test_review_rejects_missing_uniqueness_proof_only
test_review_rejects_safety_report_with_blocking_findings
test_review_rejects_failed_trace
test_review_rejects_mismatched_trace_hash
test_review_rejects_mismatched_uniqueness_proof_hash
test_review_rejects_manual_review_state_without_stamp
test_review_promotes_scenario_and_locators_to_reviewed
test_review_with_fixture_proof_sets_release_ready_false
test_review_with_live_proof_can_set_release_ready_true
```

- [x] **Step 2: Define structured artifact schemas**

Safety report:

```json
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "SafetyReviewReport",
  "status": "passed",
  "reviewer": "safety-reviewer",
  "traceHash": "sha256:<hash>",
  "scenarioHash": "sha256:<hash>",
  "locatorHash": "sha256:<hash>",
  "blockingFindings": []
}
```

Uniqueness proof:

```json
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "UniquenessProof",
  "status": "passed",
  "proofMode": "fixture",
  "scenarioHash": "sha256:<hash>",
  "locatorHash": "sha256:<hash>",
  "targets": [{"target": "login.username", "candidateCount": 1}]
}
```

- [x] **Step 3: Implement review promotion**

`review` must:

```text
parse scenario, locators, safety report, trace, uniqueness proof
verify all statuses are passed
verify hashes match current files
write review.state reviewed
write reviewer and reviewedAt
write proofMode
write releaseReady false for fixture proof
write releaseReady true only for live proof
```

CLI surface:

```text
rvr-v3 review \
  --automation-root <path> \
  --scenario <path> \
  --locators <path> \
  --safety-report <path> \
  --trace <path> \
  --uniqueness-proof <path> \
  [--reviewed-at <timestamp>] \
  [--json]
```

`review` writes promoted scenario and locator metadata in place under the
automation root. The scenario review stamp includes `traceHash`,
`scenarioHash`, `locatorHash`, `proofMode`, and `reviewedAt`; the scenario hash
uses the validation canonical payload that excludes
`metadata.review.reviewStamp`, and the locator hash binds the full locator
document after locator review promotion.

- [x] **Step 4: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_review_gate.py -q
```

Expected: tests pass.

## Task 10: Live Bridge Client And Security Gates

**Files:**
- Create: `scripts/rvr_v3/bridge_client.py`
- Test: `tests/test_jsonrpc_and_fixture_bridge.py`

- [x] **Step 1: Add failing live client tests**

Required tests:

```text
test_bridge_client_rejects_non_loopback_url
test_bridge_client_requires_token
test_bridge_client_sends_authorization_header
test_bridge_client_rejects_error_response
test_bridge_client_preserves_jsonrpc_request_id
test_bridge_client_rejects_stale_session_id
test_bridge_client_rejects_wrong_window_binding
```

- [x] **Step 2: Implement async bridge client**

Requirements:

```text
allow ws://127.0.0.1:* and ws://[::1]:* only
reject localhost names that resolve ambiguously
require token from --token-env
send Authorization: Bearer <token>
include bridgeSessionId and windowBinding in action params
raise stable errors for JSON-RPC error responses
```

- [x] **Step 3: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_jsonrpc_and_fixture_bridge.py -q
```

Expected: tests pass.

Task 10 implementation note: completed with TDD. The initial verification run
failed during collection because `rvr_v3.bridge_client` did not exist. The
implemented async client uses an injected transport factory for tests, restricts
URLs to `ws://127.0.0.1:<port>` or `ws://[::1]:<port>`, rejects `localhost`
and non-bare URL forms, requires a token from `token_env`, sends
`Authorization: Bearer <token>`, includes `bridgeSessionId` and
`windowBinding` in JSON-RPC params, validates response IDs and malformed
responses, closes transports after each call, and maps JSON-RPC error responses
to stable `JsonRpcError` instances. Final verification passed with 65 tests in
`tests/test_jsonrpc_and_fixture_bridge.py`.

Task 10 sanitizer hardening note: any restricted live evidence bundle created
before the shared schema-aware sanitizer is permanently non-canonical. It must
never be reviewed, exported, or used as release evidence. Generate a new live
run with the current runner before considering sanitized evidence canonical;
restricted artifacts remain local-only and are never promotion inputs.

Task 10 final evidence note: canonical and consumer-mirror verification passed
the sanitizer regression suite and the full runner suite (488 passed; two
Windows symlink-permission skips). This establishes implementation and mirror
parity only. No readable restricted live bundle was available for this repair,
so it does not establish live acceptance or release proof; that proof requires
a newly generated live run with the current runner.

## Task 11: Release Gate And Fixture/Live Split

**Files:**
- Create: `scripts/rvr_v3/release_gate.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_release_gate.py`

- [x] **Step 1: Add failing release gate tests**

Required tests:

```text
test_fixture_reviewed_scenario_passes_fixture_ci
test_fixture_reviewed_scenario_fails_require_live
test_live_success_record_passes_require_live
test_live_success_record_must_match_scenario_hash
test_live_success_record_must_match_locator_hash
```

- [x] **Step 2: Implement `release-gate`**

`release-gate` must:

```text
read reviewed scenario and locators
read latest run result or provided live success record
pass fixture CI for fixture proof
fail --require-live unless proofMode is live and executionStatus passed
verify scenario and locator hashes match
```

- [x] **Step 3: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_release_gate.py -q
```

Expected: tests pass.

Task 11 implementation note: completed with TDD. The initial release gate
tests failed because `release-gate` still used the placeholder handler. The
implemented gate reads reviewed scenario and locator documents, validates
current review-stamp hashes, runs fixture proof when no run record is supplied,
accepts a provided live success record or explicit latest run directory,
enforces `--require-live` with live `executionStatus: passed`, verifies current
scenario and locator hashes, and writes `release-gate-result.json`. Final
verification passed with 7 tests in `tests/test_release_gate.py`.

## Task 12: C++/Qt Bridge Skeleton And Boundary Checks

**Files:**
- Create: `bridge/README.md`
- Create: `bridge/TestBridge.h`
- Create: `bridge/TestBridge.cpp`

- [x] **Step 1: Create bridge README**

Bridge README must state:

```text
compile only with ENABLE_RVR_V3_TEST_BRIDGE
bind only to 127.0.0.1 or ::1
require per-run token before JSON-RPC methods
reject stale session and wrong window
exclude bridge from release builds
```

- [x] **Step 2: Create C++ header skeleton**

Header must be wrapped in:

```cpp
#ifdef ENABLE_RVR_V3_TEST_BRIDGE
...
#endif
```

Public methods:

```text
startLoopback(port, token)
stop()
isRunning()
```

- [x] **Step 3: Create C++ implementation skeleton**

Implementation must not ignore token. If networking is not implemented yet,
`startLoopback` must return false when token is empty and must store the token
only in memory.

- [x] **Step 4: Add release-boundary documentation check**

Add a lightweight test or documented verification command that greps the bridge
files for `ENABLE_RVR_V3_TEST_BRIDGE` and fails if the guard is missing.

Task 12 implementation note: completed with subagent-driven implementation,
spec-compliance review, and code-quality review. The bridge skeleton is guarded
by `ENABLE_RVR_V3_TEST_BRIDGE`, documents loopback/token/session/window/release
boundaries, exposes `startLoopback`, `stop`, and `isRunning`, and keeps
networking intentionally unimplemented. The startup path rejects empty tokens,
stores non-empty tokens only transiently, uses best-effort overwrite before
clearing the token buffer, and leaves no running/configured state when returning
`false`. Boundary tests now verify the guard by compiling a release harness that
cannot reference `TestBridge`, compiling and running a test-build harness with
the define enabled, and scanning build manifests for unguarded bridge wiring.
Final verification passed with 7 Task 12 tests and 238 full v3 tests.

## Task 13: Final Verification And Documentation Sync

**Files:**
- Modify: `README.md`
- Modify: `docs/implementation-plan-v2.md`

- [x] **Step 1: Add README implementation status**

README must point to V2:

```text
Implementation should follow docs/implementation-plan-v2.md.
The older implementation-plan.md is retained as a superseded draft.
```

- [x] **Step 2: Run full v3 tests**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pip install -r requirements.txt
python -m pytest tests -q
```

Expected: all v3 tests pass.

- [x] **Step 3: Run CLI smoke checks**

Run:

```powershell
cd runtime-validation-runner-v3
rvr-v3 validate --automation-root templates --scenario scenario.yaml --locators locators.yaml --runtime-config runtime.example.yaml
rvr-v3 observe --automation-root templates --fixture bridge-fixture.json --output-dir build/rvr-v3 --json
```

Expected: both commands exit 0.

- [x] **Step 4: Verify old surfaces are untouched**

Run:

```powershell
git diff --quiet -- client-automation-testing client-automation-mapper docs
if ($LASTEXITCODE -ne 0) { throw "Unexpected diff in old surfaces" }
```

Expected: command completes without throwing.

- [x] **Step 5: Run whitespace check**

Run:

```powershell
git diff --check
```

Expected: exits 0.

Task 13 implementation note: completed final documentation sync and
verification. README now points implementation work to
`docs/implementation-plan-v2.md` and identifies the older plan as a superseded
draft. Verification installed editable test dependencies, passed 238 tests with
`python -m pytest tests -q`, passed CLI smoke for `validate`, and passed CLI
smoke for `observe` using the implemented evidence-writing contract with
`--output-dir build/rvr-v3`. The original V2 smoke command omitted
`--output-dir`; the command above was corrected to match the Task 6 CLI
contract. Old surfaces diff check and `git diff --check` both exited 0.

## Post-Task-13 Gap Closure

Task 1-13 produced a fixture-first runner, but follow-up review found that the
original skill architecture is still incomplete. The remaining target is not
manual artifact preparation. The target is:

```text
natural-language user goal
  -> SKILL.md main entry
  -> scenario-explorer SubAgent
  -> validated SubAgent JSON
  -> bounded runner command plan
  -> rvr-v3 observe/act/export/review/run
  -> generated artifacts and review evidence
  -> safety-reviewer and failure-diagnoser gates
```

The next tasks close this gap without allowing SubAgents to bypass the runner.
SubAgents produce advisory JSON only. The main skill/orchestrator validates the
JSON, maps it to a command plan, and invokes the runner safety gates.

## Task 14: Skill Entry And SubAgent Contracts

**Files:**
- Create: `SKILL.md`
- Create: `agents/openai.yaml`
- Create: `references/subagents/scenario-explorer.md`
- Create: `references/subagents/safety-reviewer.md`
- Create: `references/subagents/failure-diagnoser.md`
- Test: `tests/test_skill_architecture.py`

- [x] **Step 1: Add failing skill architecture tests**

Required tests:

```text
test_skill_has_valid_frontmatter_and_entry_sections
test_openai_agent_metadata_points_to_skill
test_required_subagent_docs_exist
test_subagent_docs_forbid_direct_bridge_or_review_promotion
```

- [x] **Step 2: Add the skill entry**

`SKILL.md` must define:

```text
when to use v3
consumer artifact layout
default rvr-v3 workflow
SubAgent dispatch rules
safety invariants
resource navigation
```

- [x] **Step 3: Add SubAgent role documents**

The role documents must define:

```text
scenario-explorer: observes evidence and proposes one next action or completion
safety-reviewer: reviews generated artifacts, traces, and safety policy
failure-diagnoser: classifies failures and recommends safe next evidence
```

SubAgent documents must explicitly forbid:

```text
direct Qt bridge calls
direct file mutation
manual review.state reviewed promotion
claiming execution success without runner output
```

- [x] **Step 4: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_skill_architecture.py -q
python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3
```

Expected: tests and skill validation pass.

Task 14 implementation note: completed in commit
`32323a1 feat(rvr-v3): add skill entry and subagent contracts`. The skill
entry, agent metadata, and three SubAgent contract documents exist, and
architecture tests protect their presence and core prohibitions.

## Task 15: SubAgent Contract Hardening And Command Plans

**Files:**
- Create: `scripts/rvr_v3/subagent_contracts.py`
- Create: `tests/test_subagent_contracts.py`
- Modify: `SKILL.md`
- Modify: `references/subagents/scenario-explorer.md`
- Modify: `references/subagents/safety-reviewer.md`
- Modify: `references/subagents/failure-diagnoser.md`
- Create: `docs/skill-subagent-contract-hardening-plan.md`

- [x] **Step 1: Add failing contract tests**

Required tests:

```text
test_skill_cli_examples_parse_with_current_cli
test_subagent_json_examples_validate
test_scenario_explorer_next_action_maps_to_act
test_scenario_explorer_rejects_unsupported_runner_action
test_scenario_explorer_observe_required_maps_to_observe
test_scenario_explorer_complete_maps_to_export
test_safety_reviewer_passed_maps_to_review_requirements
test_failure_diagnoser_never_maps_to_act
test_unknown_subagent_fields_fail_except_metadata
test_bad_hash_fields_fail
```

- [x] **Step 2: Implement the contract layer**

Create:

```python
class ContractError(ValueError): ...

def validate_subagent_output(role: str, payload: dict[str, object]) -> None: ...

def command_plan_from_subagent_output(role: str, payload: dict[str, object]) -> dict[str, object]: ...
```

Rules:

```text
role must be scenario-explorer, safety-reviewer, or failure-diagnoser
unknown fields fail except metadata
hashes must use sha256:<64 lowercase hex>
scenario-explorer statuses: next-action, observe-required, complete, blocked
safety-reviewer statuses: passed, failed
failure-diagnoser statuses: diagnosed, needs-evidence
only scenario-explorer next-action may produce act
scenario-explorer next-action action must be supported by the current runner
failure-diagnoser may recommend only validate, observe, or run
```

The initial supported `scenario-explorer` action set is:

```text
focus
click
toggle
```

`type` and `select` are valid SubAgent next actions only when the bounded
contract includes the required value shape. `type` accepts non-secret string
values or `value.secretRef`; sensitive targets must use `secretRef`. `select`
accepts non-secret string values.

- [x] **Step 3: Align docs with executable contracts**

Update SubAgent markdown examples so every JSON block validates through
`validate_subagent_output`. Update `SKILL.md` command examples so every
`rvr-v3 ...` snippet parses with `build_parser().parse_args()`.

- [x] **Step 4: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_subagent_contracts.py -q
python -m pytest tests/test_skill_architecture.py -q
python -m pytest tests -q
python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3
git diff --check
```

Expected: contract tests, skill tests, full v3 tests, skill validation, and
whitespace checks pass.

Task 15 implementation note: completed across commit
`2083295 feat(rvr-v3): harden subagent contracts` and the follow-up unsupported
action contract fix. The contract layer validates role-specific JSON, rejects
unknown fields except metadata, enforces sha256 hash shapes, maps advisory
SubAgent outputs to bounded runner command plans, and rejects unsupported
scenario-explorer actions such as `type` and `select` until runner value
plumbing exists.

## Task 16: Natural-Language SubAgent Explore Workflow

**Files:**
- Create: `scripts/rvr_v3/subagent_workflow.py`
- Modify: `scripts/rvr_v3/cli.py`
- Modify: `scripts/rvr_v3/runner.py`
- Test: `tests/test_subagent_workflow.py`
- Test: `tests/test_explore_run_export.py`
- Modify: `SKILL.md`

- [x] **Step 1: Add failing workflow tests**

Required tests:

```text
test_author_observes_before_requesting_subagent_action
test_author_rejects_malformed_subagent_output_before_act
test_author_requires_runtime_config_before_review_path
test_author_executes_valid_next_action_through_runner_gate
test_author_reobserves_after_action
test_author_exports_when_subagent_reports_complete_with_trace
test_author_trace_is_export_compatible_generated_trace
test_author_stops_without_artifacts_when_subagent_blocks
test_author_enforces_max_iterations
test_author_writes_workflow_transcript_without_raw_secrets
```

- [x] **Step 2: Define deterministic SubAgent I/O adapter**

Create a narrow adapter interface:

```python
class SubAgentIO(Protocol):
    def request(self, role: str, prompt: dict[str, object]) -> dict[str, object]: ...
```

For tests, implement a file-backed or in-memory adapter that returns scripted
SubAgent JSON. Do not call a real LLM from fixture CI.

- [x] **Step 3: Implement `author` orchestration**

Add a public function:

```python
def author(
    *,
    automation_root: str | Path,
    goal: str,
    locators: str | Path,
    runtime_config: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
    subagent_io: SubAgentIO,
    max_iterations: int = 8,
) -> dict[str, object]:
    ...
```

The loop must do:

```text
observe through runner
validate locators and runtime config before review-capable steps
send sanitized observation, goal, and prior trace summary to scenario-explorer
validate SubAgent output
convert to command plan
if command == act, execute runner act with required action/target/postcondition
if command == observe, execute runner observe
if command == export, execute export from the known trace
if blocked, stop without generated artifacts
record a sanitized workflow transcript
```

`author` must write an export-compatible `ActionTrace`:

```text
kind == ActionTrace
status == passed
scenarioId starts with generated:
entries use the same action/wait/observe shape as explore traces
artifactHashes reference sanitized/ or restricted/ evidence
```

Do not make `export` accept arbitrary non-generated traces. Either write author
traces in the existing generated trace shape or intentionally extend
`export._validate_trace` to accept `scenarioId` values generated by `author`
while preserving the `generated:` prefix and all existing safety checks.

- [x] **Step 4: Add CLI entry**

Add:

```text
rvr-v3 author \
  --automation-root <root> \
  --goal "<natural language goal>" \
  --locators <locators-yaml> \
  --runtime-config <runtime-config-yaml> \
  --fixture <bridge-fixture-json> \
  --output-dir <output-dir> \
  --subagent-script <jsonl> \
  [--max-iterations <n>] \
  [--json]
```

`--subagent-script` is a deterministic fixture/testing adapter for CI. The
skill runtime may supply a real SubAgent adapter outside fixture tests, but the
runner must never execute unvalidated SubAgent text.

- [x] **Step 5: Define the Skill-runtime adapter handshake**

`SKILL.md` must include an operator-facing handshake that the Codex skill uses
when it has real SubAgent capability:

```text
1. Read the current author workflow state from the runner transcript.
2. Dispatch scenario-explorer with the sanitized observation and user goal.
3. Pass only the SubAgent JSON object back to the runner contract layer.
4. Let the runner validate JSON and execute the bounded command plan.
5. Repeat until complete or blocked.
```

This is deliberately not a CLI flag for arbitrary LLM text. The CLI
`--subagent-script` remains the deterministic test adapter; the skill runtime
owns real SubAgent dispatch and must use the same JSON contract.

- [x] **Step 6: De-emphasize hardcoded `explore` planner**

Keep existing `explore --goal` behavior for backward-compatible fixture smoke,
but update `SKILL.md` to use `author` for natural-language SubAgent authoring.
Document `explore` as deterministic fixture smoke unless and until it delegates
to the same workflow.

- [x] **Step 7: Sync CLI docs early**

Update `docs/runner-cli.md` in this task, not at the end of the project, so it
lists the current command set including `release-gate` and `author`. Add a
regression test that compares documented commands with `cli.COMMANDS`.

- [x] **Step 8: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_subagent_workflow.py -q
python -m pytest tests/test_explore_run_export.py -q
python -m pytest tests/test_skill_architecture.py -q
python -m pytest tests -q
```

Expected: workflow tests pass; existing explore/run/export behavior remains
stable.

Task 16 implementation note: completed after SubAgent-driven implementation,
spec review, and code-quality review. `rvr-v3 author` now runs a deterministic
SubAgent JSONL workflow that observes through runner gates, validates
`scenario-explorer` JSON through the contract layer, executes action plans
through `runner.act`, writes a sanitized transcript, emits export-compatible
generated traces, and exports generated drafts from the known workflow trace.
`SKILL.md` now documents `author` as the primary natural-language SubAgent
entry and defines the skill-runtime adapter handshake; `explore` is documented
as deterministic fixture smoke for the legacy one-step planner. The CLI docs
command list is anchored and tested against `cli.COMMANDS`.

## Task 17: Locator Uniqueness Proof Generation

**Files:**
- Create: `scripts/rvr_v3/uniqueness.py`
- Modify: `scripts/rvr_v3/cli.py`
- Modify: `scripts/rvr_v3/review.py`
- Test: `tests/test_uniqueness_proof.py`
- Test: `tests/test_review_gate.py`
- Modify: `SKILL.md`
- Modify: `docs/runner-cli.md`

- [x] **Step 1: Add failing uniqueness tests**

Required tests:

```text
test_prove_locators_writes_fixture_uniqueness_proof
test_prove_locators_rejects_duplicate_visible_targets
test_prove_locators_rejects_missing_target
test_prove_locators_hashes_current_scenario_and_locators
test_review_accepts_generated_uniqueness_proof
test_review_rejects_uniqueness_proof_for_stale_locators
```

- [x] **Step 2: Implement proof generation**

Create:

```python
def prove_locators(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
    proof_mode: str = "fixture",
) -> dict[str, object]:
    ...
```

The proof artifact must be:

```json
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "UniquenessProof",
  "status": "passed",
  "proofMode": "fixture",
  "scenarioHash": "sha256:<current scenario hash>",
  "locatorHash": "sha256:<current locator hash>",
  "targets": [
    {"target": "login.username", "candidateCount": 1}
  ]
}
```

- [x] **Step 3: Add CLI entry**

Add:

```text
rvr-v3 prove-locators \
  --automation-root <root> \
  --scenario <scenario-yaml> \
  --locators <locators-yaml> \
  --fixture <bridge-fixture-json> \
  --output-dir <output-dir> \
  [--json]
```

- [x] **Step 4: Integrate with author workflow**

After `author` exports generated scenario and locator drafts, it must be able
to invoke `prove-locators` before review. If the proof fails, author stops and
writes a diagnosis-ready failure artifact instead of promoting anything.

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_uniqueness_proof.py -q
python -m pytest tests/test_review_gate.py -q
python -m pytest tests -q
```

Expected: uniqueness proof is generated by the workflow and accepted by the
existing review gate when hashes match.

Task 17 implementation note: completed after SubAgent-driven implementation,
spec review, and code-quality review. `rvr-v3 prove-locators` now generates a
fixture-bound `UniquenessProof` for scenario-referenced targets only, rejects
missing or ambiguous fixture candidates before writing proof artifacts, records
current scenario, locator, and fixture hashes, and is accepted by the review
gate when hashes match. `author` now runs `prove-locators` after export, returns
`proofPath`, and writes a diagnosis-ready uniqueness failure artifact while
removing stale proof files when proof generation fails.

## Task 18: Safety Reviewer Artifact Workflow

**Files:**
- Create: `scripts/rvr_v3/safety_review.py`
- Modify: `scripts/rvr_v3/subagent_workflow.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_safety_review_workflow.py`
- Test: `tests/test_subagent_contracts.py`
- Modify: `references/subagents/safety-reviewer.md`
- Modify: `SKILL.md`

- [x] **Step 1: Add failing safety workflow tests**

Required tests:

```text
test_safety_review_validates_subagent_report_before_write
test_safety_review_writes_report_artifact
test_safety_review_rejects_hash_mismatch
test_safety_review_failed_report_blocks_review
test_author_runs_safety_review_after_export
```

- [x] **Step 2: Implement safety report writer**

Create:

```python
def write_safety_review_report(
    *,
    automation_root: str | Path,
    scenario: str | Path,
    locators: str | Path,
    trace: str | Path,
    subagent_report: dict[str, object],
    output_dir: str | Path,
) -> dict[str, object]:
    ...
```

The function must:

```text
validate safety-reviewer JSON through subagent_contracts
verify traceHash, scenarioHash, and locatorHash match current files
write safety-review-report.json under output_dir
return the report path
```

- [x] **Step 3: Add CLI entry**

Add:

```text
rvr-v3 safety-review \
  --automation-root <root> \
  --scenario <generated-scenario-yaml> \
  --locators <generated-locators-yaml> \
  --trace <trace-json> \
  --subagent-report <safety-report-json> \
  --output-dir <output-dir> \
  [--json]
```

- [x] **Step 4: Integrate with author workflow**

After export, `author` requests `safety-reviewer`, validates the response,
writes the safety report artifact, then proceeds to uniqueness proof and review
only when the report status is `passed`.

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_safety_review_workflow.py -q
python -m pytest tests/test_subagent_contracts.py -q
python -m pytest tests -q
```

Expected: safety review artifacts are generated, hash-bound, and enforced
before review.

Implementation note:

- Added `safety-review` artifact writing and CLI support.
- Integrated author flow so generated exports must pass a hash-bound
  `safety-reviewer` report before locator uniqueness proof.
- Safety failure writes `safety-review-failure.json`, removes stale uniqueness
  proof, and keeps failure paths relative to the automation root.
- Reused strict mapping loaders so duplicate JSON/YAML keys are rejected in
  CLI input and author safety prompt construction.
- Verified with spec review, quality review fixes, `python -m pytest tests -q`,
  `python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3`,
  and `git diff --check`.

## Task 19: Failure Diagnoser Artifact Workflow

**Files:**
- Create: `scripts/rvr_v3/diagnostics.py`
- Modify: `scripts/rvr_v3/subagent_workflow.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_failure_diagnostics_workflow.py`
- Modify: `references/subagents/failure-diagnoser.md`
- Modify: `SKILL.md`

- [x] **Step 1: Add failing diagnostics tests**

Required tests:

```text
test_diagnose_validates_failure_diagnoser_output_before_write
test_diagnose_writes_diagnosis_artifact
test_diagnose_never_executes_mutating_action
test_author_writes_diagnosis_when_act_fails
test_author_writes_diagnosis_when_review_gate_fails
```

- [x] **Step 2: Implement diagnosis writer**

Create:

```python
def write_diagnosis(
    *,
    automation_root: str | Path,
    failure_context: dict[str, object],
    subagent_report: dict[str, object],
    output_dir: str | Path,
) -> dict[str, object]:
    ...
```

Rules:

```text
validate failure-diagnoser JSON through subagent_contracts
write failure-diagnosis.json
include failure command, sanitized error, evidence paths, and safeToRerun
never execute recommendedCommand in this function
never allow recommendedCommand act
```

- [x] **Step 3: Add CLI entry**

Add:

```text
rvr-v3 diagnose \
  --automation-root <root> \
  --failure-context <failure-context-json> \
  --subagent-report <diagnosis-json> \
  --output-dir <output-dir> \
  [--json]
```

- [x] **Step 4: Integrate with author workflow**

When observe, act, export, safety review, uniqueness proof, review, run, or
release gate fails, `author` must collect sanitized failure context, request
`failure-diagnoser`, validate the response, write a diagnosis artifact, and
stop. It may surface a recommended safe command but must not auto-run mutating
actions from diagnosis.

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_failure_diagnostics_workflow.py -q
python -m pytest tests/test_subagent_contracts.py -q
python -m pytest tests -q
```

Expected: failed workflows produce bounded diagnosis artifacts and never let
diagnosis trigger `act`.

Implementation note:

- Added `diagnose` artifact writing and CLI support for validated
  `failure-diagnoser` output.
- Author now diagnoses failed observe, act, export, safety review, uniqueness
  proof, review, run, and release-gate stages, then stops without executing
  diagnosis recommendations.
- Diagnosis context is schema-validated, sanitized, bounded to automation-root
  paths, and rejects mutating `recommendedCommand: act`.
- Author consumes the reviewed run result through `release-gate --latest-run-dir`
  to avoid duplicate fixture execution; fixture latest-run results accept native
  `status` while live success records still require explicit `executionStatus`.
- Verified with spec review, quality review fixes,
  `python -m pytest tests -q`,
  `python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3`,
  and `git diff --check`.

## Task 20: End-To-End Generated Artifact Authoring

**Files:**
- Modify: `scripts/rvr_v3/subagent_workflow.py`
- Modify: `scripts/rvr_v3/cli.py`
- Test: `tests/test_author_e2e.py`
- Modify: `templates/`
- Modify: `SKILL.md`
- Modify: `README.md`

- [x] **Step 1: Add failing end-to-end tests**

Required tests:

```text
test_author_e2e_from_natural_language_to_generated_artifacts
test_skill_runtime_adapter_contract_is_documented
test_author_e2e_promotes_only_after_safety_and_uniqueness
test_author_e2e_rejects_manual_reviewed_state
test_author_e2e_generated_artifacts_are_initially_generated
test_author_e2e_reviewed_fixture_result_is_not_release_ready
test_author_e2e_uses_configured_generated_output_dir
```

- [x] **Step 2: Implement the full fixture authoring lane**

The fixture authoring lane must execute:

```text
author natural-language goal
observe
scenario-explorer next-action
act
observe
scenario-explorer complete
export generated scenario and locators to generated/
safety-reviewer report artifact
prove-locators uniqueness proof
review promotion
run reviewed fixture scenario
release-gate fixture result with releaseReady false
```

- [x] **Step 3: Preserve generated/reviewed boundaries**

Assertions:

```text
exported artifacts are generated before review
only review command writes reviewed state
fixture proof never sets releaseReady true
manual edited reviewed state without review stamp fails validation
```

- [x] **Step 4: Update user-facing docs**

`SKILL.md` and `README.md` must show the natural-language authoring path first:

```powershell
rvr-v3 author --automation-root <root> --goal "<goal>" --locators <locators> --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated
```

Manual `validate`, `observe`, `act`, `export`, `review`, and `run` commands
remain reference/debugging surfaces.

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_author_e2e.py -q
python -m pytest tests -q
python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3
git diff --check
```

Expected: a natural-language fixture authoring run produces generated
artifacts under the configured generated output directory, review evidence,
reviewed fixture artifacts, and a non-release-ready fixture result without
manual artifact preparation.

Implementation note:

- Added end-to-end authoring coverage for natural-language fixture authoring,
  generated/reviewed artifact separation, safety-before-proof-before-review
  ordering, fixture `releaseReady: false`, and configured generated output
  directories.
- Added `--generated-output-dir` to `author`, defaulting to `generated` under
  `--output-dir` and rejecting paths outside the output directory.
- Author now rejects any generated scenario or locator draft that already has
  `review.state: reviewed` before the review command, including forged
  `reviewStamp` dictionaries.
- Updated README and SKILL guidance so the natural-language authoring path is
  first. Bare CLI/CI examples include `--subagent-script`; the skill runtime
  adapter may omit that fixture adapter when dispatching real SubAgents.
- Verified with spec review, quality review fixes,
  `python -m pytest tests -q`,
  `python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3`,
  and `git diff --check`.

## Task 20A: Locator Bootstrap And Candidate Discovery

**Files:**
- Create: `scripts/rvr_v3/locator_bootstrap.py`
- Modify: `scripts/rvr_v3/cli.py`
- Modify: `scripts/rvr_v3/subagent_workflow.py`
- Test: `tests/test_locator_bootstrap.py`
- Modify: `SKILL.md`
- Modify: `docs/runner-cli.md`

- [x] **Step 1: Add failing bootstrap tests**

Required tests:

```text
test_bootstrap_locators_from_fixture_tree
test_bootstrap_locators_marks_all_locators_generated
test_bootstrap_locators_rejects_ambiguous_duplicate_test_ids
test_author_can_start_with_locator_candidates_instead_of_reviewed_locators
test_author_does_not_require_user_to_handwrite_generated_locator_artifacts
```

- [x] **Step 2: Implement candidate extraction**

Create:

```python
def bootstrap_locators(
    *,
    automation_root: str | Path,
    fixture: str | Path,
    output_dir: str | Path,
) -> dict[str, object]:
    ...
```

Rules:

```text
read the current fixture or live tree through the runner backend
extract stable testId/objectName/page/role candidates
write generated-locator-candidates.yaml
mark every candidate review.state generated
fail on duplicate visible candidates with the same stable identity
do not promote anything to reviewed
```

- [x] **Step 3: Add CLI entry**

Add:

```text
rvr-v3 bootstrap-locators \
  --automation-root <root> \
  --fixture <bridge-fixture-json> \
  --output-dir generated \
  [--json]
```

- [x] **Step 4: Integrate with author workflow**

`author` may accept either:

```text
--locators <existing locator catalog>
--bootstrap-locators
```

When `--bootstrap-locators` is used, `author` creates generated locator
candidates first, uses them for exploration, and still requires
`prove-locators` plus `review` before any locator becomes reviewed.

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_locator_bootstrap.py -q
python -m pytest tests/test_author_e2e.py -q
python -m pytest tests -q
```

Expected: the workflow can start from natural-language goal plus observable
bridge state and does not require the user to hand-author generated locator
artifacts.

Implementation note:

- Added `bootstrap-locators` and `bootstrap_locators(...)` to generate
  fixture-backed locator candidates from visible current-page bridge elements.
- Integrated `author --bootstrap-locators` as the alternative to `--locators`;
  bootstrap candidates are used only for exploration/action safety and remain
  generated draft material.
- The author lane still exports run-specific generated locators, runs
  `safety-reviewer`, proves uniqueness, and promotes only through `review`.
- Updated skill/CLI/README docs so projects without an existing locator catalog
  can start from natural language plus observable bridge state.
- Verified with spec review, focused Task 20A tests,
  `python -m pytest tests -q`,
  `python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3`,
  and `git diff --check`.

## Task 21: Live Bridge Backend Main Path

**Files:**
- Modify: `scripts/rvr_v3/runner.py`
- Modify: `scripts/rvr_v3/bridge_client.py`
- Modify: `scripts/rvr_v3/cli.py`
- Modify: `scripts/rvr_v3/release_gate.py`
- Test: `tests/test_live_bridge_runner.py`
- Test: `tests/test_release_gate.py`
- Modify: `docs/runner-cli.md`
- Modify: `SKILL.md`

- [x] **Step 1: Add failing live backend tests**

Required tests:

```text
test_observe_can_use_live_bridge_url_and_token_env
test_act_can_use_live_bridge_url_and_token_env
test_run_can_write_live_success_record
test_release_gate_requires_live_record_for_release_ready
test_live_backend_rejects_missing_token_env_before_connect
test_live_backend_requires_bridge_session_id
test_live_backend_requires_window_binding
test_live_backend_rejects_non_loopback_url
test_live_backend_rejects_stale_session_response
test_live_backend_rejects_wrong_window_response
```

- [x] **Step 2: Add backend selection**

Runner commands must choose backend by options:

```text
--fixture -> FixtureBridge
--bridge-url + --token-env + --bridge-session-id + --window-binding -> BridgeClient-backed live bridge
fixture and bridge-url are mutually exclusive for one run
missing both fails before side effects
```

The CLI must add and preserve these live-only options:

```text
--bridge-session-id <id>
--window-binding <binding>
```

Do not weaken `BridgeClient` security checks to make live mode easier. The
runner must pass the existing required session and window binding values into
`BridgeClient`.

- [x] **Step 3: Enable live run proof**

`run` with live backend must write:

```json
{
  "apiVersion": "runtime-validation-runner-v3/v1",
  "kind": "RunResult",
  "executionStatus": "passed",
  "proofMode": "live",
  "releaseReady": true,
  "scenarioHash": "sha256:<current scenario hash>",
  "locatorHash": "sha256:<current locator hash>"
}
```

Only live proof may set `releaseReady: true`.

- [x] **Step 4: Update docs and skill guidance**

Docs must distinguish:

```text
fixture authoring and CI: fast deterministic proof, releaseReady false
live validation: required for releaseReady true
```

- [x] **Step 5: Verify**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_live_bridge_runner.py -q
python -m pytest tests/test_release_gate.py -q
python -m pytest tests -q
```

Expected: fixture and live backend paths are both available and release gating
requires live proof for release readiness.

Implementation note:
- Added fixture/live backend selection for `observe`, `act`, and `run`; live
  mode requires loopback `--bridge-url`, `--token-env`, `--bridge-session-id`,
  and `--window-binding` and delegates security validation to `BridgeClient`.
- Live `run` writes a hash-bound `RunResult` with `executionStatus: passed`,
  `proofMode: live`, and `releaseReady: true`; fixture proof remains
  `releaseReady: false`.
- Updated runner CLI and skill docs to distinguish fixture authoring/CI from
  live release validation.
- Verified with focused live runner tests, release-gate tests, full test suite,
  skill quick validation, and `git diff --check`.

## Task 22: Final Architecture Verification And Consumer Smoke

**Files:**
- Modify: `docs/implementation-plan-v2.md`
- Modify: `README.md`
- Modify: `SKILL.md`
- Test: `tests/test_skill_architecture.py`
- Test: `tests/test_author_e2e.py`

- [x] **Step 1: Add architecture regression tests**

Required tests:

```text
test_skill_documents_author_as_primary_natural_language_entry
test_runner_cli_docs_list_current_commands
test_no_docs_claim_manual_artifact_preparation_is_required_for_author
test_subagent_contracts_are_consumed_by_workflow_tests
```

- [x] **Step 2: Run local full verification**

Run:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests -q
python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3
git diff --check
```

Expected: all checks pass.

- [x] **Step 3: Run consumer fixture smoke in unifiedpromax**

Use the consuming project:

```powershell
cd E:\SuperClientProAi\unifiedpromax
rvr-v3 author --automation-root runtime-validation --goal "focus username" --runtime-config runtime.yaml --bootstrap-locators --fixture fixtures/bridge-fixture.json --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script fixtures/subagent-author.jsonl --json
```

Expected:

```text
author exits 0
generated artifacts are created under runtime-validation/generated or configured output
safety-review-report.json exists
uniqueness-proof.json exists
reviewed fixture run exists
releaseReady is false for fixture proof
no raw secret values appear in sanitized artifacts or workflow transcript
```

- [x] **Step 4: Update self-review coverage**

Append a final self-review section mapping:

```text
SubAgent entry: Tasks 14-16
generated artifacts without manual preparation: Tasks 16-20A
uniqueness proof closure: Task 17
safety/failure artifacts: Tasks 18-19
fixture/live split and release readiness: Task 21
consumer smoke: Task 22
```

Expected: the implementation plan explicitly covers the original
natural-language + SubAgent + CLI + generated artifacts architecture.

Implementation note:

- Added architecture regression tests for the primary `author` entry, current
  CLI command documentation, no manual generated-artifact preparation claims,
  and workflow consumption of SubAgent contracts.
- Ran local full verification with `python -m pytest tests -q`, skill quick
  validation, and `git diff --check`.
- Ran consumer fixture smoke in
  `E:\SuperClientProAICoding\unifiedpromax` with `rvr-v3 author
  --bootstrap-locators`; generated candidates, drafts, safety review,
  uniqueness proof, reviewed fixture run, and release gate artifacts were
  produced under `runtime-validation/build/rvr-v3`.
- Verified fixture smoke `releaseReady: false` and no raw smoke secret strings
  in sanitized build artifacts.

## Self-Review

Spec coverage:

- V3-D001 and V3-D020: Tasks 4 and 10.
- V3-D002 and V3-D008: Tasks 3, 6, 7, and 9.
- V3-D003 and V3-D010: Task 12.
- V3-D004, V3-D012, and V3-D013: Tasks 7, 8, and 9.
- V3-D005, V3-D015, and V3-D016: Tasks 2, 3, 8, and templates.
- V3-D006: Task 5.
- V3-D007: Task 3.
- V3-D009: Task 1.
- V3-D011 and V3-D019: Tasks 7, 10, 11, and 13.
- V3-D014: Tasks 1, 3, 6, 7, 8, 9, and 11.
- V3-D017 and V3-D018: Task 9.

Review feedback coverage:

- Missing `explore`/`run`: Task 7.
- Bypassable review: Task 9.
- Cleanup contradiction: Task 3.
- Fake `act`: Tasks 4 and 6.
- Weak validation: Task 3.
- CLI/automation-root mismatch: Tasks 1 and 2.
- Packaging/PYTHONPATH: Task 1.
- Bridge security: Task 10 and Task 12.
- Evidence leakage: Task 5 and Task 8.
- Fixture/live split: Task 11.
- SubAgent entry: Tasks 14-16.
- Generated artifacts without manual preparation: Tasks 16-20A.
- Uniqueness proof closure: Task 17.
- Safety and failure artifacts: Tasks 18-19.
- Fixture/live split and release readiness: Task 21.
- Consumer smoke: Task 22.

Placeholder scan:

- No placeholder markers are used.
- Each task has explicit files, tests, implementation requirements, commands,
  and expected outcomes.
