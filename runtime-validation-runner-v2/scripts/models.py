from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class ScenarioStep:
    action: str
    params: dict[str, object]


@dataclass(slots=True)
class ScenarioDefinition:
    scenario_id: str
    name: str
    timeout_s: float
    params: dict[str, str] = field(default_factory=dict)
    steps: list[ScenarioStep] = field(default_factory=list)
    assertions: list[dict[str, object]] = field(default_factory=list)
