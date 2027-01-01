"""MCP tools for a single OKF bundle."""

from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecurityMiddleware, TransportSecuritySettings
from mcp.types import ToolAnnotations
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from .browser import (
    anchor, browse, compare_models, html_page, open_acp_evidence, open_artifact, open_concept, open_graph,
    open_model_preview, page, url,
)
from .knowledge import Bundle
from .review import record_review
from .settings import DEFAULT_EVENTS_DB, DEFAULT_HTTP_PORT
from .status_page import render_status_page


class LocalRequestsOnly:
    """Refuse requests for another host or from another website, on every route.

    The SDK checks only /mcp. Without this, a website could read the other pages by DNS rebinding.
    """

    def __init__(self, app: ASGIApp, settings: TransportSecuritySettings | None):
        self.app = app
        self.security = TransportSecurityMiddleware(settings)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            refusal = await self.security.validate_request(Request(scope))
            if refusal is not None:
                await refusal(scope, receive, send)
                return
        await self.app(scope, receive, send)


class KnowledgeServer(FastMCP):
    def streamable_http_app(self) -> Starlette:
        app = super().streamable_http_app()
        app.add_middleware(LocalRequestsOnly, settings=self.settings.transport_security)
        return app


def create_server(
    directory: Path,
    *,
    port: int = DEFAULT_HTTP_PORT,
    config_file: Path | None = None,
    events_db: Path | None = None,
    asset_runs_dir: Path | None = None,
    reviewer: str | None = None,
) -> FastMCP:
    server = KnowledgeServer(
        "anything-mcp",
        instructions="Retrieve reference material from a local OKF bundle.",
        host="127.0.0.1",
        port=port,
        stateless_http=True,
    )
    @server.custom_route("/", methods=["GET"])
    async def status_page(_request: Request) -> HTMLResponse:
        endpoint = f"http://{server.settings.host}:{server.settings.port}{server.settings.streamable_http_path}"
        html = await run_in_threadpool(render_status_page, directory, endpoint, config_file, events_db)
        return html_page(html)

    @server.custom_route("/knowledge", methods=["GET"])
    async def knowledge_browser(request: Request) -> HTMLResponse:
        query = request.query_params.get("q", "").strip()
        folder = request.query_params.get("folder", "")
        review_only = request.query_params.get("review") == "1"
        return await run_in_threadpool(browse, directory, query, folder, review_only)

    @server.custom_route("/knowledge/concept", methods=["GET"])
    async def concept_page(request: Request) -> HTMLResponse:
        return await run_in_threadpool(
            open_concept, directory, request.query_params.get("path", ""), asset_runs_dir, reviewer,
        )

    if reviewer:
        # The only route that writes. It is not an MCP tool, so a model that only has the tools can't approve a page.
        @server.custom_route("/knowledge/review", methods=["POST"])
        async def review_page(request: Request) -> Response:
            if request.headers.get("origin") != f"http://{request.headers.get('host')}":
                return page("Review not saved", "<p>Reviews are only accepted from this site's own form.</p>", status=403)
            body = b""
            async for chunk in request.stream():
                body += chunk
                if len(body) > 10_000:
                    return page("Review not saved", "<p>The form is too large.</p>", status=413)
            form = {key: values[0] for key, values in parse_qs(body.decode("utf-8", "replace")).items()}
            path = form.get("path", "")
            try:
                await run_in_threadpool(
                    record_review, directory, path, form.get("action", ""), form.get("by", ""),
                    form.get("seen", ""), form.get("check_again", ""),
                )
            except (OSError, ValueError) as exc:
                reason = str(exc) if isinstance(exc, ValueError) else "The file could not be written."
                back = anchor(url("/knowledge/concept", path=path), "Back to the page")
                return page("Review not saved", f"<p>{escape(reason)}</p><p>{back}</p>", status=400)
            return RedirectResponse(url("/knowledge/concept", path=path), status_code=303)

    @server.custom_route("/knowledge/graph", methods=["GET"])
    async def graph_page(request: Request) -> HTMLResponse:
        return await run_in_threadpool(open_graph, directory, request.query_params.get("path", ""))

    @server.custom_route("/knowledge/evidence", methods=["GET"])
    async def evidence_page(request: Request) -> HTMLResponse:
        return await run_in_threadpool(
            open_acp_evidence, request.query_params.get("ref", ""), events_db or DEFAULT_EVENTS_DB,
        )

    @server.custom_route("/knowledge/artifact", methods=["GET"])
    async def artifact_page(request: Request) -> Response:
        params = request.query_params
        return await run_in_threadpool(
            open_artifact, asset_runs_dir, params.get("run", ""), params.get("piece", ""),
            params.get("round", ""), params.get("name", ""),
        )

    @server.custom_route("/knowledge/preview", methods=["GET"])
    async def preview_page(request: Request) -> HTMLResponse:
        params = request.query_params
        return await run_in_threadpool(
            open_model_preview, asset_runs_dir, params.get("run", ""), params.get("piece", ""),
            params.get("round", ""), params.get("concept", ""),
        )

    @server.custom_route("/knowledge/compare", methods=["GET"])
    async def comparison_page(request: Request) -> HTMLResponse:
        params = request.query_params
        return await run_in_threadpool(
            compare_models, asset_runs_dir, params.get("run", ""), params.get("piece", ""),
            params.get("round", ""), params.get("concept", ""),
        )

    @server.custom_route("/knowledge/preview.js", methods=["GET"])
    async def preview_script(_request: Request) -> FileResponse:
        return FileResponse(
            Path(__file__).with_name("static") / "preview.js", media_type="text/javascript",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @server.custom_route("/knowledge/copy.js", methods=["GET"])
    async def copy_script(_request: Request) -> FileResponse:
        return FileResponse(
            Path(__file__).with_name("static") / "copy.js", media_type="text/javascript",
            headers={"X-Content-Type-Options": "nosniff"},
        )

    read_only = ToolAnnotations(
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )

    @server.tool(annotations=read_only)
    def knowledge_folders() -> dict[str, Any]:
        """List the bundle's folders at every depth, such as "seahill" and "seahill/seahill_wilds".

        Each count includes the concepts in its subfolders.
        """
        return {"folders": [{"folder": name, "concepts": count} for name, count in Bundle(directory).folders().items()]}

    @server.tool(annotations=read_only)
    def knowledge_search(query: str, limit: int = 10, folder: str = "") -> dict[str, Any]:
        """Search concept titles, types, tags, descriptions, and bodies by keyword.

        Name a folder from knowledge_folders to search only it and its subfolders. Leave it empty to search everything.

        A result shows what its page says about itself: status (draft, stable or deprecated), superseded_by, who
        verified it and when, and whether it is stale. changed_since_check means that nobody has checked the page as it
        is now. Deprecated pages come last. Use the superseded_by page instead, and tell the user when an answer rests
        on a draft, stale, changed or deprecated page.
        """
        return {"results": Bundle(directory).search(query, limit, folder)}

    @server.tool(annotations=read_only)
    def knowledge_get(path: str) -> dict[str, Any]:
        """Read an OKF concept by its bundle-relative path, including frontmatter.

        If the result has a warning, pass it on to the user with your answer.
        """
        concept = Bundle(directory).get(path)
        warning = concept.warning()
        return {**({"warning": warning} if warning else {}), **concept.summary(), "markdown": concept.markdown}

    @server.tool(annotations=read_only)
    def knowledge_related(path: str) -> dict[str, Any]:
        """Find concepts linked to or from the given concept."""
        return {"results": Bundle(directory).related(path)}

    @server.tool(annotations=read_only)
    def knowledge_status() -> dict[str, Any]:
        """Count readable concepts and report files with invalid frontmatter."""
        bundle = Bundle(directory)
        return {"concept_count": len(bundle.concepts), "issues": bundle.issues}

    return server
