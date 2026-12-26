"""Workspace settings for the MCP server and evidence commands."""

from dataclasses import dataclass
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


CONFIG_NAME = "anything-mcp.toml"
DEFAULT_KNOWLEDGE_DIR = Path(".anything-mcp/knowledge")
DEFAULT_EVENTS_DB = Path(".anything-mcp/events.sqlite")
DEFAULT_HTTP_PORT = 8088
TRANSPORTS = ("streamable-http", "stdio")


@dataclass(frozen=True)
class Settings:
    knowledge_dir: Path
    events_db: Path
    transport: str
    port: int
    config_file: Path | None
    asset_runs_dir: Path | None = None
    reviewer: str | None = None


def load_settings(config: Path | None = None) -> Settings:
    config_file = (config or Path(CONFIG_NAME)).expanduser().resolve()
    if config is None and not config_file.exists():
        return Settings(
            DEFAULT_KNOWLEDGE_DIR.resolve(), DEFAULT_EVENTS_DB.resolve(),
            TRANSPORTS[0], DEFAULT_HTTP_PORT, None,
        )

    with config_file.open("rb") as source:
        data = tomllib.load(source)

    unknown = data.keys() - {"knowledge_dir", "events_db", "transport", "port", "asset_runs_dir", "reviewer"}
    if unknown:
        raise ValueError(f"{config_file}: unknown settings: {', '.join(sorted(unknown))}")

    paths = {}
    defaults = {"knowledge_dir": str(DEFAULT_KNOWLEDGE_DIR), "events_db": str(DEFAULT_EVENTS_DB)}
    if "asset_runs_dir" in data:
        defaults["asset_runs_dir"] = None
    for key, default in defaults.items():
        value = data.get(key, default)
        if not isinstance(value, str) or not value.strip() or "\0" in value:
            raise ValueError(f"{config_file}: {key} must be a nonempty path string")
        paths[key] = (config_file.parent / Path(value).expanduser()).resolve()

    transport = data.get("transport", TRANSPORTS[0])
    if transport not in TRANSPORTS:
        raise ValueError(f"{config_file}: transport must be streamable-http or stdio")
    port = data.get("port", DEFAULT_HTTP_PORT)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError(f"{config_file}: port must be an integer between 1 and 65535")

    reviewer = data.get("reviewer")
    if reviewer is not None and (not isinstance(reviewer, str) or not reviewer.strip()):
        raise ValueError(f"{config_file}: reviewer must be a name")

    return Settings(
        paths["knowledge_dir"], paths["events_db"], transport, port, config_file,
        asset_runs_dir=paths.get("asset_runs_dir"), reviewer=reviewer,
    )
