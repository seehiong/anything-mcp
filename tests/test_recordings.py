import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from anything_mcp.recordings import import_recording


class RecordingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "20261220_120000_session.jsonl"
        self.db = root / "events.sqlite"
        self.header = {"type": "session_start", "session_id": "session", "ts": "2026-12-20T04:00:00Z"}
        self.prompt = {"type": "prompt", "turn": 1, "text": "PRIVATE"}
        self.call = {
            "type": "tool_call", "seq": 1, "turn": 1, "ts": "2026-12-20T04:00:01Z",
            "server": "assets", "tool": "inspect", "ok": False, "duration_ms": 20,
            "arguments": {"token": "PRIVATE"}, "output_preview": "PRIVATE", "error": "PRIVATE",
        }

    def write(self, *events):
        self.source.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")

    def test_import_linkage_retry_and_append(self):
        self.write(self.header, self.prompt, self.call)
        self.assertEqual(1, import_recording(self.source, self.db)["imported"])
        self.assertEqual(0, import_recording(self.source, self.db)["imported"])
        self.write(self.header, self.prompt, self.call, {**self.call, "seq": 2, "ok": True})
        self.assertEqual(1, import_recording(self.source, self.db)["imported"])
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute(
                """SELECT session_id, recording_name, source_path, seq, source_line, ok
                   FROM acp_tool_calls JOIN acp_recordings ON recording_id = id ORDER BY seq"""
            ).fetchall()
            self.assertEqual([
                ("session", self.source.name, str(self.source), 1, 3, 0),
                ("session", self.source.name, str(self.source), 2, 4, 1),
            ], rows)
        self.assertNotIn(b"PRIVATE", self.db.read_bytes())

    def test_invalid_and_changed_calls_do_not_partially_import(self):
        self.write(self.header, self.call, self.call)
        with self.assertRaisesRegex(ValueError, "line 3"):
            import_recording(self.source, self.db)
        self.assertFalse(self.db.exists())

        self.write(self.header, self.call)
        import_recording(self.source, self.db)
        self.write(self.header, {**self.call, "seq": 2}, {**self.call, "tool": "different"})
        with self.assertRaisesRegex(ValueError, "changed"):
            import_recording(self.source, self.db)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual([(1, "inspect")], db.execute("SELECT seq, tool FROM acp_tool_calls").fetchall())

    def test_multiple_recordings_in_one_session_have_separate_sequences(self):
        self.write(self.header, self.call)
        import_recording(self.source, self.db)
        self.source = self.source.with_name("20261220_120010_session.jsonl")
        self.write(self.header, self.call)
        self.assertEqual(1, import_recording(self.source, self.db)["imported"])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual([(1,), (1,)], db.execute("SELECT seq FROM acp_tool_calls").fetchall())
