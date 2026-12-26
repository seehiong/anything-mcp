"""Record a person's review in a concept's frontmatter, and change nothing else in the file."""

import hashlib
import json
import os
import tempfile
from datetime import date, datetime
from pathlib import Path

import yaml

from .knowledge import CONTENT_KEY, Bundle, content_fingerprint, read_concept, set_field

ACTIONS = ("checked", "draft")


def fingerprint(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def record_review(
    directory: Path, concept_path: str, action: str, by: str, seen: str, check_again: str = "", now: datetime | None = None,
) -> None:
    """Mark a page as checked or as a draft. `seen` is the fingerprint of the file that the reviewer was shown."""
    concept = Bundle(directory).get(concept_path)  # Only a page of this bundle, so never a path outside it.
    path = directory.resolve() / concept.path.lstrip("/")
    now = now or datetime.now().astimezone()
    today = now.date()
    if action not in ACTIONS:
        raise ValueError("Choose whether the page is checked or a draft.")
    if concept.deprecated:
        raise ValueError("This page is deprecated. Review the page that replaces it.")
    if fingerprint(path) != seen:
        raise ValueError("The page changed after you opened it. Read it again, then review it.")

    expected = dict(concept.metadata)
    if action == "draft":
        fields = {"status": "draft"}
    else:
        by = by.strip()
        if not by or len(by) > 100 or not by.isprintable():
            raise ValueError("Enter the name of the person who checked the page.")
        earlier = concept.metadata.get("verified") or []
        earlier = earlier if isinstance(earlier, list) else [earlier]
        check = {
            "by": by if by.startswith("human:") else f"human:{by}",  # OKF's way to say that this is a person.
            "at": now.isoformat(timespec="seconds"),
            CONTENT_KEY: content_fingerprint(concept.markdown),
        }
        fields = {"status": "stable", "verified": [*earlier, check], "stale_after": None}
        if check_again:
            try:
                due = date.fromisoformat(check_again)
            except ValueError:
                raise ValueError("Enter the next check as a date.") from None
            if due <= today:
                raise ValueError("The next check must be after today.")
            fields["stale_after"] = due.isoformat()

    text = path.read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = text.replace("\r\n", "\n").split("\n")
    end = lines.index("---", 1)
    front = lines[1:end]
    for key, value in fields.items():
        if value is None:
            new = []
            expected.pop(key, None)
        else:
            expected[key] = value
            if key == "verified":  # JSON strings are valid YAML, whatever is in the name.
                new = ["verified:", *("  - " + json.dumps(entry, ensure_ascii=False, default=str) for entry in value)]
            else:
                new = [f"{key}: {json.dumps(value)}" if key == "stale_after" else f"{key}: {value}"]
        front = set_field(front, key, new)

    updated = newline.join([lines[0], *front, *lines[end:]])
    after = yaml.safe_load("\n".join(front))
    if json.dumps(after, default=str, sort_keys=True) != json.dumps(expected, default=str, sort_keys=True):
        raise ValueError("The page's frontmatter is laid out in a way this can't edit safely. Edit the file by hand.")

    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".review-")
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(updated.encode("utf-8"))
        os.chmod(temporary, path.stat().st_mode & 0o777)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    read_concept(directory.resolve(), path)
