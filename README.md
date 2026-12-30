# anything-mcp

[![M8ven Score](https://m8ven.ai/badge/mcp/seehiong-anything-mcp-ahwgxg?v=74cb05d05d8f16dca656c3ae538e00b1)](https://m8ven.ai/mcp/seehiong-anything-mcp-ahwgxg?s=readme)

A local-first MCP knowledge server for agents. [anything-acp](https://github.com/seehiong/anything-acp)
runs agent sessions and records what happened. anything-mcp gives any MCP client access
to reusable knowledge from a directory of [Open Knowledge Format (OKF) documents](https://github.com/open-knowledge-format/open-knowledge-format/blob/main/SPEC.md).

## How the projects fit together

```mermaid
flowchart LR
    subgraph ACP["anything-acp"]
        session["Agent orchestration and MCP pass-through"] --> recording["Session and tool-call recording"]
    end
    subgraph MCP["anything-mcp"]
        evidence["SQLite evidence references"]
        curate["Planned knowledge extraction and consolidation"]
        bundle["Reviewed OKF documents"] --> retrieval["Search and follow concept links"]
        evidence -.-> curate
        curate -.-> bundle
    end
    recording -->|Opt-in JSONL import| evidence
    retrieval --> client["MCP clients"]
```

The dashed path shows planned automated curation. Today, clients retrieve
hand-curated OKF documents, and a local command resolves their evidence citations.

## Quick start

Requires Python 3.10+ with SQLite FTS5 support. Try it with [anything-kb](https://github.com/seehiong/anything-kb),
a small library of security pages:

```sh
pip install anything-mcp
git clone https://github.com/seehiong/anything-kb
cd anything-kb
anything-mcp --knowledge-dir . serve --port 8767
```

Open `http://127.0.0.1:8767/knowledge` to browse the pages. The MCP endpoint is `http://127.0.0.1:8767/mcp`.
With [uv](https://docs.astral.sh/uv/) there is nothing to install: use `uvx anything-mcp` in place of `anything-mcp`.

### Try it from a checkout

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install .
anything-mcp --knowledge-dir examples/knowledge validate
anything-mcp --knowledge-dir examples/knowledge search "GLB import"
```

### Workspace settings

`anything-mcp` loads `anything-mcp.toml` from the current directory when present.
The one in this checkout serves the bundled example. For your own pages, put a file like
this in your project and run `anything-mcp serve` there.

```toml
knowledge_dir = "knowledge"
events_db = ".anything-mcp/events.sqlite"
transport = "streamable-http"
port = 8088
```

Use `anything-mcp --config /path/to/anything-mcp.toml serve` from another working
directory. Paths in TOML are relative to that file. Command-line paths are
relative to the current working directory and override the corresponding TOML
values. With no settings file, the defaults are `.anything-mcp/knowledge`,
`.anything-mcp/events.sqlite`, Streamable HTTP, and port 8088. The status page
shows the settings file and paths in use. Restart the server to apply settings
changes.

### Connect over Streamable HTTP

To serve a folder without a settings file, name it on the command line.

```sh
anything-mcp --knowledge-dir examples/knowledge serve
```

Open `http://127.0.0.1:8088/` in a browser for the bundle status and ACP setup.
The MCP endpoint is `http://127.0.0.1:8088/mcp`. The server listens on loopback
and streams MCP responses over HTTP. Use `serve --port 8767` to run another bundle
on a separate port.

For anything-acp, add the running endpoint to the workspace's `.mcp.json`.

```json
{
  "mcpServers": {
    "anything-mcp": {
      "type": "http",
      "url": "http://127.0.0.1:8088/mcp"
    }
  }
}
```

### Browse knowledge

Open `http://127.0.0.1:8088/knowledge` to search concepts and follow their
incoming and outgoing links. Choose **View concept graph** on any concept for a
2D view of its immediate neighbors. Click a neighbor to center the graph on it,
or **Open concept** to return to its document and evidence.

An OKF source with an `acp://recordings/` citation
opens the tool-call metadata and its recorded output preview once the cited
recording has been imported into the active evidence database.

Set `asset_runs_dir` to the Asset Agent directory to open its local run reports,
renders, checks, critiques, parameters, and programs from a concept page. The
browser links to artifacts found on disk. A reference with no local artifacts
still shows the run and round it recorded. Where a GLB exists, choose **Preview model**
to rotate, zoom, or reset the view. The preview uses a bundled Three.js viewer and
runs locally in a WebGL2-capable browser. A model with animations plays one
(`idle` first when it has one), and **Animation** picks another or the rest pose. On a fix with GLBs from both the prior
round and the fix round, use **Compare fix** to view them at the same scale.
Drag, scroll, or pinch in either pane to rotate or zoom both. The checks under each
model show which failures cleared, persisted, or appeared between the rounds, with
links to the full reports. Comparisons use the recorded check diagnostics.

### Review pages

Reviewing is off by default. Start the server with your name to mark pages as checked in the browser:

```sh
anything-mcp serve --reviewer "Your name"
```

Or set `reviewer = "Your name"` in `anything-mcp.toml`, then restart the server. The option belongs to one server, so
if you run two, only the one with a reviewer shows the review box. Leave it off for pages that a program writes, since
the program could overwrite your review.

Each page then has a **Review this page** box. Compare the
page with its sources, then choose **I've checked this page**. That sets `status: stable`, adds your name and the date to
`verified`, and sets `stale_after` if you gave a date for the next check. Nothing else in the file changes.

The check also stores a fingerprint of the content. If someone edits the page later, it is shown as **Changed since it
was checked** until a person checks it again. The same happens when `generated.at` is later than the check, which is
OKF's own rule. The fingerprint leaves out `status`, `verified`, `stale_after` and `generated`.

**Copy for AI review** copies the page with instructions for checking it, to paste into an AI that can open its sources.
The AI separates what must be fixed from what is optional, since a reviewer can always suggest more. Approve a page
when it is correct for its purpose, not when it covers everything.

Without a reviewer, the server only reads. The review box isn't an MCP tool, so an agent that only has the tools
can't approve a page. A program that can already reach your files or this port could.

### Group concepts into folders

Folders can nest to any depth, such as a project holding several kits. There is nothing to
register: make a folder and it appears, with 0 concepts until you add some.

```text
knowledge/
└── seahill/
    ├── seahill_wilds/
    │   └── prop_log_bench.md
    └── seahill_strawberry/
        └── prop_strawberry_house.md
```

The browser lists the folders as a tree and can show one at a time. A folder includes its
subfolders, so `seahill` shows both kits above. To search one folder, pass `folder` to
`knowledge_search`, or use the command line:

```sh
anything-mcp search "bench" --folder seahill/seahill_wilds
```

Concepts directly in the knowledge directory stay searchable, and are listed under "Top level".

### Connect over stdio

If your client launches the MCP server as a subprocess, specify `--transport stdio`.
Use absolute paths to the installed executable and the knowledge directory.

```json
{
  "mcpServers": {
    "anything-mcp": {
      "command": "/absolute/path/to/anything-mcp/.venv/bin/anything-mcp",
      "args": [
        "--knowledge-dir",
        "/absolute/path/to/anything-mcp/examples/knowledge",
        "serve",
        "--transport",
        "stdio"
      ]
    }
  }
}
```

| Tool | What it returns |
| --- | --- |
| `knowledge_folders` | Every folder at any depth, and the number of concepts in each, counting subfolders |
| `knowledge_search` | Ranked keyword matches across titles, types, descriptions, tags, and bodies, in one folder or all |
| `knowledge_get` | The complete concept document, including provenance metadata when present |
| `knowledge_related` | Incoming and outgoing Markdown links between concepts |
| `knowledge_status` | The readable concept count and basic parsing issues |

Search results also show what a page says about itself, in the OKF fields below. A field that the page
leaves out is left out of the result. Deprecated pages come after all the others.

| In the page | In a result |
| --- | --- |
| `status: draft`, `stable` or `deprecated` | `status` |
| `superseded_by`, on a deprecated page | `superseded_by`, the path of the page to use instead |
| `verified`, a list of who checked it and when | `verified`, the latest check, and `changed_since_check` if the page has changed since |
| `stale_after`, the date it needs checking by | `stale_after`, and `stale`, which is true from that date |

anything-mcp reports these. It doesn't check that they are right. The browser shows them too.
`draft` is about the page, not the standard or product it describes.

Concept IDs are paths relative to the bundle root, such as `/glb-assets.md`.
Each concept is a Markdown document with YAML frontmatter and a required `type`.
Edit the files directly. The next tool call reads the updated bundle. Search builds
an in-memory FTS5 index on demand, which is intended for small bundles.
Use a separate knowledge directory for each scope you want to expose to a client.
`validate` checks that the server can load the concept files. It performs basic
frontmatter validation.

### Start afresh

Run these from the folder that holds your `anything-mcp.toml`. First preview what would move.
This changes nothing.

```sh
anything-mcp purge
```

Then move the files to a backup and leave an empty bundle:

```sh
anything-mcp purge --yes
```

The output shows the backup path, a `<name>-backup-<time>` folder beside the
bundle. A running server uses the empty bundle on its next request, with no
restart. Imported evidence and run artifacts are not changed. The command
refuses a folder that contains anything other than Markdown files.

To undo, put the backup back in place of the new folder, using the backup name from the output:

```sh
mv knowledge knowledge-after-purge
mv knowledge-backup-20261220_201834 knowledge
```

## From sessions to knowledge

Import a finished JSONL recording created by `anything-acp --record-dir recordings`
or its MCP proxy. Import runs only when you name a file explicitly.

```sh
anything-mcp import-acp /path/to/recordings/20261220_120000_session.jsonl
```

The default evidence store is `.anything-mcp/events.sqlite`. Use
`--events-db /path/to/events.sqlite` to keep evidence for a different project
in its own database. Each reference consists of the ACP session ID, recording
filename, and original tool-call sequence number. The database also keeps the
local source path and line number so a curator can look up the original event.
Both successful and failed calls are recorded as observations.

Prompts, arguments, output previews, and error bodies stay in the original JSONL.
Retain that file at its original path to resolve references. Re-importing the same
file adds only new tool calls. If a resumed session writes a new recording, import
that file separately so its sequence numbers stay distinct. Invalid records or changes to imported metadata
cause the file import to fail without adding observations.

### Verify the example citation

Search for the [bundle health playbook](https://github.com/seehiong/anything-mcp/blob/main/examples/knowledge/check-bundle-health.md).
Its OKF `sources` entry cites a real `knowledge_status` call captured by the
anything-acp MCP proxy against the example bundle.

```sh
anything-mcp --knowledge-dir examples/knowledge search "bundle health"
anything-mcp import-acp examples/recordings/20261220_171511_proxy_cd5263e66b.jsonl
anything-mcp evidence show \
  'acp://recordings/proxy_cd5263e66b/20261220_171511_proxy_cd5263e66b.jsonl/1' \
  --include-payload
```

The final command reads the original JSONL, checks the session header and tool-call
metadata against the database, and returns the cited call's source line. The
optional `--include-payload` flag also prints its stored arguments, response preview,
and error if present. The preview is the recorder's captured text and may be truncated.
The check confirms the reference and its metadata. It does not attest to the claims
in a tool response or detect edits limited to the payload.

To cite your own call, append its `seq` to the `evidence_prefix` printed by
`import-acp`. Use that URI as the `resource` of an OKF `sources` entry and cite its
`id` as a Markdown footnote. Evidence stays separate from the searchable OKF bundle.

## Development

```sh
python -m unittest discover -s tests -v
```

The viewer bundle is checked in so the Python package can serve it offline. To
rebuild it after editing [viewer/preview.js](https://github.com/seehiong/anything-mcp/blob/main/viewer/preview.js):

```sh
cd viewer
npm ci
npm run build
```

## License

anything-mcp is [MIT licensed](https://github.com/seehiong/anything-mcp/blob/main/LICENSE). It includes [three.js](https://threejs.org/) for the model viewer,
also under the [MIT license](https://github.com/seehiong/anything-mcp/blob/main/src/anything_mcp/static/three-LICENSE.txt).
