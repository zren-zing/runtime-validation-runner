from __future__ import annotations

from pathlib import Path
import platform
import sys
import time
from typing import Any, Callable

if __package__:
    from .captcha_solver import (
        CaptchaTargetSolution,
        locate_captcha_target_opencv,
        solve_captcha_ai,
    )
    from .evidence import (
        build_result_document,
        normalize_artifact_path,
        normalize_platform,
        utc_now_iso,
    )
    from .models import ScenarioDefinition, ScenarioStep
    from .ui_driver import UIDriver
else:
    scripts_dir = Path(__file__).resolve().parent
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from captcha_solver import CaptchaTargetSolution, locate_captcha_target_opencv, solve_captcha_ai
    from evidence import (
        build_result_document,
        normalize_artifact_path,
        normalize_platform,
        utc_now_iso,
    )
    from models import ScenarioDefinition, ScenarioStep
    from ui_driver import UIDriver


def _handle_wait(*, index: int, step: ScenarioStep) -> dict[str, object]:
    """执行最小等待动作，便于串联场景节奏。"""

    seconds = float(step.params.get("seconds", 0.0))
    time.sleep(seconds)
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "seconds": seconds,
    }


def _require_param(step: ScenarioStep, key: str) -> Any:
    """读取必填参数，缺失时立即阻断当前 step。"""

    value = step.params.get(key)
    if value in (None, ""):
        raise ValueError(f"step '{step.action}' requires param '{key}'")
    return value


def _require_control(
    *,
    driver: UIDriver,
    name: str,
    role: str | None = None,
    timeout_s: float = 10.0,
) -> Any:
    """统一包装控件查找，保证失败信息稳定。"""

    control = driver.find_control(name=name, role=role, timeout_s=timeout_s)
    if control is None:
        raise LookupError(f"control not found: {name}")
    return control


def _require_visible_control(
    *,
    driver: UIDriver,
    name: str,
    role: str | None = None,
    timeout_s: float = 10.0,
) -> Any:
    """Require an exact-match control that is also visibly rendered."""

    control = driver.find_visible_control(name=name, role=role, timeout_s=timeout_s)
    if control is None:
        raise LookupError(f"visible control not found: {name}")
    return control


def _require_visible_control_by_regex(
    *,
    driver: UIDriver,
    pattern: str,
    role: str | None = None,
    timeout_s: float = 10.0,
) -> Any:
    """Require a visible control whose AutomationId or Name matches a regex."""

    control = driver.find_visible_control_by_regex(
        pattern=pattern,
        role=role,
        timeout_s=timeout_s,
    )
    if control is None:
        raise LookupError(f"visible control not found by regex: {pattern}")
    return control


def _click_with_requery(
    *,
    resolver: Callable[[], Any],
    clicker: Callable[[Any], bool],
    description: str,
    attempts: int = 3,
) -> bool:
    """Retry transient UIA click failures by resolving the target again."""

    last_error: Exception | None = None
    for attempt in range(attempts):
        control = resolver()
        try:
            return clicker(control)
        except Exception as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                break
            time.sleep(0.2)
    raise RuntimeError(f"failed to click {description}") from last_error


def _build_artifact_record(
    *,
    run_dir: Path,
    artifact_path: Path,
    artifact_type: str,
    tag: str,
    metadata: dict[str, object] | None = None,
) -> dict[str, object]:
    """规范化产物路径，避免产物逃逸出 run 目录。"""

    artifact = {
        "type": artifact_type,
        "tag": tag,
        "path": normalize_artifact_path(run_dir=run_dir, artifact_path=artifact_path),
    }
    if metadata:
        artifact.update(metadata)
    return artifact


def _expand_bounds(
    bounds: tuple[int, int, int, int],
    *,
    padding: int = 0,
) -> tuple[int, int, int, int]:
    """Expand capture bounds with optional padding while keeping a valid rectangle."""

    left, top, right, bottom = bounds
    expanded_left = max(0, int(left) - int(padding))
    expanded_top = max(0, int(top) - int(padding))
    expanded_right = max(expanded_left + 1, int(right) + int(padding))
    expanded_bottom = max(expanded_top + 1, int(bottom) + int(padding))
    return (
        expanded_left,
        expanded_top,
        expanded_right,
        expanded_bottom,
    )


def _handle_launch_app(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """启动目标应用并记录进程信息。"""

    exe_path = str(_require_param(step, "exe"))
    raw_args = step.params.get("args", [])
    if raw_args is None:
        args: list[str] = []
    elif isinstance(raw_args, list):
        args = [str(item) for item in raw_args]
    else:
        raise ValueError("launch_app.args must be a list when provided")

    pid = driver.launch_app(exe_path=exe_path, args=args)
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "exe": exe_path,
        "pid": pid,
    }


def _handle_wait_for_window(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """等待主窗口出现。"""

    title_pattern = str(_require_param(step, "title_pattern"))
    timeout_s = float(step.params.get("timeout_s", 10.0))
    if not driver.wait_for_window(title_pattern=title_pattern, timeout_s=timeout_s):
        raise TimeoutError(f"window not found: {title_pattern}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "title_pattern": title_pattern,
        "timeout_s": timeout_s,
    }


def _handle_wait_for_control(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """等待指定控件可见。"""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    _require_visible_control(driver=driver, name=name, role=role_text, timeout_s=timeout_s)
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "timeout_s": timeout_s,
    }


def _handle_wait_for_control_regex(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Wait for a visible control selected by dynamic anchor regex."""

    pattern = str(_require_param(step, "pattern"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    control = _require_visible_control_by_regex(
        driver=driver,
        pattern=pattern,
        role=role_text,
        timeout_s=timeout_s,
    )
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "pattern": pattern,
        "resolved_control": str(getattr(control, "AutomationId", "") or getattr(control, "Name", "") or ""),
        "timeout_s": timeout_s,
    }


def _handle_click_control(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Click a resolved control by exact selector."""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    optional = bool(step.params.get("optional", False))
    def resolve_control() -> Any:
        if optional:
            return driver.find_visible_control(name=name, role=role_text, timeout_s=timeout_s)
        return _require_visible_control(
            driver=driver, name=name, role=role_text, timeout_s=timeout_s
        )

    control = resolve_control()
    if control is None:
        return {
            "index": index,
            "action": step.action,
            "status": "passed",
            "control": name,
            "optional": True,
            "clicked": False,
            "timeout_s": timeout_s,
        }
    if not _click_with_requery(
        resolver=resolve_control,
        clicker=driver.click,
        description=f"control: {name}",
    ):
        raise RuntimeError(f"failed to click control: {name}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "clicked": True,
        "timeout_s": timeout_s,
    }


def _handle_right_click_control(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Right click a resolved control by exact selector."""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    def resolve_control() -> Any:
        return _require_visible_control(
            driver=driver, name=name, role=role_text, timeout_s=timeout_s
        )

    if not _click_with_requery(
        resolver=resolve_control,
        clicker=driver.right_click,
        description=f"control: {name}",
    ):
        raise RuntimeError(f"failed to right click control: {name}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "timeout_s": timeout_s,
    }


def _handle_right_click_control_regex(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Right click a visible control selected by dynamic anchor regex."""

    pattern = str(_require_param(step, "pattern"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    def resolve_control() -> Any:
        return _require_visible_control_by_regex(
            driver=driver,
            pattern=pattern,
            role=role_text,
            timeout_s=timeout_s,
        )

    control = resolve_control()
    if not _click_with_requery(
        resolver=resolve_control,
        clicker=driver.right_click,
        description=f"control regex: {pattern}",
    ):
        raise RuntimeError(f"failed to right click control by regex: {pattern}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "pattern": pattern,
        "resolved_control": str(getattr(control, "AutomationId", "") or getattr(control, "Name", "") or ""),
        "timeout_s": timeout_s,
    }


def _handle_double_click_control(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Double click a resolved control by exact selector."""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    def resolve_control() -> Any:
        return _require_visible_control(
            driver=driver, name=name, role=role_text, timeout_s=timeout_s
        )

    if not _click_with_requery(
        resolver=resolve_control,
        clicker=driver.double_click,
        description=f"control: {name}",
    ):
        raise RuntimeError(f"failed to double click control: {name}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "timeout_s": timeout_s,
    }


def _handle_set_control_value(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Fill a specific control with text."""

    name = str(_require_param(step, "name"))
    value = str(_require_param(step, "value"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    control = _require_visible_control(
        driver=driver, name=name, role=role_text, timeout_s=timeout_s
    )
    if not driver.set_value(control, value):
        raise RuntimeError(f"failed to set value for control: {name}")

    submit_keys = step.params.get("submit_keys")
    if submit_keys not in (None, ""):
        if not driver.send_keys(control, str(submit_keys)):
            raise RuntimeError(f"failed to submit keys for control: {name}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "timeout_s": timeout_s,
    }


def _handle_drag_control_by_offset(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Drag a visible control by the given offset."""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    x_offset = int(_require_param(step, "x_offset"))
    y_offset = int(step.params.get("y_offset", 0))
    control = _require_visible_control(
        driver=driver, name=name, role=role_text, timeout_s=timeout_s
    )
    if not driver.drag_by_offset(control, x_offset, y_offset):
        raise RuntimeError(f"failed to drag control: {name}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "x_offset": x_offset,
        "y_offset": y_offset,
        "timeout_s": timeout_s,
    }


def _handle_wheel_control(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Apply wheel steps on a visible control."""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    delta_steps = int(_require_param(step, "delta_steps"))
    control = _require_visible_control(
        driver=driver, name=name, role=role_text, timeout_s=timeout_s
    )
    if not driver.wheel_on_control(control, delta_steps):
        raise RuntimeError(f"failed to wheel control: {name}")
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "delta_steps": delta_steps,
        "timeout_s": timeout_s,
    }


def _handle_hover_control(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """Move the cursor onto a visible control and optionally wait for hover styles."""

    name = str(_require_param(step, "name"))
    role = step.params.get("role")
    role_text = None if role is None else str(role)
    timeout_s = float(step.params.get("timeout_s", 10.0))
    settle_s = float(step.params.get("settle_s", 0.2))
    control = _require_visible_control(
        driver=driver, name=name, role=role_text, timeout_s=timeout_s
    )
    if not driver.hover_on_control(control):
        raise RuntimeError(f"failed to hover control: {name}")
    if settle_s > 0:
        time.sleep(settle_s)
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "control": name,
        "settle_s": settle_s,
        "timeout_s": timeout_s,
    }


def _handle_fill_login_form(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """填写登录表单，并在提供提交控件时点击登录。"""

    field_specs = (
        ("username", "username_control"),
        ("password", "password_control"),
        ("endpoint", "endpoint_control"),
    )

    filled_fields: list[str] = []
    for field_name, control_key in field_specs:
        control_name = step.params.get(control_key)
        field_value = step.params.get(field_name)
        if control_name in (None, "") or field_value is None:
            continue

        control = _require_control(driver=driver, name=str(control_name))
        try:
            if not driver.set_value(control, str(field_value)):
                raise RuntimeError(f"failed to set value for: {field_name}")
        except Exception as exc:
            raise RuntimeError(
                f"fill_login_form set_value failed for field '{field_name}' "
                f"using control '{control_name}': {exc}"
            ) from exc
        filled_fields.append(field_name)

    if not filled_fields:
        raise ValueError("fill_login_form did not receive any field values")

    submitted = False
    submit_control_name = step.params.get("submit_control")
    if submit_control_name not in (None, ""):
        submit_control = _require_control(driver=driver, name=str(submit_control_name))
        try:
            if not driver.click(submit_control):
                raise RuntimeError("failed to click submit control")
        except Exception as exc:
            raise RuntimeError(
                f"fill_login_form click failed for submit control '{submit_control_name}': {exc}"
            ) from exc
        submitted = True

    submit_via_enter_control_name = step.params.get("submit_via_enter_control")
    if submit_via_enter_control_name not in (None, ""):
        enter_control = _require_control(driver=driver, name=str(submit_via_enter_control_name))
        submit_keys = str(step.params.get("submit_keys", "{Enter}"))
        try:
            if not driver.send_keys(enter_control, submit_keys):
                raise RuntimeError("failed to send submit keys")
        except Exception as exc:
            raise RuntimeError(
                "fill_login_form send_keys failed for submit control "
                f"'{submit_via_enter_control_name}': {exc}"
            ) from exc
        submitted = True

    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "filled_fields": filled_fields,
        "submitted": submitted,
    }


def _handle_screenshot(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
    run_dir: Path,
) -> tuple[dict[str, object], dict[str, object]]:
    """优先抓取目标窗口或目标控件区域，避免整屏截图污染证据。"""

    tag = str(step.params.get("tag", f"step-{index}"))
    screenshot_path = run_dir / "screenshots" / f"{index:02d}-{tag}.png"
    control_name = str(step.params.get("control", "") or "").strip()
    if control_name:
        timeout_s = float(step.params.get("timeout_s", 10.0))
        padding = int(step.params.get("padding", 8))
        control = _require_visible_control(
            driver=driver,
            name=control_name,
            timeout_s=timeout_s,
        )
        control_bounds = _expand_bounds(driver.get_bounds(control), padding=padding)
        saved_path = driver.screenshot_region(control_bounds, screenshot_path)
        metadata = {
            "scope": "control",
            "control": control_name,
        }
    else:
        saved_path = driver.capture_screenshot(screenshot_path)
        metadata = {
            "scope": driver.get_last_capture_scope(),
        }
    artifact = _build_artifact_record(
        run_dir=run_dir,
        artifact_path=saved_path,
        artifact_type="screenshot",
        tag=tag,
        metadata=metadata,
    )
    return (
        {
            "index": index,
            "action": step.action,
            "status": "passed",
            "artifact": artifact,
        },
        artifact,
    )


def _capture_captcha_debug_artifacts(
    *,
    driver: UIDriver,
    run_dir: Path,
    background_control: Any,
    piece_control: Any,
    attempt: int,
) -> tuple[Path, Path, list[dict[str, object]]]:
    """每次求解前都落盘背景图和滑块图，失败时便于定位。"""

    debug_dir = run_dir / "captcha-debug"
    background_path = debug_dir / f"attempt-{attempt:02d}-background.png"
    piece_path = debug_dir / f"attempt-{attempt:02d}-piece.png"

    saved_background_path = driver.screenshot_region(
        driver.get_bounds(background_control),
        background_path,
    )
    saved_piece_path = driver.screenshot_region(
        driver.get_bounds(piece_control),
        piece_path,
    )

    artifacts = [
        _build_artifact_record(
            run_dir=run_dir,
            artifact_path=saved_background_path,
            artifact_type="captcha-debug",
            tag=f"captcha-background-attempt-{attempt:02d}",
            metadata={"attempt": attempt, "kind": "background", "scope": "control-region"},
        ),
        _build_artifact_record(
            run_dir=run_dir,
            artifact_path=saved_piece_path,
            artifact_type="captcha-debug",
            tag=f"captcha-piece-attempt-{attempt:02d}",
            metadata={"attempt": attempt, "kind": "piece", "scope": "control-region"},
        ),
    ]
    return saved_background_path, saved_piece_path, artifacts


def _scale_captcha_offset(
    *,
    target_x: int,
    visible_piece_x: int,
    background_bounds: tuple[int, int, int, int],
    piece_bounds: tuple[int, int, int, int],
    track_bounds: tuple[int, int, int, int],
    handle_bounds: tuple[int, int, int, int],
) -> int:
    """将背景图坐标换算为滑轨拖拽距离。"""

    background_width = max(1, background_bounds[2] - background_bounds[0])
    piece_width = max(1, piece_bounds[2] - piece_bounds[0])
    track_width = max(1, track_bounds[2] - track_bounds[0])
    handle_width = max(1, handle_bounds[2] - handle_bounds[0])

    background_drag_span = max(1, background_width - piece_width)
    drag_span = max(0, track_width - handle_width)
    background_delta = max(0, min(int(target_x) - int(visible_piece_x), background_drag_span))
    scaled_offset = round((background_delta / background_drag_span) * drag_span)
    return max(0, min(int(scaled_offset), drag_span))


def _apply_captcha_attempt_adjustment(
    *,
    base_offset: int,
    drag_span: int,
    attempt_index: int,
) -> int:
    """为重复验证码尝试注入比例级候选偏移，覆盖偏大和偏小两类模板误差。"""

    candidate_factors = (1.00, 0.84, 1.04, 0.92, 1.12, 0.76, 1.20)
    factor = candidate_factors[min(max(0, int(attempt_index)), len(candidate_factors) - 1)]
    adjusted_offset = round(int(base_offset) * factor)
    return max(0, min(adjusted_offset, max(0, int(drag_span))))


def _build_captcha_attempt_offsets(
    *,
    base_offset: int,
    drag_span: int,
    attempt_index: int,
) -> list[int]:
    """为单次验证码求解构造一组由近到远的偏移候选。"""

    candidate_factor_windows = (
        (1.00, 0.84, 1.04),
        (0.92, 1.12),
        (0.76, 1.20),
    )
    factor_window = candidate_factor_windows[
        min(max(0, int(attempt_index)), len(candidate_factor_windows) - 1)
    ]

    candidate_offsets: list[int] = []
    for factor in factor_window:
        adjusted_offset = round(int(base_offset) * float(factor))
        safe_offset = max(0, min(adjusted_offset, max(0, int(drag_span))))
        if safe_offset not in candidate_offsets:
            candidate_offsets.append(safe_offset)
    return candidate_offsets


def _select_captcha_attempt_offset(
    *,
    base_offset: int,
    drag_span: int,
    attempt_index: int,
    raw_target_x: int | None,
    raw_visible_piece_x: int | None,
    target_score: float | None,
) -> int:
    """根据位移长度与匹配置信度，优先挑选更像首轮命中的偏移候选。"""

    candidate_factors = (1.00, 0.84, 1.04, 0.92, 1.12, 0.76, 1.20)
    preferred_factor = candidate_factors[0]
    if raw_target_x is not None and raw_visible_piece_x is not None:
        travel_distance = int(raw_target_x) - int(raw_visible_piece_x)
        if travel_distance >= 180:
            preferred_factor = 1.04
        elif target_score is not None and float(target_score) < 0.80 and travel_distance >= 110:
            preferred_factor = 0.92

    ordered_factors = [preferred_factor]
    ordered_factors.extend(factor for factor in candidate_factors if factor != preferred_factor)
    factor = ordered_factors[min(max(0, int(attempt_index)), len(ordered_factors) - 1)]
    adjusted_offset = round(int(base_offset) * float(factor))
    return max(0, min(adjusted_offset, max(0, int(drag_span))))


def _captcha_background_cleared_after_drag(
    *,
    driver: UIDriver,
    background_name: str,
    settle_s: float,
    check_timeout_s: float,
) -> bool:
    """Treat captcha as solved only after the background control disappears."""

    if settle_s > 0:
        time.sleep(settle_s)
    remaining_background = driver.find_control(
        name=background_name,
        timeout_s=check_timeout_s,
    )
    return remaining_background is None


def _handle_solve_captcha(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
    run_dir: Path,
    artifacts: list[dict[str, object]],
) -> dict[str, object]:
    """执行 OpenCV-first 验证码求解，必要时走占位 AI 兜底。"""

    background_name = str(_require_param(step, "background"))
    piece_name = str(_require_param(step, "piece"))
    slider_track_name = str(_require_param(step, "slider_track"))
    slider_handle_name = str(_require_param(step, "slider_handle"))
    timeout_s = float(step.params.get("timeout_s", 10.0))
    max_attempts = int(step.params.get("max_attempts", 1))
    optional = bool(step.params.get("optional", False))
    success_control = str(step.params.get("success_control", "") or "").strip()
    post_drag_settle_s = float(step.params.get("post_drag_settle_s", 1.0))
    post_drag_check_timeout_s = float(step.params.get("post_drag_check_timeout_s", 0.2))
    if max_attempts <= 0:
        raise ValueError("solve_captcha.max_attempts must be greater than 0")

    background_probe = None
    last_probe_error: Exception | None = None
    if optional and success_control:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            try:
                ready_control = driver.find_visible_control(name=success_control, timeout_s=0.5)
            except Exception as exc:
                last_probe_error = exc
                time.sleep(0.2)
                continue
            if ready_control is not None:
                return {
                    "index": index,
                    "action": step.action,
                    "status": "passed",
                    "solver": "skipped-page-ready",
                    "optional": True,
                }
            try:
                background_probe = driver.find_control(name=background_name, timeout_s=0.5)
            except Exception as exc:
                last_probe_error = exc
                time.sleep(0.2)
                continue
            if background_probe is not None:
                break
    else:
        background_probe = driver.find_control(name=background_name, timeout_s=timeout_s)

    if background_probe is None:
        if optional and success_control:
            try:
                ready_control = driver.find_visible_control(name=success_control, timeout_s=1.0)
            except Exception as exc:
                last_probe_error = exc
                ready_control = None
            if ready_control is not None:
                return {
                    "index": index,
                    "action": step.action,
                    "status": "passed",
                    "solver": "skipped-page-ready",
                    "optional": True,
                }
        if last_probe_error is not None:
            raise last_probe_error
        raise LookupError(f"control not found: {background_name}")

    for attempt in range(1, max_attempts + 1):
        try:
            background_control = background_probe if attempt == 1 else _require_control(
                driver=driver, name=background_name, timeout_s=timeout_s)
            piece_control = _require_control(driver=driver, name=piece_name, timeout_s=timeout_s)
            track_control = _require_control(driver=driver, name=slider_track_name, timeout_s=timeout_s)
            handle_control = _require_control(driver=driver, name=slider_handle_name, timeout_s=timeout_s)

            background_bounds = driver.get_bounds(background_control)
            piece_bounds = driver.get_bounds(piece_control)
            track_bounds = driver.get_bounds(track_control)
            handle_bounds = driver.get_bounds(handle_control)
        except Exception:
            if attempt == max_attempts:
                raise
            background_probe = None
            continue

        background_path, piece_path, debug_artifacts = _capture_captcha_debug_artifacts(
            driver=driver,
            run_dir=run_dir,
            background_control=background_control,
            piece_control=piece_control,
            attempt=attempt,
        )
        artifacts.extend(debug_artifacts)

        opencv_solution = locate_captcha_target_opencv(
            background_path=background_path,
            piece_path=piece_path,
        )
        solver_name = "opencv"
        raw_visible_piece_x = 0
        raw_target_x: int | None = None
        if opencv_solution is not None:
            raw_visible_piece_x = int(opencv_solution.visible_piece_x)
            raw_target_x = int(opencv_solution.target_x)
        if raw_target_x is None:
            ai_offset = solve_captcha_ai(
                background_path=background_path,
                piece_path=piece_path,
            )
            raw_target_x = None if ai_offset is None else int(ai_offset)
            raw_visible_piece_x = 0
            solver_name = "ai" if raw_target_x is not None else "unavailable"
        if raw_target_x is None:
            continue

        drag_span = max(0, track_bounds[2] - track_bounds[0] - (handle_bounds[2] - handle_bounds[0]))
        base_drag_offset = _scale_captcha_offset(
            target_x=raw_target_x,
            visible_piece_x=raw_visible_piece_x,
            background_bounds=background_bounds,
            piece_bounds=piece_bounds,
            track_bounds=track_bounds,
            handle_bounds=handle_bounds,
        )
        drag_offset = _select_captcha_attempt_offset(
            base_offset=base_drag_offset,
            drag_span=drag_span,
            attempt_index=attempt - 1,
            raw_target_x=raw_target_x,
            raw_visible_piece_x=raw_visible_piece_x,
            target_score=None if opencv_solution is None else float(opencv_solution.target_score),
        )
        if not driver.drag_by_offset(handle_control, drag_offset):
            raise RuntimeError("failed to drag captcha slider")
        if not _captcha_background_cleared_after_drag(
            driver=driver,
            background_name=background_name,
            settle_s=post_drag_settle_s,
            check_timeout_s=post_drag_check_timeout_s,
        ):
            if optional and success_control:
                ready_control = driver.find_visible_control(name=success_control, timeout_s=1.0)
                if ready_control is not None:
                    return {
                        "index": index,
                        "action": step.action,
                        "status": "passed",
                        "attempts": attempt,
                        "solver": "page-ready-after-drag",
                        "x_offset": drag_offset,
                        "raw_x_offset": raw_target_x,
                        "raw_visible_piece_x": raw_visible_piece_x,
                        "optional": True,
                    }
            if attempt == max_attempts:
                raise RuntimeError("captcha background still visible after drag")
            continue

        return {
            "index": index,
            "action": step.action,
            "status": "passed",
            "attempts": attempt,
            "solver": solver_name,
            "x_offset": drag_offset,
            "raw_x_offset": raw_target_x,
            "raw_visible_piece_x": raw_visible_piece_x,
        }

    if optional and success_control:
        ready_control = driver.find_visible_control(name=success_control, timeout_s=1.0)
        if ready_control is not None:
            return {
                "index": index,
                "action": step.action,
                "status": "passed",
                "solver": "skipped-page-ready",
                "optional": True,
            }

    raise RuntimeError(f"captcha could not be solved after {max_attempts} attempts")


def _handle_wait_for_page(
    *,
    index: int,
    step: ScenarioStep,
    driver: UIDriver,
) -> dict[str, object]:
    """等待页面到达锚点出现。"""

    indicator_control = str(_require_param(step, "indicator_control"))
    timeout_s = float(step.params.get("timeout_s", 10.0))
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        visible_control = driver.find_visible_control(name=indicator_control, timeout_s=0.5)
        if visible_control is not None:
            return {
                "index": index,
                "action": step.action,
                "status": "passed",
                "indicator_control": indicator_control,
                "timeout_s": timeout_s,
            }

        if indicator_control == "work.main.content":
            remind_later_button = driver.find_visible_control(
                name="upgrade.remind_later.button",
                role="button",
                timeout_s=0.2,
            )
            if remind_later_button is not None:
                if not driver.click(remind_later_button):
                    raise RuntimeError("failed to dismiss optional upgrade dialog")
                time.sleep(0.5)
                continue

    _require_visible_control(driver=driver, name=indicator_control, timeout_s=0.1)
    return {
        "index": index,
        "action": step.action,
        "status": "passed",
        "indicator_control": indicator_control,
        "timeout_s": timeout_s,
    }


def _run_assertions(
    *,
    assertions: list[dict[str, object]],
    driver: UIDriver,
    assertion_results: list[dict[str, object]],
) -> None:
    """执行最小断言集合，当前仅支持控件可见性。"""

    for index, assertion in enumerate(assertions, start=1):
        assertion_type = str(assertion.get("type", ""))
        assertion_result = {
            "index": index,
            "type": assertion_type,
            "status": "failed",
        }
        name = str(assertion.get("name", ""))
        if not name:
            assertion_result["error"] = f"{assertion_type} assertion requires 'name'"
            assertion_results.append(assertion_result)
            raise ValueError(f"{assertion_type} assertion requires 'name'")

        role = assertion.get("role")
        timeout_s = float(assertion.get("timeout_s", 1.0))

        if assertion_type == "control_visible":
            control = driver.find_visible_control(
                name=name,
                role=None if role is None else str(role),
                timeout_s=timeout_s,
            )
            if control is None:
                assertion_result["name"] = name
                assertion_result["error"] = f"assertion failed: control not visible: {name}"
                assertion_results.append(assertion_result)
                raise AssertionError(f"assertion failed: control not visible: {name}")

            assertion_results.append(
                {
                    "index": index,
                    "type": assertion_type,
                    "status": "passed",
                    "name": name,
                }
            )
            continue

        if assertion_type == "control_not_visible":
            control = driver.find_visible_control(
                name=name,
                role=None if role is None else str(role),
                timeout_s=timeout_s,
            )
            if control is not None:
                assertion_result["name"] = name
                assertion_result["error"] = f"assertion failed: control is visible: {name}"
                assertion_results.append(assertion_result)
                raise AssertionError(f"assertion failed: control is visible: {name}")

            assertion_results.append(
                {
                    "index": index,
                    "type": assertion_type,
                    "status": "passed",
                    "name": name,
                }
            )
            continue

        if assertion_type == "control_width_at_least":
            min_width = int(assertion.get("min_width", 0))
            control = driver.find_visible_control(
                name=name,
                role=None if role is None else str(role),
                timeout_s=timeout_s,
            )
            if control is None:
                assertion_result["name"] = name
                assertion_result["error"] = f"assertion failed: control not visible: {name}"
                assertion_results.append(assertion_result)
                raise AssertionError(f"assertion failed: control not visible: {name}")

            bounds = driver.get_bounds(control)
            actual_width = max(0, int(bounds[2]) - int(bounds[0]))
            if actual_width < min_width:
                assertion_result["name"] = name
                assertion_result["min_width"] = min_width
                assertion_result["actual_width"] = actual_width
                assertion_result["error"] = f"assertion failed: control width too small: {name}"
                assertion_results.append(assertion_result)
                raise AssertionError(f"assertion failed: control width too small: {name}")

            assertion_results.append(
                {
                    "index": index,
                    "type": assertion_type,
                    "status": "passed",
                    "name": name,
                    "min_width": min_width,
                    "actual_width": actual_width,
                }
            )
            continue

        if assertion_type in {"control_text_equals", "control_text_contains"}:
            expected = str(_require_param(ScenarioStep(action=assertion_type, params=assertion),
                                          "value"))
            control = _require_control(
                driver=driver,
                name=name,
                role=None if role is None else str(role),
                timeout_s=timeout_s,
            )
            actual = driver.get_text(control)
            matched = actual == expected if assertion_type == "control_text_equals" else expected in actual
            if not matched:
                assertion_result["name"] = name
                assertion_result["expected"] = expected
                assertion_result["actual"] = actual
                assertion_result["error"] = f"assertion failed: text mismatch for {name}"
                assertion_results.append(assertion_result)
                raise AssertionError(f"assertion failed: text mismatch for {name}")

            assertion_results.append(
                {
                    "index": index,
                    "type": assertion_type,
                    "status": "passed",
                    "name": name,
                    "value": expected,
                }
            )
            continue

        assertion_result["error"] = f"unsupported assertion: {assertion_type}"
        assertion_results.append(assertion_result)
        raise ValueError(f"unsupported assertion: {assertion_type}")


def run_scenario(
    scenario: ScenarioDefinition,
    driver: UIDriver,
    run_dir: Path,
) -> dict[str, object]:
    """按顺序执行场景步骤，并在失败时保留完整结构化证据。"""

    run_dir.mkdir(parents=True, exist_ok=True)
    started_at = utc_now_iso()
    normalized_platform = normalize_platform(platform.system())
    step_results: list[dict[str, object]] = []
    artifacts: list[dict[str, object]] = []
    assertion_results: list[dict[str, object]] = []
    current_index: int | None = None
    current_step: ScenarioStep | None = None
    timeout_s = max(0.0, float(scenario.timeout_s))
    deadline = time.monotonic() + timeout_s

    try:
        for index, step in enumerate(scenario.steps, start=1):
            current_index = index
            current_step = step
            if time.monotonic() >= deadline:
                raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")

            if step.action == "wait":
                step_results.append(_handle_wait(index=index, step=step))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "launch_app":
                step_results.append(_handle_launch_app(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "wait_for_window":
                step_results.append(_handle_wait_for_window(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "wait_for_control":
                step_results.append(_handle_wait_for_control(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "wait_for_control_regex":
                step_results.append(
                    _handle_wait_for_control_regex(index=index, step=step, driver=driver)
                )
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "click_control":
                step_results.append(_handle_click_control(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "right_click_control":
                step_results.append(
                    _handle_right_click_control(index=index, step=step, driver=driver)
                )
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "right_click_control_regex":
                step_results.append(
                    _handle_right_click_control_regex(index=index, step=step, driver=driver)
                )
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "double_click_control":
                step_results.append(
                    _handle_double_click_control(index=index, step=step, driver=driver)
                )
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "set_control_value":
                step_results.append(_handle_set_control_value(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "drag_control_by_offset":
                step_results.append(
                    _handle_drag_control_by_offset(index=index, step=step, driver=driver)
                )
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "wheel_control":
                step_results.append(_handle_wheel_control(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "hover_control":
                step_results.append(_handle_hover_control(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "fill_login_form":
                step_results.append(_handle_fill_login_form(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "solve_captcha":
                step_results.append(
                    _handle_solve_captcha(
                        index=index,
                        step=step,
                        driver=driver,
                        run_dir=run_dir,
                        artifacts=artifacts,
                    )
                )
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "wait_for_page":
                step_results.append(_handle_wait_for_page(index=index, step=step, driver=driver))
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            if step.action == "screenshot":
                step_result, artifact = _handle_screenshot(
                    index=index,
                    step=step,
                    driver=driver,
                    run_dir=run_dir,
                )
                step_results.append(step_result)
                artifacts.append(artifact)
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"scenario timeout exceeded after {timeout_s:g}s")
                continue
            raise ValueError(f"unsupported action: {step.action}")

        current_index = None
        current_step = None
        _run_assertions(
            assertions=scenario.assertions,
            driver=driver,
            assertion_results=assertion_results,
        )
    except Exception as exc:
        if current_index is not None and current_step is not None:
            try:
                if current_step.action in {"wait_for_page", "solve_captcha"}:
                    debug_path = run_dir / "screenshots" / f"{current_index:02d}-{current_step.action}-failure.png"
                    saved_path = driver.capture_screenshot(debug_path)
                    artifacts.append(
                        _build_artifact_record(
                            run_dir=run_dir,
                            artifact_path=saved_path,
                            artifact_type="failure-screenshot",
                            tag=f"{current_step.action}-failure",
                            metadata={"scope": driver.get_last_capture_scope()},
                        )
                    )
            except Exception:
                pass
        if current_index is not None and current_step is not None:
            failed_step = {
                "index": current_index,
                "action": current_step.action,
                "status": "failed",
                "error": str(exc),
            }
            if step_results and step_results[-1].get("index") == current_index:
                step_results[-1] = failed_step
            else:
                step_results.append(failed_step)
        result = build_result_document(
            run_id=run_dir.name,
            scenario_id=scenario.scenario_id,
            platform=normalized_platform,
            status="failed",
            started_at=started_at,
            finished_at=utc_now_iso(),
            steps=step_results,
            artifacts=artifacts,
            error={
                "type": exc.__class__.__name__,
                "message": str(exc),
            },
            assertions=assertion_results,
            diagnostics={},
            input_profile={},
        )
        return result

    result = build_result_document(
        run_id=run_dir.name,
        scenario_id=scenario.scenario_id,
        platform=normalized_platform,
        status="passed",
        started_at=started_at,
        finished_at=utc_now_iso(),
        steps=step_results,
        artifacts=artifacts,
        error=None,
        assertions=assertion_results,
        diagnostics={},
        input_profile={},
    )
    return result
