from pathlib import Path
import tempfile
import unittest

from anything_mcp.knowledge import Bundle
from anything_mcp.purge import purge


class PurgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.bundle = Path(temp.name).resolve() / "knowledge"
        (self.bundle / "failures").mkdir(parents=True)
        self.page = self.bundle / "failures/a.md"
        self.page.write_text("---\ntype: Failure Mode\n---\nbody\n", encoding="utf-8")

    def test_preview_changes_nothing(self):
        self.assertFalse(purge(self.bundle)["purged"])
        self.assertTrue(self.page.is_file())
        self.assertEqual([self.bundle], list(self.bundle.parent.iterdir()))

    def test_confirmed_purge_keeps_a_backup_and_leaves_a_usable_empty_bundle(self):
        result = purge(self.bundle, confirmed=True)
        self.assertTrue((Path(result["backup"]) / "failures/a.md").is_file())
        self.assertEqual({}, Bundle(self.bundle).concepts)
        self.assertEqual([], Bundle(self.bundle).search("wheel"))
        self.assertFalse(purge(self.bundle, confirmed=True)["purged"])

    def test_refuses_a_folder_that_is_not_a_bundle(self):
        (self.bundle / "script.py").touch()
        with self.assertRaisesRegex(ValueError, "Refusing"):
            purge(self.bundle, confirmed=True)
        self.assertTrue(self.page.is_file())
