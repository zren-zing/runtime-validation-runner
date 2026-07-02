---
name: client-automation-mapper
description: Generate, assess, validate, review, diagnose, and scrub application-neutral client automation maps for a UIA-first test system with reviewed vision fallback. Use when working on UIA discovery candidates, vision candidates, locators.yaml, flow review metadata, coverage gaps, fallback readiness, evidence hygiene, or map doctor output.
---

# Client Automation Mapper

Use this skill to operate the map-authoring and coverage-assessment side of the
client automation contract. It helps produce reviewed UIA locators, scoped
vision fallback candidates, coverage snapshots, and actionable diagnostics.

## Rules

- Support only `uia` and `vision`.
- Keep discovery deterministic unless a future task explicitly adds a live
  driver behind the same contract.
- Treat vision as a proof and fallback recognition lane only; never use it to
  click, fill, invoke, drag, type, or read UI state.
- Do not introduce any automation lane beyond UIA and vision.
- Never replace a reviewed UIA locator with a vision fallback automatically.
- Preserve stronger review states such as `ci-approved`.
- Keep maps and examples application-neutral.
- Treat raw screenshots, OCR text, UIA dumps, and template crops as restricted
  evidence unless explicitly retained for local debugging.

## Commands

Run commands from this skill directory or pass the script path explicitly.

```powershell
python scripts/client_automation_mapper.py discover-uia --automation-root <root> --process-name <name> --fixture <uia-json>
python scripts/client_automation_mapper.py capture-session --automation-root <root> --exe <client-executable>
python scripts/client_automation_mapper.py discover-vision --automation-root <root> --window-binding <binding-json> --fixture <vision-json>
python scripts/client_automation_mapper.py validate --automation-root <root> --all --ci
python scripts/client_automation_mapper.py assess-uia-coverage --automation-root <root> --all --fixture <coverage-json>
python scripts/client_automation_mapper.py validate-vision --automation-root <root> --all --ci
python scripts/client_automation_mapper.py mark-reviewed --automation-root <root> --target <target> --lane uia
python scripts/client_automation_mapper.py doctor --automation-root <root> --target <target>
python scripts/client_automation_mapper.py scrub-evidence --automation-root <root> --check
python scripts/client_automation_mapper.py apply-feedback --automation-root <root> --feedback <map-feedback.json> --output <map-patch.json>
python scripts/client_automation_mapper.py capture-state --automation-root <root> --fixture <state-fixture.json> --reason <reason> --output <state-capture.json>
```

Discovery commands currently use fixture JSON for deterministic candidate
generation. `discover-uia` can also collect live UIA candidates when no fixture
is supplied. It requires exactly one target selector: `--exe`,
`--process-name`, or `--window-binding`.

Use `capture-session` for manual navigation plus automatic capture. The user
drives the client UI; the mapper polls UIA, detects new page fingerprints, asks
whether to save, skip, merge, or stop, and writes `pages.yaml`,
`evidence/<page>.uia.json`, and generated locator candidates.
`discover-vision` requires a window binding and blocks restricted/raw artifacts
unless `--debug-retain-raw` is explicit.

Use `apply-feedback` after `client-automation-testing run --live` reports
coverage gaps. It consumes `map-feedback.json` and writes a generated
`map-patch.json` for review. Generated patches must not silently promote
locators, flows, or assertions to reviewed state.

Use `capture-state` for targeted dynamic-state capture such as menus, dialogs,
dropdowns, expanded panels, or newly visible regions. The current command shape
uses fixture input for deterministic verification; live capture must still stay
within UIA plus proof-only vision and must preserve reviewed map content.

Use `mark-reviewed --lane flow --flow <flow-name> --target <target>` only when
the named flow directly contains the target. The command fails closed when the
flow does not contain that target.

## Resources

- `scripts/client_automation_mapper.py`: CLI entry point.
- `scripts/client_automation_contracts.py`: shared YAML contract and compiler.
- `scripts/client_automation_coverage.py`: coverage and baseline helpers.
- `scripts/client_automation_boundary.py`: window binding and evidence boundary
  helpers.
- `references/client-automation-mapper-design.md`: detailed design.
- `references/client-automation-implementation-plan.md`: implementation plan.

Read the reference design only when changing behavior or resolving an ambiguity.
