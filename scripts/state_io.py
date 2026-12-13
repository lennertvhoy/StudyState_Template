"""Shared state-file helpers: timestamps and comment-preserving YAML.

State files document themselves in a leading comment block. ``yaml.safe_dump``
drops comments, so every script that rewrites a state file writes through
:func:`save_yaml`, which carries the header across the rewrite.
"""

from __future__ import annotations

import os
import stat
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def parse_now(value: str | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO 8601 timestamp; naive values are read as UTC."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def load_yaml(path: Path) -> dict:
    try:
        import yaml
    except ImportError:  # pragma: no cover
        print("Error: PyYAML is required.")
        sys.exit(1)

    if not path.is_file():
        return {}
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        print(f"Error reading {path}: {exc}")
        sys.exit(1)


def _leading_comment_block(text: str) -> str:
    """Return the comment and blank lines before the first YAML key."""
    kept: list[str] = []
    for line in text.splitlines(keepends=True):
        stripped = line.strip()
        if stripped == "---":
            continue
        if stripped == "" or stripped.startswith("#"):
            kept.append(line)
            continue
        break
    return "".join(kept)


def save_yaml(path: Path, data: dict) -> None:
    """Write ``data`` atomically as YAML, keeping the file's leading comment block.

    ``yaml.safe_dump`` drops comments; a state file's header is its in-place
    documentation, so it is carried across the rewrite.
    """
    import yaml

    header = ""
    mode: int | None = None
    if path.is_file():
        header = _leading_comment_block(path.read_text(encoding="utf-8"))
        mode = stat.S_IMODE(path.stat().st_mode)
    body = yaml.safe_dump(data, sort_keys=False)
    encoded = (header + body).replace("\r\n", "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
        if mode is not None:
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise
