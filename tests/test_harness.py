"""Unit tests for the repository harness (stdlib only)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tools.harness import context, gates, policy, tasks, util
from tools.harness.cli import _strip_jsonc


class PolicyTests(unittest.TestCase):
    def test_repository_policy_is_valid(self) -> None:
        data = policy.load(util.ROOT)
        self.assertEqual(policy.validate(data), [])
        self.assertTrue(policy.is_semver(str(data["version"])))

    def test_semver(self) -> None:
        self.assertTrue(policy.is_semver("0.4.0"))
        self.assertFalse(policy.is_semver("v0.4.0"))
        self.assertFalse(policy.is_semver("0.4"))

    def test_bump_level(self) -> None:
        self.assertEqual(policy.bump_level("0.4.0", "0.5.0"), "minor")
        self.assertEqual(policy.bump_level("0.4.0", "0.4.1"), "patch")
        self.assertEqual(policy.bump_level("0.4.0", "1.0.0"), "major")
        self.assertEqual(policy.bump_level("0.5.0", "0.5.0"), "none")

    def test_autonomy_keys_have_values(self) -> None:
        data = policy.load(util.ROOT)
        for key in policy.AUTONOMY_KEYS:
            self.assertIn(policy.autonomy(data, key), policy.AUTONOMY_VALUES)


class PauseTests(unittest.TestCase):
    def test_pause_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertFalse(util.is_paused(root))
            util.pause(root, "test")
            self.assertTrue(util.is_paused(root))
            self.assertTrue(util.resume(root))
            self.assertFalse(util.is_paused(root))


class TaskTests(unittest.TestCase):
    def _minimal_policy(self, root: Path) -> None:
        path = root / "docs" / "harness" / "policy.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "schema": 1,
                    "version": "0.0.0",
                    "release": {
                        "tag_prefix": "v",
                        "scheme": "semver",
                        "gate": "release",
                    },
                    "autonomy": {key: "ask" for key in policy.AUTONOMY_KEYS},
                    "paths": {
                        "writable": ["tools/"],
                        "readonly": ["translations/uk/"],
                        "local_only": ["work/"],
                        "forbidden": [".git/"],
                    },
                    "models": {
                        "worker": "",
                        "max_steps": 1,
                        "allow_subagents": False,
                    },
                    "gates": {
                        "fast": ["compile"],
                        "full": ["verify"],
                        "release": ["clean-tree"],
                    },
                }
            ),
            encoding="utf-8",
        )

    def test_create_show_and_close(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._minimal_policy(root)
            task = tasks.create(
                root,
                "Coverage ingest",
                kind="feature",
                scope=["tools/coverage.py"],
            )
            task_dir = root / "work" / "tasks" / task["id"]
            self.assertTrue(task["id"].startswith("T-"))
            self.assertTrue((task_dir / "task.json").is_file())
            self.assertTrue((task_dir / "context.md").is_file())
            self.assertTrue((task_dir / "report.md").is_file())
            self.assertEqual(tasks.load(root, task["id"])["title"], "Coverage ingest")
            closed = tasks.close(root, task["id"], note="done")
            self.assertEqual(closed["status"], "done")


class GatePlanTests(unittest.TestCase):
    def test_fast_plan_uses_existing_tools(self) -> None:
        names = {check.name for check in gates.plan("fast", util.ROOT)}
        self.assertIn("compile", names)
        self.assertIn("validate-jsonl", names)
        self.assertIn("status-badge", names)
        self.assertIn("unittest", names)

    def test_release_plan_has_policy_checks(self) -> None:
        names = {check.name for check in gates.plan("release", util.ROOT)}
        self.assertIn("runtime-open", names)
        self.assertIn("version-tag", names)
        self.assertIn("clean-tree", names)


class ContextTests(unittest.TestCase):
    def test_digest_mentions_policy_version(self) -> None:
        text = context.digest(util.ROOT)
        data = policy.load(util.ROOT)
        self.assertIn("Harness context", text)
        self.assertIn(str(data["version"]), text)


class RuntimeGateTests(unittest.TestCase):
    def test_header_only_open_file_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "work" / "runtime" / "open.tsv"
            path.parent.mkdir(parents=True)
            path.write_text(
                "status\thash\tcount\tbuild\tscene\tpath\tkeys\ttext\tnote\n",
                encoding="utf-8",
            )
            ok, message = gates._runtime_open(root)
            self.assertTrue(ok)
            self.assertIn("empty", message)
            self.assertEqual(context.runtime_open_count(root), 0)


class JsoncTests(unittest.TestCase):
    def test_comments_are_removed_but_urls_are_kept(self) -> None:
        data = _strip_jsonc(
            '{\n'
            '  // comment\n'
            '  "url": "https://example.test/a//b",\n'
            '  /* block */\n'
            '  "warming": false\n'
            '}\n'
        )
        self.assertEqual(
            json.loads(data),
            {"url": "https://example.test/a//b", "warming": False},
        )


if __name__ == "__main__":
    unittest.main()
