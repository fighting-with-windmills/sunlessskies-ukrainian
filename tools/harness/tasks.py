"""Task packets under ``work/tasks/``.

A task is a small, self-contained directory so a fresh agent can resume work
without any chat history:

``task.json``   machine-readable packet
``context.md``  generated brief (policy, boundaries, repo digest)
``report.md``   the worker fills this in before reporting back
"""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import context, ledger, policy, util

TASKS_RELATIVE = Path("work/tasks")
KINDS = ("feature", "fix", "refactor", "docs", "qa", "release")


def directory(root: Path = util.ROOT) -> Path:
    return root / TASKS_RELATIVE


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:32] or "task"


def _head(root: Path) -> str:
    result = util.run(["git", "rev-parse", "--short", "HEAD"], cwd=root, capture=True)
    return result.stdout.strip() if result.returncode == 0 else ""


def _new_id(root: Path, title: str, kind: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    digest = hashlib.sha1(title.encode("utf-8")).hexdigest()[:4]
    candidate = f"T-{stamp}-{kind}-{digest}"
    if not (directory(root) / candidate).exists():
        return candidate
    for counter in range(2, 100):
        alt = f"{candidate}-{counter}"
        if not (directory(root) / alt).exists():
            return alt
    raise SystemExit("could not allocate a task id")


def create(
    root: Path = util.ROOT,
    title: str = "",
    *,
    kind: str = "feature",
    scope: list[str] | None = None,
    goal: str | None = None,
    acceptance: list[str] | None = None,
) -> dict[str, Any]:
    if not title.strip():
        raise SystemExit("task title must not be empty")
    if kind not in KINDS:
        raise SystemExit(f"unknown kind {kind!r}; choose one of {', '.join(KINDS)}")

    try:
        policy_data = policy.load(root)
        policy_version = str(policy_data.get("version", "?"))
    except SystemExit:
        policy_version = "?"

    task_id = _new_id(root, title, kind)
    task_dir = directory(root) / task_id
    task_dir.mkdir(parents=True, exist_ok=False)

    task: dict[str, Any] = {
        "schema": 1,
        "id": task_id,
        "title": title.strip(),
        "kind": kind,
        "status": "open",
        "created_at": util.utc_now(),
        "base_commit": _head(root),
        "policy_version": policy_version,
        "scope": scope or [],
        "goal": (goal or title).strip(),
        "acceptance": acceptance or ["python -m tools.harness check --profile fast"],
    }

    util.write_json(task_dir / "task.json", task)
    (task_dir / "context.md").write_text(
        context.task_brief(root, task), encoding="utf-8", newline="\n"
    )
    (task_dir / "report.md").write_text(
        "# Report\n\n## What changed\n\n## Why\n\n## Checks\n\n"
        "## Risks and follow-ups\n",
        encoding="utf-8",
        newline="\n",
    )
    ledger.append("task.created", root=root, task=task_id, title=task["title"], kind=kind)
    return task


def load(root: Path, task_id: str) -> dict[str, Any]:
    path = directory(root) / task_id / "task.json"
    data = util.read_json(path)
    if not isinstance(data, dict):
        raise SystemExit(f"unknown task {task_id!r}")
    return data


def list_tasks(root: Path = util.ROOT) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for path in sorted(directory(root).glob("*/task.json")):
        data = util.read_json(path)
        if isinstance(data, dict):
            tasks.append(data)
    return tasks


def close(
    root: Path,
    task_id: str,
    *,
    status: str = "done",
    note: str = "",
) -> dict[str, Any]:
    if status not in {"done", "abandoned"}:
        raise SystemExit("status must be done or abandoned")
    task = load(root, task_id)
    task["status"] = status
    task["closed_at"] = util.utc_now()
    if note:
        task["close_note"] = note
    util.write_json(directory(root) / task_id / "task.json", task)
    ledger.append(
        "task.closed", root=root, task=task_id, status=status, note=note or None
    )
    return task
