"""Shared JSON serialization and atomic file writing utilities."""

import dataclasses
import json
import os
import pathlib
from enum import Enum


def json_default(obj: object) -> object:
    """Serialize dataclass instances via asdict(), Enums via .value, else str()."""
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return dataclasses.asdict(obj)
    if isinstance(obj, Enum):
        return obj.value
    return str(obj)


def atomic_write_json(
    path: pathlib.Path | str | os.PathLike[str],
    payload: object,
    *,
    indent: int = 2,
) -> None:
    """Write payload as UTF-8 JSON atomically via a sibling .tmp file and replace()."""
    target = pathlib.Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.with_suffix(target.suffix + ".tmp")
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, default=json_default, indent=indent)
        tmp_path.replace(target)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise
