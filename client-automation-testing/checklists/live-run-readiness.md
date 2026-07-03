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
- Physical input is not required; if it is required, stop and repair the map or
  UIA exposure before proceeding.
- No step depends on full-desktop capture.
- No step assumes hidden endpoints, source inspection, or bridge hooks.

## Expected Outputs

- Result JSON path is known.
- Feedback output path is set when live repair signals are needed.
- Restricted evidence retention is disabled unless explicit local debugging is
  required.
