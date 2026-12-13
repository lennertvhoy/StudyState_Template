"""Who owns which file: the template, or the learner instance.

A learner instance is cast from this template and then lives on its own. To keep
it current without overwriting learner state, every file the template ships has
exactly one owner class, declared in ``core/ownership.json``:

``managed``
    Template-owned. ``update_instance.py`` replaces it when the template changes.
``seeded``
    Copied once when the instance is created, instance-owned afterwards.
``composite``
    One file with two owners (``AGENTS.md`` holds a template-managed block inside
    instance-owned text; the version file is merged key by key).
``template_only``
    Maintenance material for the mold; never copied into an instance.

The longest matching pattern wins, so ``state/STATE_MANIFEST.yaml`` can be
``managed`` inside the ``seeded`` ``state/**``. ``*`` matches across ``/``.

This module is standard-library only so it runs wherever Python does.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import studystate_paths as sp  # noqa: E402

OWNERSHIP_PATH = "core/ownership.json"
LOCK_PATH = "state/TEMPLATE_LOCK.json"
CANONICAL_VERSION_PATH = sp.CANONICAL_VERSION_PATH
LEGACY_VERSION_PATH = sp.LEGACY_VERSION_PATH
VERSION_PATH = CANONICAL_VERSION_PATH
VERSION_PATHS = sp.VERSION_PATHS
CANONICAL_MODE_PATH = sp.CANONICAL_MODE_PATH
LEGACY_MODE_PATH = sp.LEGACY_MODE_PATH
MODE_PATH = CANONICAL_MODE_PATH
MODE_PATHS = sp.MODE_PATHS
AGENTS_PATH = "AGENTS.md"
CORE_BLOCK_PATH = "core/AGENTS.studystate.md"

CLASSES = ("managed", "seeded", "composite", "template_only")

BLOCK_START_RE = re.compile(r"^<!-- studystate:managed:start release=(\S+) -->[ \t]*$", re.MULTILINE)
BLOCK_END = "<!-- studystate:managed:end -->"
BLOCK_END_RE = re.compile(r"^" + re.escape(BLOCK_END) + r"[ \t]*$", re.MULTILINE)

SKIP_DIRS = {
    ".git", ".venv", ".studystate", ".studydd", "__pycache__", ".pytest_cache", ".mypy_cache",
    ".ruff_cache", ".worktrees", ".claude", ".opencode", "node_modules",
}
SKIP_NAMES = {".DS_Store"}
SKIP_SUFFIXES = {".pyc", ".pyo"}


class OwnershipError(ValueError):
    """The ownership file or a block marker is malformed."""


# --- digests ---------------------------------------------------------------


def digest_bytes(data: bytes) -> str:
    """sha256 of ``data``, ignoring CRLF versus LF in text files."""
    if b"\0" not in data:
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def digest_file(path: Path) -> str:
    return digest_bytes(path.read_bytes())


# --- line endings ----------------------------------------------------------


def read_text_eol(path: Path) -> tuple[str, str]:
    """Read UTF-8 text as LF, plus the file's line ending ("\\n" or "\\r\\n").

    A file that is uniformly CRLF (a Windows checkout) round-trips; one that mixes
    endings, or holds a lone CR, raises, so local text is never silently mangled.
    """
    data = path.read_bytes()
    crlf = data.count(b"\r\n")
    if data.count(b"\r") != crlf:
        raise OwnershipError(f"{path.name} has mixed or lone CR line endings; convert it to LF")
    if crlf and crlf != data.count(b"\n"):
        raise OwnershipError(f"{path.name} mixes CRLF and LF line endings; convert it to LF")
    return data.decode("utf-8").replace("\r\n", "\n"), "\r\n" if crlf else "\n"


def encode_text(text: str, eol: str) -> bytes:
    return (text.replace("\n", eol) if eol != "\n" else text).encode("utf-8")


# --- ownership -------------------------------------------------------------


@dataclass(frozen=True)
class Ownership:
    patterns: tuple[tuple[str, str], ...]  # (class, pattern)
    formerly_managed: frozenset[str] = frozenset()

    def matches(self, rel: str) -> list[tuple[str, str]]:
        return [(cls, pat) for cls, pat in self.patterns if fnmatch.fnmatchcase(rel, pat)]

    def classify(self, rel: str) -> str | None:
        """Owner class of ``rel`` (longest pattern wins), or None if unclassified."""
        found = self.matches(rel)
        if not found:
            return None
        best = max(len(pat) for _, pat in found)
        winners = {cls for cls, pat in found if len(pat) == best}
        if len(winners) > 1:
            raise OwnershipError(f"{rel} is matched equally well by classes {sorted(winners)}")
        return winners.pop()


def _is_valid_rel_path(rel: str) -> bool:
    if not isinstance(rel, str) or not rel or "\\" in rel:
        return False
    parts = rel.split("/")
    return not rel.startswith("/") and ":" not in parts[0] and not any(p in {"", ".", ".."} for p in parts)


def load_ownership(root: Path) -> Ownership:
    path = root / OWNERSHIP_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OwnershipError(f"cannot read {OWNERSHIP_PATH}: {exc}") from exc
    classes = data.get("classes")
    if not isinstance(classes, dict) or set(classes) != set(CLASSES):
        raise OwnershipError(f"{OWNERSHIP_PATH} must define exactly the classes {list(CLASSES)}")
    patterns: list[tuple[str, str]] = []
    for cls in CLASSES:
        entries = classes[cls]
        if not isinstance(entries, list) or not all(isinstance(p, str) and p for p in entries):
            raise OwnershipError(f"{OWNERSHIP_PATH} class {cls!r} must be a list of non-empty patterns")
        patterns.extend((cls, p.replace("**", "*")) for p in entries)
    raw_formerly = data.get("formerly_managed", [])
    if not isinstance(raw_formerly, list) or not all(_is_valid_rel_path(p) for p in raw_formerly):
        raise OwnershipError(f"{OWNERSHIP_PATH} formerly_managed must be a list of relative POSIX paths")
    ownership = Ownership(tuple(patterns), frozenset(raw_formerly))
    for rel in raw_formerly:
        if ownership.classify(rel) == "managed":
            raise OwnershipError(f"{OWNERSHIP_PATH} formerly_managed lists {rel!r}, which is still managed")
    return ownership


def is_skipped_path(rel: str) -> bool:
    """True when ``rel`` sits inside ``SKIP_DIRS`` or has a skipped name/suffix.

    Runtime caches (``.studystate/``, ``.studydd/``, ``__pycache__/``, ...) are never
    template content. Tracked paths are exempt at the call site, so a tracked file in
    one of those directories still fails closed instead of disappearing.
    """
    parts = Path(rel).parts
    name = parts[-1] if parts else rel
    return (
        any(part in SKIP_DIRS for part in parts)
        or name in SKIP_NAMES
        or Path(name).suffix in SKIP_SUFFIXES
    )


def _walk(root: Path) -> list[str]:
    files: list[str] = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if not path.is_file() or path.is_symlink():
            continue
        rel_posix = rel.as_posix()
        if is_skipped_path(rel_posix):
            continue
        files.append(rel_posix)
    return files


def _git_paths(root: Path, *args: str) -> set[str] | None:
    try:
        result = subprocess.run(
            ["git", "ls-files", *args, "-z"],
            cwd=root, capture_output=True, check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return {p for p in result.stdout.decode("utf-8", "replace").split("\0") if p}


def template_files(root: Path) -> list[str]:
    """Every file the template ships, as sorted POSIX paths relative to ``root``.

    Uses Git (tracked plus untracked-but-not-ignored) when ``root`` is a repository,
    so uncommitted work is classified too; otherwise walks the tree. Untracked files
    inside ``SKIP_DIRS`` / skip names / skip suffixes (stale runtime caches such as a
    leftover pre-0.15.0 ``.studydd/`` directory) are dropped here, once, so every
    Git-backed caller agrees with ``_walk()``; an explicitly tracked path is always
    kept, so it still fails closed.
    """
    tracked = _git_paths(root, "--cached")
    untracked = _git_paths(root, "--others", "--exclude-standard")
    if tracked is None or untracked is None:
        return _walk(root)
    listed = tracked | {p for p in untracked if not is_skipped_path(p)}
    return sorted({p for p in listed if (root / p).is_file() and not (root / p).is_symlink()})


def files_of_class(root: Path, ownership: Ownership, cls: str) -> list[str]:
    return [rel for rel in template_files(root) if ownership.classify(rel) == cls]


def unclassified(root: Path, ownership: Ownership) -> list[str]:
    return [rel for rel in template_files(root) if ownership.classify(rel) is None]


# --- the AGENTS.md managed block ------------------------------------------


@dataclass(frozen=True)
class Block:
    release: str
    inner: str          # text between the marker lines, LF, ends with a newline
    start: int          # offset of the start marker line
    end: int            # offset just past the end marker line (including its newline)


def find_block(text: str) -> Block | None:
    starts = list(BLOCK_START_RE.finditer(text))
    ends = list(BLOCK_END_RE.finditer(text))
    if not starts and not ends:
        return None
    if len(starts) != 1 or len(ends) != 1 or ends[0].start() < starts[0].end():
        raise OwnershipError("AGENTS.md has malformed studystate:managed markers (need exactly one start and one end)")
    start, end = starts[0], ends[0]
    inner = text[start.end():end.start()].lstrip("\n")
    stop = end.end()
    if text[stop:stop + 1] == "\n":
        stop += 1
    return Block(start.group(1), inner, start.start(), stop)


def render_block(release: str, inner: str) -> str:
    if not inner.endswith("\n"):
        inner += "\n"
    return f"<!-- studystate:managed:start release={release} -->\n{inner}{BLOCK_END}\n"


def replace_block(text: str, release: str, inner: str) -> str:
    block = find_block(text)
    if block is None:
        raise OwnershipError("AGENTS.md has no studystate:managed block")
    return text[: block.start] + render_block(release, inner) + text[block.end:]


def block_digest(inner: str) -> str:
    return digest_bytes(inner.encode("utf-8"))


# --- the instance lock -----------------------------------------------------


def read_lock(root: Path) -> dict | None:
    path = root / LOCK_PATH
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise OwnershipError(f"cannot read {LOCK_PATH}: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise OwnershipError(f"{LOCK_PATH} is malformed")
    return data


def write_lock(root: Path, version: str, commit: str, files: dict[str, str], block: str | None) -> None:
    data = {
        "format": 1,
        "template_version": version,
        "template_commit": commit,
        "agents_block_sha256": block,
        "files": dict(sorted(files.items())),
    }
    path = root / LOCK_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def template_version(root: Path) -> str:
    """The template's version, read without a YAML parser (canonical or legacy)."""
    try:
        return sp.read_template_version_scalar(root)
    except (FileNotFoundError, ValueError, sp.IdentifierConflictError) as exc:
        raise OwnershipError(str(exc)) from exc


def read_mode(root: Path) -> str | None:
    try:
        return sp.read_mode_scalar(root)
    except sp.IdentifierConflictError as exc:
        raise OwnershipError(str(exc)) from exc


def git_head(root: Path) -> str:
    try:
        result = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=False)
    except OSError:
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""
