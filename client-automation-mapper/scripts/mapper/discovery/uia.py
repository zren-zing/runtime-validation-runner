from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Iterable, Mapping


def discover_live_uia_candidates(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
) -> list[dict[str, object]]:
    if selector is None:
        raise ValueError("target selector is required")
    try:
        import uiautomation as auto
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("uiautomation is required for live discover-uia") from exc

    process: subprocess.Popen[str] | None = None
    selector_type = str(selector["type"])
    selector_value = str(selector["value"])
    try:
        if selector_type == "exe":
            exe_path = Path(selector_value).expanduser().resolve()
            if not exe_path.is_file():
                raise FileNotFoundError(f"application executable not found: {exe_path}")
            process = subprocess.Popen([str(exe_path)], cwd=str(exe_path.parent))
            window = wait_for_uia_window(
                auto=auto,
                process_id=process.pid,
                title_pattern=window_title,
                timeout_s=timeout_s,
            )
        elif selector_type == "pid":
            window = wait_for_uia_window(
                auto=auto,
                process_id=int(selector_value),
                title_pattern=window_title,
                timeout_s=timeout_s,
            )
        elif selector_type == "process-name":
            window = wait_for_uia_window(
                auto=auto,
                process_name=selector_value,
                title_pattern=window_title,
                timeout_s=timeout_s,
            )
        else:
            raise ValueError("live discover-uia supports --exe, --pid, or --process-name")
        if window is None:
            raise RuntimeError("target window was not found")
        return walk_uia_candidates(window)
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)


def iter_capture_session_samples(
    *,
    selector: Mapping[str, object] | None,
    window_title: str | None,
    timeout_s: float,
    interval_s: float,
    max_captures: int,
) -> Iterable[list[dict[str, object]]]:
    import time

    capture_count = 0
    while max_captures <= 0 or capture_count < max_captures:
        candidates = discover_live_uia_candidates(
            selector=selector,
            window_title=window_title,
            timeout_s=timeout_s,
        )
        capture_count += 1
        yield candidates
        if max_captures > 0 and capture_count >= max_captures:
            break
        time.sleep(max(0.1, float(interval_s)))


def wait_for_uia_window(
    *,
    auto: object,
    timeout_s: float,
    process_id: int | None = None,
    process_name: str | None = None,
    title_pattern: str | None = None,
) -> object | None:
    import time

    deadline = time.monotonic() + max(0.1, float(timeout_s))
    while time.monotonic() < deadline:
        for window in iter_top_level_uia_windows(auto):
            if window_matches(window, process_id=process_id, process_name=process_name, title_pattern=title_pattern):
                return window
        time.sleep(0.2)
    return None


def iter_top_level_uia_windows(auto: object) -> list[object]:
    root = auto.GetRootControl()
    children = getattr(root, "GetChildren", None)
    if not callable(children):
        return []
    try:
        return list(children())
    except Exception:
        return []


def window_matches(
    window: object,
    *,
    process_id: int | None,
    process_name: str | None,
    title_pattern: str | None,
) -> bool:
    try:
        if process_id is not None and int(getattr(window, "ProcessId", 0) or 0) != int(process_id):
            return False
        if process_name:
            executable = str(getattr(window, "ProcessName", "") or "")
            if not executable or executable.lower() != process_name.lower():
                return False
        title = str(getattr(window, "Name", "") or "")
    except Exception:
        return False
    if not title_pattern:
        return True
    try:
        import re

        return re.search(title_pattern, title, flags=re.IGNORECASE) is not None
    except re.error:
        return title_pattern.lower() in title.lower()


def walk_uia_candidates(window: object, *, max_nodes: int = 2000) -> list[dict[str, object]]:
    candidates: list[dict[str, object]] = []
    queue: list[tuple[object, str, int]] = [(window, "", 0)]
    visited = 0
    captured_at = datetime.now(UTC).isoformat()
    while queue and visited < max_nodes:
        control, parent_path, depth = queue.pop(0)
        visited += 1
        candidate = uia_candidate(control, parent_path=parent_path, depth=depth, captured_at=captured_at)
        candidates.append(candidate)
        children = getattr(control, "GetChildren", None)
        if not callable(children):
            continue
        try:
            child_controls = list(children())
        except Exception:
            continue
        child_parent = str(candidate["path"])
        for child in child_controls:
            queue.append((child, child_parent, depth + 1))
    return candidates


def uia_candidate(
    control: object,
    *,
    parent_path: str,
    depth: int,
    captured_at: str,
) -> dict[str, object]:
    automation_id = safe_str_attr(control, "AutomationId")
    name = safe_str_attr(control, "Name")
    control_type = safe_str_attr(control, "ControlTypeName")
    path = candidate_path(parent_path=parent_path, automation_id=automation_id, name=name, control_type=control_type, depth=depth)
    bounds = safe_bounds(control)
    return {
        "target": candidate_target(automation_id=automation_id, name=name, control_type=control_type, path=path),
        "automationId": automation_id,
        "name": name,
        "role": control_type,
        "controlType": control_type,
        "bounds": bounds,
        "visible": safe_visible(control, bounds),
        "enabled": safe_bool_attr(control, "IsEnabled"),
        "parentPath": parent_path,
        "path": path,
        "depth": depth,
        "processId": safe_int_attr(control, "ProcessId"),
        "windowTitle": safe_str_attr(control, "Name") if depth == 0 else "",
        "windowHandle": str(safe_int_attr(control, "NativeWindowHandle") or ""),
        "capturedAt": captured_at,
        "selectors": candidate_selectors(automation_id=automation_id, name=name, control_type=control_type),
        "reviewState": "generated",
    }


def candidate_path(*, parent_path: str, automation_id: str, name: str, control_type: str, depth: int) -> str:
    label = automation_id or name or control_type or f"node-{depth}"
    normalized = slug(label)[:80] or f"node-{depth}"
    return f"{parent_path}/{normalized}" if parent_path else normalized


def candidate_target(*, automation_id: str, name: str, control_type: str, path: str) -> str:
    if automation_id:
        suffix = slug(name) if name else ""
        return slug(f"{automation_id}.{suffix}") if suffix else slug(automation_id)
    if name:
        return slug(f"{name}.{control_type or 'control'}")
    return slug(path)


def candidate_selectors(*, automation_id: str, name: str, control_type: str) -> dict[str, str]:
    selectors: dict[str, str] = {}
    if automation_id:
        selectors["automationId"] = automation_id
    if name:
        selectors["name"] = name
    if control_type:
        selectors["controlType"] = control_type
    return selectors


def slug(value: str) -> str:
    import re

    normalized = re.sub(r"[^A-Za-z0-9]+", "-", value.strip()).strip("-").lower()
    return normalized or "unnamed"


def safe_str_attr(control: object, attr: str) -> str:
    try:
        return str(getattr(control, attr, "") or "")
    except Exception:
        return ""


def safe_int_attr(control: object, attr: str) -> int | None:
    try:
        value = getattr(control, attr, None)
        return None if value is None else int(value)
    except Exception:
        return None


def safe_bool_attr(control: object, attr: str) -> bool | None:
    try:
        value = getattr(control, attr, None)
        return None if value is None else bool(value)
    except Exception:
        return None


def safe_bounds(control: object) -> dict[str, int]:
    try:
        rectangle = getattr(control, "BoundingRectangle", None)
        if rectangle is None:
            raise ValueError("missing BoundingRectangle")
        left = int(rectangle.left)
        top = int(rectangle.top)
        right = int(rectangle.right)
        bottom = int(rectangle.bottom)
        return {"x": left, "y": top, "width": max(0, right - left), "height": max(0, bottom - top)}
    except Exception:
        return {"x": 0, "y": 0, "width": 0, "height": 0}


def safe_visible(control: object, bounds: Mapping[str, int]) -> bool:
    try:
        if bool(getattr(control, "IsOffscreen", False)):
            return False
    except Exception:
        pass
    return int(bounds.get("width", 0)) > 0 and int(bounds.get("height", 0)) > 0
