"""Shared helpers for the repository harness."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

ROOT = Path(__file__).resolve().parents[2]


def utc_now() -> str:
    """Return an ISO-8601 UTC timestamp without microseconds."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def read_json(path: Path, default: Any = None) -> Any:
    if not path.is_file():
        return default
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def run(
    argv: Sequence[str],
    *,
    cwd: Path = ROOT,
    timeout: int | None = None,
    capture: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run a command with a UTF-8 environment."""
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    env.setdefault("PYTHONUTF8", "1")
    options: dict[str, Any] = {
        "cwd": str(cwd),
        "env": env,
        "timeout": timeout,
    }
    if capture:
        options.update(
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    return subprocess.run(list(argv), **options)


def python(*args: str) -> list[str]:
    return [sys.executable, *args]


def rel(path: Path, root: Path = ROOT) -> str:
    try:
        return str(path.resolve().relative_to(root.resolve())).replace("\\", "/")
    except ValueError:
        return str(path)


def is_paused(root: Path = ROOT) -> bool:
    return (root / "work" / "harness" / "PAUSED").is_file()


def pause(root: Path = ROOT, reason: str = "") -> Path:
    path = root / "work" / "harness" / "PAUSED"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{utc_now()}\n{reason}\n", encoding="utf-8")
    return path


def resume(root: Path = ROOT) -> bool:
    path = root / "work" / "harness" / "PAUSED"
    if path.is_file():
        path.unlink()
        return True
    return False
