import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from html import unescape
from pathlib import Path

import yaml

from local_client import LocalClient
from anything_mcp.knowledge import Bundle
from anything_mcp.review import fingerprint, record_review
from anything_mcp.server import create_server

PAGE = """---
type: Rule
title: "A: rule"  # Keep this comment.
status: draft
verified:
- by: Ann
  at: 2025-01-02
tags: [one, two]
sources:
  - id: s
    resource: https://example.com
---

# A: rule

status: draft in the body stays. </textarea><script>alert(1)</script>
"""


class ReviewTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.file = self.root / "rule.md"
        self.file.write_text(PAGE, encoding="utf-8")

    def review(self, action="checked", **fields):
        record_review(self.root, "/rule.md", action, **{"by": 'Bo "B": x', "seen": fingerprint(self.file),
                                                        "now": datetime(2026, 12, 26, 7, tzinfo=timezone(timedelta(hours=8))), **fields})

    def test_changes_only_the_review_fields(self):
        self.review(check_again="2027-12-26")
        text = self.file.read_text(encoding="utf-8")
        meta = yaml.safe_load(text.split("---")[1])
        self.assertEqual("stable", meta["status"])
        self.assertEqual("2027-12-26", meta["stale_after"])
        self.assertEqual([("Ann", "2025-01-02"), ('human:Bo "B": x', "2026-12-26T07:00:00+08:00")],
                         [(entry["by"], str(entry["at"])) for entry in meta["verified"]])
        self.assertIn('title: "A: rule"  # Keep this comment.\n', text)
        self.assertIn("sources:\n  - id: s\n    resource: https://example.com\n", text)
        self.assertEqual(PAGE.split("---\n", 2)[2], text.split("---\n", 2)[2])

        self.review()  # A new check without a date clears the old one.
        self.assertNotIn("stale_after", self.file.read_text(encoding="utf-8"))
        self.review("draft")
        self.assertIn("\nstatus: draft\n", self.file.read_text(encoding="utf-8").split("---")[1])

    def test_says_when_a_page_changed_after_its_check(self):
        def standing():
            return Bundle(self.root).get("/rule.md").standing()

        def edit(old, new):
            text = self.file.read_text(encoding="utf-8")
            self.assertEqual(1, text.count(old))
            self.file.write_text(text.replace(old, new), encoding="utf-8")

        self.review(check_again="2999-01-01")
        self.assertEqual({"by": 'human:Bo "B": x', "at": "2026-12-26"}, standing()["verified"])
        self.assertNotIn("changed_since_check", standing())
        edit("2999-01-01", "2999-02-02")  # Review fields and line endings are not the content.
        self.file.write_bytes(self.file.read_bytes().replace(b"\n", b"\r\n"))
        self.assertNotIn("changed_since_check", standing())

        for old, new in (("in the body stays", "in the body changed"), ("resource: https://example.com", "resource: https://example.org")):
            with self.subTest(old=old):
                edit(old, new)
                self.assertTrue(standing()["changed_since_check"])  # Ann's older check doesn't hide this.
                self.review()
                self.assertNotIn("changed_since_check", standing())

    def test_shows_a_changed_page_in_the_browser_and_search(self):
        self.file.write_text(PAGE.replace("verified:\n- by: Ann\n  at: 2025-01-02\n", ""), encoding="utf-8")
        self.review()
        checked = self.file.read_text(encoding="utf-8")
        with LocalClient(create_server(self.root).streamable_http_app()) as client:
            show = lambda: client.get("/knowledge/concept", params={"path": "/rule.md"}).text
            self.assertIn("Checked by Bo", show())
            self.assertEqual("", Bundle(self.root).get("/rule.md").warning())
            for changed in (checked + "\nMore.\n", checked.replace("tags:", 'generated: { by: a/b, at: "2026-12-27" }\ntags:')):
                self.file.write_text(changed, encoding="utf-8")
                self.assertIn("Changed since it was checked.", show())
                self.assertNotIn("<small>Checked by", show())
                self.assertIn("Changed since check", client.get("/knowledge").text)
                self.assertTrue(Bundle(self.root).search("rule")[0]["changed_since_check"])
                self.assertIn("changed after its last check on 2026-12-26", Bundle(self.root).get("/rule.md").warning())

    def test_keeps_windows_line_endings(self):
        self.file.write_bytes(PAGE.replace("\n", "\r\n").encode())
        self.review()
        self.assertEqual(b"", self.file.read_bytes().replace(b"\r\n", b"").translate(None, bytes(set(range(256)) - {10})))

    def test_refuses_what_it_cannot_record_safely(self):
        for problem in ({"by": " "}, {"by": "a\nstatus: x"}, {"seen": "old"}, {"check_again": "soon"},
                        {"check_again": "2026-12-26"}, {"action": "deprecated"}):
            with self.subTest(problem=problem), self.assertRaises(ValueError):
                self.review(**problem)
        with self.assertRaises(ValueError):
            record_review(self.root, "/../rule.md", "checked", "Bo", "")
        self.assertEqual(PAGE, self.file.read_text(encoding="utf-8"))

    def test_form_is_off_by_default_and_only_accepts_its_own_site(self):
        with LocalClient(create_server(self.root).streamable_http_app()) as client:
            self.assertNotIn("script-src", client.get("/knowledge/concept", params={"path": "/rule.md"}).headers["Content-Security-Policy"])
            self.assertNotIn("Review this page", client.get("/knowledge/concept", params={"path": "/rule.md"}).text)
            self.assertEqual(404, client.post("/knowledge/review").status_code)

        with LocalClient(create_server(self.root, reviewer="Bo").streamable_http_app()) as client:
            opened = client.get("/knowledge/concept", params={"path": "/rule.md"}).text
            self.assertIn("Review this page", opened)
            form = {"path": "/rule.md", "action": "checked", "by": "Bo", "seen": fingerprint(self.file)}
            self.assertIn(form["seen"], opened)
            copied = unescape(opened.split('aria-label="Text for AI review">', 1)[1].split("</textarea>", 1)[0])
            self.assertIn("===== PAGE START: /rule.md =====\n" + PAGE.strip() + "\n===== PAGE END", copied)
            self.assertIn("newer version", copied)
            self.assertIn("Ready to approve", copied)
            for headers in ({}, {"Origin": "https://example.com"}, {"Origin": "null"}, {"Origin": "http://127.0.0.1:9999"},
                            {"Origin": "http://evil.example", "Host": "evil.example"}):
                with self.subTest(headers=headers):
                    self.assertIn(client.post("/knowledge/review", data=form, headers=headers).status_code, (403, 421))
            self.assertEqual(PAGE, self.file.read_text(encoding="utf-8"))

            own = {"Origin": "http://127.0.0.1:8088"}
            saved = client.post("/knowledge/review", data=form, headers=own)
            self.assertEqual(200, saved.status_code)
            self.assertIn("Checked by Bo on", saved.text)
            self.assertEqual(400, client.post("/knowledge/review", data=form, headers=own).status_code)  # It changed since.
            self.assertEqual(413, client.post("/knowledge/review", content=b"x" * 20_000, headers=own).status_code)


if __name__ == "__main__":
    unittest.main()
