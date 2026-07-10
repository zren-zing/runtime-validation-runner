from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest
import yaml


SKILL_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = SKILL_ROOT.parent
for module_name in list(sys.modules):
    if module_name == "scripts" or module_name.startswith("scripts."):
        del sys.modules[module_name]
for skill_name in ("client-automation-testing", "client-automation-mapper", "runtime-validation-runner-v2"):
    skill_path = str(REPO_ROOT / skill_name)
    sys.path[:] = [path for path in sys.path if path != skill_path]
sys.path.insert(0, str(SKILL_ROOT))
from scripts.client_automation_contracts import load_flow_set_yaml, load_locator_set_yaml
import scripts.client_automation_mapper as mapper_module

main = mapper_module.main


def test_validate_passes_for_all_scenarios(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "validate"
    assert payload["status"] == "passed"
    assert payload["scenario_count"] == 1
    assert payload["errors"] == []


def test_validate_ci_fails_for_unreviewed_locator(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, uia_review_state="generated")

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "primary lane 'uia'" in payload["errors"][0]["message"]


def test_validate_ci_fails_for_unreviewed_vision_fallback(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        vision_review_state="generated",
        action="assert",
        fallback_via="vision",
        vision_selectors="text: Submit",
    )

    exit_code = main(["validate", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "vision fallback" in payload["errors"][0]["message"].lower()


def test_validate_fails_when_pointer_fallback_lacks_reviewed_vision_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        action="click",
        fallback_via="pointer",
        vision_review_state="generated",
        pointer_review_state="reviewed",
    )

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "pointer fallback" in payload["errors"][0]["message"].lower()
    assert "vision lane" in payload["errors"][0]["message"].lower()


def test_validate_fails_when_pointer_fallback_lacks_reviewed_pointer_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        action="click",
        fallback_via="pointer",
        pointer_review_state="generated",
    )

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "pointer fallback" in payload["errors"][0]["message"].lower()
    assert "pointer lane" in payload["errors"][0]["message"].lower()


def test_validate_passes_when_pointer_fallback_has_reviewed_vision_and_pointer_lanes(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        action="click",
        fallback_via="pointer",
        pointer_review_state="reviewed",
    )

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["errors"] == []


def test_assess_uia_coverage_passes_for_covered_entries(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True, "candidate_count": 1}})

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "assess-uia-coverage"
    assert payload["status"] == "passed"
    assert [entry["status"] for entry in payload["entries"]] == ["covered"]


def test_infer_business_combines_uia_and_vision_evidence_for_review(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {
            "businessDomains": [
                {"businessDomain": "domain-a", "tokens": ["area-a", "primary-area"]},
                {"businessDomain": "domain-b", "tokens": ["area-b"]},
            ],
            "uiaCandidates": [
                {
                    "target": "domain-a-nav",
                    "automationId": "switch.panel.nav.area-a",
                    "name": "Switch panel nav area-a",
                    "controlType": "ButtonControl",
                },
                {
                    "target": "domain-a-list",
                    "automationId": "primary-area.list",
                    "name": "",
                    "controlType": "GroupControl",
                },
            ],
            "visionCandidates": [
                {"region": "right.panel", "text": "Area A", "confidence": 0.91},
                {"region": "toolbar", "text": "Area B", "confidence": 0.65},
            ],
        },
    )

    exit_code = main(["infer-business", "--automation-root", str(root), "--fixture", str(fixture)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "infer-business"
    assert payload["status"] == "review-required"
    assert payload["primary"]["businessDomain"] == "domain-a"
    assert payload["primary"]["confidence"] >= 0.8
    assert payload["primary"]["reviewState"] == "generated"
    assert "domain-a-nav" in payload["primary"]["targets"]
    assert any("UIA" in item for item in payload["primary"]["evidence"])
    assert any("vision" in item for item in payload["primary"]["evidence"])
    assert payload["reviewQuestions"] == [
        {
            "question": "Confirm captured state belongs to business domain 'domain-a'.",
            "defaultAnswer": "confirm",
            "options": ["confirm", "choose-alternative", "reject"],
        }
    ]


def test_infer_business_asks_disambiguation_when_domains_conflict(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {
            "businessDomains": [
                {"businessDomain": "domain-a", "tokens": ["area-a"]},
                {"businessDomain": "domain-b", "tokens": ["area-b"]},
            ],
            "uiaCandidates": [
                {
                    "target": "domain-a-nav",
                    "automationId": "switch.panel.nav.area-a",
                    "name": "Switch panel nav area-a",
                    "controlType": "ButtonControl",
                },
                {
                    "target": "domain-b-nav",
                    "automationId": "switch.panel.nav.area-b",
                    "name": "Switch panel nav area-b",
                    "controlType": "ButtonControl",
                },
            ],
            "visionCandidates": [
                {"region": "right.panel", "text": "Area A Area B", "confidence": 0.9},
            ],
        },
    )

    exit_code = main(["infer-business", "--automation-root", str(root), "--fixture", str(fixture)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "needs-disambiguation"
    assert [candidate["businessDomain"] for candidate in payload["candidates"][:2]] == ["domain-a", "domain-b"]
    assert payload["reviewQuestions"][0]["question"] == (
        "Captured state has competing business-domain signals; choose the intended domain."
    )
    assert payload["reviewQuestions"][0]["options"] == ["domain-a", "domain-b", "reject"]


def test_infer_business_requires_configured_domain_rules(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {
            "uiaCandidates": [
                {
                    "target": "domain-a-nav",
                    "automationId": "switch.panel.nav.area-a",
                    "name": "Switch panel nav area-a",
                    "controlType": "ButtonControl",
                }
            ],
            "visionCandidates": [{"region": "right.panel", "text": "Area A", "confidence": 0.91}],
        },
    )

    exit_code = main(["infer-business", "--automation-root", str(root), "--fixture", str(fixture)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "needs-disambiguation"
    assert payload["candidates"] == []
    assert payload["reviewQuestions"][0]["question"] == "No business-domain rules matched; provide mapper-reviewed domain rules."


def test_assess_uia_coverage_blocks_physical_input_actions(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, action="right_click")
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True, "candidate_count": 1, "supports_action": True}})

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert payload["command"] == "assess-uia-coverage"
    assert payload["status"] == "failed"
    assert payload["entries"][0]["status"] == "physical-input-required"


def test_assess_uia_coverage_accepts_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True}})
    binding = tmp_path / "binding.json"
    binding.write_text(json.dumps({"bindingId": "binding-1"}), encoding="utf-8")

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(fixture),
            "--window-binding",
            str(binding),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["entries"][0]["status"] == "covered"


def test_assess_uia_coverage_ci_requires_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True}})

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(fixture),
            "--ci",
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert "requires window binding" in payload["errors"][0]["message"]


def test_assess_uia_coverage_rejects_missing_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True}})

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(fixture),
            "--window-binding",
            str(tmp_path / "missing-binding.json"),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert "window binding file is missing" in payload["errors"][0]["message"]


def test_assess_uia_coverage_rejects_invalid_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True}})
    binding = tmp_path / "binding.json"
    binding.write_text(json.dumps({"windowHandle": "0xabc"}), encoding="utf-8")

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(fixture),
            "--window-binding",
            str(binding),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert "requires bindingId" in payload["errors"][0]["message"]


def test_assess_uia_coverage_rejects_invalid_utf8_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True}})
    binding = tmp_path / "binding.json"
    binding.write_bytes(b"\xff\xfe\xfa")

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(fixture),
            "--window-binding",
            str(binding),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "invalid window binding" in payload["errors"][0]["message"]


def test_assess_uia_coverage_passes_for_weak_coverage(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True, "weak": True}})

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["entries"][0]["status"] == "weak-coverage"


def test_assess_uia_coverage_passes_for_covered_by_vision_fallback(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, action="assert", fallback_via="vision")
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True, "assertion_observable": False}})

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["entries"][0]["status"] == "covered-by-vision-fallback"


def test_assess_uia_coverage_unresolved_gap_exits_one(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": False}})

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["blocking_gap_count"] == 1
    assert payload["entries"][0]["status"] == "uia-not-exposed"


def test_assess_uia_coverage_missing_fixture_exits_two(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(tmp_path / "missing.json"),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "fixture file is missing" in payload["errors"][0]["message"]


def test_assess_uia_coverage_invalid_utf8_fixture_exits_two(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = tmp_path / "fixture.json"
    fixture.write_bytes(b"\xff\xfe\xfa")

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "invalid fixture" in payload["errors"][0]["message"]


def test_assess_uia_coverage_fixture_error_output_write_failure_emits_json(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    output_parent = tmp_path / "output-parent"
    output_parent.write_text("not a directory", encoding="utf-8")

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(tmp_path / "missing.json"),
            "--output",
            str(output_parent / "coverage.json"),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "failed to write output" in payload["errors"][0]["message"]


def test_assess_uia_coverage_invalid_fixture_exits_two(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = tmp_path / "fixture.json"
    fixture.write_text("[]", encoding="utf-8")

    exit_code = main(["assess-uia-coverage", "--automation-root", str(root), "--all", "--fixture", str(fixture)])

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "fixture root must be a JSON object" in payload["errors"][0]["message"]


def test_assess_uia_coverage_output_writes_file(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"submit-button": {"exposed": True}})
    output = tmp_path / "reports" / "coverage.json"

    exit_code = main(
        [
            "assess-uia-coverage",
            "--automation-root",
            str(root),
            "--all",
            "--fixture",
            str(fixture),
            "--output",
            str(output),
        ]
    )

    assert exit_code == 0
    assert capsys.readouterr().out == ""
    payload = json.loads(output.read_text(encoding="utf-8"))
    assert payload["status"] == "passed"
    assert payload["entries"][0]["status"] == "covered"


def test_validate_vision_passes_for_reviewed_text_selector(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["validate-vision", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["checked"] == 1
    assert payload["errors"] == []


def test_validate_vision_without_all_passes_for_valid_locators(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["validate-vision", "--automation-root", str(root)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["checked"] == 1
    assert payload["errors"] == []


def test_validate_vision_accepts_valid_discovery(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    discovery = tmp_path / "discovery.json"
    discovery.write_text(json.dumps({"targets": {}}), encoding="utf-8")

    exit_code = main(["validate-vision", "--automation-root", str(root), "--discovery", str(discovery)])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["checked"] == 1


def test_validate_vision_rejects_missing_discovery(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "validate-vision",
            "--automation-root",
            str(root),
            "--discovery",
            str(tmp_path / "missing-discovery.json"),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "discovery file is missing" in payload["errors"][0]["message"]


def test_validate_vision_rejects_invalid_discovery(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    discovery = tmp_path / "discovery.json"
    discovery.write_text("[]", encoding="utf-8")

    exit_code = main(["validate-vision", "--automation-root", str(root), "--discovery", str(discovery)])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "discovery root must be a JSON object" in payload["errors"][0]["message"]


def test_validate_vision_rejects_invalid_utf8_discovery(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    discovery = tmp_path / "discovery.json"
    discovery.write_bytes(b"\xff\xfe\xfa")

    exit_code = main(["validate-vision", "--automation-root", str(root), "--discovery", str(discovery)])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "invalid discovery" in payload["errors"][0]["message"]


def test_validate_vision_ci_fails_for_unreviewed_and_missing_selector(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, vision_review_state="generated", vision_selectors="")

    exit_code = main(["validate-vision", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    messages = "\n".join(error["message"] for error in payload["errors"])
    assert "missing a selector" in messages
    assert "not reviewed" in messages


def test_validate_vision_ci_fails_for_unreviewed_scenario_fallback(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        action="assert",
        fallback_via="vision",
        scenario_target="status-label",
        include_uia_only_target=True,
    )

    exit_code = main(["validate-vision", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["checked"] == 1
    assert payload["errors"] == [
        {
            "path": "scenarios/login.yaml",
            "message": "Step 'press' vision fallback for target 'status-label' is not reviewed",
        }
    ]


def test_validate_vision_ci_reports_pointer_fallback_missing_vision_readiness(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        action="click",
        fallback_via="pointer",
        scenario_target="status-label",
        include_uia_only_target=True,
    )

    exit_code = main(["validate-vision", "--automation-root", str(root), "--all", "--ci"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["checked"] == 1
    assert {
        "path": "scenarios/login.yaml",
        "message": "Step 'press' pointer fallback for target 'status-label' requires reviewed vision lane",
    } in payload["errors"]


def test_discover_uia_requires_one_target_selector(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"candidates": []})

    exit_code = main(["discover-uia", "--automation-root", str(root), "--fixture", str(fixture)])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["command"] == "discover-uia"
    assert payload["status"] == "failed"
    assert "exactly one target selector" in payload["errors"][0]["message"]


def test_discover_uia_rejects_multiple_target_selectors(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"candidates": []})

    exit_code = main(
        [
            "discover-uia",
            "--automation-root",
            str(root),
            "--exe",
            "client.exe",
            "--process-name",
            "client",
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "exactly one target selector" in payload["errors"][0]["message"]


def test_discover_uia_fixture_success(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {"candidates": [{"automationId": "submit", "controlType": "Button"}]},
    )

    exit_code = main(
        [
            "discover-uia",
            "--automation-root",
            str(root),
            "--process-name",
            "client",
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "discover-uia"
    assert payload["status"] == "passed"
    assert payload["driver"] == "uia"
    assert payload["selector"] == {"type": "process-name", "value": "client"}
    assert payload["candidate_count"] == 1
    assert payload["candidates"] == [{"automationId": "submit", "controlType": "Button"}]
    assert payload["errors"] == []


def test_discover_uia_live_success_writes_generated_locators(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    candidates = [
        {
            "target": "submit-button",
            "selectors": {
                "automationId": "submit",
                "controlType": "ButtonControl",
            },
        }
    ]
    monkeypatch.setattr(mapper_module, "_discover_live_uia_candidates", lambda **kwargs: candidates)

    exit_code = main(
        [
            "discover-uia",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--write-locators",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "discover-uia"
    assert payload["status"] == "passed"
    assert payload["candidate_count"] == 1
    locators = load_locator_set_yaml((root / "locators.yaml").read_text(encoding="utf-8"))
    assert locators.locators["submit-button"].uia is not None
    assert locators.locators["submit-button"].uia.selectors["automationId"] == "submit"


def test_discover_uia_exe_selector_uses_existing_window_without_starting_process(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    exe = tmp_path / "ClientApp.exe"
    exe.write_text("", encoding="utf-8")
    window = _FakeControl(
        automation_id="main-window",
        name="Client",
        control_type="WindowControl",
        process_name="ClientApp.exe",
    )
    fake_auto = _FakeAutomation([window])

    monkeypatch.setitem(sys.modules, "uiautomation", fake_auto)

    def fail_popen(*_args, **_kwargs):
        raise AssertionError("discover-uia --exe must not start the target process")

    monkeypatch.setattr(subprocess, "Popen", fail_popen)

    candidates = mapper_module._discover_live_uia_candidates(
        selector={"type": "exe", "value": str(exe)},
        window_title=None,
        timeout_s=0.1,
    )

    assert candidates[0]["target"] == "main-window-client"


def test_uia_candidate_target_disambiguates_same_automation_id_with_name() -> None:
    primary_item = _FakeControl(
        automation_id="QGuiApplication.Main.QQuickPopupItem.ThemeMenuItem",
        name="Primary item",
        control_type="MenuItemControl",
    )
    secondary_item = _FakeControl(
        automation_id="QGuiApplication.Main.QQuickPopupItem.ThemeMenuItem",
        name="Secondary item",
        control_type="MenuItemControl",
    )

    first = mapper_module._uia_candidate(primary_item, parent_path="menu", depth=2, captured_at="now")
    second = mapper_module._uia_candidate(secondary_item, parent_path="menu", depth=2, captured_at="now")

    assert first["target"] != second["target"]
    assert first["target"].endswith("primary-item")
    assert second["target"].endswith("secondary-item")


def test_discover_uia_rejects_missing_fixture(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "discover-uia",
            "--automation-root",
            str(root),
            "--exe",
            "client.exe",
            "--fixture",
            str(tmp_path / "missing.json"),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "fixture file is missing" in payload["errors"][0]["message"]


def test_discover_uia_rejects_invalid_fixture(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = tmp_path / "fixture.json"
    fixture.write_text("[]", encoding="utf-8")

    exit_code = main(
        [
            "discover-uia",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "fixture root must be a JSON object" in payload["errors"][0]["message"]


def test_capture_session_saves_new_pages_and_merges_locators(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(
        "\n".join(
            [
                json.dumps({"action": "save", "pageId": "login"}),
                json.dumps({"action": "skip"}),
                json.dumps({"action": "save", "pageId": "home"}),
            ]
        ),
        encoding="utf-8",
    )
    samples = [
        [
            _candidate("login-username-input", "login.username.input", "Login username input", "EditControl"),
            _candidate("login-submit-button", "login.submit.button", "Login submit button", "ButtonControl"),
        ],
        [
            _candidate("diagnostic-label", "diagnostic.label", "Diagnostic", "TextControl"),
        ],
        [
            _candidate("home-main-content", "home.main.content", "Home main content", "PaneControl"),
        ],
    ]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter(samples))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--decision-script",
            str(decisions),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert [page["pageId"] for page in payload["pages"]] == ["login", "home"]
    assert (root / "evidence" / "login.uia.json").is_file()
    assert (root / "evidence" / "home.uia.json").is_file()
    pages = yaml.safe_load((root / "pages.yaml").read_text(encoding="utf-8"))
    assert [page["pageId"] for page in pages["pages"]] == ["login", "home"]
    locators = load_locator_set_yaml((root / "locators.yaml").read_text(encoding="utf-8"))
    assert "login-username-input" in locators.locators
    assert "home-main-content" in locators.locators
    assert "diagnostic-label" not in locators.locators


def test_capture_session_deduplicates_seen_fingerprints(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(json.dumps({"action": "save", "pageId": "login"}) + "\n", encoding="utf-8")
    login_sample = [_candidate("login-submit-button", "login.submit.button", "Login submit button", "ButtonControl")]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([login_sample, login_sample]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--decision-script",
            str(decisions),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert len(payload["pages"]) == 1
    assert payload["pages"][0]["pageId"] == "login"


def test_capture_session_can_force_capture_unchanged_uia_state(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(
        "\n".join(
            [
                json.dumps({"action": "save", "pageId": "before-menu"}),
                json.dumps({"action": "save", "pageId": "right-click-menu"}),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample, sample]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--decision-script",
            str(decisions),
            "--capture-unchanged",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert [page["pageId"] for page in payload["pages"]] == ["before-menu", "right-click-menu"]
    assert payload["pages"][1]["duplicateFingerprint"] is True
    assert (root / "evidence" / "right-click-menu.uia.json").is_file()
    pages = yaml.safe_load((root / "pages.yaml").read_text(encoding="utf-8"))
    assert pages["pages"][1]["duplicateFingerprint"] is True


def test_capture_session_ready_confirm_auto_saves_without_user_merge_decision(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample, sample]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--capture-unchanged",
            "--ready-confirm",
            "--max-captures",
            "2",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert [page["pageId"] for page in payload["pages"]] == ["capture-001", "capture-002"]
    assert payload["pages"][1]["duplicateFingerprint"] is True
    assert payload["pages"][0]["source"] == "user-ready-confirmed"
    assert payload["pages"][1]["source"] == "user-ready-confirmed"
    assert (root / "evidence" / "capture-001.uia.json").is_file()
    assert (root / "evidence" / "capture-002.uia.json").is_file()


def test_capture_session_ready_confirm_reports_saved_capture_for_review(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    sample = [
        _candidate("login-username-input", "login.username.input", "Login username input", "EditControl"),
        _candidate("login-password-input", "login.password.input", "Login password input", "EditControl"),
        _candidate("login-submit-button", "login.submit.button", "Login submit button", "ButtonControl"),
        _candidate("captcha-slider-handle", "captcha.slider.handle", "Captcha slider handle", "GroupControl"),
    ]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample]))
    monkeypatch.setattr(mapper_module, "_iter_capture_session_visual_samples", lambda **kwargs: iter([b"login-screen"]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--ready-confirm",
            "--capture-visual",
            "--max-captures",
            "1",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    assert payload["status"] == "passed"
    assert "Saved capture capture-001" in captured.err
    assert "candidates: 4" in captured.err
    assert "Human review summary:" in captured.err
    assert "likely module/state: form-like state" in captured.err
    assert "review focus: inputs=2, buttons=1, security=2" in captured.err
    assert "captured entries: Login username input, Login password input, Login submit button, Captcha slider handle" in captured.err
    assert "UIA evidence: evidence/capture-001.uia.json" in captured.err
    assert "visual evidence: evidence/capture-001.visual.bin" in captured.err
    assert "login-username-input | login.username.input | Login username input | EditControl" in captured.err
    assert "login-password-input | login.password.input | Login password input | EditControl" in captured.err
    assert "login-submit-button | login.submit.button | Login submit button | ButtonControl" in captured.err
    assert "captcha-slider-handle | captcha.slider.handle | Captcha slider handle | GroupControl" in captured.err


def test_capture_session_records_runtime_uia_regions_for_review(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(json.dumps({"action": "save", "pageId": "device-dashboard"}) + "\n", encoding="utf-8")
    sample = [
        _candidate(
            "client-root",
            "",
            "Client Root",
            "WindowControl",
            path=["client-root"],
            bounds={"x": 0, "y": 0, "width": 1000, "height": 720},
            depth=0,
        ),
        _candidate(
            "device-tree",
            "device.tree",
            "Device navigation",
            "TreeControl",
            path=["client-root", "main-window", "device-tree"],
            bounds={"x": 0, "y": 80, "width": 240, "height": 620},
            depth=2,
        ),
        _candidate(
            "device-node",
            "device.node",
            "Device node",
            "TreeItemControl",
            path=["client-root", "main-window", "device-tree", "device-node"],
            bounds={"x": 8, "y": 120, "width": 212, "height": 30},
            depth=3,
        ),
        _candidate(
            "detail-panel",
            "detail.panel",
            "Device detail panel",
            "PaneControl",
            path=["client-root", "main-window", "detail-panel"],
            bounds={"x": 250, "y": 80, "width": 730, "height": 620},
            depth=2,
        ),
        _candidate(
            "status-tab",
            "status.tab",
            "Status tab",
            "TabControl",
            path=["client-root", "main-window", "detail-panel", "status-tab"],
            bounds={"x": 260, "y": 90, "width": 700, "height": 570},
            depth=3,
        ),
        _candidate(
            "status-grid",
            "status.grid",
            "Status grid",
            "DataGridControl",
            path=["client-root", "main-window", "detail-panel", "status-tab", "status-grid"],
            bounds={"x": 270, "y": 140, "width": 670, "height": 480},
            depth=4,
        ),
    ]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--decision-script",
            str(decisions),
            "--max-captures",
            "1",
        ]
    )

    captured = capsys.readouterr()
    payload = json.loads(captured.out)
    assert exit_code == 0
    regions = payload["pages"][0]["regions"]
    assert regions == [
        {
            "regionId": "device-tree",
            "label": "Device navigation",
            "role": "navigation",
            "path": ["client-root", "main-window", "device-tree"],
            "candidateCount": 2,
            "fingerprint": regions[0]["fingerprint"],
            "bounds": {"x": 0, "y": 80, "width": 240, "height": 620},
            "targets": ["device-tree", "device-node"],
            "children": [],
        },
        {
            "regionId": "detail-panel",
            "label": "Device detail panel",
            "role": "detail-panel",
            "path": ["client-root", "main-window", "detail-panel"],
            "candidateCount": 3,
            "fingerprint": regions[1]["fingerprint"],
            "bounds": {"x": 250, "y": 80, "width": 730, "height": 620},
            "targets": ["detail-panel", "status-tab", "status-grid"],
            "children": [
                {
                    "regionId": "status-tab",
                    "label": "Status tab",
                    "role": "tab",
                    "path": ["client-root", "main-window", "detail-panel", "status-tab"],
                    "candidateCount": 2,
                    "fingerprint": regions[1]["children"][0]["fingerprint"],
                    "bounds": {"x": 260, "y": 90, "width": 700, "height": 570},
                    "targets": ["status-tab", "status-grid"],
                    "children": [],
                }
            ],
        },
    ]
    pages = yaml.safe_load((root / "pages.yaml").read_text(encoding="utf-8"))
    assert pages["pages"][0]["regions"] == regions
    assert "Regions:" in captured.err
    assert "- navigation: Device navigation (2 candidates)" in captured.err
    assert "- detail-panel: Device detail panel (3 candidates)" in captured.err
    assert "  - tab: Status tab (2 candidates)" in captured.err


def test_capture_session_ready_confirm_happens_before_sampling(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    events: list[str] = []
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]

    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": events.append("confirm") or "")

    def fake_samples(**kwargs):
        events.append("uia")
        return iter([sample])

    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", fake_samples)

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--ready-confirm",
            "--max-captures",
            "1",
        ]
    )

    assert exit_code == 0
    _stdout_json(capsys)
    assert events == ["confirm", "uia"]


def test_capture_session_records_visual_change_when_uia_is_unchanged(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample, sample]))
    monkeypatch.setattr(mapper_module, "_iter_capture_session_visual_samples", lambda **kwargs: iter([b"closed", b"menu-open"]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--capture-unchanged",
            "--ready-confirm",
            "--capture-visual",
            "--max-captures",
            "2",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["pages"][0]["signals"] == {
        "userReady": True,
        "uiaChanged": True,
        "visualChanged": True,
    }
    assert payload["pages"][1]["signals"] == {
        "userReady": True,
        "uiaChanged": False,
        "visualChanged": True,
    }
    assert payload["pages"][1]["duplicateFingerprint"] is True
    assert payload["pages"][0]["visualEvidence"] == "evidence/capture-001.visual.bin"
    assert payload["pages"][1]["visualEvidence"] == "evidence/capture-002.visual.bin"
    assert payload["pages"][0]["visualHash"] != payload["pages"][1]["visualHash"]
    assert (root / "evidence" / "capture-001.visual.bin").read_bytes() == b"closed"
    assert (root / "evidence" / "capture-002.visual.bin").read_bytes() == b"menu-open"


def test_capture_session_records_unchanged_visual_signal(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    samples = [
        [_candidate("device-node", "device.node", "Device node", "TreeItemControl")],
        [_candidate("folder-node", "folder.node", "Folder node", "TreeItemControl")],
    ]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter(samples))
    monkeypatch.setattr(mapper_module, "_iter_capture_session_visual_samples", lambda **kwargs: iter([b"same", b"same"]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--ready-confirm",
            "--capture-visual",
            "--max-captures",
            "2",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["pages"][0]["signals"] == {
        "userReady": True,
        "uiaChanged": True,
        "visualChanged": True,
    }
    assert payload["pages"][1]["signals"] == {
        "userReady": True,
        "uiaChanged": True,
        "visualChanged": False,
    }
    assert payload["pages"][0]["visualHash"] == payload["pages"][1]["visualHash"]


def test_capture_session_reads_visual_fixture_directory(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    visual_dir = tmp_path / "visual"
    visual_dir.mkdir()
    (visual_dir / "001.bin").write_bytes(b"first-state")
    (visual_dir / "002.bin").write_bytes(b"second-state")
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample, sample]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--capture-unchanged",
            "--ready-confirm",
            "--capture-visual",
            "--visual-fixture-dir",
            str(visual_dir),
            "--max-captures",
            "2",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["pages"][0]["visualHash"] != payload["pages"][1]["visualHash"]
    assert (root / "evidence" / "capture-001.visual.bin").read_bytes() == b"first-state"
    assert (root / "evidence" / "capture-002.visual.bin").read_bytes() == b"second-state"


def test_capture_session_live_visual_uses_window_capture(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]
    captured_selectors: list[dict[str, object] | None] = []

    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample]))

    def fake_capture(**kwargs) -> bytes:
        captured_selectors.append(kwargs["selector"])
        return b"window-image"

    monkeypatch.setattr(mapper_module, "_capture_live_visual_sample", fake_capture)

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--ready-confirm",
            "--capture-visual",
            "--max-captures",
            "1",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert captured_selectors == [{"type": "process-name", "value": "ClientApp.exe"}]
    assert payload["pages"][0]["signals"]["visualChanged"] is True
    assert (root / "evidence" / "capture-001.visual.bin").read_bytes() == b"window-image"


def test_live_visual_capture_requires_target_window_selector() -> None:
    with pytest.raises(ValueError, match="target selector is required"):
        mapper_module._capture_live_visual_sample(
            selector=None,
            window_title=None,
            timeout_s=0.1,
        )


def test_capture_session_fails_when_visual_fixture_count_is_short(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    visual_dir = tmp_path / "visual"
    visual_dir.mkdir()
    (visual_dir / "001.bin").write_bytes(b"only-state")
    sample = [_candidate("device-node", "device.node", "Device node", "TreeItemControl")]
    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", lambda **kwargs: iter([sample, sample]))

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--process-name",
            "ClientApp.exe",
            "--capture-unchanged",
            "--ready-confirm",
            "--capture-visual",
            "--visual-fixture-dir",
            str(visual_dir),
            "--max-captures",
            "2",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "has 1 files but max captures requires 2" in payload["errors"][0]["message"]


def test_capture_session_accepts_pid_selector(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    decisions = tmp_path / "decisions.jsonl"
    decisions.write_text(json.dumps({"action": "save", "pageId": "login"}) + "\n", encoding="utf-8")
    login_sample = [_candidate("login-submit-button", "login.submit.button", "Login submit button", "ButtonControl")]
    captured_selector: dict[str, object] = {}

    def fake_samples(**kwargs):
        captured_selector.update(kwargs["selector"])
        return iter([login_sample])

    monkeypatch.setattr(mapper_module, "_iter_capture_session_samples", fake_samples)

    exit_code = main(
        [
            "capture-session",
            "--automation-root",
            str(root),
            "--pid",
            "1234",
            "--decision-script",
            str(decisions),
        ]
    )

    assert exit_code == 0
    assert captured_selector == {"type": "pid", "value": 1234}
    payload = _stdout_json(capsys)
    assert payload["pages"][0]["pageId"] == "login"


def test_capture_state_fixture_success_writes_candidates(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    candidates = [
        {"target": "submit-button", "automationId": "submit"},
        {"target": "cancel-button", "automationId": "cancel"},
    ]
    fixture = _fixture(tmp_path, {"candidates": candidates})
    output = tmp_path / "reports" / "capture-state.json"

    exit_code = main(
        [
            "capture-state",
            "--automation-root",
            str(root),
            "--fixture",
            str(fixture),
            "--reason",
            "dynamic menu changed",
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    assert payload == {
        "command": "capture-state",
        "status": "passed",
        "reason": "dynamic menu changed",
        "candidate_count": 2,
        "candidates": candidates,
        "errors": [],
    }


def test_capture_state_missing_fixture_arg_emits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    output = tmp_path / "capture-state.json"

    exit_code = main(
        [
            "capture-state",
            "--automation-root",
            str(root),
            "--reason",
            "dynamic menu changed",
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload == {
        "command": "capture-state",
        "status": "failed",
        "errors": [{"path": "fixture", "message": "capture-state requires --fixture for deterministic capture"}],
    }


def test_capture_state_invalid_fixture_emits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    fixture = tmp_path / "missing.json"
    output = tmp_path / "capture-state.json"

    exit_code = main(
        [
            "capture-state",
            "--automation-root",
            str(root),
            "--fixture",
            str(fixture),
            "--reason",
            "dynamic menu changed",
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["command"] == "capture-state"
    assert payload["status"] == "failed"
    assert payload["errors"] == [{"path": str(fixture), "message": "fixture file is missing"}]


@pytest.mark.parametrize(
    ("raw_fixture", "expected_message"),
    [
        ("{invalid", "invalid fixture"),
        ("[]", "fixture root must be a JSON object"),
    ],
)
def test_capture_state_invalid_fixture_content_emits_structured_error(
    raw_fixture: str,
    expected_message: str,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    fixture = tmp_path / "state.json"
    fixture.write_text(raw_fixture, encoding="utf-8")
    output = tmp_path / "capture-state.json"

    exit_code = main(
        [
            "capture-state",
            "--automation-root",
            str(root),
            "--fixture",
            str(fixture),
            "--reason",
            "dynamic menu changed",
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["command"] == "capture-state"
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == str(fixture)
    assert expected_message in payload["errors"][0]["message"]


def test_capture_state_output_write_failure_emits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"candidates": []})
    occupied = tmp_path / "occupied"
    occupied.write_text("not a directory", encoding="utf-8")
    output = occupied / "capture-state.json"

    exit_code = main(
        [
            "capture-state",
            "--automation-root",
            str(root),
            "--fixture",
            str(fixture),
            "--reason",
            "dynamic menu changed",
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert payload["command"] == "capture-state"
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == str(output)
    assert "failed to write file" in payload["errors"][0]["message"]


def test_apply_feedback_writes_reviewable_map_patch(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-001",
            "windowBindingId": "binding-001",
            "sourceHashes": _source_hashes(root),
            "events": [
                {
                    "eventId": "event-001",
                    "kind": "Mapping",
                    "scenarioStepId": "open-menu",
                    "action": "right_click",
                    "target": "device-node",
                    "status": "dynamic-state-missing",
                    "reason": "context menu item missing",
                    "requestedMapperAction": "capture-context-menu",
                }
            ],
        },
    )
    output = tmp_path / "reports" / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    assert payload == {
        "apiVersion": "client-automation-map-patch.v1",
        "feedbackRunId": "run-001",
        "scenarioId": "login",
        "windowBindingId": "binding-001",
        "changes": [
            {
                "changeId": "change-001",
                "type": "capture-required",
                "reviewState": "generated",
                "sourceEventId": "event-001",
                "scenarioStepId": "open-menu",
                "target": "device-node",
                "action": "right_click",
                "status": "dynamic-state-missing",
                "severity": None,
                "reason": "context menu item missing",
                "requestedMapperAction": "capture-context-menu",
                "candidateHints": [],
                "evidence": [],
            }
        ],
    }


def test_apply_feedback_preserves_execution_context_for_mapper_followup(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-001",
            "windowBindingId": "binding-001",
            "sourceHashes": _source_hashes(root),
            "events": [
                {
                    "eventId": "event-001",
                    "kind": "Mapping",
                    "scenarioStepId": "open-menu",
                    "action": "right_click",
                    "target": "device-node",
                    "status": "dynamic-state-missing",
                    "severity": "blocking",
                    "reason": "context menu item missing",
                    "requestedMapperAction": "capture-state",
                    "candidateHints": [{"target": "device-node-menu"}],
                    "evidence": [{"kind": "uia", "path": "evidence/menu.uia.json"}],
                }
            ],
        },
    )
    output = tmp_path / "reports" / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    assert payload["windowBindingId"] == "binding-001"
    assert payload["changes"][0]["scenarioStepId"] == "open-menu"
    assert payload["changes"][0]["status"] == "dynamic-state-missing"
    assert payload["changes"][0]["severity"] == "blocking"
    assert payload["changes"][0]["candidateHints"] == [{"target": "device-node-menu"}]
    assert payload["changes"][0]["evidence"] == [{"kind": "uia", "path": "evidence/menu.uia.json"}]


def test_apply_feedback_generates_pointer_fallback_and_uia_remediation_for_input_gap(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-001",
            "windowBindingId": "binding-001",
            "sourceHashes": _source_hashes(root),
            "events": [
                {
                    "eventId": "event-001",
                    "kind": "Mapping",
                    "scenarioStepId": "press",
                    "action": "click",
                    "target": "submit-button",
                    "status": "physical-input-required",
                    "severity": "blocking",
                    "reason": "uia-action-unsupported",
                    "requestedMapperAction": "apply-feedback",
                    "candidateHints": [
                        {
                            "driver": "vision",
                            "selectors": {"text": "Submit", "region": "footer.actions"},
                            "confidence": 0.93,
                        }
                    ],
                }
            ],
        },
    )
    output = tmp_path / "reports" / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    change = payload["changes"][0]
    assert change["type"] == "fallback-candidate"
    assert change["reviewState"] == "generated"
    assert change["vision"]["selectors"] == {"text": "Submit", "region": "footer.actions"}
    assert change["vision"]["reviewState"] == "generated"
    assert change["pointer"]["source"] == "vision"
    assert change["pointer"]["operation"] == "click"
    assert change["pointer"]["reviewState"] == "generated"
    assert change["pointer"]["preconditions"]["requireUniqueMatch"] is True
    assert change["pointer"]["preconditions"]["recaptureBeforeAction"] is True
    assert change["pointer"]["postconditions"]["failClosed"] is True
    assert change["uiaRemediation"]["target"] == "submit-button"
    assert change["uiaRemediation"]["action"] == "click"
    assert change["uiaRemediation"]["required"]["AutomationId"] == "submit-button"
    assert change["uiaRemediation"]["required"]["patterns"] == ["InvokePattern"]


def test_apply_feedback_missing_feedback_emits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    output = tmp_path / "map-patch.json"
    missing = tmp_path / "missing-feedback.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(missing),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload == {
        "command": "apply-feedback",
        "status": "failed",
        "errors": [{"path": str(missing), "message": "feedback file is missing"}],
    }


def test_apply_feedback_rejects_stale_source_hashes(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    hashes = _source_hashes(root)
    hashes["locators.yaml"] = "sha256:stale"
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-001",
            "windowBindingId": "binding-001",
            "sourceHashes": hashes,
            "events": [],
        },
    )
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["command"] == "apply-feedback"
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == "sourceHashes"
    assert "stale feedback" in payload["errors"][0]["message"]


def test_apply_feedback_rejects_incomplete_source_hashes(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    hashes = _source_hashes(root)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-001",
            "windowBindingId": "binding-001",
            "sourceHashes": {"locators.yaml": hashes["locators.yaml"]},
            "events": [],
        },
    )
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["errors"][0]["path"] == "sourceHashes"
    assert "incomplete feedback sourceHashes" in payload["errors"][0]["message"]


def test_apply_feedback_unsupported_api_version_emits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v0",
            "scenarioId": "login",
            "runId": "run-001",
            "events": [],
        },
    )
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["command"] == "apply-feedback"
    assert payload["status"] == "failed"
    assert payload["errors"] == [
        {"path": str(feedback), "message": "unsupported feedback apiVersion"}
    ]


def test_apply_feedback_rejects_structurally_invalid_feedback(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-002",
            "events": {},
        },
    )
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["errors"] == [{"path": str(feedback), "message": "feedback events must be a list"}]


@pytest.mark.parametrize(
    ("raw_feedback", "expected_message"),
    [
        ("{invalid", "invalid feedback"),
        ("[]", "feedback root must be a JSON object"),
        (
            json.dumps(
                {
                    "apiVersion": "client-automation-feedback.v1",
                    "scenarioId": "login",
                    "events": [],
                }
            ),
            "feedback requires runId",
        ),
        (
            json.dumps(
                {
                    "apiVersion": "client-automation-feedback.v1",
                    "runId": "run-002",
                    "events": [],
                }
            ),
            "feedback requires scenarioId",
        ),
    ],
)
def test_apply_feedback_rejects_invalid_feedback_shapes(
    raw_feedback: str,
    expected_message: str,
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    feedback = tmp_path / "map-feedback.json"
    feedback.write_text(raw_feedback, encoding="utf-8")
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert not output.exists()
    assert payload["command"] == "apply-feedback"
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == str(feedback)
    assert expected_message in payload["errors"][0]["message"]


def test_apply_feedback_consumes_testing_feedback_event_contract(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-002",
            "windowBindingId": "binding-001",
            "sourceHashes": _source_hashes(root),
            "events": [
                {
                    "eventId": "event-001",
                    "scenarioId": "login",
                    "scenarioStepId": "open-menu",
                    "action": "right_click",
                    "target": "device-node",
                    "status": "locator-missing",
                    "severity": "blocking",
                    "reason": "target locator was not found",
                    "requestedMapperAction": "repair-locator",
                    "candidateHints": [],
                    "evidence": [],
                }
            ],
        },
    )
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    assert payload["changes"] == [
        {
            "changeId": "change-001",
            "type": "capture-required",
            "reviewState": "generated",
            "sourceEventId": "event-001",
            "scenarioStepId": "open-menu",
            "target": "device-node",
            "action": "right_click",
            "status": "locator-missing",
            "severity": "blocking",
            "reason": "target locator was not found",
            "requestedMapperAction": "repair-locator",
            "candidateHints": [],
            "evidence": [],
        }
    ]


def test_apply_feedback_write_failure_emits_structured_error(
    tmp_path: Path,
    capsys,
) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-002",
            "sourceHashes": _source_hashes(root),
            "events": [],
        },
    )
    occupied = tmp_path / "occupied"
    occupied.write_text("not a directory", encoding="utf-8")
    output = occupied / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = _stdout_json(capsys)
    assert exit_code == 1
    assert payload["command"] == "apply-feedback"
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == str(output)
    assert "failed to write file" in payload["errors"][0]["message"]


def test_apply_feedback_skips_evidence_and_non_object_events(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    feedback = _feedback_file(
        tmp_path,
        {
            "apiVersion": "client-automation-feedback.v1",
            "scenarioId": "login",
            "runId": "run-002",
            "sourceHashes": _source_hashes(root),
            "events": [
                {
                    "eventId": "event-screenshot",
                    "kind": "Evidence",
                    "action": "screenshot",
                    "target": "screen",
                    "reason": "diagnostic evidence",
                    "requestedMapperAction": "none",
                },
                "not-an-object",
                {
                    "eventId": "event-mapping",
                    "type": "Mapping",
                    "action": "click",
                    "target": "submit-button",
                    "reason": "locator missing",
                    "requestedMapperAction": "capture-state",
                },
            ],
        },
    )
    output = tmp_path / "map-patch.json"

    exit_code = main(
        [
            "apply-feedback",
            "--automation-root",
            str(root),
            "--feedback",
            str(feedback),
            "--output",
            str(output),
        ]
    )

    payload = json.loads(output.read_text(encoding="utf-8"))
    assert exit_code == 0
    assert capsys.readouterr().out == ""
    assert payload["changes"] == [
        {
            "changeId": "change-001",
            "type": "capture-required",
            "reviewState": "generated",
            "sourceEventId": "event-mapping",
            "scenarioStepId": None,
            "target": "submit-button",
            "action": "click",
            "status": None,
            "severity": None,
            "reason": "locator missing",
            "requestedMapperAction": "capture-state",
            "candidateHints": [],
            "evidence": [],
        }
    ]


def test_discover_vision_requires_window_binding(tmp_path: Path) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"candidates": []})

    with pytest.raises(SystemExit) as exc:
        main(["discover-vision", "--automation-root", str(root), "--fixture", str(fixture)])

    assert exc.value.code == 2


def test_discover_vision_rejects_invalid_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"candidates": []})
    binding = tmp_path / "binding.json"
    binding.write_text(json.dumps({"windowHandle": "0xabc"}), encoding="utf-8")

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(binding),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "requires bindingId" in payload["errors"][0]["message"]


def test_discover_vision_rejects_missing_fixture(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(tmp_path / "missing.json"),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["command"] == "discover-vision"
    assert payload["status"] == "failed"
    assert "fixture file is missing" in payload["errors"][0]["message"]


def test_discover_vision_rejects_invalid_fixture(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = tmp_path / "fixture.json"
    fixture.write_text("[]", encoding="utf-8")

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "fixture root must be a JSON object" in payload["errors"][0]["message"]


def test_discover_vision_fixture_success(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(tmp_path, {"candidates": [{"region": "submit", "confidence": 0.9}], "artifacts": []})

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["command"] == "discover-vision"
    assert payload["status"] == "passed"
    assert payload["driver"] == "vision"
    assert payload["window_binding"] == {"bindingId": "binding-1"}
    assert payload["debug_retain_raw"] is False
    assert payload["candidate_count"] == 1
    assert payload["artifacts"] == []
    assert payload["errors"] == []


def test_discover_vision_rejects_artifact_from_different_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {
            "candidates": [],
            "artifacts": [
                {
                    "path": "evidence/screen.bin",
                    "kind": "target-window-screenshot",
                    "classification": "derived",
                    "windowBindingId": "other-binding",
                }
            ],
        },
    )

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == "artifacts[0]"
    assert "windowBindingId mismatch" in payload["errors"][0]["message"]


def test_discover_vision_rejects_artifact_without_window_binding(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {
            "candidates": [],
            "artifacts": [
                {
                    "path": "evidence/screen.bin",
                    "kind": "target-window-screenshot",
                    "classification": "derived",
                }
            ],
        },
    )

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == "artifacts[0]"
    assert "missing windowBindingId" in payload["errors"][0]["message"]


def test_discover_vision_rejects_restricted_artifact_without_debug_retention(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    artifact = tmp_path / "raw.png"
    artifact.write_text("raw", encoding="utf-8")
    fixture = _fixture(
        tmp_path,
        {
            "candidates": [],
            "artifacts": [
                {"path": str(artifact), "kind": "raw-screenshot", "classification": "restricted"},
            ],
        },
    )

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 2
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "privacy violation" in payload["errors"][0]["message"]
    assert artifact.exists()


def test_discover_vision_debug_retention_allows_restricted_artifact(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {
            "candidates": [],
            "artifacts": [
                {"kind": "raw-screenshot", "classification": "restricted", "windowBindingId": "binding-1"},
            ],
        },
    )

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
            "--debug-retain-raw",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["debug_retain_raw"] is True
    assert payload["artifacts"] == [
        {"kind": "raw-screenshot", "classification": "restricted", "windowBindingId": "binding-1"}
    ]


def test_discover_vision_allows_restricted_candidate_without_debug_retention(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    fixture = _fixture(
        tmp_path,
        {"candidates": [{"region": "submit", "classification": "restricted"}], "artifacts": []},
    )

    exit_code = main(
        [
            "discover-vision",
            "--automation-root",
            str(root),
            "--window-binding",
            str(_window_binding(tmp_path)),
            "--fixture",
            str(fixture),
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["status"] == "passed"
    assert payload["candidate_count"] == 1


def test_mark_reviewed_updates_uia_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, uia_review_state="generated")

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "uia",
            "--reviewer",
            "reviewer",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["updated"] == [{"path": "locators.yaml", "target": "submit-button", "lane": "uia"}]
    assert "reviewState: reviewed" in (root / "locators.yaml").read_text(encoding="utf-8")


def test_mark_reviewed_preserves_ci_approved_locator_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, uia_review_state="ci-approved", vision_review_state="ci-approved")

    uia_exit = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "uia",
        ]
    )
    _stdout_json(capsys)
    vision_exit = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "vision",
        ]
    )
    _stdout_json(capsys)

    assert uia_exit == 0
    assert vision_exit == 0
    text = (root / "locators.yaml").read_text(encoding="utf-8")
    assert text.count("reviewState: ci-approved") == 2
    assert "reviewState: reviewed" not in text


def test_mark_reviewed_updates_vision_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, vision_review_state="generated")

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "vision",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["lane"] == "vision"
    assert payload["status"] == "passed"
    load_locator_set_yaml((root / "locators.yaml").read_text(encoding="utf-8"))


def test_mark_reviewed_updates_pointer_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, pointer_review_state="generated")

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "pointer",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["updated"] == [{"path": "locators.yaml", "target": "submit-button", "lane": "pointer"}]
    locators = load_locator_set_yaml((root / "locators.yaml").read_text(encoding="utf-8"))
    pointer = locators.locators["submit-button"].pointer
    assert pointer is not None
    assert pointer.review_state.value == "reviewed"


def test_mark_reviewed_updates_flow(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "flows.yaml", _flows_with_review_yaml("generated"))

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "flow",
            "--flow",
            "submit-flow",
        ]
    )

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["updated"] == [{"path": "flows.yaml", "target": "submit-button", "lane": "flow", "flow": "submit-flow"}]
    assert "reviewState: reviewed" in (root / "flows.yaml").read_text(encoding="utf-8")
    load_flow_set_yaml((root / "flows.yaml").read_text(encoding="utf-8"))


def test_mark_reviewed_preserves_ci_approved_flow(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "flows.yaml", _flows_with_review_yaml("ci-approved"))

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "flow",
            "--flow",
            "submit-flow",
        ]
    )

    assert exit_code == 0
    _stdout_json(capsys)
    text = (root / "flows.yaml").read_text(encoding="utf-8")
    assert "reviewState: ci-approved" in text
    assert "reviewState: reviewed" not in text


def test_mark_reviewed_rejects_missing_target(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "missing-target",
            "--lane",
            "uia",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "target not found" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_missing_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, include_uia_only_target=True)

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "status-label",
            "--lane",
            "vision",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "lane not found" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_missing_flow_argument(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "flow",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "requires --flow" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_unknown_flow(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "flow",
            "--flow",
            "missing-flow",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert "flow not found" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_flow_without_target_step(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "flows.yaml", _flows_with_review_yaml("generated", target="other-target"))

    exit_code = main(
        [
            "mark-reviewed",
            "--automation-root",
            str(root),
            "--target",
            "submit-button",
            "--lane",
            "flow",
            "--flow",
            "submit-flow",
        ]
    )

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "target not found in flow" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_missing_target_argument(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["mark-reviewed", "--automation-root", str(root), "--lane", "uia"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["command"] == "mark-reviewed"
    assert payload["status"] == "failed"
    assert "requires --target" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_missing_lane_argument(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["mark-reviewed", "--automation-root", str(root), "--target", "submit-button"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["command"] == "mark-reviewed"
    assert payload["status"] == "failed"
    assert "requires --lane" in payload["errors"][0]["message"]


def test_mark_reviewed_rejects_invalid_lane_argument(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["mark-reviewed", "--automation-root", str(root), "--target", "submit-button", "--lane", "bridge"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["command"] == "mark-reviewed"
    assert payload["status"] == "failed"
    assert "invalid lane" in payload["errors"][0]["message"]


def test_doctor_reports_missing_target(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["doctor", "--automation-root", str(root), "--target", "missing-target"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert payload["findings"] == [{"code": "locator-missing", "target": "missing-target"}]
    assert payload["recommendations"] == ["add locator or change the flow"]


def test_doctor_reports_uia_gap(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    _write(root / "locators.yaml", _vision_only_locators_yaml("reviewed"))

    exit_code = main(["doctor", "--automation-root", str(root), "--target", "submit-button"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert {"code": "uia-not-exposed", "target": "submit-button"} in payload["findings"]
    assert "improve UIA exposure" in payload["recommendations"]


def test_doctor_reports_unreviewed_vision(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, vision_review_state="generated")

    exit_code = main(["doctor", "--automation-root", str(root), "--target", "submit-button"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert {"code": "vision-unreviewed", "target": "submit-button"} in payload["findings"]
    assert "review vision fallback" in payload["recommendations"]


def test_doctor_reports_pointer_readiness_gaps(tmp_path: Path, capsys) -> None:
    root = _automation_root(
        tmp_path,
        vision_review_state="generated",
        pointer_review_state="generated",
    )

    exit_code = main(["doctor", "--automation-root", str(root), "--target", "submit-button"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert {"code": "vision-unreviewed", "target": "submit-button"} in payload["findings"]
    assert {"code": "pointer-unreviewed", "target": "submit-button"} in payload["findings"]
    assert "review vision fallback" in payload["recommendations"]
    assert "review pointer fallback" in payload["recommendations"]


def test_doctor_reports_pointer_requires_vision_lane(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path, pointer_review_state="reviewed", include_vision_lane=False)

    exit_code = main(["doctor", "--automation-root", str(root), "--target", "submit-button"])

    assert exit_code == 0
    payload = _stdout_json(capsys)
    assert {"code": "pointer-missing-vision", "target": "submit-button"} in payload["findings"]
    assert "add reviewed vision lane for pointer fallback readiness" in payload["recommendations"]


def test_doctor_rejects_invalid_discovery(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    discovery = tmp_path / "discovery.json"
    discovery.write_text("[]", encoding="utf-8")

    exit_code = main(["doctor", "--automation-root", str(root), "--discovery", str(discovery)])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert "discovery root must be a JSON object" in payload["errors"][0]["message"]


def test_doctor_rejects_missing_discovery(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)

    exit_code = main(["doctor", "--automation-root", str(root), "--discovery", str(tmp_path / "missing.json")])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["command"] == "doctor"
    assert payload["status"] == "failed"
    assert "discovery file is missing" in payload["errors"][0]["message"]


def test_scrub_evidence_check_and_delete(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    evidence = root / "evidence"
    nested = evidence / "nested"
    nested.mkdir(parents=True)
    artifact = nested / "screen.png"
    artifact.write_text("raw", encoding="utf-8")

    check_exit = main(["scrub-evidence", "--automation-root", str(root), "--check"])
    check_payload = _stdout_json(capsys)
    delete_exit = main(["scrub-evidence", "--automation-root", str(root), "--delete"])
    delete_payload = _stdout_json(capsys)
    clean_exit = main(["scrub-evidence", "--automation-root", str(root), "--check"])
    clean_payload = _stdout_json(capsys)

    assert check_exit == 1
    assert check_payload["evidence"] == [str(artifact.resolve())]
    assert delete_exit == 1
    assert delete_payload["deleted"] == [str(artifact.resolve())]
    assert not artifact.exists()
    assert clean_exit == 0
    assert clean_payload["evidence"] == []


def test_scrub_evidence_delete_reports_unlink_failure(tmp_path: Path, capsys, monkeypatch) -> None:
    root = _automation_root(tmp_path)
    evidence = root / "evidence"
    evidence.mkdir()
    artifact = evidence / "screen.png"
    artifact.write_text("raw", encoding="utf-8")
    original_unlink = Path.unlink

    def fail_artifact_unlink(path: Path, *args: object, **kwargs: object) -> None:
        if path == artifact.resolve():
            raise OSError("locked")
        original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", fail_artifact_unlink)

    exit_code = main(["scrub-evidence", "--automation-root", str(root), "--delete"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["deleted"] == []
    assert "failed to delete evidence" in payload["errors"][0]["message"]
    assert artifact.exists()


def test_scrub_evidence_delete_does_not_delete_sibling_file(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    evidence = root / "evidence"
    evidence.mkdir()
    inside = evidence / "screen.png"
    sibling = root / "evidence-sibling.png"
    outside = tmp_path / "outside.png"
    inside.write_text("inside", encoding="utf-8")
    sibling.write_text("sibling", encoding="utf-8")
    outside.write_text("outside", encoding="utf-8")

    exit_code = main(["scrub-evidence", "--automation-root", str(root), "--delete"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["deleted"] == [str(inside.resolve())]
    assert not inside.exists()
    assert sibling.exists()
    assert outside.exists()


def test_scrub_evidence_rejects_symlink_evidence_root(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    real_evidence = tmp_path / "real-evidence"
    real_evidence.mkdir()
    external = real_evidence / "external.png"
    external.write_text("external", encoding="utf-8")
    evidence = root / "evidence"
    try:
        evidence.symlink_to(real_evidence, target_is_directory=True)
    except OSError as exc:
        raise pytest.skip.Exception(f"symlink creation not permitted: {exc}")

    check_exit = main(["scrub-evidence", "--automation-root", str(root), "--check"])
    check_payload = _stdout_json(capsys)
    delete_exit = main(["scrub-evidence", "--automation-root", str(root), "--delete"])
    delete_payload = _stdout_json(capsys)

    assert check_exit == 1
    assert check_payload["evidence"] == []
    assert "unsafe" in check_payload["errors"][0]["message"]
    assert delete_exit == 1
    assert delete_payload["deleted"] == []
    assert "unsafe" in delete_payload["errors"][0]["message"]
    assert external.exists()


def test_scrub_evidence_rejects_junction_evidence_root_without_delete(
    tmp_path: Path,
    capsys,
    monkeypatch,
) -> None:
    root = _automation_root(tmp_path)
    evidence = root / "evidence"
    evidence.mkdir()
    artifact = evidence / "screen.png"
    artifact.write_text("raw", encoding="utf-8")

    def fake_is_junction(path: Path) -> bool:
        return path == evidence

    monkeypatch.setattr(Path, "is_junction", fake_is_junction, raising=False)

    exit_code = main(["scrub-evidence", "--automation-root", str(root), "--delete"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["deleted"] == []
    assert "unsafe" in payload["errors"][0]["message"]
    assert artifact.exists()


def test_validate_reports_invalid_utf8_locator_as_structured_error(tmp_path: Path, capsys) -> None:
    root = _automation_root(tmp_path)
    (root / "locators.yaml").write_bytes(b"\xff\xfe\xfa")

    exit_code = main(["validate", "--automation-root", str(root), "--all"])

    assert exit_code == 1
    payload = _stdout_json(capsys)
    assert payload["status"] == "failed"
    assert payload["errors"][0]["path"] == "locators.yaml"
    assert "failed to read file" in payload["errors"][0]["message"]


def test_module_validate_smoke(tmp_path: Path) -> None:
    root = _automation_root(tmp_path)

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "scripts.client_automation_mapper",
            "validate",
            "--automation-root",
            str(root),
            "--all",
        ],
        cwd=SKILL_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 0
    payload = json.loads(result.stdout)
    assert payload["command"] == "validate"
    assert payload["status"] == "passed"


def test_direct_script_validate_missing_root_error_path(tmp_path: Path) -> None:
    script_path = SKILL_ROOT / "scripts" / "client_automation_mapper.py"

    result = subprocess.run(
        [
            sys.executable,
            str(script_path),
            "validate",
            "--automation-root",
            str(tmp_path / "missing"),
            "--all",
        ],
        cwd=SKILL_ROOT,
        capture_output=True,
        check=False,
        text=True,
    )

    assert result.returncode == 1
    payload = json.loads(result.stdout)
    assert payload["command"] == "validate"
    assert payload["status"] == "failed"
    assert "automation root is missing" in payload["errors"][0]["message"]


def _stdout_json(capsys) -> dict[str, object]:
    return json.loads(capsys.readouterr().out)


def _automation_root(
    tmp_path: Path,
    *,
    uia_review_state: str = "reviewed",
    vision_review_state: str = "reviewed",
    vision_selectors: str = "text: Submit",
    pointer_review_state: str | None = None,
    action: str = "click",
    fallback_via: str | None = None,
    scenario_target: str = "submit-button",
    include_uia_only_target: bool = False,
    include_vision_lane: bool = True,
) -> Path:
    root = tmp_path / "automation"
    (root / "scenarios").mkdir(parents=True)
    _write(
        root / "locators.yaml",
        _locators_yaml(
            uia_review_state=uia_review_state,
            vision_review_state=vision_review_state,
            vision_selectors=vision_selectors,
            pointer_review_state=pointer_review_state,
            include_uia_only_target=include_uia_only_target,
            include_vision_lane=include_vision_lane,
        ),
    )
    _write(root / "flows.yaml", _flows_yaml())
    _write(
        root / "scenarios" / "login.yaml",
        _scenario_yaml(action=action, fallback_via=fallback_via, target=scenario_target),
    )
    return root


def _fixture(tmp_path: Path, payload: dict[str, object]) -> Path:
    path = tmp_path / "fixture.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _feedback_file(tmp_path: Path, payload: dict[str, object]) -> Path:
    path = tmp_path / "map-feedback.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _source_hashes(root: Path) -> dict[str, str]:
    paths = ("locators.yaml", "flows.yaml", "scenarios/login.yaml")
    return {
        path: f"sha256:{hashlib.sha256((root / path).read_text(encoding='utf-8').encode('utf-8')).hexdigest()}"
        for path in paths
    }


def _candidate(
    target: str,
    automation_id: str,
    name: str,
    control_type: str,
    *,
    path: list[str] | None = None,
    bounds: dict[str, int] | None = None,
    depth: int | None = None,
) -> dict[str, object]:
    candidate: dict[str, object] = {
        "target": target,
        "automationId": automation_id,
        "name": name,
        "controlType": control_type,
        "selectors": {
            "automationId": automation_id,
            "name": name,
            "controlType": control_type,
        },
    }
    if path is not None:
        candidate["path"] = path
    if bounds is not None:
        candidate["bounds"] = bounds
    if depth is not None:
        candidate["depth"] = depth
    return candidate


class _FakeRect:
    left = 0
    top = 0
    right = 100
    bottom = 30


class _FakeControl:
    def __init__(
        self,
        *,
        automation_id: str,
        name: str,
        control_type: str,
        process_name: str = "",
        children: list["_FakeControl"] | None = None,
    ) -> None:
        self.AutomationId = automation_id
        self.Name = name
        self.ControlTypeName = control_type
        self.ProcessName = process_name
        self.BoundingRectangle = _FakeRect()
        self.IsEnabled = True
        self.IsOffscreen = False
        self.ProcessId = 1
        self.NativeWindowHandle = 0
        self._children = children or []

    def GetChildren(self) -> list["_FakeControl"]:
        return self._children


class _FakeAutomation:
    def __init__(self, windows: list[_FakeControl]) -> None:
        self._root = _FakeControl(
            automation_id="desktop-root",
            name="Desktop",
            control_type="WindowControl",
            children=windows,
        )

    def GetRootControl(self) -> _FakeControl:
        return self._root


def _window_binding(tmp_path: Path) -> Path:
    path = tmp_path / "binding.json"
    path.write_text(json.dumps({"bindingId": "binding-1"}), encoding="utf-8")
    return path


def _write(path: Path, text: str) -> None:
    path.write_text(text.lstrip(), encoding="utf-8")


def _locators_yaml(
    *,
    uia_review_state: str,
    vision_review_state: str,
    vision_selectors: str,
    pointer_review_state: str | None,
    include_uia_only_target: bool,
    include_vision_lane: bool,
) -> str:
    selectors_header = "selectors:" if vision_selectors else "selectors: {}"
    selectors_block = f"\n{_indent(vision_selectors, 8)}" if vision_selectors else ""
    vision_locator = (
        f"""
    vision:
      target: submit-button
      {selectors_header}{selectors_block}
      reviewState: {vision_review_state}
"""
        if include_vision_lane
        else ""
    )
    pointer_locator = (
        f"""
    pointer:
      target: submit-button
      selectors:
        point: center
      reviewState: {pointer_review_state}
"""
        if pointer_review_state is not None
        else ""
    )
    uia_only_locator = (
        """
  status-label:
    uia:
      target: status-label
      selectors:
        automationId: status
      reviewState: reviewed
"""
        if include_uia_only_target
        else ""
    )
    return f"""
apiVersion: client-automation-contracts.v1
kind: LocatorSet
metadata:
  id: locators
locators:
  submit-button:
    uia:
      target: submit-button
      selectors:
        automationId: submit
      reviewState: {uia_review_state}
{vision_locator}{pointer_locator}
{uia_only_locator}
"""


def _flows_yaml() -> str:
    return """
apiVersion: client-automation-contracts.v1
kind: FlowSet
metadata:
  id: flows
flows: {}
"""


def _flows_with_review_yaml(review_state: str, target: str = "submit-button") -> str:
    return f"""
apiVersion: client-automation-contracts.v1
kind: FlowSet
metadata:
  id: flows
flows:
  submit-flow:
    reviewState: {review_state}
    steps:
      - stepId: submit
        action: click
        target: {target}
"""


def _vision_only_locators_yaml(vision_review_state: str) -> str:
    return f"""
apiVersion: client-automation-contracts.v1
kind: LocatorSet
metadata:
  id: locators
locators:
  submit-button:
    vision:
      target: submit-button
      selectors:
        text: Submit
      reviewState: {vision_review_state}
"""


def _scenario_yaml(*, action: str, fallback_via: str | None, target: str) -> str:
    fallback_line = f"\n    fallbackVia: {fallback_via}" if fallback_via is not None else ""
    return f"""
apiVersion: client-automation-contracts.v1
kind: Scenario
metadata:
  id: login
defaults:
  variantProfile: compact
  via: uia
steps:
  - stepId: press
    action: {action}
    target: {target}{fallback_line}
assertions: []
policy: {{}}
"""


def _indent(text: str, spaces: int) -> str:
    prefix = " " * spaces
    return "\n".join(f"{prefix}{line}" if line else line for line in text.splitlines())


