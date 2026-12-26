"""Set a knowledge bundle aside and start an empty one."""

from datetime import datetime
from pathlib import Path


def purge(directory: Path, confirmed: bool = False) -> dict:
    """Move the bundle to a sibling backup. Without confirmation, report what would move."""
    directory = directory.resolve()
    files = []
    for path in directory.rglob("*"):
        if path.is_dir() and not path.is_symlink():
            continue
        # Moving the wrong folder would be costly, so accept only a folder of Markdown documents.
        if path.suffix != ".md":
            raise ValueError(f"Refusing to purge: {path} is not a Markdown file, so this may not be a knowledge bundle")
        files.append(path)
    if not files:
        return {"purged": False, "files": 0, "message": "The knowledge directory is already empty."}

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = directory.with_name(f"{directory.name}-backup-{stamp}")
    if not confirmed:
        return {"purged": False, "files": len(files), "directory": str(directory),
                "message": "Preview only. Run again with --yes to move these files to a backup."}
    if backup.exists():
        raise ValueError(f"Backup already exists: {backup}")
    directory.rename(backup)
    directory.mkdir()
    return {"purged": True, "files": len(files), "directory": str(directory), "backup": str(backup)}
