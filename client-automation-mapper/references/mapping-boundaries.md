# Client Automation Mapper Mapping Boundaries

This reference captures the stable operating boundaries for
`client-automation-mapper` and is intended for repeated skill use.

## Supported Lanes

- `uia` is the primary discovery lane.
- `vision` is the fallback recognition and visible-proof lane.
- No other automation lane is allowed.

## Discovery Rules

- UIA discovery collects candidates; it does not infer business intent by
  itself.
- Vision discovery produces reviewable candidates only; it does not create
  trusted locators automatically.
- Generated UIA locator candidates are also reviewable candidates. Do not use
  them for mutating live execution until the target lane is reviewed.
- Do not use bridge hooks, hidden protocols, source inspection, or full-desktop
  capture.

## Review Rules

- Review state is lane-specific: UIA review does not imply vision review.
- Never replace a reviewed UIA locator with vision fallback automatically.
- Never delete reviewed locators during regeneration.
- Generated business-domain mapping stays generated until a human confirms or
  disambiguates it.

## Evidence Boundary

- Scope UIA dumps, screenshots, OCR sources, and visual matches to the selected
  application window.
- Treat raw screenshots, OCR text, UIA dumps, and template crops as restricted
  evidence by default.
- Do not copy raw evidence into committed YAML.

## Testing Handoff

- Produce reviewed domain metadata before testing uses `--business-domain`.
- Produce fresh coverage snapshots before testing CI relies on them.
- Use `capture-state` for dynamic-state gaps and `apply-feedback` for generated
  patch proposals.
