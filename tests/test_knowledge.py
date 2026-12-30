import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from starlette.testclient import TestClient

from local_client import LocalClient
from anything_mcp.knowledge import Bundle
from anything_mcp.server import create_server

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "knowledge"


class BundleTests(unittest.TestCase):
    def test_results_show_status_and_put_deprecated_pages_last(self):
        pages = {
            "a-old": "status: deprecated\nsuperseded_by: rules/new.md\n"
                     "verified: {by: Ann, at: 2024-05-01}",
            "rules/new": "status: stable\nstale_after: 2999-01-01\n"
                         "verified:\n  - {by: Ann, at: '2026-01-02'}\n  - {by: Bo, at: 2026-03-04T10:00:00Z}\n  - {by: Cy, at: soon}",
            "rules/stale": "status: draft\nstale_after: '2020-01-01'",
            "rules/plain": "tags: [password]",
            "rules/odd": "status: [draft]\nverified: yes\nstale_after: later\nsuperseded_by: new.md",
        }
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "rules").mkdir()
            for name, fields in pages.items():
                # The deprecated page is the best match for the words.
                title = "Password length password length" if name == "a-old" else name
                (root / f"{name}.md").write_text(
                    f"---\ntype: Rule\ntitle: {title}\n{fields}\n---\nThe password length.\n", encoding="utf-8",
                )
            results = Bundle(root).search("password length")
            json.dumps(results)
            self.assertEqual("/a-old.md", results[-1]["path"])
            self.assertNotIn("/a-old.md", [r["path"] for r in Bundle(root).search("password length", limit=4)])

            keys = ("status", "superseded_by", "verified", "stale_after", "stale")
            shown = {r["path"]: {key: r[key] for key in keys if key in r} for r in results}
            self.assertEqual({"status": "deprecated", "superseded_by": "/rules/new.md",
                              "verified": {"by": "Ann", "at": "2024-05-01"}}, shown["/a-old.md"])
            self.assertEqual({"status": "stable", "verified": {"by": "Bo", "at": "2026-03-04"},
                              "stale_after": "2999-01-01", "stale": False}, shown["/rules/new.md"])
            self.assertEqual({"status": "draft", "stale_after": "2020-01-01", "stale": True}, shown["/rules/stale.md"])
            self.assertEqual({}, shown["/rules/plain.md"])
            self.assertEqual({}, shown["/rules/odd.md"])

            with LocalClient(create_server(root).streamable_http_app()) as client:
                old = client.get("/knowledge/concept", params={"path": "/a-old.md"}).text
                self.assertIn('Use <a href="/knowledge/concept?path=%2Frules%2Fnew.md">rules/new</a> instead', old)
                self.assertIn("Checked by Ann on 2024-05-01", old)
                stale = client.get("/knowledge/concept", params={"path": "/rules/stale.md"}).text
                self.assertIn("<strong>Draft page.</strong>", stale)
                self.assertIn("<strong>Out of date.</strong>", stale)
                self.assertNotIn('role="note"', client.get("/knowledge/concept", params={"path": "/rules/new.md"}).text)
                listing = client.get("/knowledge").text
                self.assertIn('<span class="label">Deprecated</span>', listing)
                self.assertNotIn(">Stable<", listing)
                self.assertIn("<h2>rules</h2>", listing)

                found = client.get("/knowledge", params={"q": "password length"}).text
                self.assertNotIn("<h2>", found)
                positions = [found.index(f"<code>{result['path']}</code>") for result in results]
                self.assertEqual(sorted(positions), positions)

    def test_ignores_non_concepts_and_reads_fresh_edits(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "index.md").write_text("# Index", encoding="utf-8")
            (root / "README.md").write_text("# About this bundle", encoding="utf-8")
            (root / "broken.md").write_text("---\ntitle: Missing type\n---", encoding="utf-8")
            concept = root / "sample.md"
            concept.write_text("---\ntype: Reference\ntags: render\n---\nFern", encoding="utf-8")

            bundle = Bundle(root)
            self.assertEqual(["/broken.md"], [issue["path"] for issue in bundle.issues])
            self.assertEqual(("/sample.md",), tuple(bundle.concepts))
            self.assertEqual(["render"], bundle.search('"render" OR *')[0]["tags"])

            concept.write_text("---\ntype: Playbook\n---\nMoss", encoding="utf-8")
            self.assertEqual([], Bundle(root).search("fern"))
            self.assertEqual("Playbook", Bundle(root).search("moss")[0]["type"])
            with self.assertRaises(ValueError):
                bundle.get("../sample.md")

    def test_folders_nest_and_searches_include_subfolders(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for path in ("loose.md", "town/bench.md", "seahill/wilds/bench.md", "seahill/wilds/trees/pine.md",
                         "seahill/berry/house.md"):
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text("---\ntype: Item\n---\nOak", encoding="utf-8")
            (root / "empty").mkdir()
            (root / ".hidden").mkdir()
            bundle = Bundle(root)
            self.assertEqual({"empty": 0, "seahill": 3, "seahill/berry": 1, "seahill/wilds": 2, "seahill/wilds/trees": 1,
                              "town": 1}, bundle.folders())
            self.assertEqual(["empty", "seahill", "seahill/berry", "seahill/wilds", "seahill/wilds/trees", "town"],
                             list(bundle.folders()))
            self.assertEqual(5, len(bundle.search("oak")))
            self.assertEqual({"/seahill/wilds/bench.md", "/seahill/wilds/trees/pine.md"},
                             {found["path"] for found in bundle.search("oak", folder="seahill/wilds/")})
            self.assertEqual(3, len(bundle.search("oak", folder="seahill")))
            self.assertEqual("seahill/wilds/trees", bundle.search("pine oak", folder="seahill/wilds/trees")[0]["folder"])
            self.assertEqual([], bundle.search("oak", folder="empty"))
            with self.assertRaisesRegex(ValueError, "Folders: empty, seahill, seahill/berry"):
                bundle.search("oak", folder="sea")  # A folder name, not the start of one.

            with LocalClient(create_server(root).streamable_http_app()) as client:
                everything = client.get("/knowledge").text
                for heading in ("Top level", "town", "seahill/wilds", "seahill/wilds/trees"):
                    self.assertIn(f"<h2>{heading}</h2>", everything)
                seahill = client.get("/knowledge", params={"folder": "seahill", "q": "oak"}).text
                self.assertIn("3 matches", seahill)
                self.assertNotIn("<h2>town</h2>", seahill)
                self.assertIn('name="folder" type="hidden" value="seahill"', seahill)
                self.assertIn("5 concepts", client.get("/knowledge", params={"folder": "<gone>"}).text)
                page = client.get("/knowledge/concept", params={"path": "/seahill/wilds/bench.md"}).text
                self.assertIn('folder=seahill">seahill</a> / ', page)
                self.assertIn('folder=seahill%2Fwilds">wilds</a> / ', page)


class StdioTests(unittest.IsolatedAsyncioTestCase):
    async def test_client_can_search_read_and_follow_links(self):
        await asyncio.wait_for(self.check_stdio_tools(), timeout=10)

    async def check_stdio_tools(self):
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "anything_mcp", "--knowledge-dir", str(EXAMPLE), "serve", "--transport", "stdio"],
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as client:
                await client.initialize()
                tools = await client.list_tools()
                self.assertEqual(
                    {"knowledge_folders", "knowledge_search", "knowledge_get", "knowledge_related", "knowledge_status"},
                    {tool.name for tool in tools.tools},
                )
                for tool in tools.tools:
                    self.assertIsNotNone(tool.annotations, tool.name)
                    self.assertIs(tool.annotations.readOnlyHint, True, tool.name)
                    self.assertIs(tool.annotations.destructiveHint, False, tool.name)
                    self.assertIs(tool.annotations.idempotentHint, True, tool.name)
                    self.assertIs(tool.annotations.openWorldHint, False, tool.name)
                status = await client.call_tool("knowledge_status")
                self.assertEqual({"concept_count": 3, "issues": []}, status.structuredContent)
                search = await client.call_tool("knowledge_search", {"query": "GLB"})
                self.assertEqual(2, len(search.structuredContent["results"]))
                concept = await client.call_tool("knowledge_get", {"path": "/glb-assets.md"})
                self.assertIn("type: Reference", concept.structuredContent["markdown"])

                playbook = await client.call_tool("knowledge_get", {"path": "/check-bundle-health.md"})
                self.assertIn("resource: acp://recordings/", playbook.structuredContent["markdown"])

                for path, direction, target in [
                    ("/glb-assets.md", "outgoing", "/validate-glb.md"),
                    ("/validate-glb.md", "incoming", "/glb-assets.md"),
                ]:
                    related = await client.call_tool("knowledge_related", {"path": path})
                    result, = related.structuredContent["results"]
                    self.assertEqual((direction, target), (result["direction"], result["path"]))


class StreamableHttpTests(unittest.TestCase):
    def test_home_page_displays_status_and_config_for_current_port(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "broken<script>.md").write_text("# Missing header", encoding="utf-8")
            config_file = directory / "anything-mcp.toml"
            events_db = directory / "evidence.sqlite"
            server = create_server(directory, port=8767, config_file=config_file, events_db=events_db)
            with TestClient(server.streamable_http_app(), base_url="http://127.0.0.1:8767") as client:
                response = client.get("/")
            response.raise_for_status()
            self.assertEqual("no-store", response.headers["cache-control"])
            self.assertIn("Server running", response.text)
            self.assertIn("http://127.0.0.1:8767/mcp", response.text)
            self.assertIn(".mcp.json", response.text)
            self.assertIn(str(config_file), response.text)
            self.assertIn(str(events_db), response.text)
            self.assertIn("<strong>0</strong> readable concepts", response.text)
            self.assertIn("<strong>1</strong> parsing issues", response.text)
            self.assertIn("broken&lt;script&gt;.md", response.text)

    def test_tool_result_uses_streamable_http(self):
        server = create_server(EXAMPLE)
        with TestClient(server.streamable_http_app(), base_url="http://127.0.0.1:8088") as client:
            response = client.post(
                "/mcp",
                headers={"Accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "knowledge_status", "arguments": {}},
                },
            )
        response.raise_for_status()
        self.assertTrue(response.headers["content-type"].startswith("text/event-stream"))
        self.assertNotIn("mcp-session-id", response.headers)
        replies = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith("data:")]
        reply, = [message for message in replies if message.get("id") == 1]
        self.assertEqual({"concept_count": 3, "issues": []}, reply["result"]["structuredContent"])
