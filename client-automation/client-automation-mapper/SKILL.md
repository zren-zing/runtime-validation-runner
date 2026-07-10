---
name: client-automation-mapper
description: Use when generating, assessing, validating, reviewing, diagnosing, or scrubbing client automation maps for already-running clients; when working on UIA discovery candidates, target-window vision candidates, locators.yaml, pages.yaml, flows.yaml, flow review metadata, coverage gaps, fallback readiness, evidence hygiene, map doctor output, business-domain inference, testing feedback, or map patches.
---

# Client Automation Mapper

Use this skill to operate the map-authoring and coverage-assessment side of the
client automation contract. It helps produce reviewed UIA locators, scoped
vision recognition candidates, reviewed pointer fallback candidates, UIA
remediation requirements, coverage snapshots, and actionable diagnostics.

## Rules

- Support only `uia`, `vision`, and `pointer`.
- Do not use bridge drivers, hidden application endpoints, hidden protocols,
  debug-only hooks, or application source inspection to infer business paths,
  actions, or locators.
- Keep discovery deterministic unless a future task explicitly adds a live
  driver behind the same contract.
- Treat vision as a proof and fallback recognition lane only; never use vision
  itself to click, fill, invoke, drag, type, or read UI state.
- Treat pointer as a reviewed OS-input fallback lane only. Pointer fallback must
  be target-window scoped, backed by a reviewed unique vision match, meet a
  configured minimum confidence, recapture before action, verify a postcondition
  after action, and fail closed when any precondition or postcondition is not
  satisfied.
- Do not introduce any automation lane beyond UIA, vision, and pointer.
- Never replace a reviewed UIA locator with a vision fallback automatically.
- Never add, promote, or use pointer fallback silently. Generated pointer
  fallback remains reviewable until explicitly reviewed or CI-approved.
- Preserve stronger review states such as `ci-approved`.
- Keep maps and examples application-neutral.
- Scope every live vision screenshot, crop, OCR source, visual hash, and target
  match to the selected application window. Never capture the full desktop,
  active screen, or unrelated user windows.
- Reject visual evidence when its `windowBindingId` is missing or does not
  match the selected application window.
- Treat raw screenshots, OCR text, UIA dumps, and template crops as restricted
  evidence unless explicitly retained for local debugging.
- Produce UIA remediation requirements for fallback targets and actions so
  consumers can choose to expose better UIA instead of approving fallback.

## Do Not Use This Skill When

- The task is to execute an already-reviewed scenario or produce runtime
  result JSON. Use `client-automation-testing`.
- The requested path needs bridge hooks, hidden protocols, source scanning,
  full-desktop screenshots, unreviewed pointer actions, or vision-only
  clicks/fills. Those are outside this skill.
- The user asks to silently approve generated locators, generated flows, or
  generated business-domain mappings. Generated output must remain reviewable
  until explicitly reviewed.

## Commands

Run commands from this skill directory or pass the script path explicitly.

```powershell
python scripts/client_automation_mapper.py discover-uia --automation-root <root> --process-name <name> --fixture <uia-json>
python scripts/client_automation_mapper.py capture-session --automation-root <root> --process-name <name> --ready-confirm --capture-unchanged --capture-visual
python scripts/client_automation_mapper.py discover-vision --automation-root <root> --window-binding <binding-json> --fixture <vision-json>
python scripts/client_automation_mapper.py infer-business --automation-root <root> --fixture <captured-state-json>
python scripts/client_automation_mapper.py validate --automation-root <root> --all --ci
python scripts/client_automation_mapper.py assess-uia-coverage --automation-root <root> --all --fixture <coverage-json>
python scripts/client_automation_mapper.py validate-vision --automation-root <root> --all --ci
python scripts/client_automation_mapper.py mark-reviewed --automation-root <root> --target <target> --lane uia
python scripts/client_automation_mapper.py mark-reviewed --automation-root <root> --target <target> --lane flow --flow <flow-name>
python scripts/client_automation_mapper.py doctor --automation-root <root> --target <target>
python scripts/client_automation_mapper.py scrub-evidence --automation-root <root> --check
python scripts/client_automation_mapper.py apply-feedback --automation-root <root> --feedback <map-feedback.json> --output <map-patch.json>
python scripts/client_automation_mapper.py capture-state --automation-root <root> --fixture <state-fixture.json> --reason <reason> --output <state-capture.json>
```

Live map generation policy:

- Treat `capture-session --ready-confirm --capture-unchanged --capture-visual`
  as the first-priority command when the user asks to generate, build, map, or
  refresh a map for an already-running client, application, window, module, or
  business view.
- Do not run `discover-uia` first as a shortcut, probe, or "good enough" map
  when the request is worded as map generation. `discover-uia` is a narrow
  single-state snapshot, not the default map-generation workflow.
- Ask the operator to prepare and confirm each page, dialog, menu, popup,
  dropdown, or dynamic state before saving it. After each saved capture, report
  the reviewable summary and ask what state to capture next.
- If the current shell cannot support interactive `--ready-confirm`, stop and
  ask the user how to proceed instead of silently using `discover-uia` or an
  auto-save decision script. Use `--decision-script` only when the user
  explicitly requests non-interactive capture or supplies the planned states.
- Use `discover-uia` only when the user explicitly requests a single current
  state, snapshot, locator probe, or one already-prepared screen and confirms
  that unvisited states are out of scope.

Discovery commands currently use fixture JSON for deterministic candidate
generation. `discover-uia` can also collect live UIA candidates when no fixture
is supplied. It is a single-state capture for an already-running application
whose current page/state has been prepared by the operator. It requires exactly
one target selector: `--exe`, `--pid`, or `--process-name`. `--exe` identifies
an already-running process by executable name; it must not launch the
application, navigate it, or imply that unvisited screens do not exist. If the
user asks for map generation, prefer guided multi-state `capture-session`; ask
only to identify the target, confirm interactive readiness, or clarify that the
user really wants a single-state capture.

Use `capture-session` for manual navigation plus automatic capture. The user
drives the client UI and only confirms when the current interface is ready to
capture. The mapper decides whether UIA changed, whether the fingerprint is a
duplicate, and how to record the state. Use `--capture-unchanged` for transient
states such as context menus, dropdowns, or popups where UIA may not expose a
new tree. Use `--capture-visual` to add a visual evidence hash so mapper can
distinguish "UIA unchanged but visual state changed" from "nothing observable
changed." Live visual capture requires an already-running target selected by
`--pid` or `--process-name`; use `--visual-fixture-dir` only for deterministic
tests. Captures write `pages.yaml`, `evidence/<page>.uia.json`, optional
`evidence/<page>.visual.bin`, and generated locator candidates.
After every operator-confirmed capture, report a reviewable summary to the
operator before asking for the next state: page id, candidate count,
`uiaChanged`/`visualChanged` signals, UIA and visual evidence paths, fingerprint,
runtime UIA-derived regions, and representative UIA candidates with target,
automation id, name, and control type. The summary must include a
natural-language review focus that a product
operator can understand, such as likely module or state, captured entrances or
actions, input/security/menu/list counts, and the core items the operator should
confirm. Do not reduce this to a bare "captured" acknowledgement or only raw
technical identifiers.
`discover-vision` requires a window binding and blocks restricted/raw artifacts
unless `--debug-retain-raw` is explicit.
Generated locator candidates are reviewable map material only. Do not use them
for mutating `client-automation-testing run --live` execution until the target
lane has been explicitly reviewed. Generated pointer fallback is also
review-only until the fallback is reviewed or CI-approved.

Capture mode decision:

- Use `capture-session --ready-confirm --capture-unchanged --capture-visual`
  first when generating a map for an already-running client or when scope is
  ambiguous.
- Use `capture-session --ready-confirm --capture-unchanged --capture-visual`
  when mapping multiple pages, dialogs, menus, popups, or user-driven states.
- Use `discover-uia` only when the target application is already open on the
  exact page/state to capture, one UIA tree snapshot is enough, and the user has
  confirmed that scope.
- Do not infer total application coverage from a single `discover-uia` result.

Use `infer-business` after UIA and target-window vision capture. It combines
structural UIA signals with scoped visual signals to propose a generated
business-domain mapping, confidence, evidence, alternatives, and focused review
questions. Business-domain signal rules must come from captured/reviewed map
metadata, not hard-coded application terms. The user confirms or disambiguates;
mapper still owns the merge into reviewable map files.

Use `apply-feedback` after `client-automation-testing run --live` reports
coverage gaps. It consumes `map-feedback.json` and writes a generated
`map-patch.json` for review. Preserve scenario step, status, severity, window
binding, candidate hints, and evidence context from testing feedback. Generated
patches must not silently promote locators, flows, assertions, or pointer
fallback to reviewed state. When feedback identifies a UIA gap, include UIA
remediation requirements for the affected target/action: required
`AutomationId`, `ControlType`, `Name`, enabled state, visible state, non-empty
target-window bounds, and required patterns such as `InvokePattern`,
`ValuePattern`, `TextPattern`, `SelectionItem`, `ExpandCollapse`, `Grid`, and
`Table` where applicable.

Use `capture-state` for targeted dynamic-state capture such as menus, dialogs,
dropdowns, expanded panels, or newly visible regions. The current command shape
uses fixture input for deterministic verification; live capture must still stay
within UIA plus target-window proof vision and reviewed pointer fallback
boundaries, and must preserve reviewed map content.

Use `mark-reviewed --lane flow --flow <flow-name> --target <target>` only when
the named flow directly contains the target. The command fails closed when the
flow does not contain that target.

Mapper-to-testing handoff rules:

- After `infer-business` is reviewed and merged into scenario metadata or
  policy, testing may use `--business-domain <domain>`.
- After `assess-uia-coverage` produces a fresh snapshot, testing must consume it
  with `validate --ci --coverage-snapshot <snapshot.json>`.
- When UIA is absent and fallback operation is requested, testing may use
  pointer only after reviewed or CI-approved fallback metadata confirms target
  window scope, unique reviewed vision recognition, minimum confidence,
  pre-action recapture, postcondition verification, and fail-closed behavior.
- When testing feedback asks for `capture-state`, capture the named dynamic
  state before producing or applying map patches.
- When testing feedback asks for `apply-feedback`, produce a generated patch for
  review and leave existing reviewed content intact.

## Resources

- `scripts/client_automation_mapper.py`: CLI entry point.
- `scripts/mapper/discovery/`: UIA discovery and target-window vision capture.
- `scripts/mapper/capture/`: capture-session orchestration.
- `scripts/mapper/inference/`: UIA + vision business-domain inference.
- `scripts/mapper/validation/`: map validation and coverage helpers.
- `scripts/mapper/hygiene/`: evidence cleanup safeguards.
- `scripts/mapper/io/`: JSON/YAML/source file helpers.
- `scripts/client_automation_contracts.py`: shared YAML contract and compiler.
- `scripts/client_automation_coverage.py`: coverage and baseline helpers.
- `scripts/client_automation_boundary.py`: window binding and evidence boundary
  helpers.
- `references/mapping-boundaries.md`: durable mapping and review boundaries.
- `checklists/map-review-readiness.md`: operator checklist for review handoff.
- `examples/uia-discovery-fixture.json`: deterministic UIA discovery fixture.
- `examples/business-inference-fixture.json`: deterministic business-domain
  inference fixture.
- `examples/map-feedback.json`: testing feedback payload shape for
  `apply-feedback`; replace source hashes with current hashes from testing
  output before using it.
- `templates/locators.yaml`: starter locator map.
- `templates/flows.yaml`: starter flow map.
- `templates/vision-fallback.yaml`: opt-in vision recognition plus pointer
  fallback and UIA remediation snippet.

Use the local reference, checklist, example, and template files for repeated
operational guidance.
