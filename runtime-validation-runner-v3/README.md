# Runtime Validation Runner V3

`runtime-validation-runner-v3` is a standalone design surface for Qt/QML
desktop automation using an explicit Testability Bridge plus a skill-led,
agent-assisted observe-plan-act workflow.

This directory is intentionally independent from:

- `runtime-validation-runner-v2`
- `client-automation-testing`
- `client-automation-mapper`

Do not import their scripts, reuse their map contracts, or treat their scope
decisions as v3 decisions unless a future migration document explicitly says
so.

Application-specific artifacts live in the consuming Qt project under a
consumer-owned `runtime-validation/` directory. The v3 runner receives that path
through `--automation-root`.

## Authoring Path

Start with natural-language artifact authoring:

```powershell
rvr-v3 author --automation-root <root> --goal "<goal>" --locators <locators> --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script <subagent-script.jsonl>
```

If the project does not have a locator catalog yet, bootstrap candidates from
the current fixture tree and let author use them for exploration:

```powershell
rvr-v3 author --automation-root <root> --goal "<goal>" --bootstrap-locators --runtime-config <runtime-config> --fixture <fixture> --output-dir build/rvr-v3 --generated-output-dir generated --subagent-script <subagent-script.jsonl>
```

The skill runtime adapter may omit this CLI fixture adapter parameter when it
dispatches real SubAgents directly; bare CLI/CI uses --subagent-script.

The author lane observes the fixture, asks `scenario-explorer` for bounded next
actions, optionally creates generated locator candidates, exports generated
scenario and locator drafts, requests
`safety-reviewer`, proves locator uniqueness, promotes only through
`rvr-v3 review`, runs the reviewed fixture scenario, and writes a fixture
release gate result with `releaseReady: false`.

Manual validate/observe/act/export/review/run commands remain reference/debug
surfaces. Use them to inspect or reproduce an individual gate, not as the
preferred authoring path.

## Direction

V3 is for Qt/QML applications where external Windows UI Automation is not
stable enough to see the real interface. The application exposes a local,
authenticated, test-build-only bridge. The runner and agent use that bridge to
observe page state, locate controls by stable `testId` or `objectName`, execute
allowlisted UI actions, and verify state after every step.

The v3 runner is planned in Python. The Qt application-side bridge is planned
as a small C++/Qt module with QML conventions for stable `testId`/`objectName`
and page state.

LLM integration is planned as a skill main entry with optional SubAgent roles.
The skill owns workflow, safety rules, templates, and runner invocation.
SubAgents may help with scenario exploration, safety review, or failure
diagnosis, but they are not the bottom-level automation engine.

```text
user scenario
  |
  v
runtime-validation-runner-v3 skill
  |
  +-- optional scenario/review/diagnosis SubAgents
  |
  v
v3 runner
  |
  v
Qt Testability Bridge
  |
  v
Qt/QML desktop application
```

## Documents

- [Accepted decisions](./docs/decisions.md)
- [Qt Bridge and agent design](./docs/qt-bridge-agent-design.md)
- [Bridge contract](./docs/bridge-contract.md)
- [Scenario contract](./docs/scenario-contract.md)
- [SubAgent roles](./docs/subagent-roles.md)
- [Runner CLI](./docs/runner-cli.md)
- [Consumer artifact layout](./docs/consumer-artifact-layout.md)
- [Implementation plan](./docs/implementation-plan.md)
- [Implementation plan V2](./docs/implementation-plan-v2.md)
- [Implementation plan adversarial review](./docs/implementation-plan-adversarial-review.md)

Starter templates live under `templates/` as references. The preferred path is
`rvr-v3 author` with `--bootstrap-locators`, which generates draft artifacts in
the consuming application's `runtime-validation/` tree without requiring users
to copy or hand-prepare generated files first.

## Implementation Status

Implementation should follow [docs/implementation-plan-v2.md](./docs/implementation-plan-v2.md).
The older [docs/implementation-plan.md](./docs/implementation-plan.md) is
retained as a superseded draft.

## Scope

In scope:

- Qt/QML Testability Bridge contract.
- Natural-language scenario exploration through observe-plan-act.
- Ordinary username/password login through `secretRef` values.
- Scenario-owned test data with cleanup or final-state assertions.
- Deterministic scenario export after successful exploration.
- Two-stage validation: deterministic fixture CI first, then required live Qt
  validation after fixture gates pass.
- Bridge locator review and evidence rules.
- Target-window screenshots, bridge tree dumps, logs, and action traces.
- Low-risk and recoverable workflows for the MVP.

Out of scope:

- Hidden protocols or release-build automation servers.
- Source scanning to infer business paths.
- Test-only business shortcuts.
- MFA, CAPTCHA, or external identity challenge automation in the MVP.
- Destructive or unrecoverable workflows in the MVP.
- Full-desktop screenshots.
- Coupling to the existing `client-automation-*` skills.
