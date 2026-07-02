from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any


class UIDriver(ABC):
    """Define the minimal UI driver protocol for runtime validation runs."""

    @abstractmethod
    def launch_app(self, exe_path: str, args: list[str] | None = None) -> int:
        """Launch the target application and return the process id."""

    @abstractmethod
    def wait_for_window(self, title_pattern: str, timeout_s: float) -> bool:
        """Wait until the main window appears."""

    @abstractmethod
    def find_control(
        self,
        name: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> Any:
        """Find a control by an exact stable anchor."""

    @abstractmethod
    def find_visible_control(
        self,
        name: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> Any:
        """Find a control that both exists and is visibly rendered."""

    @abstractmethod
    def find_visible_control_by_regex(
        self,
        pattern: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> Any:
        """Find the first visible control whose stable anchor matches a regex."""

    @abstractmethod
    def set_value(self, control: Any, text: str) -> bool:
        """Write text into an input control."""

    @abstractmethod
    def click(self, control: Any) -> bool:
        """Click the target control."""

    @abstractmethod
    def right_click(self, control: Any) -> bool:
        """Right click the target control."""

    @abstractmethod
    def double_click(self, control: Any) -> bool:
        """Double click the target control."""

    @abstractmethod
    def send_keys(self, control: Any, keys: str) -> bool:
        """Focus the target control and send keys through the active input channel."""

    @abstractmethod
    def get_text(self, control: Any) -> str:
        """Read visible text or value from the target control."""

    @abstractmethod
    def screenshot_window(self, destination: Path) -> Path:
        """Capture the current window."""

    @abstractmethod
    def get_bounds(self, control: Any) -> tuple[int, int, int, int]:
        """Read control screen bounds."""

    @abstractmethod
    def screenshot_region(
        self,
        bounds: tuple[int, int, int, int],
        destination: Path,
    ) -> Path:
        """Capture a screen region."""

    @abstractmethod
    def drag_by_offset(self, control: Any, x_offset: int, y_offset: int = 0) -> bool:
        """Drag from the control center by the given offset."""

    @abstractmethod
    def wheel_on_control(self, control: Any, delta_steps: int) -> bool:
        """Focus or position on a control and apply mouse wheel steps."""

    @abstractmethod
    def hover_on_control(self, control: Any) -> bool:
        """Move the pointer onto the target control without clicking."""

    def capture_screenshot(self, destination: Path) -> Path:
        """Reuse the window screenshot as the generic screenshot capability."""

        return self.screenshot_window(destination)

    def get_last_capture_scope(self) -> str:
        """Expose the actual capture scope used by the last screenshot call."""

        return "window"

    def close(self) -> None:
        """Allow driver implementations to clean up resources after execution."""
