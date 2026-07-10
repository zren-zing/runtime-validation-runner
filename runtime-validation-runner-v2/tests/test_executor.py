from __future__ import annotations

import sys
from pathlib import Path

import pytest


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
import scripts.executor as executor_module
from scripts.models import ScenarioDefinition, ScenarioStep

run_scenario = executor_module.run_scenario


class FakeDriver:
    def __init__(
        self,
        *,
        return_outside_path: bool = False,
        disappear_captcha_after_drag: bool = False,
        disappear_captcha_on_offsets: set[int] | None = None,
        disappear_captcha_on_total_offsets: set[int] | None = None,
        reveal_work_after_drag: bool = False,
    ) -> None:
        self.screenshots: list[str] = []
        self.region_screenshots: list[tuple[tuple[int, int, int, int], str]] = []
        self.drags: list[tuple[str, int, int]] = []
        self.clicked: list[str] = []
        self.return_outside_path = return_outside_path
        self.disappear_captcha_after_drag = disappear_captcha_after_drag
        self.disappear_captcha_on_offsets = set(disappear_captcha_on_offsets or set())
        self.disappear_captcha_on_total_offsets = set(disappear_captcha_on_total_offsets or set())
        self.reveal_work_after_drag = reveal_work_after_drag
        self.launched: list[tuple[str, list[str]]] = []
        self.values: dict[str, str] = {}
        self.total_drag_offset = 0
        self.controls = {
            "login.username.input": "username-control",
            "login.password.input": "password-control",
            "login.endpoint.input": "endpoint-control",
            "login.submit.button": "submit-control",
            "upgrade.remind_later.button": "upgrade-later-control",
            "captcha.background.image": "background-control",
            "captcha.slider.piece": "piece-control",
            "captcha.slider.track": "track-control",
            "captcha.slider.handle": "handle-control",
            "work.main.content": "work-control",
            "history.tree.panel": "history-control",
            "switch.panel.right": "right-panel-control",
        }
        self.visible_controls = dict(self.controls)
        if self.reveal_work_after_drag:
            self.visible_controls.pop("work.main.content", None)
        self.capture_scope = "window"
        self.bounds = {
            "username-control": (10, 20, 110, 120),
            "password-control": (12, 140, 112, 240),
            "endpoint-control": (14, 260, 154, 320),
            "background-control": (10, 20, 210, 120),
            "piece-control": (40, 50, 90, 100),
            "track-control": (10, 120, 250, 150),
            "handle-control": (12, 122, 36, 148),
            "history-control": (700, 80, 1028, 720),
            "right-panel-control": (696, 80, 1024, 720),
        }

    def launch_app(self, exe_path: str, args: list[str] | None = None) -> int:
        self.launched.append((exe_path, list(args or [])))
        return 1001

    def wait_for_window(self, title_pattern: str, timeout_s: float) -> bool:
        return bool(title_pattern) and timeout_s >= 0

    def find_control(self, name: str, role: str | None = None, timeout_s: float = 10.0) -> str | None:
        return self.controls.get(name)

    def find_visible_control(
        self,
        name: str,
        role: str | None = None,
        timeout_s: float = 10.0,
    ) -> str | None:
        return self.visible_controls.get(name)

    def set_value(self, control: str, text: str) -> bool:
        self.values[control] = text
        return True

    def click(self, control: str) -> bool:
        self.clicked.append(control)
        if control == "upgrade-later-control":
            self.visible_controls.pop("upgrade.remind_later.button", None)
            return True
        return control == "submit-control"

    def capture_screenshot(self, destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"fake-image")
        self.screenshots.append(destination.name)
        if self.return_outside_path:
            outside_path = destination.parent.parent.parent / "escape.png"
            outside_path.write_bytes(b"fake-image")
            return outside_path
        return destination

    def get_last_capture_scope(self) -> str:
        return self.capture_scope

    def get_bounds(self, control: str) -> tuple[int, int, int, int]:
        return self.bounds[control]

    def screenshot_region(self, bounds: tuple[int, int, int, int], destination: Path) -> Path:
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(f"region:{bounds}".encode("utf-8"))
        self.region_screenshots.append((bounds, destination.name))
        return destination

    def drag_by_offset(self, control: str, x_offset: int, y_offset: int = 0) -> bool:
        self.drags.append((control, x_offset, y_offset))
        self.total_drag_offset += int(x_offset)
        if control == "handle-control" and self.reveal_work_after_drag:
            self.visible_controls["work.main.content"] = self.controls["work.main.content"]
        if control == "handle-control" and (
            self.disappear_captcha_after_drag
            or x_offset in self.disappear_captcha_on_offsets
            or self.total_drag_offset in self.disappear_captcha_on_total_offsets
        ):
            self.controls.pop("captcha.background.image", None)
        return control == "handle-control"


class _SetValueErrorDriver(FakeDriver):
    def set_value(self, control: str, text: str) -> bool:
        raise RuntimeError("COMError at ValuePattern.SetValue")


class _ClickErrorDriver(FakeDriver):
    def click(self, control: str) -> bool:
        raise RuntimeError("COMError at Click")


def test_scale_captcha_offset_maps_background_delta_into_track_drag_span() -> None:

    drag_offset = executor_module._scale_captcha_offset(
        target_x=154,
        visible_piece_x=8,
        background_bounds=(10, 20, 478, 246),
        piece_bounds=(18, 120, 93, 195),
        track_bounds=(40, 260, 320, 300),
        handle_bounds=(40, 258, 84, 302),
    )

    assert drag_offset == 88


def test_captcha_attempt_adjustment_scales_retry_step_for_wide_drag_span() -> None:

    adjusted_offset = executor_module._apply_captcha_attempt_adjustment(
        base_offset=240,
        drag_span=420,
        attempt_index=1,
    )

    assert adjusted_offset == 202


def test_executor_runs_wait_and_screenshot_steps(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login",
        timeout_s=30,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.01}),
            ScenarioStep(action="screenshot", params={"tag": "login-page"}),
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path)

    assert result["status"] == "passed"
    assert result["steps"][1]["action"] == "screenshot"
    assert result["steps"][1]["status"] == "passed"
    assert result["steps"][1]["artifact"]["tag"] == "login-page"
    assert result["steps"][1]["artifact"]["path"] == "screenshots/02-login-page.png"
    assert result["steps"][1]["artifact"]["scope"] == "window"
    assert result["artifacts"][0]["path"] == "screenshots/02-login-page.png"


def test_executor_enforces_scenario_timeout_during_wait_step(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-TIMEOUT-001",
        name="global timeout",
        timeout_s=0.01,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.05}),
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["error"]["type"] == "TimeoutError"
    assert "scenario timeout exceeded" in result["steps"][0]["error"]


def test_executor_records_screen_region_scope_when_window_capture_falls_back(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login window capture fallback",
        timeout_s=30,
        steps=[ScenarioStep(action="screenshot", params={"tag": "login-page"})],
    )

    driver = FakeDriver()
    driver.capture_scope = "screen-region"
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert result["artifacts"][0]["scope"] == "screen-region"


def test_executor_prefers_control_region_screenshot_when_target_control_is_provided(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login control capture",
        timeout_s=30,
        steps=[
            ScenarioStep(
                action="screenshot",
                params={"tag": "login-username", "control": "login.username.input", "padding": 4},
            ),
        ],
    )

    driver = FakeDriver()
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert driver.region_screenshots == [((6, 16, 114, 124), "01-login-username.png")]
    assert result["artifacts"][0]["scope"] == "control"
    assert result["artifacts"][0]["control"] == "login.username.input"


def test_executor_optional_click_control_skips_when_control_is_absent(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-UPGRADE-001",
        name="optional upgrade dismiss",
        timeout_s=30,
        steps=[
            ScenarioStep(
                action="click_control",
                params={
                    "name": "upgrade.remind_later.button",
                    "role": "button",
                    "optional": True,
                    "timeout_s": 0.01,
                },
            ),
        ],
    )

    driver = FakeDriver()
    driver.visible_controls.pop("upgrade.remind_later.button", None)
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert result["steps"][0]["clicked"] is False


def test_executor_runs_login_reachability_steps_and_assertions(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login reachability",
        timeout_s=45,
        steps=[
            ScenarioStep(action="launch_app", params={"exe": "build/bin/ClientApp.exe"}),
            ScenarioStep(
                action="wait_for_window",
                params={"title_pattern": "ClientApp", "timeout_s": 5},
            ),
            ScenarioStep(
                action="wait_for_control",
                params={"name": "login.username.input", "timeout_s": 5},
            ),
            ScenarioStep(
                action="fill_login_form",
                params={
                    "username_control": "login.username.input",
                    "username": "demo",
                    "password_control": "login.password.input",
                    "password": "demo",
                    "endpoint_control": "login.endpoint.input",
                    "endpoint": "127.0.0.1:8080",
                },
            ),
            ScenarioStep(action="screenshot", params={"tag": "login-page"}),
        ],
        assertions=[
            {"type": "control_visible", "name": "login.username.input"},
        ],
    )

    driver = FakeDriver()
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert driver.launched == [("build/bin/ClientApp.exe", [])]
    assert driver.values == {
        "username-control": "demo",
        "password-control": "demo",
        "endpoint-control": "127.0.0.1:8080",
    }
    assert driver.clicked == []
    assert result["steps"][0]["action"] == "launch_app"
    assert result["steps"][2]["control"] == "login.username.input"
    assert result["steps"][3]["filled_fields"] == ["username", "password", "endpoint"]
    assert result["assertions"][0]["status"] == "passed"
    assert result["artifacts"][0]["tag"] == "login-page"


def test_wait_for_page_dismisses_optional_upgrade_dialog_before_failing(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="upgrade dialog dismiss",
        timeout_s=45,
        steps=[
            ScenarioStep(
                action="wait_for_page",
                params={"indicator_control": "work.main.content", "timeout_s": 1.0},
            ),
        ],
    )

    driver = FakeDriver()
    driver.visible_controls.pop("work.main.content", None)

    original_click = driver.click

    def click_with_work_reveal(control: str) -> bool:
        result = original_click(control)
        if control == "upgrade-later-control":
            driver.visible_controls["work.main.content"] = "work-control"
        return result

    driver.click = click_with_work_reveal  # type: ignore[method-assign]
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert "upgrade-later-control" in driver.clicked


def test_executor_identifies_which_login_field_failed_during_fill_login_form(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="login fill failure",
        timeout_s=30,
        steps=[
            ScenarioStep(
                action="fill_login_form",
                params={
                    "username_control": "login.username.input",
                    "username": "demo",
                    "password_control": "login.password.input",
                    "password": "demo",
                },
            ),
        ],
    )

    result = run_scenario(scenario, _SetValueErrorDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["steps"][0]["status"] == "failed"
    assert "field 'username'" in result["steps"][0]["error"]
    assert "login.username.input" in result["steps"][0]["error"]


def test_executor_identifies_submit_click_failure_during_fill_login_form(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="login submit failure",
        timeout_s=30,
        steps=[
            ScenarioStep(
                action="fill_login_form",
                params={
                    "username_control": "login.username.input",
                    "username": "demo",
                    "submit_control": "login.submit.button",
                },
            ),
        ],
    )

    result = run_scenario(scenario, _ClickErrorDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["steps"][0]["status"] == "failed"
    assert "submit control 'login.submit.button'" in result["steps"][0]["error"]
    assert "COMError at Click" in result["steps"][0]["error"]


def test_executor_solves_captcha_and_reaches_work_page(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:

    solution = executor_module.CaptchaTargetSolution(
        visible_piece_x=8,
        target_x=132,
        visible_piece_score=1.0,
        target_score=0.92,
    )
    monkeypatch.setattr(
        executor_module,
        "locate_captcha_target_opencv",
        lambda background_path, piece_path: solution,
    )
    monkeypatch.setattr(executor_module, "solve_captcha_ai", lambda background_path, piece_path: None)

    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="work page reachability",
        timeout_s=90,
        steps=[
            ScenarioStep(
                action="fill_login_form",
                params={
                    "username_control": "login.username.input",
                    "username": "demo",
                    "password_control": "login.password.input",
                    "password": "demo",
                    "endpoint_control": "login.endpoint.input",
                    "endpoint": "127.0.0.1:8080",
                    "submit_control": "login.submit.button",
                },
            ),
            ScenarioStep(
                action="solve_captcha",
                params={
                    "background": "captcha.background.image",
                    "piece": "captcha.slider.piece",
                    "slider_track": "captcha.slider.track",
                    "slider_handle": "captcha.slider.handle",
                },
            ),
            ScenarioStep(
                action="wait_for_page",
                params={"indicator_control": "work.main.content", "timeout_s": 5},
            ),
        ],
    )

    driver = FakeDriver(disappear_captcha_after_drag=True)
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert driver.clicked == ["submit-control"]
    assert driver.drags == [("handle-control", 179, 0)]
    assert len(driver.region_screenshots) == 2
    assert result["steps"][1]["action"] == "solve_captcha"
    assert result["steps"][1]["x_offset"] == 179
    assert result["steps"][1]["raw_x_offset"] == 132
    assert result["steps"][1]["raw_visible_piece_x"] == 8
    assert result["steps"][2]["action"] == "wait_for_page"
    assert any(artifact["type"] == "captcha-debug" for artifact in result["artifacts"])


def test_executor_marks_solve_captcha_failed_when_captcha_still_visible_after_drag(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:

    solution = executor_module.CaptchaTargetSolution(
        visible_piece_x=8,
        target_x=132,
        visible_piece_score=1.0,
        target_score=0.92,
    )
    monkeypatch.setattr(
        executor_module,
        "locate_captcha_target_opencv",
        lambda background_path, piece_path: solution,
    )
    monkeypatch.setattr(executor_module, "solve_captcha_ai", lambda background_path, piece_path: None)

    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="captcha validation failure",
        timeout_s=90,
        steps=[
            ScenarioStep(
                action="solve_captcha",
                params={
                    "background": "captcha.background.image",
                    "piece": "captcha.slider.piece",
                    "slider_track": "captcha.slider.track",
                    "slider_handle": "captcha.slider.handle",
                    "max_attempts": 1,
                },
            ),
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["steps"][0]["action"] == "solve_captcha"
    assert result["steps"][0]["status"] == "failed"
    assert "still visible after drag" in result["steps"][0]["error"]


def test_executor_accepts_optional_captcha_when_success_control_appears_after_drag(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:

    solution = executor_module.CaptchaTargetSolution(
        visible_piece_x=8,
        target_x=132,
        visible_piece_score=1.0,
        target_score=0.92,
    )
    monkeypatch.setattr(
        executor_module,
        "locate_captcha_target_opencv",
        lambda background_path, piece_path: solution,
    )
    monkeypatch.setattr(executor_module, "solve_captcha_ai", lambda background_path, piece_path: None)
    monkeypatch.setattr(executor_module, "_scale_captcha_offset", lambda **kwargs: 205)

    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="captcha optional success control fallback",
        timeout_s=90,
        steps=[
            ScenarioStep(
                action="solve_captcha",
                params={
                    "background": "captcha.background.image",
                    "piece": "captcha.slider.piece",
                    "slider_track": "captcha.slider.track",
                    "slider_handle": "captcha.slider.handle",
                    "optional": True,
                    "success_control": "work.main.content",
                    "max_attempts": 1,
                },
            ),
        ],
    )

    driver = FakeDriver(reveal_work_after_drag=True)
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert result["steps"][0]["status"] == "passed"
    assert result["steps"][0]["solver"] == "page-ready-after-drag"


def test_executor_prefers_second_offset_factor_on_followup_attempt(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:

    solution = executor_module.CaptchaTargetSolution(
        visible_piece_x=8,
        target_x=132,
        visible_piece_score=1.0,
        target_score=0.92,
    )
    monkeypatch.setattr(
        executor_module,
        "locate_captcha_target_opencv",
        lambda background_path, piece_path: solution,
    )
    monkeypatch.setattr(executor_module, "solve_captcha_ai", lambda background_path, piece_path: None)

    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="captcha offset retry",
        timeout_s=90,
        steps=[
            ScenarioStep(
                action="solve_captcha",
                params={
                    "background": "captcha.background.image",
                    "piece": "captcha.slider.piece",
                    "slider_track": "captcha.slider.track",
                    "slider_handle": "captcha.slider.handle",
                    "max_attempts": 3,
                },
            ),
        ],
    )

    driver = FakeDriver(disappear_captcha_on_offsets={150})
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert driver.drags == [
        ("handle-control", 179, 0),
        ("handle-control", 150, 0),
    ]
    assert result["steps"][0]["attempts"] == 2
    assert result["steps"][0]["x_offset"] == 150


def test_executor_prefers_slightly_larger_first_attempt_for_long_captcha_travel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:

    solution = executor_module.CaptchaTargetSolution(
        visible_piece_x=10,
        target_x=206,
        visible_piece_score=1.0,
        target_score=0.96,
    )
    monkeypatch.setattr(
        executor_module,
        "locate_captcha_target_opencv",
        lambda background_path, piece_path: solution,
    )
    monkeypatch.setattr(executor_module, "solve_captcha_ai", lambda background_path, piece_path: None)
    monkeypatch.setattr(executor_module, "_scale_captcha_offset", lambda **kwargs: 205)

    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="captcha long travel prefers slightly larger offset",
        timeout_s=90,
        steps=[
            ScenarioStep(
                action="solve_captcha",
                params={
                    "background": "captcha.background.image",
                    "piece": "captcha.slider.piece",
                    "slider_track": "captcha.slider.track",
                    "slider_handle": "captcha.slider.handle",
                    "max_attempts": 3,
                },
            ),
        ],
    )

    driver = FakeDriver(disappear_captcha_on_offsets={213})
    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "passed"
    assert driver.drags[0] == ("handle-control", 213, 0)
    assert result["steps"][0]["attempts"] == 1
    assert result["steps"][0]["x_offset"] == 213


def test_executor_keeps_captcha_debug_artifacts_on_solver_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:

    monkeypatch.setattr(executor_module, "locate_captcha_target_opencv", lambda background_path, piece_path: None)
    monkeypatch.setattr(executor_module, "solve_captcha_ai", lambda background_path, piece_path: None)

    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="captcha failure",
        timeout_s=90,
        steps=[
            ScenarioStep(
                action="solve_captcha",
                params={
                    "background": "captcha.background.image",
                    "piece": "captcha.slider.piece",
                    "slider_track": "captcha.slider.track",
                    "slider_handle": "captcha.slider.handle",
                    "max_attempts": 2,
                },
            ),
        ],
    )

    run_dir = tmp_path / "run-001"
    result = run_scenario(scenario, FakeDriver(), run_dir)

    assert result["status"] == "failed"
    assert result["steps"][0]["action"] == "solve_captcha"
    assert result["steps"][0]["status"] == "failed"
    assert "captcha could not be solved" in result["steps"][0]["error"]
    assert (run_dir / "captcha-debug" / "attempt-01-background.png").is_file()
    assert (run_dir / "captcha-debug" / "attempt-01-piece.png").is_file()
    assert (run_dir / "captcha-debug" / "attempt-02-background.png").is_file()
    assert (run_dir / "captcha-debug" / "attempt-02-piece.png").is_file()


def test_executor_records_failed_step_when_screenshot_artifact_escapes_run_dir(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login",
        timeout_s=30,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.0}),
            ScenarioStep(action="screenshot", params={"tag": "login-page"}),
        ],
    )

    result = run_scenario(scenario, FakeDriver(return_outside_path=True), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["steps"][0]["status"] == "passed"
    assert result["steps"][1]["index"] == 2
    assert result["steps"][1]["action"] == "screenshot"
    assert result["steps"][1]["status"] == "failed"
    assert "artifact path escapes run_dir" in result["steps"][1]["error"]
    assert result["error"]["type"] == "ValueError"


def test_executor_fails_when_required_control_is_missing(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login reachability",
        timeout_s=30,
        steps=[
            ScenarioStep(
                action="wait_for_control",
                params={"name": "login.unknown.input", "timeout_s": 0.1},
            ),
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["steps"][0]["action"] == "wait_for_control"
    assert result["steps"][0]["status"] == "failed"
    assert "login.unknown.input" in result["steps"][0]["error"]


def test_executor_assertion_failure_does_not_rewrite_previous_successful_step(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login assertion failure",
        timeout_s=30,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.0}),
        ],
        assertions=[
            {"type": "control_visible", "name": "login.unknown.input"},
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert len(result["steps"]) == 1
    assert result["steps"][0]["action"] == "wait"
    assert result["steps"][0]["status"] == "passed"
    assert result["error"]["type"] == "AssertionError"
    assert result["assertions"][0]["name"] == "login.unknown.input"
    assert result["assertions"][0]["status"] == "failed"


def test_executor_wait_for_page_fails_when_indicator_exists_but_is_not_visible(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="wait for page visibility failure",
        timeout_s=30,
        steps=[
            ScenarioStep(
                action="wait_for_page",
                params={"indicator_control": "work.main.content", "timeout_s": 0.1},
            ),
        ],
    )

    driver = FakeDriver()
    driver.visible_controls.pop("work.main.content")

    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["steps"][0]["action"] == "wait_for_page"
    assert result["steps"][0]["status"] == "failed"
    assert "work.main.content" in result["steps"][0]["error"]
    assert result["artifacts"][0]["type"] == "failure-screenshot"
    assert result["artifacts"][0]["scope"] == "window"


def test_executor_control_visible_assertion_fails_when_control_exists_but_is_not_visible(
    tmp_path: Path,
) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-001",
        name="visible assertion failure",
        timeout_s=30,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.0}),
        ],
        assertions=[
            {"type": "control_visible", "name": "work.main.content", "timeout_s": 0.1},
        ],
    )

    driver = FakeDriver()
    driver.visible_controls.pop("work.main.content")

    result = run_scenario(scenario, driver, tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["error"]["type"] == "AssertionError"
    assert result["assertions"][0]["name"] == "work.main.content"
    assert result["assertions"][0]["status"] == "failed"


def test_executor_control_width_at_least_assertion_records_actual_width(tmp_path: Path) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-VIDEO-BROWSE-RIGHT-RAIL-EXPAND",
        name="right rail minimum width",
        timeout_s=30,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.0}),
        ],
        assertions=[
            {"type": "control_width_at_least", "name": "switch.panel.right", "min_width": 300},
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["status"] == "passed"
    assert result["assertions"][0]["status"] == "passed"
    assert result["assertions"][0]["actual_width"] == 328


def test_executor_control_width_at_least_assertion_fails_when_too_narrow(
    tmp_path: Path,
) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-WORK-VIDEO-BROWSE-RIGHT-RAIL-EXPAND",
        name="right rail minimum width failure",
        timeout_s=30,
        steps=[
            ScenarioStep(action="wait", params={"seconds": 0.0}),
        ],
        assertions=[
            {"type": "control_width_at_least", "name": "switch.panel.right", "min_width": 360},
        ],
    )

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["status"] == "failed"
    assert result["error"]["type"] == "AssertionError"
    assert result["assertions"][0]["actual_width"] == 328


@pytest.mark.parametrize(
    ("raw_name", "expected"),
    [
        ("Windows", "windows"),
        ("Linux", "linux"),
        ("Darwin", "macos"),
    ],
)
def test_executor_normalizes_platform_value(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, raw_name: str, expected: str) -> None:
    scenario = ScenarioDefinition(
        scenario_id="RVA-LOGIN-001",
        name="login",
        timeout_s=30,
        steps=[],
    )

    monkeypatch.setattr(executor_module.platform, "system", lambda: raw_name)

    result = run_scenario(scenario, FakeDriver(), tmp_path / "run-001")

    assert result["platform"] == expected


