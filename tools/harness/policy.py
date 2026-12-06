"""Load, validate and query ``docs/harness/policy.json``."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from . import util

POLICY_RELATIVE = Path("docs/harness/policy.json")
TRINARY = frozenset({"allow", "ask", "deny"})
AUTONOMY_VALUES = frozenset({"allow", "ask", "deny", "dry-run-only"})
AUTONOMY_KEYS = (
    "commit",
    "tag",
    "push",
    "merge_to_main",
    "force_push",
    "edit_translations",
    "edit_canon",
    "run_patcher",
    "launch_game",
    "edit_saves",
)
AUTONOMY_ALLOWED = {
    key: TRINARY
    for key in AUTONOMY_KEYS
    if key != "run_patcher"
}
AUTONOMY_ALLOWED["run_patcher"] = frozenset({"allow", "dry-run-only", "deny"})
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
BUMP_ORDER = {"none": 0, "patch": 1, "minor": 2, "major": 3}


def path(root: Path = util.ROOT) -> Path:
    return root / POLICY_RELATIVE


def is_semver(value: str) -> bool:
    return bool(SEMVER.fullmatch(value))


def bump_level(previous: str, current: str) -> str:
    """Return the semver step from ``previous`` to ``current``."""
    if not is_semver(previous) or not is_semver(current):
        raise ValueError(f"not semver: {previous!r} -> {current!r}")
    before = tuple(int(part) for part in previous.split("."))
    after = tuple(int(part) for part in current.split("."))
    if after[0] > before[0]:
        return "major"
    if after[0] == before[0] and after[1] > before[1]:
        return "minor"
    if after[:2] == before[:2] and after[2] > before[2]:
        return "patch"
    return "none"


def load(root: Path = util.ROOT) -> dict[str, Any]:
    try:
        data = util.read_json(path(root))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"cannot read {POLICY_RELATIVE}: {exc}") from exc
    if data is None:
        raise SystemExit(
            f"missing {POLICY_RELATIVE}; create it or restore it from git"
        )
    if not isinstance(data, dict):
        raise SystemExit(f"{POLICY_RELATIVE} must contain a JSON object")
    return data


def autonomy(policy: dict[str, Any], key: str) -> str:
    value = (policy.get("autonomy") or {}).get(key)
    return value if isinstance(value, str) else "deny"


def validate(policy: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if policy.get("schema") != 1:
        errors.append("schema must be 1")
    version = policy.get("version")
    if not isinstance(version, str) or not is_semver(version):
        errors.append("version must be semver, for example 0.4.0")

    release = policy.get("release")
    if not isinstance(release, dict):
        errors.append("release must be an object")
    else:
        for key in ("tag_prefix", "scheme", "gate"):
            if not isinstance(release.get(key), str) or not release.get(key):
                errors.append(f"release.{key} must be a non-empty string")
        if release.get("scheme") != "semver":
            errors.append("release.scheme must be 'semver'")
        if release.get("gate") not in {"fast", "full", "release"}:
            errors.append("release.gate must be fast, full or release")
        bump = release.get("bump_before_push")
        if bump not in BUMP_ORDER:
            errors.append(
                "release.bump_before_push must be one of "
                f"{sorted(BUMP_ORDER)}"
            )

    autonomy_data = policy.get("autonomy")
    if not isinstance(autonomy_data, dict):
        errors.append("autonomy must be an object")
    else:
        for key in AUTONOMY_KEYS:
            value = autonomy_data.get(key)
            allowed = AUTONOMY_ALLOWED[key]
            if value not in allowed:
                errors.append(
                    f"autonomy.{key} must be one of {sorted(allowed)}"
                )

    paths = policy.get("paths")
    if not isinstance(paths, dict):
        errors.append("paths must be an object")
    else:
        for group in ("writable", "readonly", "local_only", "forbidden"):
            value = paths.get(group)
            if not isinstance(value, list) or not all(
                isinstance(item, str) for item in value
            ):
                errors.append(f"paths.{group} must be a list of strings")

    models = policy.get("models")
    if not isinstance(models, dict):
        errors.append("models must be an object")
    else:
        if not isinstance(models.get("worker"), str):
            errors.append("models.worker must be a string (empty means inherit)")
        steps = models.get("max_steps")
        if not isinstance(steps, int) or steps <= 0:
            errors.append("models.max_steps must be a positive integer")
        if not isinstance(models.get("allow_subagents"), bool):
            errors.append("models.allow_subagents must be a boolean")

    gates = policy.get("gates")
    if not isinstance(gates, dict):
        errors.append("gates must be an object")
    else:
        for name in ("fast", "full", "release"):
            value = gates.get(name)
            if not isinstance(value, list) or not value:
                errors.append(f"gates.{name} must be a non-empty list")

    return errors


def tag_for(policy: dict[str, Any], version: str | None = None) -> str:
    prefix = ((policy.get("release") or {}).get("tag_prefix") or "v")
    value = version or str(policy.get("version") or "")
    return f"{prefix}{value}"
