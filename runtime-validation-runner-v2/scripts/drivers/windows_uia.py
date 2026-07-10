from __future__ import annotations

from collections import deque
import ctypes
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any

from PIL import Image

if __package__ and "." in __package__:
    from ..cdb_capture import DEFAULT_WARNING_PATTERNS, build_cdb_launch_command, collect_warning_matches, resolve_cdb_path
    from ..ui_driver import UIDriver
else:
    scripts_dir = Path(__file__).resolve().parents[1]
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    from cdb_capture import DEFAULT_WARNING_PATTERNS, build_cdb_launch_command, collect_warning_matches, resolve_cdb_path
    from ui_driver import UIDriver

try:
    import uiautomation as auto
except ImportError:  # pragma: no cover - real environment dependency
    auto = None


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_USER32 = getattr(ctypes, "windll", None)
_USER32 = None if _USER32 is None else _USER32.user32
_GDI32 = getattr(ctypes, "windll", None)
_GDI32 = None if _GDI32 is None else _GDI32.gdi32

if _USER32 is not None and _GDI32 is not None:
    _USER32.GetWindowDC.argtypes = [ctypes.c_void_p]
    _USER32.GetWindowDC.restype = ctypes.c_void_p
    _USER32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _USER32.ReleaseDC.restype = ctypes.c_int
    _USER32.PrintWindow.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint]
    _USER32.PrintWindow.restype = ctypes.c_int
    _USER32.ScreenToClient.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _USER32.ScreenToClient.restype = ctypes.c_int
    _USER32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
    _USER32.PostMessageW.restype = ctypes.c_int

    _GDI32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
    _GDI32.CreateCompatibleDC.restype = ctypes.c_void_p
    _GDI32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
    _GDI32.CreateCompatibleBitmap.restype = ctypes.c_void_p
    _GDI32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _GDI32.SelectObject.restype = ctypes.c_void_p
    _GDI32.DeleteObject.argtypes = [ctypes.c_void_p]
    _GDI32.DeleteObject.restype = ctypes.c_int
    _GDI32.DeleteDC.argtypes = [ctypes.c_void_p]
    _GDI32.DeleteDC.restype = ctypes.c_int
    _GDI32.GetDIBits.argtypes = [
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    _GDI32.GetDIBits.restype = ctypes.c_int

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MOUSEWHEEL = 0x020A
WM_CHAR = 0x0102
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
MK_LBUTTON = 0x0001
MK_RBUTTON = 0x0002
PW_RENDERFULLCONTENT = 0x00000002
BI_RGB = 0
WHEEL_DELTA = 120
VK_RETURN = 0x0D
VK_DELETE = 0x2E
VK_CONTROL = 0x11
VK_A = 0x41


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", ctypes.c_ushort),
        ("biBitCount", ctypes.c_ushort),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class _BITMAPINFO(ctypes.Structure):
    _fields_ = [
        ("bmiHeader", _BITMAPINFOHEADER),
        ("bmiColors", ctypes.c_uint32 * 3),
    ]


EXACT_ACCESSIBLE_NAMES: dict[str, str] = {
    "login.username.input": "Login username input",
    "login.password.input": "Login password input",
    "login.endpoint.input": "Login endpoint input",
    "login.submit.button": "Login submit button",
    "captcha.background.image": "Captcha background image",
    "captcha.slider.piece": "Captcha slider piece",
    "captcha.slider.track": "Captcha slider track",
    "captcha.slider.handle": "Captcha slider handle",
    "work.main.content": "Work main content",
}


class WindowsUIADriver(UIDriver):
    """Minimal Windows UIA driver with exact anchor matching only."""

    def __init__(
        self,
        *,
        debug_capture: str = "none",
        cdb_path: str | Path | None = None,
        cdb_output_dir: str | Path | None = None,
        accessible_names: dict[str, str] | None = None,
    ) -> None:
        if auto is None:
            raise RuntimeError(
                "uiautomation is required for the Windows UIA driver. "
                "Install missing Python dependencies for the runtime-validation-runner-v2 skill first."
            )
        if debug_capture not in {"none", "cdb"}:
            raise ValueError(f"unsupported debug_capture: {debug_capture}")
        self._process: subprocess.Popen[str] | None = None
        self._window: Any | None = None
        self._window_title_pattern: str = ""
        self._last_capture_scope: str = "window"
        self._debug_capture = debug_capture
        self._cdb_path = None if cdb_path in (None, "") else resolve_cdb_path(str(cdb_path))
        self._cdb_output_dir = None if cdb_output_dir in (None, "") else Path(cdb_output_dir).expanduser().resolve()
        self._cdb_stdout_path: Path | None = None
        self._cdb_stderr_path: Path | None = None
        self._cdb_stdout_handle: Any | None = None
        self._cdb_stderr_handle: Any | None = None
        self._accessible_names = {
            **EXACT_ACCESSIBLE_NAMES,
            **(accessible_names or {}),
        }

    def launch_app(self, exe_path: str, args: list[str] | None = None) -> int:
        """Launch the target application and store the process handle."""

        resolved_exe = Path(exe_path).expanduser().resolve()
        if not resolved_exe.is_file():
            raise FileNotFoundError(f"application executable not found: {resolved_exe}")

        if self._debug_capture == "cdb":
            output_dir = self._cdb_output_dir or (resolved_exe.parent / "runtime-validation-cdb")
            output_dir.mkdir(parents=True, exist_ok=True)
            self._cdb_stdout_path = output_dir / "cdb.log"
            self._cdb_stderr_path = output_dir / "cdb.err.log"
            self._cdb_stdout_handle = self._cdb_stdout_path.open("w", encoding="utf-8", errors="ignore")
            self._cdb_stderr_handle = self._cdb_stderr_path.open("w", encoding="utf-8", errors="ignore")
            command = build_cdb_launch_command(
                self._cdb_path or resolve_cdb_path(None),
                resolved_exe,
                args or [],
            )
            self._process = subprocess.Popen(
                command,
                cwd=str(resolved_exe.parent),
                stdout=self._cdb_stdout_handle,
                stderr=self._cdb_stderr_handle,
                text=True,
            )
        else:
            command = [str(resolved_exe), *(args or [])]
            self._process = subprocess.Popen(command, cwd=str(resolved_exe.parent))
        self._window = None
        self._window_title_pattern = ""
        return int(self._process.pid)

    def wait_for_window(self, title_pattern: str, timeout_s: float) -> bool:
        """Wait for a top-level window matching title and process."""

        self._window_title_pattern = title_pattern
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            window = self._find_window(title_pattern)
            if window is not None:
                self._window = window
                return True
            time.sleep(0.2)
        return False

    def find_control(
        self,
        name: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> Any:
        """Find a control by exact AutomationId or exact Name only."""

        accessible_names = getattr(self, "_accessible_names", EXACT_ACCESSIBLE_NAMES)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for root in self._iter_search_roots():
                for query in _iter_exact_selector_queries(name, accessible_names):
                    match = self._walk_for_selector(
                        root,
                        selector=query["value"],
                        field_name=query["field"],
                        role=role,
                    )
                    if match is not None:
                        return match
            time.sleep(0.2)
        return None

    def find_visible_control(
        self,
        name: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> Any:
        """Find a control by exact selector and require it to be visibly rendered."""

        accessible_names = getattr(self, "_accessible_names", EXACT_ACCESSIBLE_NAMES)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for root in self._iter_search_roots():
                for query in _iter_exact_selector_queries(name, accessible_names):
                    match = self._walk_for_selector(
                        root,
                        selector=query["value"],
                        field_name=query["field"],
                        role=role,
                        require_visible=True,
                    )
                    if match is not None:
                        return match
            time.sleep(0.2)
        return None

    def find_visible_control_by_regex(
        self,
        pattern: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> Any:
        """Find a visible control by regex against AutomationId, then Name."""

        compiled = re.compile(pattern)
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            for root in self._iter_search_roots():
                match = self._walk_for_selector_regex(root, pattern=compiled, role=role)
                if match is not None:
                    return match
            time.sleep(0.2)
        return None

    def is_control_visible(self, control: Any) -> bool:
        """Treat a control as visible only when it is onscreen and has area."""

        try:
            if bool(getattr(control, "IsOffscreen", False)):
                return False
            left, top, right, bottom = self.get_bounds(control)
        except Exception:
            return False
        return right > left and bottom > top

    def set_value(self, control: Any, text: str) -> bool:
        """Set text through ValuePattern first, then keyboard fallback."""

        value_text = str(text)
        value_pattern_getter = getattr(control, "GetValuePattern", None)
        if callable(value_pattern_getter):
            try:
                value_pattern = value_pattern_getter()
            except Exception as exc:
                raise RuntimeError(
                    f"set_value GetValuePattern failed for {_describe_control(control)}"
                ) from exc
            setter = getattr(value_pattern, "SetValue", None)
            if callable(setter):
                try:
                    setter(value_text)
                    return True
                except Exception as exc:
                    raise RuntimeError(
                        f"set_value ValuePattern.SetValue failed for {_describe_control(control)}"
                    ) from exc

        focus = getattr(control, "SetFocus", None)
        if callable(focus):
            try:
                focus()
            except Exception as exc:
                raise RuntimeError(
                    f"set_value SetFocus failed for {_describe_control(control)}"
                ) from exc

        raise RuntimeError(
            f"set_value has no non-intrusive path for {_describe_control(control)}"
        )

    def click(self, control: Any) -> bool:
        """Perform a click on the target control."""

        invoke_getter = getattr(control, "GetInvokePattern", None)
        if callable(invoke_getter):
            try:
                invoke_pattern = invoke_getter()
                invoke = getattr(invoke_pattern, "Invoke", None)
                if callable(invoke):
                    invoke()
                    return True
            except Exception:
                pass

        self._post_mouse_click(control, double=False)
        return True

    def right_click(self, control: Any) -> bool:
        """Perform a window-scoped right click on the target control."""

        self._post_mouse_click(control, double=False, right_button=True)
        return True

    def double_click(self, control: Any) -> bool:
        """Perform a double click on the target control."""

        double_click = getattr(control, "DoubleClick", None)
        if callable(double_click):
            try:
                double_click()
                return True
            except Exception as exc:
                raise RuntimeError(f"double_click failed for {_describe_control(control)}") from exc

        self._post_mouse_click(control, double=True)
        return True

    def send_keys(self, control: Any, keys: str) -> bool:
        """Focus the target control and send raw keys via UIAutomation."""

        focus = getattr(control, "SetFocus", None)
        if callable(focus):
            try:
                focus()
            except Exception as exc:
                raise RuntimeError(
                    f"send_keys SetFocus failed for {_describe_control(control)}"
                ) from exc

        self._post_key_sequence(control, str(keys))
        return True

    def get_text(self, control: Any) -> str:
        """Read ValuePattern text first, then fall back to Name."""

        value_pattern_getter = getattr(control, "GetValuePattern", None)
        if callable(value_pattern_getter):
            try:
                value_pattern = value_pattern_getter()
                getter = getattr(value_pattern, "Value", None)
                if getter is not None:
                    value = str(getter or "")
                    if value:
                        return value
            except Exception:
                pass

        name = getattr(control, "Name", None)
        return str(name or "")

    def screenshot_window(self, destination: Path) -> Path:
        """Capture the current target window only, never the desktop."""

        window = self._window or self._find_window("")
        if window is None:
            raise RuntimeError("window is not available for screenshot")

        destination.parent.mkdir(parents=True, exist_ok=True)
        window_image = self._capture_window_image(window)
        window_image.save(destination)
        self._last_capture_scope = "window"
        return destination

    def get_bounds(self, control: Any) -> tuple[int, int, int, int]:
        """Return the control bounding rectangle."""

        rectangle = getattr(control, "BoundingRectangle", None)
        if rectangle is None:
            raise RuntimeError("control does not expose BoundingRectangle")
        return (
            int(rectangle.left),
            int(rectangle.top),
            int(rectangle.right),
            int(rectangle.bottom),
        )

    def screenshot_region(
        self,
        bounds: tuple[int, int, int, int],
        destination: Path,
    ) -> Path:
        """Capture a region from the target application window only."""

        left, top, right, bottom = bounds
        if right <= left or bottom <= top:
            raise ValueError(f"invalid screenshot bounds: {bounds}")

        destination.parent.mkdir(parents=True, exist_ok=True)
        window = self._window or self._find_window("")
        if window is None:
            raise RuntimeError("window is not available for region screenshot")

        window_bounds = self.get_bounds(window)
        crop_box = _compute_relative_crop_box(window_bounds=window_bounds, region_bounds=bounds)
        if crop_box is None:
            raise RuntimeError(f"region {bounds} is outside the target window bounds {window_bounds}")

        window_image = self._capture_window_image(window)
        image_width, image_height = window_image.size
        safe_crop_box = _clip_crop_box(
            crop_box=crop_box,
            image_width=image_width,
            image_height=image_height,
        )
        if safe_crop_box is None:
            raise RuntimeError(
                f"region {bounds} could not be clipped inside captured window image {window_image.size}"
            )

        cropped = window_image.crop(safe_crop_box)
        cropped.save(destination)
        self._last_capture_scope = "window"
        return destination

    def get_last_capture_scope(self) -> str:
        """Expose the actual capture scope used by the last capture path."""

        return self._last_capture_scope

    def drag_by_offset(self, control: Any, x_offset: int, y_offset: int = 0) -> bool:
        """Drag within the target window by posting mouse messages instead of moving the real cursor."""

        left, top, right, bottom = self.get_bounds(control)
        start_x = left + ((right - left) // 2)
        start_y = top + ((bottom - top) // 2)
        end_x = start_x + int(x_offset)
        end_y = start_y + int(y_offset)
        drag_points = _build_drag_points(
            start_x=start_x,
            start_y=start_y,
            end_x=end_x,
            end_y=end_y,
        )

        hwnd = self._resolve_window_handle(control)
        self._post_mouse_message(hwnd=hwnd, message=WM_MOUSEMOVE, x=start_x, y=start_y, w_param=0)
        self._post_mouse_message(
            hwnd=hwnd,
            message=WM_LBUTTONDOWN,
            x=start_x,
            y=start_y,
            w_param=MK_LBUTTON,
        )
        for point_x, point_y in drag_points:
            self._post_mouse_message(
                hwnd=hwnd,
                message=WM_MOUSEMOVE,
                x=point_x,
                y=point_y,
                w_param=MK_LBUTTON,
            )
            time.sleep(0.02)
        self._post_mouse_message(
            hwnd=hwnd,
            message=WM_LBUTTONUP,
            x=end_x,
            y=end_y,
            w_param=0,
        )
        return True

    def wheel_on_control(self, control: Any, delta_steps: int) -> bool:
        """Move cursor to the control center and apply wheel steps."""

        left, top, right, bottom = self.get_bounds(control)
        center_x = left + ((right - left) // 2)
        center_y = top + ((bottom - top) // 2)
        hwnd = self._resolve_window_handle(control)
        steps = int(delta_steps)
        if steps == 0:
            return True
        direction = 1 if steps > 0 else -1
        for _ in range(abs(steps)):
            self._post_mouse_wheel(hwnd=hwnd, x=center_x, y=center_y, delta=direction * WHEEL_DELTA)
            time.sleep(0.05)
        return True

    def hover_on_control(self, control: Any) -> bool:
        """Move cursor to the control center so hover states can settle."""

        left, top, right, bottom = self.get_bounds(control)
        center_x = left + ((right - left) // 2)
        center_y = top + ((bottom - top) // 2)
        hwnd = self._resolve_window_handle(control)
        self._post_mouse_message(hwnd=hwnd, message=WM_MOUSEMOVE, x=center_x, y=center_y, w_param=0)
        return True

    def close(self) -> None:
        """Terminate the launched child process when the run finishes."""

        if self._process is not None and self._process.poll() is None:
            self._process.terminate()
            try:
                self._process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._process.kill()
                self._process.wait(timeout=5)
        self._process = None
        self._window = None
        self._window_title_pattern = ""
        if self._cdb_stdout_handle is not None:
            self._cdb_stdout_handle.close()
            self._cdb_stdout_handle = None
        if self._cdb_stderr_handle is not None:
            self._cdb_stderr_handle.close()
            self._cdb_stderr_handle = None

    def collect_debug_capture_diagnostics(
        self,
        warning_patterns: list[str] | None = None,
    ) -> dict[str, object]:
        """Collect cdb output diagnostics after the scenario run."""

        if self._debug_capture != "cdb":
            return {"status": "disabled"}
        patterns = [*DEFAULT_WARNING_PATTERNS, *(warning_patterns or [])]
        log_paths = [
            path
            for path in [self._cdb_stdout_path, self._cdb_stderr_path]
            if path is not None
        ]
        warnings = collect_warning_matches(log_paths, patterns)
        return {
            "status": "configured",
            "warning_count": len(warnings),
            "warnings": warnings,
            "cdb_log": None if self._cdb_stdout_path is None else str(self._cdb_stdout_path),
            "cdb_error_log": None if self._cdb_stderr_path is None else str(self._cdb_stderr_path),
        }

    def _find_window(self, title_pattern: str) -> Any | None:
        """Find a top-level window, filtering by current process when possible."""

        process_id = (
            None
            if getattr(self, "_debug_capture", "none") == "cdb"
            else self._process.pid if self._process is not None else None
        )
        for control in self._iter_top_level_windows():
            try:
                control_process_id = getattr(control, "ProcessId", None)
            except Exception:
                continue
            if process_id is not None and control_process_id != process_id:
                continue
            try:
                control_name = str(getattr(control, "Name", "") or "")
            except Exception:
                continue
            if not title_pattern or _matches_title(control_name, title_pattern):
                return control
        return None

    def _iter_top_level_windows(self) -> list[Any]:
        """Return direct desktop children as top-level window candidates."""

        root = auto.GetRootControl()
        children = getattr(root, "GetChildren", None)
        if not callable(children):
            return []
        try:
            return list(children())
        except Exception:
            return []

    def _iter_search_roots(self) -> list[Any]:
        """Search within the located window first, else all top-level windows."""

        try:
            window = self._refresh_window_root()
        except Exception:
            window = None
        if window is not None:
            return [window]
        return self._iter_top_level_windows()

    def _refresh_window_root(self) -> Any | None:
        """Re-resolve the current window so later UIA walks do not use stale roots."""

        title_pattern = self._window_title_pattern if self._window_title_pattern else ""
        try:
            window = self._find_window(title_pattern)
        except Exception:
            window = None
        if window is not None:
            self._window = window
        return window

    def _capture_window_image(self, window: Any) -> Image.Image:
        """Capture the target window using Win32 PrintWindow, independent of the foreground desktop."""

        if _USER32 is None or _GDI32 is None:
            raise RuntimeError("user32/gdi32 is unavailable for target window capture")

        hwnd = self._resolve_window_handle(window)
        left, top, right, bottom = self.get_bounds(window)
        width = max(1, right - left)
        height = max(1, bottom - top)

        window_dc = _USER32.GetWindowDC(hwnd)
        if not window_dc:
            raise RuntimeError(f"GetWindowDC failed for hwnd={hwnd}")

        memory_dc = _GDI32.CreateCompatibleDC(window_dc)
        if not memory_dc:
            _USER32.ReleaseDC(hwnd, window_dc)
            raise RuntimeError(f"CreateCompatibleDC failed for hwnd={hwnd}")

        bitmap = _GDI32.CreateCompatibleBitmap(window_dc, width, height)
        if not bitmap:
            _GDI32.DeleteDC(memory_dc)
            _USER32.ReleaseDC(hwnd, window_dc)
            raise RuntimeError(f"CreateCompatibleBitmap failed for hwnd={hwnd}, size=({width},{height})")

        old_object = _GDI32.SelectObject(memory_dc, bitmap)
        try:
            render_ok = _USER32.PrintWindow(hwnd, memory_dc, PW_RENDERFULLCONTENT)
            if not render_ok:
                render_ok = _USER32.PrintWindow(hwnd, memory_dc, 0)
            if not render_ok:
                raise RuntimeError(f"PrintWindow failed for hwnd={hwnd}")

            bitmap_info = _BITMAPINFO()
            bitmap_info.bmiHeader.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
            bitmap_info.bmiHeader.biWidth = width
            bitmap_info.bmiHeader.biHeight = -height
            bitmap_info.bmiHeader.biPlanes = 1
            bitmap_info.bmiHeader.biBitCount = 32
            bitmap_info.bmiHeader.biCompression = BI_RGB

            buffer = ctypes.create_string_buffer(width * height * 4)
            scan_lines = _GDI32.GetDIBits(
                memory_dc,
                bitmap,
                0,
                height,
                buffer,
                ctypes.byref(bitmap_info),
                0,
            )
            if scan_lines != height:
                raise RuntimeError(
                    f"GetDIBits failed for hwnd={hwnd}, expected={height}, actual={scan_lines}"
                )

            return Image.frombuffer(
                "RGBA",
                (width, height),
                buffer,
                "raw",
                "BGRA",
                0,
                1,
            ).convert("RGB")
        finally:
            _GDI32.SelectObject(memory_dc, old_object)
            _GDI32.DeleteObject(bitmap)
            _GDI32.DeleteDC(memory_dc)
            _USER32.ReleaseDC(hwnd, window_dc)

    def _resolve_window_handle(self, control: Any | None = None) -> int:
        """Resolve a concrete HWND for window-scoped screenshot and message injection."""

        candidates = [control, self._window, self._find_window("")]
        for candidate in candidates:
            if candidate is None:
                continue
            handle = int(getattr(candidate, "NativeWindowHandle", 0) or 0)
            if handle > 0:
                return handle

        raise RuntimeError("failed to resolve target window handle")

    def _post_mouse_message(self, *, hwnd: int, message: int, x: int, y: int, w_param: int) -> None:
        """Post one mouse message using client coordinates relative to the target window."""

        if _USER32 is None:
            raise RuntimeError("user32 is unavailable for window message injection")

        point = _POINT(int(x), int(y))
        if not _USER32.ScreenToClient(hwnd, ctypes.byref(point)):
            raise RuntimeError(f"ScreenToClient failed for hwnd={hwnd}")

        l_param = ((point.y & 0xFFFF) << 16) | (point.x & 0xFFFF)
        if not _USER32.PostMessageW(hwnd, message, int(w_param), int(l_param)):
            raise RuntimeError(
                f"PostMessageW failed for hwnd={hwnd}, message=0x{message:04X}, x={point.x}, y={point.y}"
            )

    def _post_mouse_click(self, control: Any, *, double: bool, right_button: bool = False) -> None:
        """Post window-scoped click messages at the control center."""

        left, top, right, bottom = self.get_bounds(control)
        center_x = left + ((right - left) // 2)
        center_y = top + ((bottom - top) // 2)
        hwnd = self._resolve_window_handle(control)
        down_message = WM_RBUTTONDOWN if right_button else WM_LBUTTONDOWN
        up_message = WM_RBUTTONUP if right_button else WM_LBUTTONUP
        button_state = MK_RBUTTON if right_button else MK_LBUTTON
        self._post_mouse_message(hwnd=hwnd, message=WM_MOUSEMOVE, x=center_x, y=center_y, w_param=0)
        self._post_mouse_message(
            hwnd=hwnd, message=down_message, x=center_x, y=center_y, w_param=button_state
        )
        self._post_mouse_message(hwnd=hwnd, message=up_message, x=center_x, y=center_y, w_param=0)
        if double:
            self._post_mouse_message(
                hwnd=hwnd, message=WM_LBUTTONDBLCLK, x=center_x, y=center_y, w_param=MK_LBUTTON
            )
            self._post_mouse_message(
                hwnd=hwnd, message=WM_LBUTTONUP, x=center_x, y=center_y, w_param=0
            )

    def _post_mouse_wheel(self, *, hwnd: int, x: int, y: int, delta: int) -> None:
        """Post one wheel message without moving the real cursor."""

        if _USER32 is None:
            raise RuntimeError("user32 is unavailable for mouse wheel message injection")

        l_param = ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)
        w_param = ((int(delta) & 0xFFFF) << 16)
        if not _USER32.PostMessageW(hwnd, WM_MOUSEWHEEL, int(w_param), int(l_param)):
            raise RuntimeError(f"PostMessageW failed for WM_MOUSEWHEEL hwnd={hwnd}")

    def _post_key_sequence(self, control: Any, keys: str) -> None:
        """Post a minimal safe key sequence without using the real keyboard."""

        normalized = keys.strip()
        hwnd = self._resolve_window_handle(control)
        if normalized in {"{Enter}", "Enter", "\r", "\n"}:
            self._post_key(hwnd=hwnd, vk=VK_RETURN, char="\r")
            return

        raise RuntimeError(
            f"send_keys has no non-intrusive implementation for sequence '{keys}'"
        )

    def _post_key(self, *, hwnd: int, vk: int, char: str | None = None) -> None:
        """Post one key press/release pair and optional char message."""

        if _USER32 is None:
            raise RuntimeError("user32 is unavailable for keyboard message injection")

        if not _USER32.PostMessageW(hwnd, WM_KEYDOWN, int(vk), 0):
            raise RuntimeError(f"PostMessageW failed for WM_KEYDOWN hwnd={hwnd}, vk={vk}")
        if char:
            if not _USER32.PostMessageW(hwnd, WM_CHAR, ord(char), 0):
                raise RuntimeError(f"PostMessageW failed for WM_CHAR hwnd={hwnd}, char={char}")
        if not _USER32.PostMessageW(hwnd, WM_KEYUP, int(vk), 0):
            raise RuntimeError(f"PostMessageW failed for WM_KEYUP hwnd={hwnd}, vk={vk}")

    def _walk_for_selector(
        self,
        root: Any,
        *,
        selector: str,
        field_name: str,
        role: str | None,
        require_visible: bool = False,
    ) -> Any | None:
        """Traverse the control tree with BFS and exact field matching."""

        queue: deque[Any] = deque([root])
        while queue:
            control = queue.popleft()
            try:
                matched = _matches_control(
                    control=control,
                    selector=selector,
                    field_name=field_name,
                    role=role,
                )
            except Exception:
                matched = False
            if matched:
                try:
                    if require_visible and not self.is_control_visible(control):
                        continue
                except Exception:
                    continue
                return control
            children = getattr(control, "GetChildren", None)
            if callable(children):
                try:
                    queue.extend(children())
                except Exception:
                    continue
        return None

    def _walk_for_selector_regex(
        self,
        root: Any,
        *,
        pattern: re.Pattern[str],
        role: str | None,
    ) -> Any | None:
        """Traverse the control tree and match dynamic anchors with a regex."""

        queue: deque[Any] = deque([root])
        while queue:
            control = queue.popleft()
            try:
                matched = _matches_control_regex(control=control, pattern=pattern, role=role)
            except Exception:
                matched = False
            if matched:
                try:
                    if self.is_control_visible(control):
                        return control
                except Exception:
                    continue
            children = getattr(control, "GetChildren", None)
            if callable(children):
                try:
                    queue.extend(children())
                except Exception:
                    continue
        return None


def _matches_title(window_name: str, title_pattern: str) -> bool:
    """Support regex patterns and plain substring matching."""

    if not title_pattern:
        return True
    try:
        return re.search(title_pattern, window_name, flags=re.IGNORECASE) is not None
    except re.error:
        return title_pattern.lower() in window_name.lower()


def _iter_exact_selector_queries(
    name: str,
    accessible_names: dict[str, str] | None = None,
) -> list[dict[str, str]]:
    """Build exact-match queries in AutomationId-then-Name order."""

    queries = [{"field": "AutomationId", "value": name}]
    accessible_name = (accessible_names or EXACT_ACCESSIBLE_NAMES).get(name)
    if accessible_name:
        queries.append({"field": "Name", "value": accessible_name})
    elif name:
        queries.append({"field": "Name", "value": name})
    return queries


def _matches_control(
    control: Any,
    *,
    selector: str,
    field_name: str,
    role: str | None,
) -> bool:
    """Match exactly on a single UIA field and optional role."""

    control_value = str(getattr(control, field_name, "") or "")
    control_role = str(getattr(control, "ControlTypeName", "") or "")
    if selector != control_value:
        return False
    return _matches_role(control_role, role)


def _matches_control_regex(
    control: Any,
    *,
    pattern: re.Pattern[str],
    role: str | None,
) -> bool:
    """Match AutomationId first, then Name, with optional role filtering."""

    control_role = str(getattr(control, "ControlTypeName", "") or "")
    if not _matches_role(control_role, role):
        return False
    automation_id = str(getattr(control, "AutomationId", "") or "")
    if pattern.search(automation_id):
        return True
    name = str(getattr(control, "Name", "") or "")
    return bool(pattern.search(name))


def _matches_role(control_role: str, role: str | None) -> bool:
    """Apply optional role filtering using UIA control type names."""

    if role is None:
        return True

    normalized_role = role.strip().lower()
    normalized_control_role = control_role.strip().lower()
    return normalized_role in {
        normalized_control_role,
        normalized_control_role.removesuffix("control"),
    }


def _describe_control(control: Any) -> str:
    """Summarize the stable UIA anchors for error reporting."""

    automation_id = str(getattr(control, "AutomationId", "") or "")
    name = str(getattr(control, "Name", "") or "")
    control_type = str(getattr(control, "ControlTypeName", "") or "")
    return (
        f"AutomationId='{automation_id}', "
        f"Name='{name}', "
        f"ControlType='{control_type}'"
    )


def _build_drag_points(
    *,
    start_x: int,
    start_y: int,
    end_x: int,
    end_y: int,
) -> list[tuple[int, int]]:
    """Split a long drag into multiple points to improve event delivery."""

    delta_x = int(end_x) - int(start_x)
    delta_y = int(end_y) - int(start_y)
    max_delta = max(abs(delta_x), abs(delta_y))
    step_count = max(4, min(10, (max_delta // 60) + 4))

    points: list[tuple[int, int]] = []
    for step_index in range(1, step_count + 1):
        ratio = step_index / step_count
        points.append(
            (
                int(round(start_x + (delta_x * ratio))),
                int(round(start_y + (delta_y * ratio))),
            )
        )
    return points


def _compute_relative_crop_box(
    *,
    window_bounds: tuple[int, int, int, int],
    region_bounds: tuple[int, int, int, int],
) -> tuple[int, int, int, int] | None:
    """Translate absolute screen bounds into a crop box inside the captured window."""

    window_left, window_top, window_right, window_bottom = window_bounds
    region_left, region_top, region_right, region_bottom = region_bounds
    if (
        region_right <= window_left
        or region_bottom <= window_top
        or region_left >= window_right
        or region_top >= window_bottom
    ):
        return None

    return (
        max(0, region_left - window_left),
        max(0, region_top - window_top),
        max(0, region_right - window_left),
        max(0, region_bottom - window_top),
    )


def _clip_crop_box(
    *,
    crop_box: tuple[int, int, int, int],
    image_width: int,
    image_height: int,
) -> tuple[int, int, int, int] | None:
    """Clamp the crop box to the captured window image."""

    left, top, right, bottom = crop_box
    clipped = (
        max(0, min(int(left), image_width)),
        max(0, min(int(top), image_height)),
        max(0, min(int(right), image_width)),
        max(0, min(int(bottom), image_height)),
    )
    if clipped[2] <= clipped[0] or clipped[3] <= clipped[1]:
        return None
    return clipped
