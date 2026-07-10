from __future__ import annotations

from pathlib import Path

import yaml

if __package__:
    from .models import ScenarioDefinition, ScenarioStep
else:
    from models import ScenarioDefinition, ScenarioStep


def _ensure_mapping(value: object, *, name: str) -> dict[str, object]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a mapping")
    return value


def load_scenario(path: Path) -> ScenarioDefinition:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        raw = {}

    scenario = _ensure_mapping(raw, name="scenario")
    required = ("id", "name", "timeout_s", "steps")
    missing = [key for key in required if key not in scenario]
    if missing:
        raise ValueError(f"missing required keys: {', '.join(missing)}")

    steps_value = scenario["steps"]
    if not isinstance(steps_value, list):
        raise ValueError("steps must be a list")

    steps: list[ScenarioStep] = []
    for index, item in enumerate(steps_value, start=1):
        step = _ensure_mapping(item, name=f"steps[{index}]")
        if "action" not in step:
            raise ValueError(f"missing required keys: steps[{index}].action")
        action = step["action"]
        if not isinstance(action, str) or not action.strip():
            raise ValueError(f"steps[{index}].action must be a non-empty string")
        params = {key: value for key, value in step.items() if key != "action"}
        steps.append(ScenarioStep(action=action, params=params))

    params = scenario.get("params", {})
    assertions = scenario.get("assertions", [])

    if not isinstance(params, dict):
        raise ValueError("params must be a mapping")
    if not isinstance(assertions, list):
        raise ValueError("assertions must be a list")

    return ScenarioDefinition(
        scenario_id=str(scenario["id"]),
        name=str(scenario["name"]),
        timeout_s=float(scenario["timeout_s"]),
        params={str(key): str(value) for key, value in params.items()},
        steps=steps,
        assertions=[_ensure_mapping(item, name="assertion") for item in assertions],
    )
