from __future__ import annotations

from typing import Any, Protocol


class BridgeBackend(Protocol):
    def state(self) -> dict[str, Any]:
        ...

    def tree(self) -> dict[str, Any]:
        ...

    def find(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def property(self, locator: dict[str, Any], name: str) -> Any:
        ...

    def click(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def type(self, locator: dict[str, Any], value: str, secret: bool = False) -> dict[str, Any]:
        ...

    def focus(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def select(self, locator: dict[str, Any], value: str) -> dict[str, Any]:
        ...

    def toggle(self, locator: dict[str, Any]) -> dict[str, Any]:
        ...

    def wait(self, condition: dict[str, Any]) -> dict[str, Any]:
        ...
