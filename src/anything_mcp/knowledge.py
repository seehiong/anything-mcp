"""Read an OKF bundle and build a disposable search and link index."""

from __future__ import annotations

import hashlib
import posixpath
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml
from markdown_it import MarkdownIt


def timestamp(value: object) -> datetime | None:
    """An OKF timestamp: a date-time, or a date, which is the start of that day in UTC. YAML may have parsed it."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    elif isinstance(value, date) and not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day)
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def set_field(lines: list[str], key: str, new: list[str]) -> list[str]:
    """Replace a top-level field, with any lines nested under it, or add it at the end."""
    start = next((i for i, line in enumerate(lines) if re.match(rf"{key}\s*:", line)), None)
    if start is None:
        return lines + new
    end = start + 1
    while end < len(lines) and re.match(r"\s|-\s|$", lines[end]):
        end += 1
    return lines[:start] + new + lines[end:]


CONTENT_KEY = "x-anything-mcp-content"  # Kept in a check: the fingerprint of the content that was checked.


def content_fingerprint(markdown: str) -> str:
    """A fingerprint of what a reviewer reads: everything but the fields about the review and who wrote the page."""
    lines = markdown.splitlines()
    end = lines.index("---", 1)
    front = lines[1:end]
    for key in ("status", "verified", "stale_after", "generated"):
        front = set_field(front, key, [])
    return "sha256:" + hashlib.sha256("\n".join([*front, *lines[end:]]).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Concept:
    path: str
    kind: str
    title: str
    description: str
    tags: tuple[str, ...]
    markdown: str
    body: str
    metadata: dict

    @property
    def folder(self) -> str:
        """The folder that holds this concept, such as "seahill/seahill_wilds". Empty at the bundle root."""
        return self.path.rpartition("/")[0].lstrip("/")

    def is_in(self, folder: str) -> bool:
        """Whether the concept is in this folder or one of its subfolders. Everything is in ""."""
        return not folder or self.folder == folder or self.folder.startswith(folder + "/")

    @property
    def deprecated(self) -> bool:
        return self.metadata.get("status") == "deprecated"

    def still_applies(self, check: dict, at: datetime) -> bool:
        """Whether the page is unchanged since this check, by OKF's rule on dates and by our own fingerprint."""
        generated = self.metadata.get("generated")
        changed = timestamp(generated.get("at")) if isinstance(generated, dict) else None
        if changed and at < changed:
            return False
        return CONTENT_KEY not in check or check[CONTENT_KEY] == content_fingerprint(self.markdown)

    def standing(self) -> dict:
        """What the page says about how far to trust it. Anything it doesn't say is left out, not guessed."""
        found = {}
        status = self.metadata.get("status")
        if isinstance(status, str) and status.strip():
            found["status"] = status.strip()
        replacement = self.metadata.get("superseded_by")
        if self.deprecated and isinstance(replacement, str):
            found["superseded_by"] = link_target(self.path, replacement) or replacement

        checks = self.metadata.get("verified")
        checks = [checks] if isinstance(checks, dict) else checks if isinstance(checks, list) else []
        dated = [(at, check) for check in checks if isinstance(check, dict)
                 and isinstance(check.get("by"), str) and (at := timestamp(check.get("at")))]
        if dated:
            at, check = max(reversed(dated), key=lambda item: item[0])  # The last one listed, if two have the same date.
            found["verified"] = {"by": check["by"], "at": at.date().isoformat()}
            if not self.still_applies(check, at):
                found["changed_since_check"] = True

        if stale_after := timestamp(self.metadata.get("stale_after")):
            found["stale_after"] = stale_after.date().isoformat()
            found["stale"] = stale_after <= datetime.now(timezone.utc)
        return found

    def warning(self) -> str:
        """In plain words, why an answer shouldn't rest on this page without saying so. Empty if there is no reason."""
        standing = self.standing()
        reasons = []
        if self.deprecated:
            replacement = standing.get("superseded_by")
            reasons.append("This page is deprecated." + (f" Use {replacement} instead." if replacement else ""))
        elif standing.get("status") == "draft":
            reasons.append("This page is a draft that nobody has approved.")
        if standing.get("changed_since_check"):
            reasons.append(f"This page was changed after its last check on {standing['verified']['at']}. "
                           "Nobody has checked it as it is now.")
        if standing.get("stale"):
            reasons.append(f"This page is out of date. It was due for a check by {standing['stale_after']}.")
        return " ".join(reasons)

    def summary(self) -> dict:
        return {
            "path": self.path,
            "folder": self.folder,
            "type": self.kind,
            "title": self.title,
            "description": self.description,
            "tags": list(self.tags),
            **self.standing(),
        }


def read_concept(root: Path, path: Path) -> Concept:
    markdown = path.read_text(encoding="utf-8")
    lines = markdown.splitlines()
    if not lines or lines[0] != "---":
        raise ValueError("expected YAML frontmatter")

    try:
        end = lines.index("---", 1)
    except ValueError:
        raise ValueError("unclosed YAML frontmatter") from None

    metadata = yaml.safe_load("\n".join(lines[1:end]))
    if not isinstance(metadata, dict):
        raise ValueError("expected a frontmatter mapping")

    kind = metadata.get("type")
    if not isinstance(kind, str) or not kind.strip():
        raise ValueError("expected a nonempty type string")

    title = metadata.get("title")
    description = metadata.get("description")
    raw_tags = metadata.get("tags")
    if isinstance(raw_tags, str):
        raw_tags = [raw_tags]
    tags = tuple(tag for tag in raw_tags if isinstance(tag, str)) if isinstance(raw_tags, list) else ()
    return Concept(
        path="/" + path.relative_to(root).as_posix(),
        kind=kind,
        title=title if isinstance(title, str) and title.strip() else path.stem,
        description=description if isinstance(description, str) else "",
        tags=tags,
        markdown=markdown,
        body="\n".join(lines[end + 1:]),
        metadata=metadata,
    )


def link_target(source: str, href: str) -> str | None:
    try:
        url = urlsplit(href)
    except ValueError:
        return None
    if url.scheme or url.netloc or not url.path:
        return None

    target = unquote(url.path)
    if not target.startswith("/"):
        target = posixpath.join(posixpath.dirname(source).lstrip("/"), target)
    target = posixpath.normpath(target.lstrip("/"))
    if target in {".", ".."} or target.startswith("../"):
        return None
    return "/" + target


NOT_CONCEPTS = {"index.md", "log.md", "README.md"}  # Listings and notes about the bundle, not concepts.


class Bundle:
    """A fresh snapshot of a local bundle for each operation."""

    def __init__(self, directory: Path):
        self.directory = directory.resolve()
        self.concepts: dict[str, Concept] = {}
        self.issues: list[dict[str, str]] = []

        if not self.directory.is_dir():
            raise ValueError(f"Knowledge directory does not exist: {self.directory}")

        for path in sorted(self.directory.rglob("*.md")):
            relative = path.relative_to(self.directory)
            if path.name in NOT_CONCEPTS or any(part.startswith(".") for part in relative.parts):
                continue
            if not path.is_file() or path.resolve() != path:
                continue
            try:
                concept = read_concept(self.directory, path)
            except (OSError, ValueError, yaml.YAMLError) as exc:
                reason = str(exc) if type(exc) is ValueError else "could not read Markdown or parse YAML"
                self.issues.append({"path": "/" + relative.as_posix(), "reason": reason})
                continue
            self.concepts[concept.path] = concept

    def get(self, path: str) -> Concept:
        concept = self.concepts.get("/" + path.lstrip("/"))
        if concept is None:
            raise ValueError("Unknown concept path")
        return concept

    def folders(self) -> dict[str, int]:
        """Every folder at any depth, even an empty one, with the number of concepts in it and its subfolders.

        Sorted so that each folder comes right before its subfolders, as in a tree.
        """
        found = [path.relative_to(self.directory) for path in self.directory.rglob("*")
                 if path.is_dir() and not path.is_symlink()]
        names = [path.as_posix() for path in found if not any(part.startswith(".") for part in path.parts)]
        return {name: sum(concept.is_in(name) for concept in self.concepts.values())
                for name in sorted(names, key=lambda name: name.split("/"))}

    def search(self, query: str, limit: int = 10, folder: str = "") -> list[dict]:
        if not 1 <= limit <= 100:
            raise ValueError("limit must be between 1 and 100")
        folder = folder.strip("/")
        if folder and folder not in self.folders():
            raise ValueError(f"Unknown folder {folder!r}. Folders: {', '.join(self.folders()) or 'none'}")
        terms = list(dict.fromkeys(re.findall(r"[^\W_]+", query, re.UNICODE)))
        if not terms:
            return []
        expression = " OR ".join(f'"{term}"' for term in terms)

        with closing(sqlite3.connect(":memory:")) as db:
            db.execute(
                "CREATE VIRTUAL TABLE concepts USING fts5("
                "path UNINDEXED, title, kind, description, tags, body, deprecated UNINDEXED)"
            )
            db.executemany(
                "INSERT INTO concepts VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    (c.path, c.title, c.kind, c.description, " ".join(c.tags), c.body, int(c.deprecated))
                    for c in self.concepts.values()
                    if c.is_in(folder)
                ),
            )
            matches = db.execute(
                "SELECT path FROM concepts WHERE concepts MATCH ? "
                "ORDER BY deprecated, bm25(concepts, 0, 5, 2, 2, 3, 1), path LIMIT ?",
                (expression, limit),
            )
            return [self.concepts[path].summary() for (path,) in matches]

    def related(self, path: str) -> list[dict]:
        source = self.get(path).path
        parser = MarkdownIt("commonmark")
        outgoing = self._targets(parser, self.concepts[source])
        related = []
        for concept in self.concepts.values():
            if concept.path == source:
                continue
            if concept.path in outgoing:
                related.append({"direction": "outgoing", **concept.summary()})
            if source in self._targets(parser, concept):
                related.append({"direction": "incoming", **concept.summary()})
        return related

    @staticmethod
    def _targets(parser: MarkdownIt, concept: Concept) -> set[str]:
        return {
            target
            for token in parser.parse(concept.body)
            for child in token.children or []
            if child.type == "link_open"
            if (target := link_target(concept.path, child.attrGet("href") or ""))
        }
