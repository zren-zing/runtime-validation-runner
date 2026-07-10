from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping


@dataclass(frozen=True, slots=True)
class LoadedSource:
    path: Path
    relative_path: str
    text: str


@dataclass(frozen=True, slots=True)
class ValidationErrorItem:
    path: str
    message: str

    def to_json(self) -> dict[str, str]:
        return {"path": self.path, "message": self.message}


def error(path: str, message: str) -> dict[str, str]:
    return ValidationErrorItem(path=path, message=message).to_json()


def emit(payload: Mapping[str, object]) -> None:
    print(json_text(payload))


def json_text(payload: Mapping[str, object]) -> str:
    return json.dumps(payload, sort_keys=True, indent=2)


def write_output(path: Path, payload: Mapping[str, object]) -> dict[str, str] | None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json_text(payload), encoding="utf-8")
    except OSError as exc:
        return error(str(path), f"failed to write output: {exc}")
    return None


def read_source(root: Path, path: Path) -> LoadedSource:
    return LoadedSource(path=path, relative_path=relative_name(root, path), text=path.read_text(encoding="utf-8"))


def relative_name(root: Path, path: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()
