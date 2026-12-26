import tempfile
import unittest
from pathlib import Path

import yaml

from local_client import LocalClient
from anything_mcp.recordings import import_recording
from anything_mcp.server import create_server


EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


class BrowserTests(unittest.TestCase):
    def test_every_route_refuses_other_hosts_and_origins(self):
        call = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "knowledge_status", "arguments": {}}}
        server = create_server(EXAMPLES / "knowledge")
        with LocalClient(server.streamable_http_app()) as client:
            routes = [route.path for route in client.app.routes]
            self.assertIn("/mcp", routes)
            self.assertIn("/knowledge", routes)
            for path in routes:
                def status(**headers):
                    if path != "/mcp":
                        return client.get(path, headers=headers).status_code
                    accept = {"Accept": "application/json, text/event-stream"}
                    return client.post(path, json=call, headers={**accept, **headers}).status_code

                with self.subTest(path=path):
                    self.assertEqual(421, status(Host="evil.example"))
                    self.assertEqual(421, status(Host="127.0.0.1.evil.example:8088"))
                    self.assertEqual(403, status(Origin="https://example.com"))
                    self.assertEqual(403, status(Origin="null"))
                    self.assertNotIn(status(), (403, 421))
                    self.assertNotIn(status(Host="localhost:8088", Origin="http://localhost:8088"), (403, 421))

    def test_every_page_has_security_headers(self):
        with LocalClient(create_server(EXAMPLES / "knowledge").streamable_http_app()) as client:
            for path in [route.path for route in client.app.routes if route.path != "/mcp"]:
                with self.subTest(path=path):
                    response = client.get(path)
                    self.assertEqual("nosniff", response.headers.get("X-Content-Type-Options"))
                    if response.headers["Content-Type"].startswith("text/html"):
                        policy = response.headers.get("Content-Security-Policy", "")
                        self.assertIn("default-src 'none'", policy)
                        self.assertIn("frame-ancestors 'none'", policy)

    def test_concept_shows_footnotes_tables_and_one_title(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "page.md").write_text(
                "---\ntype: Reference\ntitle: Page title\n---\n\n# Page title\n\nA claim.[^source] Another.[^source]\n\n"
                "| Check | Level |\n| --- | --- |\n| One | MUST |\n\n# Page title again\n\n"
                "[^source]: From [the other page](other.md).\n",
                encoding="utf-8",
            )
            (root / "other.md").write_text("---\ntype: Reference\ntitle: Other\n---\n\n# Different heading\n", encoding="utf-8")
            with LocalClient(create_server(root).streamable_http_app()) as client:
                page = client.get("/knowledge/concept", params={"path": "/page.md"}).text
                self.assertNotIn("[^source]", page)
                self.assertEqual(2, page.count('<a href="#fn1"'))
                self.assertNotIn("1:1]", page)
                self.assertIn('id="fn1"', page)
                footnotes = page.split('class="footnotes"', 1)[1]
                self.assertIn('href="/knowledge/concept?path=%2Fother.md"', footnotes)
                self.assertIn('<div class="table"><table>', page)
                self.assertEqual(1, page.count("<h1>Page title</h1>"))
                self.assertIn("<h1>Page title again</h1>", page)
                self.assertIn("<h1>Different heading</h1>", client.get("/knowledge/concept", params={"path": "/other.md"}).text)

    def test_search_concepts_and_resolve_acp_evidence(self):
        with tempfile.TemporaryDirectory() as temp:
            database = Path(temp) / "events.sqlite"
            import_recording(next((EXAMPLES / "recordings").glob("*.jsonl")), database)
            with LocalClient(create_server(EXAMPLES / "knowledge", events_db=database).streamable_http_app()) as client:
                self.assertIn('href="/knowledge"', client.get("/").text)
                search = client.get("/knowledge", params={"q": "GLB"})
                self.assertIn("2 matches", search.text)
                concept = client.get("/knowledge/concept", params={"path": "/glb-assets.md"})
                self.assertIn('href="/knowledge/concept?path=%2Fvalidate-glb.md"', concept.text)
                related = client.get("/knowledge/concept", params={"path": "/validate-glb.md"})
                self.assertIn("Linked from", related.text)
                playbook = client.get("/knowledge/concept", params={"path": "/check-bundle-health.md"})
                self.assertIn("Cited sources", playbook.text)
                meta = yaml.safe_load((EXAMPLES / "knowledge/check-bundle-health.md").read_text().split("---", 2)[1])
                evidence = client.get("/knowledge/evidence", params={"ref": meta["sources"][0]["resource"]})
                self.assertEqual(200, evidence.status_code)
                self.assertIn("knowledge_status", evidence.text)
                self.assertIn("Recorded output preview", evidence.text)
                self.assertNotIn("source_path", evidence.text)
                self.assertNotIn(str(EXAMPLES), evidence.text)

    def test_graph_groups_directions_and_recenters(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, body in {
                "source": "[Center](center.md)",
                "center": "[Target](target.md)",
                "target": "No outgoing links.",
            }.items():
                (root / f"{name}.md").write_text(
                    f"---\ntype: Reference\ntitle: {name.title()}\n---\n{body}\n",
                    encoding="utf-8",
                )
            with LocalClient(create_server(root).streamable_http_app()) as client:
                concept = client.get("/knowledge/concept", params={"path": "/center.md"})
                self.assertIn('href="/knowledge/graph?path=%2Fcenter.md"', concept.text)
                graph = client.get("/knowledge/graph", params={"path": "/center.md"})
                self.assertEqual(200, graph.status_code)
                incoming, selected = graph.text.split('<div class="graph-current">')
                selected, outgoing = selected.split('<div class="graph-outgoing">')
                self.assertIn('href="/knowledge/graph?path=%2Fsource.md"', incoming)
                self.assertIn("<strong>Center</strong>", selected)
                self.assertIn('href="/knowledge/concept?path=%2Fcenter.md"', selected)
                self.assertIn('href="/knowledge/graph?path=%2Ftarget.md"', outgoing)

                target = client.get("/knowledge/graph", params={"path": "/target.md"})
                self.assertIn('data-outgoing="no"', target.text)
                self.assertIn("<strong>Target</strong>", target.text)
                self.assertIn('href="/knowledge/graph?path=%2Fcenter.md"', target.text)
                missing = client.get("/knowledge/graph", params={"path": "/missing.md"})
                self.assertEqual(404, missing.status_code)

    def test_asset_evidence_links_and_artifact_boundaries(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            knowledge = root / "knowledge"
            knowledge.mkdir()
            (knowledge / "failure.md").write_text(
                "---\ntype: Failure Mode\nfixes: [{run: runs_v7, piece: counter, round: 2}]\n---\n"
                "<script>unsafe()</script>\n",
                encoding="utf-8",
            )
            first = root / "runs_v7/counter/round_1"
            second = root / "runs_v7/counter/round_2"
            first.mkdir(parents=True)
            second.mkdir()
            (first / "checks.md").write_text("failed", encoding="utf-8")
            (second / "checks.md").write_text("passed", encoding="utf-8")
            (second / "program.json").symlink_to(first / "checks.md")

            server = create_server(knowledge, asset_runs_dir=root)
            with LocalClient(server.streamable_http_app()) as client:
                response = client.get("/knowledge/concept", params={"path": "/failure.md"})
                self.assertIn("Before fix", response.text)
                self.assertIn("round=2", response.text)
                self.assertIn("&lt;script&gt;", response.text)
                self.assertNotIn("program.json", response.text)
                params = {"run": "runs_v7", "piece": "counter", "round": "2", "name": "checks.md"}
                artifact = client.get("/knowledge/artifact", params=params)
                self.assertEqual("passed", artifact.text)
                self.assertTrue(artifact.headers["content-type"].startswith("text/plain"))
                for invalid in ({"name": "../checks.md"}, {"piece": "../counter"}, {"name": "program.json"}):
                    self.assertEqual(404, client.get("/knowledge/artifact", params={**params, **invalid}).status_code)

    def test_model_preview_uses_only_the_named_piece_glb(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            knowledge = root / "knowledge"
            knowledge.mkdir()
            (knowledge / "counter.md").write_text(
                "---\ntype: Asset Piece\ntitle: counter\nruns: [{run: runs_v7}]\n---\n",
                encoding="utf-8",
            )
            run = root / "runs_v7/counter"
            run.mkdir(parents=True)
            model_data = b"glTF model fixture"
            (run / "counter.glb").write_bytes(model_data)
            (run / "other.glb").write_bytes(model_data)

            server = create_server(knowledge, asset_runs_dir=root)
            with LocalClient(server.streamable_http_app()) as client:
                concept = client.get("/knowledge/concept", params={"path": "/counter.md"})
                self.assertIn("Preview model", concept.text)
                self.assertIn("/knowledge/preview?", concept.text)
                self.assertNotIn("script-src", concept.headers["content-security-policy"])
                params = {"run": "runs_v7", "piece": "counter"}
                preview = client.get("/knowledge/preview", params={**params, "concept": "/counter.md"})
                self.assertEqual(200, preview.status_code)
                self.assertIn("Back to concept", preview.text)
                self.assertIn("/knowledge/preview.js", preview.text)
                self.assertIn("script-src 'self'", preview.headers["content-security-policy"])
                script = client.get("/knowledge/preview.js")
                self.assertEqual(200, script.status_code)
                self.assertTrue(script.headers["content-type"].startswith("text/javascript"))

                model = client.get("/knowledge/artifact", params={**params, "name": "counter.glb"})
                self.assertEqual("model/gltf-binary", model.headers["content-type"])
                self.assertEqual(model_data, model.content)
                other = client.get("/knowledge/artifact", params={**params, "name": "other.glb"})
                self.assertEqual(404, other.status_code)
                missing = client.get("/knowledge/preview", params={**params, "round": "42"})
                self.assertEqual(404, missing.status_code)

    def test_fix_comparison_requires_both_consecutive_models(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            knowledge = root / "knowledge"
            knowledge.mkdir()
            (knowledge / "failure.md").write_text(
                "---\ntype: Failure Mode\nfixes: [{run: runs_v7, piece: counter, round: 2}]\n---\n",
                encoding="utf-8",
            )
            before = root / "runs_v7/counter/round_1"
            after = root / "runs_v7/counter/round_2"
            before.mkdir(parents=True)
            after.mkdir()
            (before / "counter.glb").write_bytes(b"before")
            (after / "counter.glb").write_bytes(b"after")
            (before / "checks.md").write_text(
                "- attach: 'shelf' should be attached to 'body' (on top), gap 2\n"
                "- facing: planned part 'shelf' must be seen from the front, but shows only back\n"
                "\nBuild: 10 triangles\n\nEach part's extent:\n- shelf: a measurement\n",
                encoding="utf-8",
            )
            (after / "checks.md").write_text(
                "- attach: 'shelf' should be attached to 'body' (on top), gap 1\n"
                "- buried: 'bracket' (4 voxels) is completely inside 'body'\n"
                "\nBuild: 8 triangles\n",
                encoding="utf-8",
            )
            params = {"run": "runs_v7", "piece": "counter", "round": "2", "concept": "/failure.md"}

            with LocalClient(create_server(knowledge, asset_runs_dir=root).streamable_http_app()) as client:
                concept = client.get("/knowledge/concept", params={"path": "/failure.md"})
                self.assertIn("Compare fix", concept.text)
                comparison = client.get("/knowledge/compare", params=params)
                self.assertEqual(200, comparison.status_code)
                self.assertIn("Before · round 1", comparison.text)
                self.assertIn("After · round 2", comparison.text)
                self.assertEqual(2, comparison.text.count('class="model-viewport"'))
                self.assertIn("Back to concept", comparison.text)
                self.assertIn("<strong>1</strong> resolved", comparison.text)
                self.assertIn("<strong>1</strong> still failing", comparison.text)
                self.assertIn("<strong>1</strong> new", comparison.text)
                self.assertIn("gap 1", comparison.text)
                self.assertIn("gap 2", comparison.text)
                self.assertIn("Full check report", comparison.text)
                self.assertNotIn("a measurement", comparison.text)

                (after / "checks.md").write_text("\n\nBuild: 8 triangles\n", encoding="utf-8")
                passing = client.get("/knowledge/compare", params=params)
                self.assertIn("No failures recorded.", passing.text)
                self.assertIn("<strong>2</strong> resolved", passing.text)

                (after / "checks.md").unlink()
                missing_checks = client.get("/knowledge/compare", params=params)
                self.assertIn("Check results are unavailable for this round.", missing_checks.text)
                self.assertNotIn('aria-label="Check changes"', missing_checks.text)

                (before / "counter.glb").unlink()
                concept = client.get("/knowledge/concept", params={"path": "/failure.md"})
                self.assertNotIn("Compare fix", concept.text)
                self.assertIn("Preview model", concept.text)
                self.assertEqual(404, client.get("/knowledge/compare", params=params).status_code)
