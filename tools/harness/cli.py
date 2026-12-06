"""Command line entry point: ``python -m tools.harness``."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

from . import context, gates, ledger, policy, tasks, util


# --------------------------------------------------------------------------- #
# Doctor helpers
# --------------------------------------------------------------------------- #


def _strip_jsonc(text: str) -> str:
    """Remove // and /* */ comments while respecting string literals."""
    out: list[str] = []
    index = 0
    length = len(text)
    in_string = False
    escaped = False
    while index < length:
        char = text[index]
        if in_string:
            out.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        if char == '"':
            in_string = True
            out.append(char)
            index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "/":
            while index < length and text[index] not in "\r\n":
                index += 1
            continue
        if char == "/" and index + 1 < length and text[index + 1] == "*":
            index += 2
            while index + 1 < length and not (text[index] == "*" and text[index + 1] == "/"):
                index += 1
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def _load_jsonc(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        text = path.read_text(encoding="utf-8-sig")
        return json.loads(_strip_jsonc(text))
    except (OSError, json.JSONDecodeError):
        return None


def _config_paths(root: Path) -> list[Path]:
    home = Path.home()
    candidates = [
        home / ".config" / "opencode" / "opencode.json",
        home / ".config" / "opencode" / "opencode.jsonc",
        root / "opencode.json",
        root / "opencode.jsonc",
        root / ".opencode" / "opencode.json",
        root / ".opencode" / "opencode.jsonc",
    ]
    return [path for path in candidates if path.is_file()]


def _version_tag_exists(root: Path, tag: str) -> bool:
    result = util.run(
        ["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"],
        cwd=root,
        capture=True,
    )
    return result.returncode == 0


def _latest_version_tag(root: Path, prefix: str) -> str | None:
    result = util.run(
        ["git", "tag", "--list", f"{prefix}*", "--sort=-v:refname"],
        cwd=root,
        capture=True,
    )
    if result.returncode:
        return None
    for line in result.stdout.splitlines():
        value = line[len(prefix):] if prefix and line.startswith(prefix) else line
        if policy.is_semver(value):
            return value
    return None


def _print_state(root: Path) -> None:
    try:
        policy_data = policy.load(root)
        version = policy_data.get("version", "?")
    except SystemExit:
        version = "?"
    print(f"Harness policy version: {version}")
    print(f"Paused: {'yes' if util.is_paused(root) else 'no'}")
    findings = context.runtime_open_count(root)
    print(
        "Runtime findings: "
        + ("not wired" if findings is None else f"{findings} open")
    )
    stats = context.translation_stats(root)
    total = sum(item["total"] for item in stats)
    translated = sum(item["translated"] for item in stats)
    if total:
        print(f"Translations: {translated}/{total} ({translated / total * 100:.1f}%)")


# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #


def cmd_doctor(args: argparse.Namespace) -> int:
    root = util.ROOT
    failures: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []

    if sys.version_info < (3, 11):
        failures.append(f"Python 3.11+ required, found {sys.version.split()[0]}")
    else:
        notes.append(f"Python {sys.version.split()[0]}")

    if not (root / ".git").exists():
        failures.append(f"{root} is not a git repository")
    else:
        notes.append("git repository")

    try:
        policy_data = policy.load(root)
        errors = policy.validate(policy_data)
        if errors:
            failures.extend(f"policy: {error}" for error in errors)
        else:
            notes.append(f"policy {policy_data['version']} is valid")
    except SystemExit as exc:
        policy_data = {}
        failures.append(str(exc))

    for directory in ("work/harness", "work/tasks", "work/runtime"):
        path = root / directory
        if path.is_dir():
            notes.append(f"{directory}/ exists")
        else:
            try:
                path.mkdir(parents=True, exist_ok=True)
                notes.append(f"{directory}/ created")
            except OSError as exc:
                warnings.append(f"cannot create {directory}/: {exc}")

    if importlib.util.find_spec("UnityPy") is None:
        warnings.append("UnityPy is not importable; extract/apply/full gates will fail")
    else:
        notes.append("UnityPy importable")

    info = context.git_info(root)
    if info["dirty"]:
        warnings.append(
            f"working tree has {len(info['dirty'])} uncommitted path(s); "
            "release gate will fail until they are committed or stashed"
        )
    else:
        notes.append("working tree clean")

    if policy_data:
        tag = policy.tag_for(policy_data)
        if _version_tag_exists(root, tag):
            notes.append(f"tag {tag} exists")
        else:
            warnings.append(f"tag {tag} does not exist yet")

    findings = context.runtime_open_count(root)
    if findings:
        warnings.append(
            f"{findings} open runtime finding(s) in work/runtime/open.tsv"
        )
    elif findings == 0:
        notes.append("runtime findings queue empty")

    if util.is_paused(root):
        notes.append("harness is paused (work/harness/PAUSED)")
    else:
        notes.append("harness is running")

    for config in _config_paths(root):
        data = _load_jsonc(config)
        if not isinstance(data, dict):
            warnings.append(f"could not parse {config}")
            continue
        if data.get("warming"):
            warnings.append(
                f"warming is enabled in {config}; it sends real model requests "
                "while you are idle"
            )
        model = data.get("model")
        if isinstance(model, str) and model and "free" not in model:
            notes.append(f"model in {config.name}: {model}")

    print("Harness doctor")
    print("==============")
    for note in notes:
        print(f"[ok]   {note}")
    for warning in warnings:
        print(f"[warn] {warning}")
    for failure in failures:
        print(f"[fail] {failure}")
    print()
    _print_state(root)
    print()
    if failures:
        print("Doctor found blocking problems.")
        return 1
    if warnings:
        print("Doctor finished with warnings.")
        return 0
    print("Doctor finished cleanly.")
    return 0


def cmd_pause(args: argparse.Namespace) -> int:
    path = util.pause(util.ROOT, args.reason or "")
    ledger.append("harness.paused", reason=args.reason or None)
    print(f"Harness paused. Sentinel: {util.rel(path)}")
    print("Running turns are not stopped by this; press Escape to interrupt one.")
    return 0


def cmd_resume(args: argparse.Namespace) -> int:
    if util.resume(util.ROOT):
        ledger.append("harness.resumed")
        print("Harness resumed.")
    else:
        print("Harness was not paused.")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    _print_state(util.ROOT)
    return 0


def cmd_policy(args: argparse.Namespace) -> int:
    root = util.ROOT
    if args.action == "show":
        policy_data = policy.load(root)
        print(json.dumps(policy_data, ensure_ascii=False, indent=2))
        return 0

    policy_data = policy.load(root)
    errors = policy.validate(policy_data)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1

    try:
        gates.plan("release", root)
    except SystemExit as exc:
        print(f"ERROR: {exc}")
        return 1

    print(f"Policy OK: version {policy_data['version']}, tag {policy.tag_for(policy_data)}")
    for key in policy.AUTONOMY_KEYS:
        print(f"  {key:20s} {policy.autonomy(policy_data, key)}")
    return 0


def cmd_context(args: argparse.Namespace) -> int:
    print(context.digest(util.ROOT), end="")
    return 0


def cmd_check(args: argparse.Namespace) -> int:
    root = util.ROOT
    if util.is_paused(root) and args.profile != "fast":
        print("Harness is paused (work/harness/PAUSED). Run `harness resume` first.")
        return 2
    checks = gates.plan(
        args.profile,
        root,
        game_dir=args.game_dir,
    )
    return gates.run_checks(checks, root=root, dry_run=args.dry_run)


def cmd_task(args: argparse.Namespace) -> int:
    root = util.ROOT
    action = args.task_action

    if action == "new":
        title = " ".join(args.title).strip()
        task = tasks.create(
            root,
            title,
            kind=args.kind,
            scope=args.scope,
            goal=args.goal,
            acceptance=args.acceptance,
        )
        print(f"Created {task['id']}: {task['title']}")
        print(f"  packet:  {util.rel(root / 'work' / 'tasks' / task['id'] / 'task.json')}")
        print(f"  context: {util.rel(root / 'work' / 'tasks' / task['id'] / 'context.md')}")
        print(f"  report:  {util.rel(root / 'work' / 'tasks' / task['id'] / 'report.md')}")
        return 0

    if action == "list":
        rows = tasks.list_tasks(root)
        if not rows:
            print("No tasks.")
            return 0
        print(f"{'ID':34s} {'STATUS':10s} {'KIND':9s} TITLE")
        for task in rows:
            print(
                f"{task.get('id', '?'):34s} {task.get('status', '?'):10s} "
                f"{task.get('kind', '?'):9s} {task.get('title', '')}"
            )
        return 0

    if action == "show":
        task = tasks.load(root, args.id)
        print(json.dumps(task, ensure_ascii=False, indent=2))
        brief = root / "work" / "tasks" / args.id / "context.md"
        if brief.is_file():
            print()
            print(brief.read_text(encoding="utf-8"))
        return 0

    if action == "close":
        task = tasks.close(root, args.id, status=args.status, note=args.note or "")
        print(f"Closed {task['id']} as {task['status']}.")
        return 0

    raise SystemExit(f"unknown task action {action!r}")


def cmd_release(args: argparse.Namespace) -> int:
    root = util.ROOT
    policy_data = policy.load(root)
    version = args.version or str(policy_data.get("version", ""))
    if not policy.is_semver(version):
        print(f"Invalid version {version!r}; expected semver such as 0.4.0.")
        return 2
    configured = str(policy_data.get("version", ""))
    if version != configured:
        print(
            f"Version {version} does not match policy version {configured}. "
            "Update docs/harness/policy.json first."
        )
        return 2

    tag = policy.tag_for(policy_data, version)
    if _version_tag_exists(root, tag):
        print(f"Tag {tag} already exists. Bump the version in policy.json.")
        return 2

    if args.push:
        prefix = str((policy_data.get("release") or {}).get("tag_prefix") or "v")
        previous = _latest_version_tag(root, prefix)
        required = str(
            (policy_data.get("release") or {}).get("bump_before_push") or "none"
        )
        if previous and required != "none":
            level = policy.bump_level(previous, version)
            if policy.BUMP_ORDER[level] < policy.BUMP_ORDER[required]:
                print(
                    f"Policy requires at least a {required} bump before push: "
                    f"{prefix}{previous} -> {prefix}{version} is {level}."
                )
                return 2

    checks = gates.plan("release", root, version=version)
    if gates.run_checks(checks, root=root, dry_run=args.dry_run):
        return 1

    if args.dry_run:
        print(f"Dry run passed; would create tag {tag}.")
        return 0
    if not args.apply:
        print(f"Gate passed. Rerun with --apply to create tag {tag}.")
        return 0

    mode = policy.autonomy(policy_data, "tag")
    if mode == "deny":
        print("Policy forbids tagging (autonomy.tag=deny).")
        return 2
    result = util.run(
        ["git", "tag", "-a", tag, "-m", f"Release {tag}"], cwd=root
    )
    if result.returncode:
        print(f"git tag failed with exit code {result.returncode}.")
        return 1
    ledger.append("release.tagged", version=version, tag=tag)
    print(f"Created tag {tag}.")

    if args.push:
        push_mode = policy.autonomy(policy_data, "push")
        if push_mode == "deny":
            print("Policy forbids pushing (autonomy.push=deny).")
            return 2
        if push_mode == "ask" and not args.yes:
            print("Policy requires approval for push; rerun with --yes to push.")
            return 2
        result = util.run(["git", "push", "origin", tag], cwd=root)
        if result.returncode:
            print(f"git push failed with exit code {result.returncode}.")
            return 1
        ledger.append("release.pushed", version=version, tag=tag)
        print(f"Pushed {tag}.")
    else:
        print(f"Tag is local only. Push it with: git push origin {tag}")
    return 0


def cmd_ledger(args: argparse.Namespace) -> int:
    records = ledger.tail(args.count, util.ROOT)
    if not records:
        print("Ledger is empty.")
        return 0
    for record in records:
        print(json.dumps(record, ensure_ascii=False))
    return 0


# --------------------------------------------------------------------------- #
# Parser
# --------------------------------------------------------------------------- #


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="harness",
        description="Repository harness: context, task packets, gates and releases.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    doctor = sub.add_parser("doctor", help="Check the environment and configuration")
    doctor.set_defaults(func=cmd_doctor)

    pause = sub.add_parser("pause", help="Stop new harness tasks (does not stop a running turn)")
    pause.add_argument("--reason", default="")
    pause.set_defaults(func=cmd_pause)

    resume = sub.add_parser("resume", help="Resume harness tasks")
    resume.set_defaults(func=cmd_resume)

    status = sub.add_parser("status", help="Show pause state, version and counts")
    status.set_defaults(func=cmd_status)

    policy_parser = sub.add_parser("policy", help="Inspect or validate the policy")
    policy_sub = policy_parser.add_subparsers(dest="action", required=True)
    policy_show = policy_sub.add_parser("show", help="Print policy.json")
    policy_show.set_defaults(func=cmd_policy, action="show")
    policy_check = policy_sub.add_parser("check", help="Validate policy.json")
    policy_check.set_defaults(func=cmd_policy, action="check")

    context_parser = sub.add_parser("context", help="Print a compact repo digest")
    context_parser.set_defaults(func=cmd_context)

    check = sub.add_parser("check", help="Run verification gates")
    check.add_argument(
        "--profile",
        choices=("fast", "full", "release"),
        default="fast",
        help="fast = compile/validate/tests; full adds verify/qa; release adds patch/runtime/tag/tree",
    )
    check.add_argument("--dry-run", action="store_true", help="Print commands without running them")
    check.add_argument("--game-dir", type=Path, default=None, help="Game copy for patch-dry-run")
    check.set_defaults(func=cmd_check)

    task_parser = sub.add_parser("task", help="Manage task packets")
    task_sub = task_parser.add_subparsers(dest="task_action", required=True)

    task_new = task_sub.add_parser("new", help="Create a task packet")
    task_new.add_argument("title", nargs="+", help="Short task title")
    task_new.add_argument("--kind", choices=tasks.KINDS, default="feature")
    task_new.add_argument("--scope", action="append", default=[], help="Path or area in scope")
    task_new.add_argument("--goal", default=None, help="Longer goal statement")
    task_new.add_argument(
        "--acceptance",
        action="append",
        default=[],
        help="Command that must pass (repeatable)",
    )
    task_new.set_defaults(func=cmd_task, task_action="new")

    task_list = task_sub.add_parser("list", help="List tasks")
    task_list.set_defaults(func=cmd_task, task_action="list")

    task_show = task_sub.add_parser("show", help="Show a task packet and context")
    task_show.add_argument("id")
    task_show.set_defaults(func=cmd_task, task_action="show")

    task_close = task_sub.add_parser("close", help="Close a task")
    task_close.add_argument("id")
    task_close.add_argument("--status", choices=("done", "abandoned"), default="done")
    task_close.add_argument("--note", default="")
    task_close.set_defaults(func=cmd_task, task_action="close")

    release = sub.add_parser("release", help="Run the release gate and tag")
    release.add_argument("--version", default=None, help="Defaults to policy.json version")
    release.add_argument("--dry-run", action="store_true", help="Show checks only")
    release.add_argument("--apply", action="store_true", help="Create the annotated tag")
    release.add_argument("--push", action="store_true", help="Also push the tag")
    release.add_argument("--yes", action="store_true", help="Approve a push when policy says ask")
    release.set_defaults(func=cmd_release)

    ledger_parser = sub.add_parser("ledger", help="Inspect the append-only ledger")
    ledger_sub = ledger_parser.add_subparsers(dest="ledger_action", required=True)
    ledger_tail = ledger_sub.add_parser("tail", help="Show the last events")
    ledger_tail.add_argument("--count", type=int, default=10)
    ledger_tail.set_defaults(func=cmd_ledger)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))
