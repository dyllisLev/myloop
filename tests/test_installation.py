from __future__ import annotations

import shutil
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from tempfile import TemporaryDirectory
from unittest.mock import patch

from myloop.installation import (
    MANIFEST_RELATIVE,
    UPGRADE_COMPONENTS,
    initialize_project,
    upgrade_project,
)
from myloop.errors import ValidationError
from tests.helpers import PROJECT_ROOT


class InstallationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = TemporaryDirectory()
        self.root = Path(self.temporary.name) / "target"

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_init_preserves_existing_agents_without_state_changes(self) -> None:
        self.root.mkdir()
        agents = self.root / "AGENTS.md"
        agents.write_text("project instructions\n", encoding="utf-8")

        result = initialize_project(self.root, PROJECT_ROOT)

        self.assertEqual(result["status"], "preserved_existing")
        self.assertEqual(agents.read_text(encoding="utf-8"), "project instructions\n")
        self.assertEqual(result["copied"], [])
        self.assertFalse((self.root / ".myloop").exists())

    def test_cancelled_init_session_cannot_be_resumed(self) -> None:
        pending = initialize_project(self.root, PROJECT_ROOT)
        cancelled = initialize_project(
            self.root,
            PROJECT_ROOT,
            resume=pending["session_id"],
            cancel=True,
        )
        session_path = (
            self.root
            / ".myloop/private/init-sessions"
            / f"{pending['session_id']}.json"
        )
        cancelled_state = session_path.read_bytes()
        answers = self.root / "answers.json"
        answers.write_text(
            '{"purpose":"p","outcomes":"o","constraints":"c","commands":"cmd"}',
            encoding="utf-8",
        )

        self.assertEqual(cancelled["status"], "cancelled")
        with self.assertRaisesRegex(ValidationError, "cannot be resumed"):
            initialize_project(
                self.root,
                PROJECT_ROOT,
                resume=pending["session_id"],
            )
        with self.assertRaisesRegex(ValidationError, "cannot be resumed"):
            initialize_project(
                self.root,
                PROJECT_ROOT,
                resume=pending["session_id"],
                answers=answers,
            )
        self.assertEqual(session_path.read_bytes(), cancelled_state)
        self.assertFalse((self.root / "AGENTS.md").exists())

    def test_interactive_cancel_token_marks_session_terminal(self) -> None:
        pending = initialize_project(self.root, PROJECT_ROOT)
        with patch("builtins.input", return_value=":cancel"):
            cancelled = initialize_project(
                self.root,
                PROJECT_ROOT,
                resume=pending["session_id"],
                interactive=True,
            )

        self.assertEqual(cancelled["status"], "cancelled")
        self.assertTrue((self.root / ".myloop").is_dir())
        self.assertFalse((self.root / "AGENTS.md").exists())
        with self.assertRaisesRegex(ValidationError, "cannot be resumed"):
            initialize_project(
                self.root,
                PROJECT_ROOT,
                resume=pending["session_id"],
            )

    def test_agents_symlink_is_rejected_before_state_changes(self) -> None:
        self.root.mkdir()
        outside = Path(self.temporary.name) / "outside-agents"
        outside.write_text("outside\n", encoding="utf-8")
        agents = self.root / "AGENTS.md"
        agents.symlink_to(outside)

        with self.assertRaisesRegex(ValidationError, "AGENTS.md"):
            initialize_project(self.root, PROJECT_ROOT)

        self.assertTrue(agents.is_symlink())
        self.assertEqual(outside.read_text(encoding="utf-8"), "outside\n")
        self.assertFalse((self.root / ".myloop").exists())

    def test_concurrent_fresh_init_reuses_one_pending_session(self) -> None:
        barrier = Barrier(2)

        def initialize() -> dict:
            barrier.wait()
            return initialize_project(self.root, PROJECT_ROOT)

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: initialize(), range(2)))

        self.assertEqual(
            {result["status"] for result in results},
            {"needs_input"},
        )
        self.assertEqual(
            len({result["session_id"] for result in results}),
            1,
        )
        sessions = list(
            (self.root / ".myloop/private/init-sessions").glob("*.json")
        )
        self.assertEqual(len(sessions), 1)

    def test_upgrade_rejects_uninitialized_target(self) -> None:
        with self.assertRaisesRegex(ValidationError, "myloop init"):
            upgrade_project(
                self.root, PROJECT_ROOT, apply=False, force=False
            )

    def test_force_requires_apply(self) -> None:
        (self.root / ".myloop").mkdir(parents=True)
        with self.assertRaisesRegex(ValidationError, "--force requires --apply"):
            upgrade_project(
                self.root, PROJECT_ROOT, apply=False, force=True
            )

    def test_manifest_allows_unmodified_managed_files_to_upgrade(self) -> None:
        initialize_project(self.root, PROJECT_ROOT)
        with TemporaryDirectory() as template_directory:
            template = Path(template_directory)
            self._copy_upgrade_template(template)
            workflow = template / ".myloop/workflows/default.yaml"
            workflow.write_text(
                workflow.read_text(encoding="utf-8") + "\n",
                encoding="utf-8",
            )

            result = upgrade_project(
                self.root, template, apply=True, force=False
            )

        self.assertEqual(result["status"], "upgraded")
        self.assertIn(
            ".myloop/workflows/default.yaml",
            [entry["path"] for entry in result["updated"]],
        )
        self.assertIsNotNone(result["backup_dir"])

    def test_upgrade_adds_bundled_ponytail_to_existing_workspace(self) -> None:
        initialize_project(self.root, PROJECT_ROOT)
        shutil.rmtree(self.root / ".agents/skills/ponytail")

        plan = upgrade_project(
            self.root, PROJECT_ROOT, apply=False, force=False
        )

        self.assertEqual(plan["status"], "planned")
        self.assertEqual(
            {
                ".agents/skills/ponytail/LICENSE",
                ".agents/skills/ponytail/SKILL.md",
            },
            {entry["path"] for entry in plan["added"]},
        )

        result = upgrade_project(
            self.root, PROJECT_ROOT, apply=True, force=False
        )

        self.assertEqual(result["status"], "upgraded")
        self.assertTrue(
            (self.root / ".agents/skills/ponytail/SKILL.md").is_file()
        )

    def test_legacy_conflict_requires_force_and_is_backed_up(self) -> None:
        initialize_project(self.root, PROJECT_ROOT)
        manifest = self.root / MANIFEST_RELATIVE
        manifest.unlink()
        workflow = self.root / ".myloop/workflows/default.yaml"
        workflow.write_text('{"legacy": true}\n', encoding="utf-8")
        runtime = self.root / ".myloop/state/tasks/existing-task.json"
        runtime.parent.mkdir(parents=True, exist_ok=True)
        runtime.write_text('{"task_id":"existing-task"}\n', encoding="utf-8")

        blocked = upgrade_project(
            self.root, PROJECT_ROOT, apply=True, force=False
        )

        self.assertEqual(blocked["status"], "conflicts")
        self.assertEqual(workflow.read_text(encoding="utf-8"), '{"legacy": true}\n')

        upgraded = upgrade_project(
            self.root, PROJECT_ROOT, apply=True, force=True
        )

        self.assertEqual(upgraded["status"], "upgraded")
        self.assertEqual(
            workflow.read_text(encoding="utf-8"),
            (PROJECT_ROOT / ".myloop/workflows/default.yaml").read_text(
                encoding="utf-8"
            ),
        )
        backup = (
            Path(upgraded["backup_dir"])
            / ".myloop/workflows/default.yaml"
        )
        self.assertEqual(backup.read_text(encoding="utf-8"), '{"legacy": true}\n')
        self.assertTrue(runtime.is_file())

    def test_symlinked_managed_path_is_never_followed_even_with_force(self) -> None:
        outside = Path(self.temporary.name) / "outside"
        outside.mkdir()
        sentinel = outside / "default.yaml"
        sentinel.write_text("outside\n", encoding="utf-8")
        (self.root / ".myloop").mkdir(parents=True)
        (self.root / ".myloop/workflows").symlink_to(outside)

        result = upgrade_project(
            self.root, PROJECT_ROOT, apply=True, force=True
        )

        self.assertEqual(result["status"], "blocked")
        self.assertTrue(result["unsafe"])
        self.assertEqual(sentinel.read_text(encoding="utf-8"), "outside\n")

    def test_symlinked_private_directory_cannot_receive_backups(self) -> None:
        outside = Path(self.temporary.name) / "private-outside"
        outside.mkdir()
        (self.root / ".myloop").mkdir(parents=True)
        (self.root / ".myloop/private").symlink_to(outside)

        with self.assertRaisesRegex(ValidationError, "runtime path"):
            upgrade_project(
                self.root, PROJECT_ROOT, apply=True, force=True
            )

        self.assertEqual(list(outside.iterdir()), [])

    @staticmethod
    def _copy_upgrade_template(target: Path) -> None:
        for relative in UPGRADE_COMPONENTS:
            source = PROJECT_ROOT / relative
            destination = target / relative
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, destination)


if __name__ == "__main__":
    unittest.main()
