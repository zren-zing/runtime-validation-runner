# Client Automation Testing Execution Boundaries

This reference captures the stable operating boundaries for
`client-automation-testing` and is intended for repeated skill use.

## Supported Lanes

- `uia` is the primary interactive lane.
- `vision` is a proof-only fallback lane for visual waits and assertions.
- `pointer` is an explicit, reviewed, target-window-scoped fallback lane for
  physical-input gaps.
- No other automation lane is allowed.

## Interaction Rules

- Use UIA first for click, fill, invoke, drag, type, wait, and read actions.
- Try UIA pattern execution and target-window message execution before any real
  external mouse or keyboard input.
- Do not use UIA wrapper mouse helpers as a "safe" shortcut.
- Physical input is outside this skill's execution path. Treat any physical
  input requirement without reviewed pointer fallback as a coverage gap for
  mapper or application repair.

## Vision Rules

- Vision may be used only for target-window screenshots, visual waits, and
  visible-proof assertions.
- Vision must not click, fill, invoke, drag, type, or read hidden UI state.
- Vision fallback must be explicitly declared and backed by reviewed locator
  metadata.
- Vision recognition may support pointer targeting only when the pointer lane
  is also reviewed.

## Pointer Rules

- Pointer must be declared only as `fallbackVia: pointer`; `via: pointer` is
  invalid.
- Pointer may cover click, fill, drag, type, right_click, and double_click only.
  It must not cover invoke, read, assert, wait, screenshot, or hidden state.
- Pointer fallback requires reviewed vision and pointer locator lanes.
- Pointer execution must be scoped to the bound target window, recapture
  immediately before the action, match exactly one target with confidence at
  least `0.9`, and verify the postcondition.
- If any gate fails, fail closed and report the UIA remediation requirement
  instead of operating out of band.

## Evidence Boundary

- Scope screenshots, OCR sources, crops, and matches to the bound application
  window.
- Never capture the full desktop or unrelated windows.
- Do not write secrets, runtime config values, OCR text, screenshots, or raw
  evidence to stdout or committed files.

## Mapper Handoff

- Use mapper when business-domain selection is ambiguous.
- Use mapper when UIA coverage is missing, weak, or interactive input would be
  required.
- Use mapper feedback flow for locator/state/assertion gaps discovered during
  live runs.
- Use mapper UIA remediation output to decide whether to expose AutomationId,
  ControlType, Name, bounds, enabled/visible state, and required UIA patterns
  instead of relying on pointer fallback.
