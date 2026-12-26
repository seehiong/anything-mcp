"""Render the local HTTP status page."""

import json
from html import escape
from pathlib import Path

from .knowledge import Bundle
from .settings import DEFAULT_EVENTS_DB


def render_status_page(
    directory: Path, endpoint: str, config_file: Path | None, events_db: Path | None,
) -> str:
    config_source = escape(str(config_file)) if config_file else "No settings file loaded"
    evidence_path = escape(str(events_db or DEFAULT_EVENTS_DB.resolve()))
    config = json.dumps(
        {"mcpServers": {"anything-mcp": {"type": "http", "url": endpoint}}},
        indent=2,
    )

    try:
        bundle = Bundle(directory)
    except (OSError, ValueError):
        bundle_status = "<p>The knowledge bundle could not be loaded.</p>"
    else:
        issue_count = len(bundle.issues)
        bundle_status = (
            f"<p><strong>{len(bundle.concepts)}</strong> readable concepts · "
            f"<strong>{issue_count}</strong> parsing issues</p>"
        )
        if bundle.issues:
            items = "".join(
                f"<li><code>{escape(issue['path'])}</code> — {escape(issue['reason'])}</li>"
                for issue in bundle.issues
            )
            bundle_status += f"<ul>{items}</ul>"

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>anything-mcp status</title>
  <style>
    :root {{ color-scheme: light dark; font-family: system-ui, sans-serif; line-height: 1.55; }}
    body {{ margin: 0; }}
    main {{ width: min(40rem, calc(100% - 2.5rem)); margin: 3rem auto; }}
    h1 {{ font-size: 2.25rem; margin: 0 0 .2rem; }}
    h2 {{ font-size: 1.2rem; margin: 0 0 .6rem; }}
    p {{ margin: .5rem 0; }}
    section {{ margin-top: 1.75rem; padding-top: 1rem; border-top: 1px solid GrayText; }}
    code {{ overflow-wrap: anywhere; }}
    pre {{ padding: 1rem; overflow: auto; border: 1px solid GrayText; border-radius: .5rem; }}
    pre code {{ overflow-wrap: normal; }}
    dt {{ font-weight: 600; }}
    dd {{ margin: 0 0 .65rem; }}
  </style>
</head>
<body>
  <main>
    <h1>anything-mcp</h1>
    <p>Server running · <code>{escape(endpoint)}</code></p>
    <section>
      <h2>Active settings</h2>
      <dl>
        <dt>Settings file</dt><dd><code>{config_source}</code></dd>
        <dt>Knowledge directory</dt><dd><code>{escape(str(directory))}</code></dd>
        <dt>Evidence database</dt><dd><code>{evidence_path}</code></dd>
      </dl>
    </section>
    <section>
      <h2>Knowledge bundle</h2>
      {bundle_status}
      <p><a href="/knowledge">Browse knowledge</a></p>
    </section>
    <section>
      <h2>Connect anything-acp</h2>
      <p>Add this server to <code>.mcp.json</code> in your ACP workspace.
        If the file already lists servers, add <code>anything-mcp</code>
        under the existing <code>mcpServers</code> entry.</p>
      <pre><code>{escape(config)}</code></pre>
      <p>Start a new ACP session in that workspace so it loads the configuration.</p>
    </section>
  </main>
</body>
</html>"""
