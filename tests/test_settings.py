import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from anything_mcp.settings import load_settings


class SettingsTests(unittest.TestCase):
    def test_config_paths_and_cli_overrides_use_their_own_base(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            workspace = root / "workspace"
            workspace.mkdir()
            configured = workspace / "knowledge"
            configured.mkdir()
            (configured / "example.md").write_text("---\ntype: Reference\n---\n", encoding="utf-8")
            override = root / "override"
            override.mkdir()
            config = workspace / "anything-mcp.toml"
            config.write_text(
                'knowledge_dir = "knowledge"\nevents_db = "store/events.sqlite"\n'
                'port = 9911\ntransport = "stdio"\n',
                encoding="utf-8",
            )

            settings = load_settings(config)
            self.assertEqual(config, settings.config_file)
            self.assertEqual(configured, settings.knowledge_dir)
            self.assertEqual(workspace / "store" / "events.sqlite", settings.events_db)
            self.assertEqual(("stdio", 9911), (settings.transport, settings.port))

            def validate(cwd, *args):
                command = [sys.executable, "-m", "anything_mcp", *args, "validate"]
                return json.loads(subprocess.check_output(command, cwd=cwd))["concept_count"]

            self.assertEqual(1, validate(workspace))
            self.assertEqual(1, validate(root, "--config", str(config)))
            self.assertEqual(0, validate(root, "--config", str(config), "--knowledge-dir", "override"))

    def test_rejects_invalid_config(self):
        with tempfile.TemporaryDirectory() as temporary:
            config = Path(temporary) / "anything-mcp.toml"
            config.write_text("port = true\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "port must be an integer"):
                load_settings(config)
            config.write_text("unknown = 1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unknown settings"):
                load_settings(config)
