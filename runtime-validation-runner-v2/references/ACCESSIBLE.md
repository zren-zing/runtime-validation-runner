# Accessible Contract

`runtime-validation-runner-v2` drives Windows clients through UI Automation.
Scenarios refer to stable logical anchors such as `login.username.input`.
The driver resolves each anchor in this order:

1. Exact `AutomationId` match.
2. Exact UIA `Name` match from `accessible_names` in the runtime config.
3. Exact UIA `Name` match equal to the anchor itself.

Prefer exposing the logical anchor as `AutomationId`. Use `accessible_names`
only when the application framework cannot expose a stable `AutomationId`.

## Client Requirements

Expose each automatable UI element with:

- A stable `AutomationId` or stable `Name`.
- A useful UIA control type, such as `EditControl`, `ButtonControl`,
  `PaneControl`, `ImageControl`, or `GroupControl`.
- A non-empty bounding rectangle when visible.
- `IsOffscreen = false` when the element is rendered and actionable.

Avoid generated, localized, or stateful values for `AutomationId`. User-visible
text can change; automation anchors should not.

## Runtime Config Mapping

Example:

```yaml
accessible_names:
  login.username.input: "Login username input"
  login.password.input: "Login password input"
  login.submit.button: "Sign in"
  work.main.content: "Work main content"
```

This lets scenario YAML keep stable logical names while each project maps them
to its own accessible `Name` values.

## Supported Operations

The runner supports these scenario actions:

- `launch_app`: start an executable. Params: `exe`, optional `args`.
- `wait_for_window`: wait for a top-level window title regex or substring.
  Params: `title_pattern`, optional `timeout_s`.
- `wait_for_control`: wait for a visible exact anchor. Params: `name`,
  optional `role`, `timeout_s`.
- `wait_for_control_regex`: wait for a visible anchor matched by regex against
  `AutomationId` or `Name`. Params: `pattern`, optional `role`, `timeout_s`.
- `click_control`: click a visible exact anchor. Params: `name`, optional
  `role`, `timeout_s`, `optional`.
- `right_click_control`: right-click a visible exact anchor.
- `right_click_control_regex`: right-click a visible regex-matched anchor.
- `double_click_control`: double-click a visible exact anchor.
- `set_control_value`: set text with `ValuePattern`. Params: `name`, `value`,
  optional `role`, `timeout_s`, `submit_keys`.
- `drag_control_by_offset`: drag a visible control by offset. Params: `name`,
  `x_offset`, optional `y_offset`, `role`, `timeout_s`.
- `wheel_control`: post mouse wheel events over a visible control. Params:
  `name`, `delta_steps`, optional `role`, `timeout_s`.
- `hover_control`: post a mouse move over a visible control. Params: `name`,
  optional `role`, `timeout_s`, `settle_s`.
- `fill_login_form`: set username/password/endpoint controls and optionally
  submit. Params use `*_control` plus corresponding values.
- `solve_captcha`: capture captcha image controls, solve with OpenCV-first
  matching, then drag the slider handle.
- `wait_for_page`: wait for an indicator control and dismiss the built-in
  optional upgrade reminder when waiting for `work.main.content`.
- `screenshot`: capture the target window or a specific control region. Params:
  optional `tag`, `control`, `padding`, `timeout_s`.
- `wait`: sleep for a fixed number of seconds. Params: `seconds`.

## Supported Assertions

- `control_visible`: visible exact anchor exists.
- `control_not_visible`: visible exact anchor does not exist.
- `control_width_at_least`: visible anchor width is at least `min_width`.
- `control_text_equals`: control text/value equals `value`.
- `control_text_contains`: control text/value contains `value`.

## Interaction Safety

The Windows driver prefers `ValuePattern` and `InvokePattern`. When patterns are
not available, it posts window-scoped mouse or key messages to the target window
instead of moving the user's physical mouse or keyboard. Screenshots are scoped
to the target window or a requested control region.
