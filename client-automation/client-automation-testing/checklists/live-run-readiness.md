# Client Automation Testing Live Run Readiness Checklist

Use this checklist before `run --live`.

## Preconditions

- The scenario or business-domain target is unambiguous.
- The target window is bound and matches the intended application.
- Required locators and flows are present.
- Required secrets are available through `secretRef`.
- Runtime config matches an allowed environment.

## Safety Gates

- UIA is the primary path for every interactive step.
- Any declared vision fallback is reviewed and scoped.
- Any declared pointer fallback is reviewed, backed by reviewed vision
  recognition, scoped to the target window, and limited to supported input
  actions.
- Physical input is not required outside reviewed pointer fallback; if it is
  required, stop and repair the map or UIA exposure before proceeding.
- No step depends on full-desktop capture.
- No step assumes hidden endpoints, source inspection, or bridge hooks.
- UIA remediation requirements are recorded for every step that still needs
  pointer fallback.

## Expected Outputs

- Result JSON path is known.
- Feedback output path is set when live repair signals are needed.
- Restricted evidence retention is disabled unless explicit local debugging is
  required.
