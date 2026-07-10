from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Mapping

from scripts.client_automation_contracts import CompiledStep
from scripts.client_automation_live import UiaLiveDriver


@dataclass(frozen=True, slots=True)
class UnavailableLiveDriver:
    def perform(self, step: CompiledStep) -> Mapping[str, object]:
        return {
            "status": "failed",
            "reason": "live UIA driver is not available in this task",
            "feedbackStatus": "live-driver-unavailable",
            "requestedMapperAction": "inspect-live-step",
        }


def live_driver_from_args(
    args: object,
    *,
    driver_factory: Callable[..., object] | None = None,
    root_resolver: Callable[[int], object] | None = None,
) -> object:
    resolved_driver_factory = driver_factory or UiaLiveDriver
    resolved_root_resolver = root_resolver or uia_root_for_pid
    window_binding_id = str(getattr(args, "window_binding_id", "") or "")
    if window_binding_id.startswith("pid-"):
        try:
            process_id = int(window_binding_id.removeprefix("pid-"))
        except ValueError:
            return UnavailableLiveDriver()
        return resolved_driver_factory(root_provider=lambda: resolved_root_resolver(process_id))
    return UnavailableLiveDriver()


def uia_root_for_pid(process_id: int) -> object:
    try:
        import uiautomation as auto
    except ImportError as exc:  # pragma: no cover - environment dependency
        raise RuntimeError("uiautomation is required for live UIA execution") from exc

    root = auto.GetRootControl()
    children = getattr(root, "GetChildren", None)
    if not callable(children):
        raise RuntimeError("UIA root does not expose top-level children")
    for child in children():
        try:
            if int(getattr(child, "ProcessId", 0) or 0) == int(process_id):
                return child
        except Exception:
            continue
    raise RuntimeError(f"target window was not found for pid {process_id}")
