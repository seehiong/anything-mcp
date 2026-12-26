import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

from anything_mcp.recordings import import_recording, show_evidence

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        directory = Path(self.temporary.name)
        playbook = (EXAMPLES / "knowledge" / "check-bundle-health.md").read_text(encoding="utf-8")
        frontmatter = yaml.safe_load(playbook.split("---", 2)[1])
        self.reference = frontmatter["sources"][0]["resource"]
        filename = unquote(urlsplit(self.reference).path.split("/")[2])
        self.recording = directory / filename
        self.recording.write_bytes((EXAMPLES / "recordings" / filename).read_bytes())
        self.db = directory / "events.sqlite"

    def cli(self, *args):
        result = subprocess.check_output(
            [sys.executable, "-m", "anything_mcp", *args, "--events-db", str(self.db)],
            text=True,
        )
        return json.loads(result)

    def test_resolve_playbook_citation_from_original_proxy_capture(self):
        imported = self.cli("import-acp", str(self.recording))
        self.assertEqual(self.reference, imported["evidence_prefix"] + "1")
        evidence = self.cli("evidence", "show", self.reference)
        self.assertEqual(("knowledge_status", 2, True), (
            evidence["tool"], evidence["source_line"], evidence["ok"],
        ))
        self.assertNotIn("payload", evidence)
        full = self.cli("evidence", "show", self.reference, "--include-payload")
        self.assertEqual({"concept_count": 2, "issues": []}, json.loads(full["payload"]["output_preview"]))

    def test_missing_database_and_changed_source_fail(self):
        with self.assertRaisesRegex(ValueError, "Import the recording first"):
            show_evidence(self.reference, self.db)
        self.assertFalse(self.db.exists())

        import_recording(self.recording, self.db)
        contents = self.recording.read_text(encoding="utf-8")
        self.recording.write_text(contents.replace("knowledge_status", "different_tool"), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not match imported evidence"):
            show_evidence(self.reference, self.db)
