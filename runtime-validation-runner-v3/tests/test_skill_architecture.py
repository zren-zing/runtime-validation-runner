from __future__ import annotations

from pathlib import Path
import re

import yaml

from rvr_v3.cli import COMMANDS


ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "SKILL.md"
RUNNER_CLI = ROOT / "docs" / "runner-cli.md"
OPENAI_YAML = ROOT / "agents" / "openai.yaml"
LOCAL_QUICK_VALIDATE = ROOT / "scripts" / "quick_validate.py"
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


def test_skill_documents_author_as_primary_natural_language_entry() -> None:
    text = SKILL.read_text(encoding="utf-8")
    workflow = text.split("## Workflow", 1)[1]

    assert "python scripts/rvr_v3.py author --automation-root <root> --goal" in workflow
    assert workflow.index("python scripts/rvr_v3.py author --automation-root <root> --goal") < workflow.index(
        "Manual validate/observe/act/export/review/run commands"
    )
    assert "Use `author` as the primary natural-language" in text
    assert "--bootstrap-locators" in text


def test_skill_keeps_cli_reference_progressively_disclosed() -> None:
    text = SKILL.read_text(encoding="utf-8")
    powershell_blocks = re.findall(r"```powershell\n(.*?)\n```", text, re.DOTALL)
    skill_commands = [
        line.strip()
        for block in powershell_blocks
        for line in block.splitlines()
        if line.strip().startswith("python scripts/rvr_v3.py ")
    ]

    assert 1 <= len(skill_commands) <= 4
    assert "Read `docs/runner-cli.md` before using those commands" in text
    assert "Do not copy the CLI reference into this entry file." in text
    assert "`docs/implementation-plan.md`: treat as a superseded draft." in text


def test_skill_validation_uses_local_script() -> None:
    text = SKILL.read_text(encoding="utf-8")

    assert LOCAL_QUICK_VALIDATE.exists()
    assert "python scripts/quick_validate.py ." in text
    assert ".codex/skills/.system" not in text
    assert "C:/Users/" not in text
    assert "C:\\Users\\" not in text


def test_skill_requires_consolidation_guidance_after_authoring() -> None:
    skill_text = SKILL.read_text(encoding="utf-8")
    runner_text = RUNNER_CLI.read_text(encoding="utf-8")

    required_skill_phrases = (
        "Always report the consolidation decision after `author`, `explore`, or live path validation.",
        "recommend solidifying it with `rvr-v3 review`",
        "explain why it cannot be solidified yet",
        "Avoid endless exploration loops",
    )
    for phrase in required_skill_phrases:
        assert phrase in skill_text

    required_runner_phrases = (
        "Report a consolidation decision after authoring.",
        "return a recommendation to solidify the path with `rvr-v3 review`",
        "return the blocking reasons instead of silently continuing exploration",
    )
    for phrase in required_runner_phrases:
        assert phrase in runner_text


def test_runner_cli_docs_list_current_commands() -> None:
    text = RUNNER_CLI.read_text(encoding="utf-8")
    match = re.search(
        r"<!-- COMMANDS:START -->\s*```text\n(.*?)\n```\s*<!-- COMMANDS:END -->",
        text,
        re.DOTALL,
    )

    assert match is not None
    documented = tuple(line.strip() for line in match.group(1).splitlines() if line.strip())
    assert documented == COMMANDS


def test_no_docs_claim_manual_artifact_preparation_is_required_for_author() -> None:
    docs = {
        "SKILL.md": SKILL.read_text(encoding="utf-8").lower(),
        "docs/runner-cli.md": RUNNER_CLI.read_text(encoding="utf-8").lower(),
    }
    forbidden_phrases = (
        "manually prepare generated",
        "manual artifact preparation",
        "hand-author generated",
        "handwrite generated",
        "user must prepare generated",
        "user must create generated",
    )

    for path, text in docs.items():
        for phrase in forbidden_phrases:
            assert phrase not in text, f"{path} still contains {phrase!r}"


def test_skill_defines_first_use_runtime_configuration_preflight() -> None:
    skill_text = SKILL.read_text(encoding="utf-8")
    normalized_skill_text = " ".join(skill_text.split())

    required_guidance = (
        "## Runtime configuration preflight",
        "`<automation-root>/config/runtime.yaml`",
        "`<automation-root>/.env`",
        "`templates/runtime.example.yaml`",
        "`templates/runtime.env.example`",
        "report only missing key names",
        "Do not ask the user to paste secret values into chat",
        "stop before any live mutation",
    )
    for guidance in required_guidance:
        assert guidance in skill_text

    assert "python scripts/rvr_v3.py config --automation-root <root> --init" in skill_text
    assert (
        "python scripts/rvr_v3.py config --automation-root <root> "
        "--runtime-config config/runtime.yaml --json"
    ) in skill_text
    assert "Live `run` automatically enforces the same operation-specific preflight" in normalized_skill_text


def test_live_lifecycle_uses_the_runtime_configured_token_environment_name() -> None:
    documents = {
        "SKILL.md": SKILL.read_text(encoding="utf-8"),
        "docs/runner-cli.md": RUNNER_CLI.read_text(encoding="utf-8"),
    }
    required_fragments = (
        "$tokenEnv = '<bridge.tokenEnv from config/runtime.yaml>'",
        "$token = $envValues[$tokenEnv]",
        "$managedEnvNames = @($tokenEnv, 'RVR_V3_BRIDGE_PORT', 'RVR_V3_BRIDGE_SESSION_ID')",
        'Set-Item -LiteralPath "Env:$tokenEnv" -Value $token',
        "--token-env $tokenEnv",
    )

    for path, text in documents.items():
        for fragment in required_fragments:
            assert fragment in text, f"{path} is missing {fragment!r}"
        assert "'Env:RVR_V3_BRIDGE_TOKEN'" not in text, f"{path} hard-codes the token env name"


def test_subagent_contracts_are_consumed_by_workflow_tests() -> None:
    workflow_tests = [
        ROOT / "tests" / "test_author_e2e.py",
        ROOT / "tests" / "test_safety_review_workflow.py",
        ROOT / "tests" / "test_failure_diagnostics_workflow.py",
        ROOT / "tests" / "test_subagent_contracts.py",
    ]
    combined = "\n".join(path.read_text(encoding="utf-8") for path in workflow_tests)

    assert "from rvr_v3.subagent_contracts import" in combined
    for role in SUBAGENTS:
        assert role in combined
