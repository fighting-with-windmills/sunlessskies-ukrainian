"""Build compact, reproducible context digests for humans and agents."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import policy, util


def _count_jsonl(path: Path) -> tuple[int, int]:
    total = translated = 0
    if not path.is_file():
        return 0, 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        total += 1
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and isinstance(row.get("uk"), str) and row["uk"].strip():
            translated += 1
    return total, translated


def translation_stats(root: Path = util.ROOT) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    directory = root / "translations" / "uk"
    for path in sorted(directory.glob("*.jsonl")):
        total, translated = _count_jsonl(path)
        rows.append(
            {
                "name": path.stem,
                "total": total,
                "translated": translated,
                "empty": total - translated,
            }
        )
    return rows


def source_stats(root: Path = util.ROOT) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    directory = root / "work" / "source"
    for path in sorted(directory.glob("*.jsonl")):
        total, _ = _count_jsonl(path)
        rows.append({"name": path.stem, "total": total})
    return rows


def _git(root: Path, *args: str) -> str:
    result = util.run(["git", *args], cwd=root, capture=True)
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def git_info(root: Path = util.ROOT) -> dict[str, Any]:
    status = _git(root, "status", "--porcelain")
    dirty = [line for line in status.splitlines() if line.strip()]
    return {
        "branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "head": _git(root, "rev-parse", "--short", "HEAD"),
        "dirty": dirty,
        "latest_tag": _git(root, "describe", "--tags", "--abbrev=0"),
    }


def runtime_open_count(root: Path = util.ROOT) -> int | None:
    path = root / "work" / "runtime" / "open.tsv"
    if not path.is_file():
        return None
    return sum(
        1
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.startswith("status\t")
    )


def _tsv_rows(path: Path) -> int:
    if not path.is_file():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            count += 1
    return count


def digest(root: Path = util.ROOT) -> str:
    info = git_info(root)
    stats = translation_stats(root)
    sources = source_stats(root)
    total = sum(item["total"] for item in stats)
    translated = sum(item["translated"] for item in stats)
    percent = (translated / total * 100) if total else 0.0

    try:
        policy_data = policy.load(root)
        version = policy_data.get("version", "?")
        autonomy = policy_data.get("autonomy", {})
    except SystemExit:
        version = "?"
        autonomy = {}

    lines: list[str] = []
    lines.append(f"# Harness context")
    lines.append("")
    lines.append(f"- Repo: `{root}`")
    lines.append(f"- Branch: `{info['branch'] or '?'}` at `{info['head'] or '?'}`")
    lines.append(f"- Latest tag: `{info['latest_tag'] or 'none'}`")
    lines.append(f"- Policy version: `{version}`")
    lines.append(f"- Working tree: {'dirty (' + str(len(info['dirty'])) + ' files)' if info['dirty'] else 'clean'}")
    lines.append(
        f"- Translations: **{translated}/{total}** ({percent:.1f}%) across {len(stats)} files"
    )
    if sources:
        lines.append(
            f"- Extracted source: {sum(item['total'] for item in sources)} rows"
        )
    open_findings = runtime_open_count(root)
    if open_findings is None:
        lines.append("- Runtime findings: `work/runtime/open.tsv` not created yet")
    else:
        lines.append(f"- Runtime findings: **{open_findings}** open")
    lines.append(
        f"- Canon: `docs/names.tsv` ({_tsv_rows(root / 'docs' / 'names.tsv')} rows), "
        f"`docs/glossary.tsv` ({_tsv_rows(root / 'docs' / 'glossary.tsv')} rows)"
    )

    if autonomy:
        lines.append("")
        lines.append("## Autonomy")
        for key in policy.AUTONOMY_KEYS:
            lines.append(f"- `{key}`: **{autonomy.get(key, '?')}**")

    if stats:
        lines.append("")
        lines.append("## Corpora")
        lines.append("")
        lines.append("| Corpus | Translated | Empty |")
        lines.append("| --- | ---: | ---: |")
        for item in stats:
            lines.append(
                f"| `{item['name']}` | {item['translated']}/{item['total']} | {item['empty']} |"
            )

    if info["dirty"]:
        lines.append("")
        lines.append("## Uncommitted files")
        for entry in info["dirty"][:20]:
            lines.append(f"- `{entry}`")

    return "\n".join(lines) + "\n"


def task_brief(root: Path, task: dict[str, Any]) -> str:
    try:
        policy_data = policy.load(root)
    except SystemExit:
        policy_data = {}
    paths = policy_data.get("paths", {})
    autonomy = policy_data.get("autonomy", {})

    lines: list[str] = []
    lines.append(f"# Task {task.get('id', '?')}: {task.get('title', '')}")
    lines.append("")
    lines.append(f"- Kind: `{task.get('kind', '?')}`")
    lines.append(f"- Status: `{task.get('status', 'open')}`")
    lines.append(f"- Base commit: `{task.get('base_commit') or '?'}`")
    lines.append(f"- Policy version: `{task.get('policy_version', '?')}`")
    lines.append("")
    lines.append("## Goal")
    lines.append("")
    lines.append(str(task.get("goal") or task.get("title") or ""))
    lines.append("")
    lines.append("## Scope")
    lines.append("")
    for item in task.get("scope") or []:
        lines.append(f"- `{item}`")
    if not task.get("scope"):
        lines.append("- _(not specified; keep the change minimal)_")
    lines.append("")
    lines.append("## Acceptance")
    lines.append("")
    for item in task.get("acceptance") or []:
        lines.append(f"- `{item}`")
    lines.append("")
    lines.append("## Write boundaries")
    lines.append("")
    lines.append("- Writable: " + ", ".join(f"`{p}`" for p in paths.get("writable", [])))
    lines.append("- Read-only: " + ", ".join(f"`{p}`" for p in paths.get("readonly", [])))
    lines.append("- Local only: " + ", ".join(f"`{p}`" for p in paths.get("local_only", [])))
    lines.append("")
    lines.append("## Autonomy")
    for key in policy.AUTONOMY_KEYS:
        lines.append(f"- `{key}`: **{autonomy.get(key, '?')}**")
    lines.append("")
    lines.append("## Before reporting")
    lines.append("")
    lines.append("1. Run `python -m tools.harness check --profile fast`.")
    lines.append("2. Write what changed and why to `report.md` in this task directory.")
    lines.append("3. Do not touch `translations/uk`, `docs/names.tsv` or `docs/glossary.tsv`.")
    lines.append("4. Do not push, force-push or tag; the human approves releases.")
    lines.append("")
    lines.append("---")
    lines.append("")
    lines.append(digest(root))
    return "\n".join(lines)
