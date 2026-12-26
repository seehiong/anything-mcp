"""Import evidence references from anything-acp's SessionRecorder JSONL."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit


@dataclass(frozen=True)
class ToolCall:
    seq: int
    line: int
    timestamp: str
    turn: int
    server: str
    tool: str
    ok: bool
    duration_ms: int


def require_fields(event: dict, **fields: type) -> None:
    for key, expected in fields.items():
        if type(event.get(key)) is not expected:
            raise ValueError(f"expected {key} to be {expected.__name__}")


def parse_tool_call(event: dict, line: int) -> ToolCall:
    require_fields(
        event, seq=int, ts=str, turn=int, server=str, tool=str, ok=bool, duration_ms=int,
    )
    if event["seq"] < 1:
        raise ValueError("expected a positive tool-call seq")
    return ToolCall(
        event["seq"], line, event["ts"], event["turn"], event["server"],
        event["tool"], event["ok"], event["duration_ms"],
    )


def read_recording(path: Path) -> tuple[str, str, list[ToolCall]]:
    session_id = None
    started_at = ""
    calls = []
    sequences = set()
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
                if not isinstance(event, dict):
                    raise ValueError("expected a JSON object")
                event_type = event.get("type")
                if session_id is None:
                    if event_type != "session_start":
                        raise ValueError("expected a session_start event first")
                    require_fields(event, session_id=str, ts=str)
                    session_id, started_at = event["session_id"], event["ts"]
                    if not session_id.strip() or not started_at.strip():
                        raise ValueError("expected a session ID and timestamp")
                elif event_type == "session_start":
                    raise ValueError("found a second session_start event")
                elif event_type == "tool_call":
                    call = parse_tool_call(event, line_number)
                    if call.seq in sequences:
                        raise ValueError("expected a unique tool-call seq")
                    sequences.add(call.seq)
                    calls.append(call)
                elif event_type != "prompt":
                    raise ValueError("unrecognized recording event type")
            except (ValueError, RecursionError) as exc:
                raise ValueError(f"{path.name}, line {line_number}: {exc}") from None

    if session_id is None:
        raise ValueError(f"{path.name}: recording has no session_start event")
    return session_id, started_at, calls


SCHEMA = """
CREATE TABLE IF NOT EXISTS acp_recordings (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    recording_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    source_path TEXT NOT NULL,
    UNIQUE (session_id, recording_name)
);
CREATE TABLE IF NOT EXISTS acp_tool_calls (
    recording_id INTEGER NOT NULL REFERENCES acp_recordings(id),
    seq INTEGER NOT NULL,
    source_line INTEGER NOT NULL,
    timestamp TEXT NOT NULL,
    turn INTEGER NOT NULL,
    server TEXT NOT NULL,
    tool TEXT NOT NULL,
    ok INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    PRIMARY KEY (recording_id, seq)
);
"""


def import_recording(source: Path, database: Path) -> dict:
    source = source.resolve(strict=True)
    session_id, started_at, calls = read_recording(source)
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db:
        db.execute("PRAGMA foreign_keys = ON")
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        with db:
            existing = db.execute(
                """SELECT id, started_at, source_path FROM acp_recordings
                   WHERE session_id = ? AND recording_name = ?""",
                (session_id, source.name),
            ).fetchone()
            if existing is None:
                cursor = db.execute(
                    """INSERT INTO acp_recordings
                           (session_id, recording_name, started_at, source_path)
                       VALUES (?, ?, ?, ?)""",
                    (session_id, source.name, started_at, str(source)),
                )
                recording_id = cursor.lastrowid
            else:
                recording_id, previous_start, previous_source = existing
                if (started_at, str(source)) != (previous_start, previous_source):
                    raise ValueError(f"{source.name}: recording identity conflicts with an existing import")

            previous_calls = {
                row[0]: row for row in db.execute(
                    """SELECT seq, source_line, timestamp, turn, server, tool, ok, duration_ms
                       FROM acp_tool_calls WHERE recording_id = ?""",
                    (recording_id,),
                )
            }
            new_calls = []
            for call in calls:
                row = (
                    call.seq, call.line, call.timestamp, call.turn, call.server,
                    call.tool, call.ok, call.duration_ms,
                )
                previous = previous_calls.pop(call.seq, None)
                if previous is None:
                    new_calls.append((recording_id, *row))
                elif previous != row:
                    raise ValueError(f"{source.name}: tool call {call.seq} changed since import")
            if previous_calls:
                raise ValueError(f"{source.name}: previously imported tool calls are missing")

            db.executemany(
                """INSERT INTO acp_tool_calls
                       (recording_id, seq, source_line, timestamp, turn, server, tool, ok, duration_ms)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                new_calls,
            )

    return {
        "session_id": session_id,
        "recording": source.name,
        "evidence_prefix": evidence_prefix(session_id, source.name),
        "tool_calls": len(calls),
        "imported": len(new_calls),
    }


def evidence_prefix(session_id: str, recording: str) -> str:
    return f"acp://recordings/{quote(session_id, safe='')}/{quote(recording, safe='')}/"


def show_evidence(reference: str, database: Path, *, include_payload: bool = False) -> dict:
    url = urlsplit(reference)
    parts = url.path.split("/")
    if (url.scheme, url.netloc) != ("acp", "recordings") or len(parts) != 4 or url.query or url.fragment:
        raise ValueError("expected acp://recordings/<session>/<recording>/<seq>")
    session_id, recording, seq_text = (unquote(part) for part in parts[1:])
    if not session_id or not recording or not seq_text.isascii() or not seq_text.isdecimal():
        raise ValueError("expected a session, recording filename, and positive sequence number")
    seq = int(seq_text)
    if not 0 < seq < 2**63:
        raise ValueError("tool-call sequence number is out of range")
    if not database.is_file():
        raise ValueError("Evidence database does not exist. Import the recording first.")

    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        row = db.execute(
            """SELECT source_path, started_at, source_line, timestamp, turn, server, tool, ok, duration_ms
               FROM acp_tool_calls JOIN acp_recordings ON recording_id = id
               WHERE session_id = ? AND recording_name = ? AND seq = ?""",
            (session_id, recording, seq),
        ).fetchone()
    if row is None:
        raise ValueError("Evidence reference was not found. Import the cited recording into this database.")

    path, started_at, line_number, timestamp, turn, server, tool, ok, duration_ms = row
    expected = ToolCall(seq, line_number, timestamp, turn, server, tool, bool(ok), duration_ms)
    event = verify_source(Path(path), session_id, started_at, expected)
    result = {
        "reference": evidence_prefix(session_id, recording) + str(seq),
        "session_id": session_id,
        "recording": recording,
        "source_path": path,
        "source_line": line_number,
        "seq": seq,
        "timestamp": timestamp,
        "turn": turn,
        "server": server,
        "tool": tool,
        "ok": bool(ok),
        "duration_ms": duration_ms,
    }
    if include_payload:
        result["payload"] = {key: event[key] for key in ("arguments", "output_preview", "error") if key in event}
    return result


def verify_source(path: Path, session_id: str, started_at: str, expected: ToolCall) -> dict:
    header = None
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, 1):
            if not line.strip():
                continue
            if header is None:
                header = json.loads(line)
                if (
                    not isinstance(header, dict)
                    or header.get("type") != "session_start"
                    or header.get("session_id") != session_id
                    or header.get("ts") != started_at
                ):
                    raise ValueError(f"{path.name}: recording header does not match the imported session")
            if line_number == expected.line:
                event = json.loads(line)
                if (
                    not isinstance(event, dict)
                    or event.get("type") != "tool_call"
                    or parse_tool_call(event, line_number) != expected
                ):
                    raise ValueError(f"{path.name}, line {line_number}: tool call does not match imported evidence")
                return event
            if line_number > expected.line:
                break
    raise ValueError(f"{path.name}, line {expected.line}: cited tool call is missing")
