from __future__ import annotations

import hashlib
import json
import tomllib
import unittest
from pathlib import Path

import myloop


ROOT = Path(__file__).resolve().parents[1]
PLUGIN_ROOT = ROOT / "plugins" / "myloop"


class PluginDistributionTests(unittest.TestCase):
    def test_plugin_version_matches_python_distribution(self) -> None:
        manifest = json.loads(
            (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(
                encoding="utf-8"
            )
        )
        project = tomllib.loads(
            (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )

        self.assertEqual("myloop", manifest["name"])
        self.assertEqual(project["project"]["version"], manifest["version"])
        self.assertEqual(myloop.__version__, manifest["version"])

    def test_plugin_exposes_every_myloop_role_skill(self) -> None:
        repository_skills = ROOT / ".agents" / "skills"
        plugin_skills = PLUGIN_ROOT / "skills"
        expected_names = {
            path.name
            for path in repository_skills.glob("myloop*")
            if (path / "SKILL.md").is_file()
        }
        actual_names = {
            path.name
            for path in plugin_skills.iterdir()
            if (path / "SKILL.md").is_file()
        }

        self.assertEqual(expected_names, actual_names)
        for name in expected_names:
            source_root = repository_skills / name
            bundled_root = plugin_skills / name
            source_files = {
                path.relative_to(source_root)
                for path in source_root.rglob("*")
                if path.is_file()
            }
            bundled_files = {
                path.relative_to(bundled_root)
                for path in bundled_root.rglob("*")
                if path.is_file()
            }
            self.assertEqual(source_files, bundled_files, name)
            for relative in source_files:
                self.assertEqual(
                    (source_root / relative).read_bytes(),
                    (bundled_root / relative).read_bytes(),
                    f"{name}/{relative}",
                )

    def test_plugin_declares_bundled_mcp_server(self) -> None:
        manifest = json.loads(
            (PLUGIN_ROOT / ".codex-plugin" / "plugin.json").read_text(
                encoding="utf-8"
            )
        )
        mcp_config = json.loads(
            (PLUGIN_ROOT / ".mcp.json").read_text(encoding="utf-8")
        )

        self.assertEqual("./.mcp.json", manifest["mcpServers"])
        self.assertEqual(
            {
                "command": "python3",
                "args": ["mcp_server.py"],
                "cwd": ".",
                "startup_timeout_sec": 10,
                "tool_timeout_sec": 300,
            },
            mcp_config["mcpServers"]["myloop"],
        )

    def test_bundled_payload_matches_repository_sources(self) -> None:
        payload_root = PLUGIN_ROOT / "payload"
        generated = json.loads(
            (payload_root / ".generated.json").read_text(encoding="utf-8")
        )
        expected_files: set[str] = set()
        for component in generated["source_components"]:
            source = ROOT / component
            if source.is_file():
                expected_files.add(component)
                continue
            for path in source.rglob("*"):
                if (
                    path.is_file()
                    and "__pycache__" not in path.parts
                    and path.suffix != ".pyc"
                ):
                    expected_files.add(path.relative_to(ROOT).as_posix())

        self.assertEqual(expected_files, set(generated["files"]))
        for relative, expected_digest in generated["files"].items():
            bundled = payload_root / relative
            source = ROOT / relative
            self.assertTrue(source.is_file(), relative)
            self.assertEqual(
                expected_digest,
                hashlib.sha256(bundled.read_bytes()).hexdigest(),
                relative,
            )
            self.assertEqual(source.read_bytes(), bundled.read_bytes(), relative)

    def test_repository_marketplace_exposes_plugin(self) -> None:
        marketplace = json.loads(
            (
                ROOT / ".agents" / "plugins" / "marketplace.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual("myloop", marketplace["name"])
        self.assertEqual(
            {
                "name": "myloop",
                "source": {
                    "source": "local",
                    "path": "./plugins/myloop",
                },
                "policy": {
                    "installation": "AVAILABLE",
                    "authentication": "ON_INSTALL",
                },
                "category": "Developer Tools",
            },
            marketplace["plugins"][0],
        )


if __name__ == "__main__":
    unittest.main()
