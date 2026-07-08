from __future__ import annotations

from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
OPENAI_YAML = ROOT / "agents" / "openai.yaml"
SUBAGENT_ROOT = ROOT / "references" / "subagents"
SUBAGENTS = ("scenario-explorer", "safety-reviewer", "failure-diagnoser")


def test_v3_skill_has_standard_entry_and_metadata() -> None:
    assert SKILL.exists()
    assert OPENAI_YAML.exists()

    text = SKILL.read_text(encoding="utf-8")
    assert text.startswith("---\n")
    _, frontmatter, body = text.split("---", 2)
    metadata = yaml.safe_load(frontmatter)

    assert metadata == {
        "name": "runtime-validation-runner-v3",
        "description": (
            "Use when authoring, exploring, validating, running, reviewing, "
            "or diagnosing Qt/QML runtime validation scenarios through the v3 "
            "Testability Bridge; when working with rvr-v3, bridge fixtures, "
            "scenario YAML, locator YAML, runtime config, evidence bundles, "
            "review gates, release gates, or the scenario-explorer, "
            "safety-reviewer, and failure-diagnoser SubAgent contracts."
        ),
    }
    assert "## Workflow" in body
    assert "rvr-v3" in body

    interface = yaml.safe_load(OPENAI_YAML.read_text(encoding="utf-8"))
    assert interface["interface"]["display_name"] == "Runtime Validation Runner V3"
    assert "Qt/QML" in interface["interface"]["short_description"]
    assert "$runtime-validation-runner-v3" in interface["interface"]["default_prompt"]


def test_v3_skill_references_all_subagent_contracts() -> None:
    skill_text = SKILL.read_text(encoding="utf-8")

    for name in SUBAGENTS:
        contract = SUBAGENT_ROOT / f"{name}.md"
        assert contract.exists()
        assert f"references/subagents/{name}.md" in skill_text
        assert name in skill_text


def test_subagent_contracts_define_operational_boundaries() -> None:
    required_sections = (
        "## Purpose",
        "## Dispatch When",
        "## Required Inputs",
        "## Allowed Actions",
        "## Forbidden Actions",
        "## Output Contract",
        "## Stop Conditions",
        "## Example Prompt",
        "## Example Output",
    )

    for name in SUBAGENTS:
        text = (SUBAGENT_ROOT / f"{name}.md").read_text(encoding="utf-8")
        for section in required_sections:
            assert section in text, f"{name} is missing {section}"
        assert "SubAgent must not bypass `rvr-v3` runner gates." in text
        assert "review.state: reviewed" in text


def test_skill_forbids_subagents_from_bypassing_runner() -> None:
    text = SKILL.read_text(encoding="utf-8")

    assert "SubAgents must not call the Qt bridge directly." in text
    assert "SubAgents must not write `review.state: reviewed` directly." in text
    assert "Only `rvr-v3 review` may promote generated artifacts." in text
