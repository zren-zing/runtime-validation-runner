# Skill And SubAgent Contract Hardening Plan

Status: Accepted for direct execution in current side conversation
Date: 2026-07-08

## Goal

Make the v3 skill and SubAgent contract surface stable, executable, and
machine-checked without expanding the `rvr-v3` CLI or letting SubAgents bypass
the runner. The target outcome is:

- `SKILL.md` workflow commands match the current CLI parser.
- Every SubAgent JSON example is parseable and accepted by a shared contract
  validator.
- SubAgent outputs can be translated into a controlled command plan.
- Command plans describe the next `rvr-v3` command but never execute it.
- Review-gate hash fields are documented using the same source rules as the
  runner implementation.

## Non-Goals

- Do not add `rvr-v3 --subagent-output`.
- Do not make the CLI read SubAgent markdown.
- Do not let SubAgents call the Qt bridge directly.
- Do not let SubAgents write `review.state: reviewed`.
- Do not change Qt bridge, runner execution, or review promotion logic.
- Do not commit unless explicitly requested after implementation.

## Architecture

```text
SKILL.md
  -> workflow entry, resource navigation, SubAgent dispatch rules

references/subagents/*.md
  -> role-specific inputs, outputs, examples, and forbidden actions

scripts/rvr_v3/subagent_contracts.py
  -> validate_subagent_output(role, payload)
  -> command_plan_from_subagent_output(role, payload)

rvr-v3 runner
  -> existing validate/observe/act/explore/run/export/review/release-gate
```

The contract layer is a validation and planning boundary. It does not execute
runner commands, mutate artifacts, or promote generated material.

## Confirmed Design Decisions

- Put the contract layer in production package code:
  `scripts/rvr_v3/subagent_contracts.py`.
- Use strict core schemas with one controlled extension field: `metadata`.
- Add command-plan generation to close the stable-consumption gap.
- Keep `scenario-explorer`, `safety-reviewer`, and `failure-diagnoser` command
  plans bounded by their roles.
- Validate documentation examples and CLI snippets in tests.

## Task 1: Contract Tests

Files:

- Modify/Create: `tests/test_subagent_contracts.py`

Requirements:

- Extract `rvr-v3 ...` commands from `SKILL.md` PowerShell blocks and validate
  them with `build_parser().parse_args()`.
- Extract JSON examples from the three SubAgent markdown files.
- Validate each example with `validate_subagent_output(role, payload)`.
- Translate each example with
  `command_plan_from_subagent_output(role, payload)`.
- Reject bad payloads for missing fields, wrong enums, bad hashes, conflicting
  safety report status, and unknown top-level fields outside `metadata`.

Target drift check:

- The tests must protect the accepted architecture, not merely check that files
  or strings exist.

## Task 2: Contract Validator And Command Plans

Files:

- Create: `scripts/rvr_v3/subagent_contracts.py`

Public API:

```python
class ContractError(ValueError): ...

def validate_subagent_output(role: str, payload: dict[str, object]) -> None: ...

def command_plan_from_subagent_output(role: str, payload: dict[str, object]) -> dict[str, object]: ...
```

Rules:

- Unknown roles fail.
- Unknown top-level fields fail unless the field is `metadata`.
- Hash fields use `sha256:<64 lowercase hex>`.
- `scenario-explorer` supports `next-action`, `observe-required`,
  `complete`, and `blocked`.
- `safety-reviewer` supports `SafetyReviewReport` with `passed` or `failed`.
- `failure-diagnoser` supports `diagnosed` and `needs-evidence`.
- Mutating `act` command plans are allowed only for `scenario-explorer`
  `next-action`.
- `failure-diagnoser` must not produce a mutating `act` command plan.

Target drift check:

- The module must remain a schema/planning layer and must not import runner
  execution modules.

## Task 3: Skill Workflow Alignment

Files:

- Modify: `SKILL.md`

Requirements:

- Replace stale `explore` command options with current `--goal` form.
- Replace stale `release-gate --run-result` with current
  `--latest-run-dir` or `--live-success-record` options.
- Clarify that SubAgent command plans are advisory and still require the main
  skill/operator to invoke `rvr-v3`.

Target drift check:

- Do not document future CLI options as if they already exist.

## Task 4: SubAgent Contract Documents

Files:

- Modify: `references/subagents/scenario-explorer.md`
- Modify: `references/subagents/safety-reviewer.md`
- Modify: `references/subagents/failure-diagnoser.md`

Requirements:

- Add full JSON examples for every declared status.
- Document command-plan mapping for each role.
- Document safety-review hash sources:
  - `traceHash`: SHA-256 of trace JSON file bytes.
  - `scenarioHash`: `canonical_digest(scenario_hash_payload(scenario))`.
  - `locatorHash`: `canonical_digest(locators)`.
- Keep examples valid under `subagent_contracts.py`.

Target drift check:

- The docs must describe only bounded advisory outputs, not execution authority.

## Task 5: Verification

Commands:

```powershell
cd runtime-validation-runner-v3
python -m pytest tests/test_subagent_contracts.py -q
python -m pytest tests/test_skill_architecture.py -q
python -m pytest tests -q
python C:/Users/HP/.codex/skills/.system/skill-creator/scripts/quick_validate.py runtime-validation-runner-v3
git diff --check
```

Expected result:

- Contract tests pass.
- Existing v3 tests pass.
- Skill validation passes.
- Whitespace check passes.

Target drift check:

- The diff must stay limited to skill/SubAgent contract hardening and tests.
