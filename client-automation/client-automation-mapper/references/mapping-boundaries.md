# Client Automation Mapper Mapping Boundaries

This reference captures the stable operating boundaries for
`client-automation-mapper` and is intended for repeated skill use.

## Supported Lanes

- `uia` is the primary discovery lane.
- `vision` is the fallback recognition and visible-proof lane.
- `pointer` is the reviewed OS-input fallback lane for operating a reviewed
  unique vision match when UIA is absent.
- No other automation lane is allowed.

## Discovery Rules

- UIA discovery collects candidates; it does not infer business intent by
  itself.
- `discover-uia` is a single-state capture. The target application must already
  be running and positioned on the page/state to inspect.
- `discover-uia --exe` selects an already-running process by executable name; it
  must not launch, navigate, or terminate the application.
- Use `capture-session` when the operator needs to navigate through multiple
  pages, dialogs, menus, or transient states.
- Capture-session may group the captured UIA tree into reviewable runtime
  regions when container paths and bounds are present. These regions describe
  the observed target-window hierarchy only; they are not source-derived route
  declarations.
- If the requested capture mode is ambiguous, ask whether to capture the current
  prepared state or run a guided multi-state session.
- Vision discovery produces reviewable candidates only; it does not create
  trusted locators automatically.
- Pointer fallback candidates are reviewable candidates only; they must not be
  used until explicitly reviewed or CI-approved.
- Generated UIA locator candidates are also reviewable candidates. Do not use
  them for mutating live execution until the target lane is reviewed.
- Do not use bridge hooks, hidden protocols, source inspection, or full-desktop
  capture.
- Do not use full-desktop capture.

## Review Rules

- Review state is lane-specific: UIA review does not imply vision review.
- Never replace a reviewed UIA locator with vision fallback automatically.
- Pointer review is separate from UIA and vision review. Do not add, promote, or
  run pointer fallback silently.
- Pointer fallback requires target-window scope, a reviewed unique vision match,
  configured minimum confidence, pre-action recapture, postcondition
  verification, and fail-closed behavior.
- Never delete reviewed locators during regeneration.
- Generated business-domain mapping stays generated until a human confirms or
  disambiguates it.
- For each fallback target/action, produce UIA remediation requirements:
  required `AutomationId`, `ControlType`, `Name`, enabled state, visible state,
  non-empty target-window bounds, and required patterns such as
  `InvokePattern`, `ValuePattern`, `TextPattern`, `SelectionItem`,
  `ExpandCollapse`, `Grid`, and `Table` where applicable.

## Evidence Boundary

- Scope UIA dumps, screenshots, OCR sources, and visual matches to the selected
  application window.
- Do not use pointer fallback against the full desktop, an active screen, an
  unbound window, stale evidence, or multiple visual matches.
- Treat raw screenshots, OCR text, UIA dumps, and template crops as restricted
  evidence by default.
- Do not copy raw evidence into committed YAML.

## Testing Handoff

- Produce reviewed domain metadata before testing uses `--business-domain`.
- Produce fresh coverage snapshots before testing CI relies on them.
- Use `capture-state` for dynamic-state gaps and `apply-feedback` for generated
  patch proposals.
