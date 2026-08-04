from __future__ import annotations

import json
import os
import inspect
from collections.abc import Awaitable, Callable
from itertools import count
from typing import Any, Protocol
from urllib.parse import urlparse

from rvr_v3.jsonrpc import (
    ERROR_INVALID_REQUEST,
    ERROR_SECURITY_DENIED,
    JsonRpcError,
    make_request,
    validate_response_message,
)


class AsyncTransport(Protocol):
    async def send(self, message: str) -> None:
        ...

    async def recv(self) -> str:
        ...

    async def close(self) -> None:
        ...


TransportFactory = Callable[[str, dict[str, str]], Awaitable[AsyncTransport]]
_TEST_TRANSPORT_FACTORY: TransportFactory | None = None


class BridgeClient:
    def __init__(
        self,
        url: str,
        *,
        token_env: str,
        bridge_session_id: str,
        window_binding: str,
        transport_factory: TransportFactory | None = None,
    ) -> None:
        _validate_loopback_url(url)
        token = _read_token(token_env)
        if not bridge_session_id:
            raise JsonRpcError(ERROR_SECURITY_DENIED, "bridgeSessionId is required")
        if not window_binding:
            raise JsonRpcError(ERROR_SECURITY_DENIED, "windowBinding is required")

        self.url = url
        self.bridge_session_id = bridge_session_id
        self.window_binding = window_binding
        self._headers = {"Authorization": f"Bearer {token}"}
        self._transport_factory = transport_factory or _websocket_transport_factory
        self._request_ids = count(1)

    async def state(self) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.state"))

    async def tree(self) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.tree"))

    async def logs(self, *, tail_lines: int) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.logs", {"tailLines": tail_lines}))

    async def find(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.find", {"locator": locator}))

    async def property(self, locator: dict[str, Any], name: str) -> Any:
        return await self.call("rvr.property", {"locator": locator, "name": name})

    async def click(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.click", {"locator": locator}))

    async def right_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.rightClick", {"locator": locator}))

    async def double_click(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.doubleClick", {"locator": locator}))

    async def type(self, locator: dict[str, Any], value: str, secret: bool = False) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.type", {"locator": locator, "value": value, "secret": secret}))

    async def drag(
        self,
        locator: dict[str, Any],
        *,
        delta_x: int | float,
        delta_y: int | float = 0,
    ) -> dict[str, Any]:
        return _require_mapping(
            await self.call(
                "rvr.drag",
                {"locator": locator, "deltaX": delta_x, "deltaY": delta_y},
            )
        )

    async def focus(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.focus", {"locator": locator}))

    async def select(self, locator: dict[str, Any], value: str) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.select", {"locator": locator, "value": value}))

    async def toggle(self, locator: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.toggle", {"locator": locator}))

    async def key_chord(self, key: str, modifiers: list[str]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.keyChord", {"key": key, "modifiers": modifiers}))

    async def wait(self, condition: dict[str, Any]) -> dict[str, Any]:
        return _require_mapping(await self.call("rvr.wait", {"condition": condition}))

    async def call(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        request_id: str | int | None = None,
    ) -> Any:
        current_request_id = request_id if request_id is not None else next(self._request_ids)
        request_params = {
            **(params or {}),
            "bridgeSessionId": self.bridge_session_id,
            "windowBinding": self.window_binding,
        }
        request = make_request(method, request_params, request_id=current_request_id)
        try:
            transport = await self._transport_factory(self.url, dict(self._headers))
        except JsonRpcError:
            raise
        except Exception as exc:
            raise JsonRpcError(ERROR_INVALID_REQUEST, "Bridge transport failed before request") from exc

        primary_error: BaseException | None = None
        try:
            await transport.send(json.dumps(request, separators=(",", ":")))

            response = _decode_response(await transport.recv())
            if response["id"] != current_request_id:
                raise JsonRpcError(ERROR_INVALID_REQUEST, "JSON-RPC response id does not match request id")
            if "error" in response:
                error = response["error"]
                self._validate_binding(error.get("data"), require_evidence=False)
                raise JsonRpcError(error["code"], error["message"], error.get("data"))
            result = response["result"]
            self._validate_binding(result, require_evidence=_requires_binding_evidence(method))
            return result
        except JsonRpcError as exc:
            primary_error = exc
            raise
        except Exception as exc:
            primary_error = exc
            raise JsonRpcError(ERROR_INVALID_REQUEST, "Bridge transport failed during request") from exc
        finally:
            try:
                await transport.close()
            except Exception as exc:
                if primary_error is None:
                    raise JsonRpcError(ERROR_INVALID_REQUEST, "Bridge transport failed while closing") from exc

    def _validate_binding(self, result: Any, *, require_evidence: bool) -> None:
        if not isinstance(result, dict):
            if require_evidence:
                raise JsonRpcError(ERROR_SECURITY_DENIED, "Bridge response is missing binding evidence")
            return
        bridge_session_id = result.get("bridgeSessionId")
        if require_evidence and bridge_session_id is None:
            raise JsonRpcError(ERROR_SECURITY_DENIED, "Bridge response is missing bridge session evidence")
        if bridge_session_id is not None and bridge_session_id != self.bridge_session_id:
            raise JsonRpcError(
                ERROR_SECURITY_DENIED,
                "Bridge response has stale bridge session",
                {"bridgeSessionId": bridge_session_id},
            )
        window_binding = result.get("windowBinding", result.get("activeWindow"))
        if require_evidence and window_binding is None:
            raise JsonRpcError(ERROR_SECURITY_DENIED, "Bridge response is missing window binding evidence")
        if window_binding is not None and window_binding != self.window_binding:
            raise JsonRpcError(
                ERROR_SECURITY_DENIED,
                "Bridge response has wrong window binding",
                {"windowBinding": window_binding},
            )


def _validate_loopback_url(url: str) -> None:
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise JsonRpcError(ERROR_SECURITY_DENIED, "Bridge URL must use a valid loopback port") from exc

    if (
        parsed.scheme != "ws"
        or port is None
        or parsed.hostname not in {"127.0.0.1", "::1"}
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise JsonRpcError(
            ERROR_SECURITY_DENIED,
            "Bridge URL must be loopback ws://127.0.0.1:<port> or ws://[::1]:<port>",
        )


def _read_token(token_env: str) -> str:
    if not token_env:
        raise JsonRpcError(ERROR_SECURITY_DENIED, "Bridge token environment variable name is required")
    token = os.environ.get(token_env)
    if not token:
        raise JsonRpcError(ERROR_SECURITY_DENIED, f"Bridge token is required from {token_env}")
    return token


def _decode_response(message: str) -> dict[str, Any]:
    try:
        decoded = json.loads(message)
    except json.JSONDecodeError as exc:
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Bridge response is not valid JSON") from exc
    return validate_response_message(decoded)


def _require_mapping(result: Any) -> dict[str, Any]:
    if not isinstance(result, dict):
        raise JsonRpcError(ERROR_INVALID_REQUEST, "Bridge response result must be an object")
    return result


def _requires_binding_evidence(method: str) -> bool:
    return method in {
        "rvr.state",
        "rvr.tree",
        "rvr.logs",
        "rvr.click",
        "rvr.rightClick",
        "rvr.doubleClick",
        "rvr.drag",
        "rvr.type",
        "rvr.focus",
        "rvr.select",
        "rvr.toggle",
        "rvr.keyChord",
        "rvr.wait",
    }


async def _websocket_transport_factory(url: str, headers: dict[str, str]) -> AsyncTransport:
    import websockets

    connect_parameters = inspect.signature(websockets.connect).parameters
    header_arg = (
        {"additional_headers": headers}
        if "additional_headers" in connect_parameters
        else {"extra_headers": headers}
    )
    proxy_arg = {"proxy": None} if "proxy" in connect_parameters else {}
    return await websockets.connect(url, **header_arg, **proxy_arg)
