from __future__ import annotations

import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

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

    def test_init_records_managed_files_without_overwriting_project_files(self) -> None:
        self.root.mkdir()
        agents = self.root / "AGENTS.md"
        agents.write_text("project instructions\n", encoding="utf-8")

        result = initialize_project(self.root, PROJECT_ROOT)

        self.assertEqual(result["status"], "initialized")
        self.assertEqual(agents.read_text(encoding="utf-8"), "project instructions\n")
        self.assertTrue((self.root / MANIFEST_RELATIVE).is_file())
        self.assertTrue(
            (self.root / "ai-development-harness-master-prompt-ko.md").is_file()
        )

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
