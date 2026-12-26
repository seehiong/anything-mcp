"""Read and compare failure diagnostics from Asset Agent's checks.md."""

import re
from collections import Counter
from pathlib import Path


def read_check_failures(path: Path | None) -> list[str] | None:
    """Return failures from the opening list, before the build and geometry notes."""
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    header, separator, _ = text.partition("\nBuild: ")
    if not separator:
        return None
    lines = header.strip().splitlines()
    if any(not line.startswith("- ") for line in lines):
        return None
    return [line[2:] for line in lines]


# Preserve the identity of each check while ignoring measurements and repair hints.
CHECK_IDENTITIES = (
    re.compile(r"^facing: planned part .+? must be seen from .+?(?=,)"),
    re.compile(r"^attach: .+? should (?:be attached to|rest on top of) .+?(?= \()"),
    re.compile(r"^(?:buried|hidden|floating): .+?(?= \()"),
    re.compile(r"^count: .+? should be \d+ separate pieces"),
    re.compile(r"^missing: planned part .+? has no voxels"),
    re.compile(r"^\d+ triangles is over the \d+ budget"),
)


def check_identity(message: str) -> str:
    for pattern in CHECK_IDENTITIES:
        match = pattern.match(message)
        if match is not None:
            return match[0]
    if message.startswith("size: "):
        axes = re.findall(r"(width x|height y|depth z) is ", message)
        if axes:
            return "size: " + ", ".join(sorted(axes))
    return message


def check_states(current: list[str] | None, other: list[str] | None, difference: str) -> list[str]:
    if current is None or other is None:
        return []
    available = Counter(map(check_identity, other))
    states = []
    for message in current:
        identity = check_identity(message)
        if available[identity] > 0:
            states.append("Still failing")
            available[identity] -= 1
        else:
            states.append(difference)
    return states
