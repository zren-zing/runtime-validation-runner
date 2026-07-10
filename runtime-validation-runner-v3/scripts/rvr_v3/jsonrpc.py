from __future__ import annotations

from dataclasses import dataclass
from typing import Any


ERROR_INVALID_REQUEST = -32600
ERROR_PARSE_ERROR = -32700
ERROR_TARGET_NOT_FOUND = -32010
ERROR_TARGET_AMBIGUOUS = -32011
ERROR_PRECONDITION_FAILED = -32020
ERROR_UNSUPPORTED_ACTION = -32030
ERROR_WAIT_CONDITION_FAILED = -32040
ERROR_SECURITY_DENIED = -32050


@dataclass(frozen=True)
class JsonRpcError(ValueError):
    code: int
    message: str
    data: dict[str, Any] | None = None

    def __str__(self) -> str:
        return self.message


def make_request(method: str, params: dict[str, Any] | None = None, request_id: str | int | None = None) -> dict[str, Any]:
    request: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if request_id is not None:
        request = {**request, "id": request_id}
    if params is not None:
        request = {**request, "params": params}
    return validate_request_message(request)


def make_success(request_id: str | int | None, result: Any) -> dict[str, Any]:
    return validate_response_message({
        "jsonrpc": "2.0",
        "id": request_id,
        "result": result,
    })


def make_error(
    request_id: str | int | None,
    code: int,
    message: str,
    data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error = {**error, "data": data}
    return validate_response_message({
        "jsonrpc": "2.0",
        "id": request_id,
        "error": error,
    })


def make_event(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    event: dict[str, Any] = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        event = {**event, "params": params}
    return validate_request_message(event)


def validate_request_message(message: Any) -> dict[str, Any]:
    if not isinstance(message, dict):
        raise _invalid_request("JSON-RPC message must be an object")
    if message.get("jsonrpc") != "2.0":
        raise _invalid_request("JSON-RPC request must include jsonrpc='2.0'")
    if not isinstance(message.get("method"), str) or message["method"] == "":
        raise _invalid_request("JSON-RPC request must include a method")
    if "id" in message:
        _validate_id(message["id"], allow_none=False)
    if "params" in message and not isinstance(message["params"], (dict, list)):
        raise _invalid_request("JSON-RPC request params must be an object or array")
    return message


def validate_response_message(message: Any) -> dict[str, Any]:
    if not isinstance(message, dict):
        raise _invalid_request("JSON-RPC message must be an object")
    if message.get("jsonrpc") != "2.0":
        raise _invalid_request("JSON-RPC response must include jsonrpc='2.0'")
    if "id" not in message:
        raise _invalid_request("JSON-RPC response must include an id")

    has_result = "result" in message
    has_error = "error" in message
    if has_result == has_error:
        raise _invalid_request("JSON-RPC response must include exactly one of result or error")

    if has_result:
        _validate_id(message["id"], allow_none=False)
        return message

    error = message["error"]
    if not isinstance(error, dict):
        raise _invalid_request("JSON-RPC error must be an object")
    if not isinstance(error.get("code"), int) or isinstance(error.get("code"), bool):
        raise _invalid_request("JSON-RPC error code must be an integer")
    if not isinstance(error.get("message"), str) or error["message"] == "":
        raise _invalid_request("JSON-RPC error message must be a non-empty string")

    if message["id"] is None:
        if error["code"] not in {ERROR_PARSE_ERROR, ERROR_INVALID_REQUEST}:
            raise _invalid_request("JSON-RPC error id may be null only for parse error or invalid request")
    else:
        _validate_id(message["id"], allow_none=False)
    return message


def _validate_id(request_id: Any, *, allow_none: bool) -> None:
    if request_id is None:
        if allow_none:
            return
        raise _invalid_request("JSON-RPC id must not be null")
    if isinstance(request_id, bool) or not isinstance(request_id, (str, int)):
        raise _invalid_request("JSON-RPC id must be a string or integer")


def _invalid_request(message: str) -> JsonRpcError:
    return JsonRpcError(ERROR_INVALID_REQUEST, message)
