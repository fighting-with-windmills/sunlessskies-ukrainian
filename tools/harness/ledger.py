"""Append-only task and release ledger."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import util

LEDGER_RELATIVE = Path("work/harness/ledger.jsonl")


def path(root: Path = util.ROOT) -> Path:
    return root / LEDGER_RELATIVE


def append(event: str, root: Path = util.ROOT, **fields: Any) -> dict[str, Any]:
    record = {"ts": util.utc_now(), "event": event, **fields}
    target = path(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def read(root: Path = util.ROOT) -> list[dict[str, Any]]:
    target = path(root)
    if not target.is_file():
        return []
    records: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict):
            records.append(value)
    return records


def tail(count: int = 10, root: Path = util.ROOT) -> list[dict[str, Any]]:
    return read(root)[-count:]
