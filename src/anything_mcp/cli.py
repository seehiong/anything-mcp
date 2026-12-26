"""Command-line entry point."""

import argparse
import json
import sqlite3
from pathlib import Path

from .knowledge import Bundle
from .settings import TRANSPORTS, load_settings


def main() -> int:
    parser = argparse.ArgumentParser(prog="anything-mcp", description="Retrieve knowledge from OKF documents.")
    parser.add_argument("--config", type=Path, help="Settings file (default: ./anything-mcp.toml if present)")
    parser.add_argument("--knowledge-dir", type=Path, help="Override the configured knowledge directory")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Serve knowledge tools over MCP Streamable HTTP or stdio")
    serve.add_argument("--transport", choices=TRANSPORTS, help="Override the configured transport")
    serve.add_argument("--port", type=int, help="Override the configured loopback HTTP port")
    serve.add_argument("--reviewer", help="Your name. Lets you mark pages as checked in the browser")
    commands.add_parser("validate", help="Check that concept files can be loaded")
    search = commands.add_parser("search", help="Search concepts by keyword")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--folder", default="", help="Search only this folder of the bundle and its subfolders")
    purge_command = commands.add_parser("purge", help="Move the knowledge bundle to a backup and start empty")
    purge_command.add_argument("--yes", action="store_true", help="Move the files; without this, only preview")
    import_acp = commands.add_parser("import-acp", help="Import evidence from an anything-acp recording")
    import_acp.add_argument("recording", type=Path)
    import_acp.add_argument("--events-db", type=Path, help="Override the configured evidence database")
    evidence = commands.add_parser("evidence", help="Inspect imported evidence")
    evidence_commands = evidence.add_subparsers(dest="evidence_command", required=True)
    show = evidence_commands.add_parser("show", help="Resolve a citation against its source recording")
    show.add_argument("reference")
    show.add_argument("--events-db", type=Path, help="Override the configured evidence database")
    show.add_argument("--include-payload", action="store_true", help="Print the cited call's original payload")
    args = parser.parse_args()

    try:
        settings = load_settings(args.config)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))

    if args.command in {"import-acp", "evidence"}:
        from .recordings import import_recording, show_evidence

        events_db = args.events_db.expanduser().resolve() if args.events_db is not None else settings.events_db
        try:
            if args.command == "import-acp":
                result = import_recording(args.recording, events_db)
            else:
                result = show_evidence(args.reference, events_db, include_payload=args.include_payload)
        except (OSError, ValueError, sqlite3.Error) as exc:
            parser.error(str(exc))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    directory = args.knowledge_dir.expanduser().resolve() if args.knowledge_dir is not None else settings.knowledge_dir
    if not directory.is_dir():
        parser.error(f"Knowledge directory does not exist: {directory}")

    if args.command == "purge":
        from .purge import purge

        try:
            result = purge(directory, confirmed=args.yes)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 0

    if args.command == "serve":
        from .server import create_server

        transport = args.transport or settings.transport

        if args.port is not None:
            if transport == "stdio":
                serve.error("--port applies only to Streamable HTTP")
            if not 1 <= args.port <= 65535:
                serve.error("--port must be between 1 and 65535")

        create_server(
            directory,
            port=args.port if args.port is not None else settings.port,
            config_file=settings.config_file,
            events_db=settings.events_db,
            asset_runs_dir=settings.asset_runs_dir,
            reviewer=args.reviewer or settings.reviewer,
        ).run(transport=transport)
        return 0

    bundle = Bundle(directory)
    if args.command == "validate":
        print(json.dumps({"concept_count": len(bundle.concepts), "issues": bundle.issues}, indent=2))
        return int(bool(bundle.issues))

    try:
        results = bundle.search(args.query, args.limit, args.folder)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(results, indent=2, ensure_ascii=False))
    return 0
