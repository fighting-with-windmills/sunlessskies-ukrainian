"""Verification gates for the repository harness.

The harness never re-implements the localization tools.  It runs the existing
scripts in a defined order and adds a few repository-level checks (clean tree,
runtime findings, version tag).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import policy, util

CheckFunc = Callable[[Path], tuple[bool, str]]


@dataclass
class Check:
    name: str
    argv: list[str] | None = None
    note: str = ""
    required: bool = True
    func: CheckFunc | None = None


def default_game_dir() -> Path | None:
    value = os.environ.get("SUNLESS_GAME_DIR")
    if value:
        return Path(value)
    candidate = Path(r"D:\Games\SunlessSkies_t")
    return candidate if candidate.is_dir() else None


def _has_source(root: Path) -> bool:
    directory = root / "work" / "source"
    return directory.is_dir() and any(directory.glob("*.jsonl"))


def _registry(
    root: Path,
    policy_data: dict,
    game_dir: Path | None,
    version: str | None,
) -> dict[str, Check]:
    """Build every known check once; the policy chooses which ones run."""
    checks: dict[str, Check] = {
        "compile": Check(
            "compile",
            util.python("-m", "compileall", "-q", "tools", "installer", "tests"),
            note="Python syntax check for tooling and tests",
        ),
        "validate-jsonl": Check(
            "validate-jsonl",
            util.python("tools/validate_jsonl.py", "translations/uk"),
            note="no English source, duplicate keys or malformed rows",
        ),
        "status-badge": Check(
            "status-badge",
            util.python("tools/status_badge.py", "--check"),
            note="docs/status.json matches the current translation counts",
        ),
    }

    if (root / "tests").is_dir():
        checks["unittest"] = Check(
            "unittest",
            util.python("-m", "unittest", "discover", "-s", "tests", "-v"),
            note="harness unit tests",
        )
    else:
        checks["unittest"] = Check("unittest", note="skipped: tests/ is absent")

    if _has_source(root):
        checks["verify"] = Check(
            "verify",
            util.python(
                "tools/verify.py",
                "--source-dir",
                "work/source",
                "--translations",
                "translations/uk",
            ),
            note="keys, hashes and signatures against extracted source",
        )
        checks["qa"] = Check(
            "qa",
            util.python(
                "tools/qa.py",
                "--source-dir",
                "work/source",
                "--translations",
                "translations/uk",
            ),
            note="glossary, duplicates, calques, placeholders",
        )
    else:
        note = "skipped: work/source is absent; run tools/extract.py first"
        checks["verify"] = Check("verify", note=note)
        checks["qa"] = Check("qa", note=note)

    patcher = policy.autonomy(policy_data, "run_patcher")
    if patcher == "deny":
        checks["patch-dry-run"] = Check(
            "patch-dry-run", note="skipped: policy run_patcher=deny"
        )
    else:
        target = game_dir or default_game_dir()
        if target is None or not target.is_dir():
            checks["patch-dry-run"] = Check(
                "patch-dry-run",
                note="skipped: no game directory (set SUNLESS_GAME_DIR)",
            )
        else:
            checks["patch-dry-run"] = Check(
                "patch-dry-run",
                util.python(
                    "tools/apply.py",
                    "--game-dir",
                    str(target),
                    "--dry-run",
                ),
                note=f"dry run against {target}; nothing is written",
            )

    checks["runtime-open"] = Check("runtime-open", func=_runtime_open)
    checks["version-tag"] = Check(
        "version-tag", func=lambda repo: _version_tag(repo, policy_data, version)
    )
    checks["clean-tree"] = Check("clean-tree", func=_clean_tree)
    return checks


def _runtime_open(root: Path) -> tuple[bool, str]:
    path = root / "work" / "runtime" / "open.tsv"
    if not path.is_file():
        return True, "no runtime findings yet; run the probe and `python tools/coverage.py ingest`"
    count = sum(
        1
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("status\t")
    )
    if count:
        return False, f"{count} open runtime finding(s) in work/runtime/open.tsv"
    return True, "runtime findings queue is empty"


def _clean_tree(root: Path) -> tuple[bool, str]:
    result = util.run(["git", "status", "--porcelain"], cwd=root, capture=True)
    if result.returncode != 0:
        return False, "not a git repository"
    dirty = [line for line in result.stdout.splitlines() if line.strip()]
    if dirty:
        sample = ", ".join(dirty[:6])
        return False, f"{len(dirty)} uncommitted path(s): {sample}"
    return True, "working tree is clean"


def _version_tag(root: Path, policy_data: dict, version: str | None) -> tuple[bool, str]:
    tag = policy.tag_for(policy_data, version)
    exists = util.run(["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"], cwd=root, capture=True)
    if exists.returncode != 0:
        return True, f"{tag} does not exist yet; a release will create it"
    tagged = util.run(["git", "rev-list", "-n", "1", tag], cwd=root, capture=True).stdout.strip()
    head = util.run(["git", "rev-parse", "HEAD"], cwd=root, capture=True).stdout.strip()
    if tagged != head:
        return False, f"{tag} points to {tagged[:8]}, HEAD is {head[:8]}"
    return True, f"{tag} points to HEAD"


def plan(
    profile: str,
    root: Path = util.ROOT,
    *,
    game_dir: Path | None = None,
    version: str | None = None,
) -> list[Check]:
    if profile not in {"fast", "full", "release"}:
        raise SystemExit(f"unknown profile {profile!r}")

    policy_data = policy.load(root)
    gates_config = policy_data.get("gates") or {}

    if profile == "fast":
        names = list(gates_config.get("fast") or [])
    elif profile == "full":
        names = list(gates_config.get("fast") or []) + list(
            gates_config.get("full") or []
        )
    else:
        names = (
            list(gates_config.get("fast") or [])
            + list(gates_config.get("full") or [])
            + list(gates_config.get("release") or [])
        )

    registry = _registry(root, policy_data, game_dir, version)
    selected: list[Check] = []
    seen: set[str] = set()
    for name in names:
        if name in seen:
            continue
        check = registry.get(name)
        if check is None:
            raise SystemExit(
                f"gates.{profile} references unknown check {name!r}; "
                f"known checks: {', '.join(sorted(registry))}"
            )
        selected.append(check)
        seen.add(name)

    if not selected:
        raise SystemExit(f"gates.{profile} is empty")
    return selected


def run_checks(
    checks: list[Check],
    *,
    root: Path = util.ROOT,
    dry_run: bool = False,
) -> int:
    failures = 0
    for check in checks:
        print(f"\n== {check.name} ==")
        if check.func is not None:
            ok, message = check.func(root)
            print(("OK: " if ok else "FAIL: ") + message)
            if not ok and check.required:
                failures += 1
            continue
        if not check.argv:
            print(f"SKIP: {check.note or 'no command'}")
            continue
        if check.note:
            print(f"# {check.note}")
        if dry_run:
            print("$ " + " ".join(check.argv))
            print("(dry run, not executed)")
            continue
        print("$ " + " ".join(check.argv))
        result = util.run(check.argv, cwd=root)
        if result.returncode:
            print(f"FAIL: exit code {result.returncode}")
            if check.required:
                failures += 1
        else:
            print("OK")
    print()
    print(f"Gate result: {'FAIL' if failures else 'PASS'}")
    return 1 if failures else 0
