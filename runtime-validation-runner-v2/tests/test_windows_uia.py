from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
import scripts.drivers.windows_uia as windows_uia_module

WindowsUIADriver = windows_uia_module.WindowsUIADriver


class _FakeRectangle:
    def __init__(self, left: int, top: int, right: int, bottom: int) -> None:
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom


class _FakeWindow:
    def __init__(self) -> None:
        self.BoundingRectangle = _FakeRectangle(100, 200, 300, 320)
        self.NativeWindowHandle = 1234


class _FakeWindowNoCapture:
    def __init__(self) -> None:
        self.BoundingRectangle = _FakeRectangle(100, 200, 300, 320)
        self.NativeWindowHandle = 5678


class _FakeCOMError(Exception):
    pass


class _FakeProcess:
    def __init__(self, pid: int) -> None:
        self.pid = pid


class _FakeControl:
    def __init__(
        self,
        *,
        name: str = "",
        automation_id: str = "",
        control_type: str = "",
        is_offscreen: bool = False,
        bounds: tuple[int, int, int, int] = (10, 20, 110, 120),
        children: list["_FakeControl"] | None = None,
        raise_on_children: bool = False,
    ) -> None:
        self.Name = name
        self.AutomationId = automation_id
        self.ControlTypeName = control_type
        self.IsOffscreen = is_offscreen
        self.BoundingRectangle = _FakeRectangle(*bounds)
        self._children = list(children or [])
        self._raise_on_children = raise_on_children

    def GetChildren(self) -> list["_FakeControl"]:
        if self._raise_on_children:
            raise _FakeCOMError("stale UIA element")
        return list(self._children)


class _FakeValuePattern:
    def __init__(self, *, should_raise: bool = False) -> None:
        self.should_raise = should_raise

    def SetValue(self, value: str) -> None:
        if self.should_raise:
            raise _FakeCOMError("event sink missing")


class _FakeEditableControl(_FakeControl):
    def __init__(self, *, raise_on_set_value: bool = False, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._raise_on_set_value = raise_on_set_value

    def GetValuePattern(self) -> _FakeValuePattern:
        return _FakeValuePattern(should_raise=self._raise_on_set_value)


class _FakeClickableControl(_FakeControl):
    def __init__(self, *, raise_on_click: bool = False, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._raise_on_click = raise_on_click

    def Click(self) -> None:
        if self._raise_on_click:
            raise _FakeCOMError("no subscribers")


class _FakeUser32:
    def __init__(self) -> None:
        self.events: list[tuple[str, int, int, int, int]] = []

    def ScreenToClient(self, hwnd: int, point) -> int:
        point._obj.x -= 100
        point._obj.y -= 200
        self.events.append(("ScreenToClient", hwnd, point._obj.x, point._obj.y, 0))
        return 1

    def PostMessageW(self, hwnd: int, message: int, w_param: int, l_param: int) -> int:
        self.events.append(("PostMessageW", hwnd, message, w_param, l_param))
        return 1


def test_screenshot_region_prefers_window_capture_crop(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = _FakeWindow()
    driver._process = None

    def _capture_window_image(window):
        assert window.NativeWindowHandle == 1234
        image = Image.new("RGB", (200, 120), color=(0, 0, 0))
        for x in range(200):
            for y in range(120):
                image.putpixel((x, y), (x % 256, y % 256, 64))
        return image

    monkeypatch.setattr(driver, "_capture_window_image", _capture_window_image)

    destination = tmp_path / "captcha-region.png"
    saved_path = driver.screenshot_region((120, 215, 170, 255), destination)

    assert saved_path == destination
    assert destination.is_file()

    cropped = Image.open(destination)
    assert cropped.size == (50, 40)
    assert cropped.getpixel((0, 0)) == (20, 15, 64)


def test_screenshot_window_uses_capture_to_image(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = _FakeWindow()
    driver._process = None
    driver._last_capture_scope = "window"

    monkeypatch.setattr(
        driver,
        "_capture_window_image",
        lambda window: Image.new("RGB", (200, 120), color=(1, 2, 3)),
    )

    destination = tmp_path / "window.png"
    saved_path = driver.screenshot_window(destination)

    assert saved_path == destination
    assert destination.is_file()
    assert driver.get_last_capture_scope() == "window"


def test_screenshot_window_without_capture_to_image_fails_instead_of_falling_back(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = _FakeWindowNoCapture()
    driver._process = None
    driver._last_capture_scope = "window"

    def _raise_runtime_error(window):
        raise RuntimeError("PrintWindow failed")

    monkeypatch.setattr(driver, "_capture_window_image", _raise_runtime_error)

    destination = tmp_path / "window.png"
    with pytest.raises(RuntimeError) as exc_info:
        driver.screenshot_window(destination)

    assert "PrintWindow" in str(exc_info.value)


def test_find_control_refreshes_cached_window_before_searching_new_popup_anchor() -> None:
    popup_anchor = _FakeControl(
        automation_id="captcha.background.image",
        name="Captcha background image",
        control_type="GroupControl",
    )
    stale_window = _FakeControl(
        automation_id="main-window",
        control_type="WindowControl",
        children=[],
    )
    refreshed_window = _FakeControl(
        automation_id="main-window",
        control_type="WindowControl",
        children=[popup_anchor],
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = stale_window
    driver._window_title_pattern = "ClientApp"
    driver._process = None
    driver._find_window = lambda title_pattern: refreshed_window

    match = driver.find_control("captcha.background.image", timeout_s=0.01)

    assert match is popup_anchor
    assert driver._window is refreshed_window


def test_find_window_does_not_filter_by_cdb_process_when_debug_capture_enabled() -> None:
    cdb_process = _FakeProcess(pid=100)
    app_window = _FakeControl(name="ClientApp", control_type="WindowControl")
    app_window.ProcessId = 200
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._process = cdb_process
    driver._debug_capture = "cdb"
    driver._iter_top_level_windows = lambda: [app_window]

    match = driver._find_window("ClientApp")

    assert match is app_window


def test_collect_debug_capture_diagnostics_reads_cdb_logs(tmp_path: Path) -> None:
    cdb_log = tmp_path / "cdb.log"
    cdb_err = tmp_path / "cdb.err.log"
    cdb_log.write_text(
        "qrc:/qt/qml/Example.qml:1: TypeError: Cannot read property 'x' of null\n",
        encoding="utf-8",
    )
    cdb_err.write_text("", encoding="utf-8")
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._debug_capture = "cdb"
    driver._cdb_stdout_path = cdb_log
    driver._cdb_stderr_path = cdb_err

    diagnostics = driver.collect_debug_capture_diagnostics()

    assert diagnostics["status"] == "configured"
    assert diagnostics["warning_count"] == 1
    assert diagnostics["warnings"] == [
        "qrc:/qt/qml/Example.qml:1: TypeError: Cannot read property 'x' of null"
    ]


def test_find_control_replaces_stale_cached_window_before_tree_walk() -> None:
    page_anchor = _FakeControl(
        automation_id="work.main.content",
        name="Work main content",
        control_type="PaneControl",
    )
    stale_window = _FakeControl(
        automation_id="main-window",
        control_type="WindowControl",
        raise_on_children=True,
    )
    refreshed_window = _FakeControl(
        automation_id="main-window",
        control_type="WindowControl",
        children=[page_anchor],
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = stale_window
    driver._window_title_pattern = "ClientApp"
    driver._process = None
    driver._find_window = lambda title_pattern: refreshed_window

    match = driver.find_control("work.main.content", timeout_s=0.01)

    assert match is page_anchor


def test_find_visible_control_rejects_offscreen_match() -> None:
    offscreen_anchor = _FakeControl(
        automation_id="work.main.content",
        name="Work main content",
        control_type="PaneControl",
        is_offscreen=True,
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = offscreen_anchor
    driver._window_title_pattern = "ClientApp"
    driver._process = None
    driver._find_window = lambda title_pattern: offscreen_anchor

    match = driver.find_visible_control("work.main.content", timeout_s=0.01)

    assert match is None


def test_find_visible_control_rejects_zero_sized_bounds() -> None:
    zero_bounds_anchor = _FakeControl(
        automation_id="work.main.content",
        name="Work main content",
        control_type="PaneControl",
        bounds=(10, 20, 10, 120),
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = zero_bounds_anchor
    driver._window_title_pattern = "ClientApp"
    driver._process = None
    driver._find_window = lambda title_pattern: zero_bounds_anchor

    match = driver.find_visible_control("work.main.content", timeout_s=0.01)

    assert match is None


def test_find_visible_control_accepts_visible_match() -> None:
    visible_anchor = _FakeControl(
        automation_id="work.main.content",
        name="Work main content",
        control_type="PaneControl",
        is_offscreen=False,
        bounds=(10, 20, 110, 120),
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = visible_anchor
    driver._window_title_pattern = "ClientApp"
    driver._process = None
    driver._find_window = lambda title_pattern: visible_anchor

    match = driver.find_visible_control("work.main.content", timeout_s=0.01)

    assert match is visible_anchor


def test_find_control_uses_configured_accessible_name_alias() -> None:
    aliased_control = _FakeControl(
        automation_id="generated-username-id",
        name="Project Username Field",
        control_type="EditControl",
    )
    root = _FakeControl(children=[aliased_control])
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = root
    driver._window_title_pattern = "ClientApp"
    driver._process = None
    driver._accessible_names = {"login.username.input": "Project Username Field"}
    driver._find_window = lambda title_pattern: root

    match = driver.find_control("login.username.input", timeout_s=0.01)

    assert match is aliased_control


def test_set_value_reports_exact_uia_subcall_on_value_pattern_failure() -> None:
    control = _FakeEditableControl(
        automation_id="login.username.input",
        name="Login username input",
        control_type="EditControl",
        raise_on_set_value=True,
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)

    with pytest.raises(RuntimeError) as exc_info:
        driver.set_value(control, "demo")

    message = str(exc_info.value)
    assert "ValuePattern.SetValue" in message
    assert "login.username.input" in message
    assert "Login username input" in message


def test_click_posts_window_messages_when_invoke_pattern_is_unavailable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    control = _FakeClickableControl(
        automation_id="login.submit.button",
        name="Login submit button",
        control_type="ButtonControl",
        raise_on_click=True,
    )
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = _FakeWindow()
    driver._process = None
    fake_user32 = _FakeUser32()
    monkeypatch.setattr(windows_uia_module, "_USER32", fake_user32)

    assert driver.click(control)

    message_events = [event for event in fake_user32.events if event[0] == "PostMessageW"]
    assert message_events[0][2] == 0x0200
    assert message_events[1][2] == 0x0201
    assert message_events[2][2] == 0x0202


def test_drag_by_offset_posts_window_messages_without_moving_real_cursor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    driver = WindowsUIADriver.__new__(WindowsUIADriver)
    driver._window = _FakeWindow()
    driver._process = None
    fake_user32 = _FakeUser32()

    monkeypatch.setattr(windows_uia_module, "_USER32", fake_user32)

    control = _FakeControl(
        automation_id="captcha.slider.handle",
        name="Captcha slider handle",
        control_type="ButtonControl",
        bounds=(100, 200, 156, 242),
    )

    assert driver.drag_by_offset(control, 120)

    event_names = [name for name, *_ in fake_user32.events]
    assert "ScreenToClient" in event_names
    assert event_names.count("PostMessageW") >= 3

    message_events = [event for event in fake_user32.events if event[0] == "PostMessageW"]
    assert message_events[0][2] == 0x0200
    assert message_events[1][2] == 0x0201
    assert message_events[-1][2] == 0x0202


