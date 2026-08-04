from __future__ import annotations

from typing import Any, Protocol


class BridgeBackend(Protocol):
    def state(self) -> dict[str, Any]:
        ...

    def tree(self) -> dict[str, Any]:
        ...

    def logs(self, *, tail_lines: int) -> dict[str, Any]:
        ...

    def find(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def property(self, locator: dict[str, Any], name: str) -> Any:
        ...

    def click(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def right_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def double_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def type(
        self,
        locator: dict[str, Any],
        value: str,
        secret: bool = False,
        secret_ref: str | None = None,
    ) -> dict[str, Any]:
        ...

    def drag(
        self,
        locator: dict[str, Any],
        *,
        delta_x: int | float,
        delta_y: int | float = 0,
    ) -> dict[str, Any]:
        ...

    def focus(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def select(self, locator: dict[str, Any], value: str) -> dict[str, Any]:
        ...

    def toggle(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def key_chord(self, key: str, modifiers: list[str]) -> dict[str, Any]:
        ...

    def wait(self, condition: dict[str, Any]) -> dict[str, Any]:
        ...
