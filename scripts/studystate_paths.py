"""Canonical StudyState machine identifiers and read-only legacy readers.

Single source of truth for StudyState machine identifiers (see
``docs/naming-and-compatibility.md`` and
``docs/adr/0005-machine-identifier-migration-and-compatibility-aliases.md``).

Release 0.15.0 (Phase 2) ships the pure ``canonical`` layout and writes only
canonical paths (``state/STUDYSTATE_*.yaml``, ``.studystate/``). Read-only
legacy marker readers remain so pre-0.14.0 instances stay inspectable,
validatable, and migratable in one step via ``scripts/migrate_identifiers.py``.

Three repository layouts are recognized:

``canonical``
    Only ``state/STUDYSTATE_MODE.yaml`` and
    ``state/STUDYSTATE_TEMPLATE_VERSION.yaml`` exist (0.15.0+ default).
``dual``
    Both canonical ``state/STUDYSTATE_*.yaml`` and legacy ``state/STUDYDD_*.yaml``
    exist (0.14.0 Phase 1 layout; migrate to ``canonical`` with
    ``scripts/migrate_identifiers.py --apply``).
``legacy``
    Only ``state/STUDYDD_MODE.yaml`` and ``state/STUDYDD_TEMPLATE_VERSION.yaml``
    exist (pre-0.14.0 instances; read-only support and one-step migration).

Standard-library only so lifecycle tooling runs on a bare Python install.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

# Canonical and legacy machine-identifier paths (relative POSIX paths).
CANONICAL_MODE_PATH = "state/STUDYSTATE_MODE.yaml"
LEGACY_MODE_PATH = "state/STUDYDD_MODE.yaml"
MODE_PATHS = (CANONICAL_MODE_PATH, LEGACY_MODE_PATH)

CANONICAL_VERSION_PATH = "state/STUDYSTATE_TEMPLATE_VERSION.yaml"
LEGACY_VERSION_PATH = "state/STUDYDD_TEMPLATE_VERSION.yaml"
VERSION_PATHS = (CANONICAL_VERSION_PATH, LEGACY_VERSION_PATH)

CANONICAL_RUNTIME_DIR = ".studystate"
LEGACY_RUNTIME_DIR = ".studydd"
RUNTIME_DIRS = (CANONICAL_RUNTIME_DIR, LEGACY_RUNTIME_DIR)
CONTEXT_PACK_FILENAME = "context_pack.md"
STATE_CACHE_FILENAME = "state_cache.json"

CANONICAL_CHECK_SCRIPT = "scripts/check_studystate.py"
CANONICAL_SETUP_SCRIPT = "scripts/setup_studystate.py"
CANONICAL_PRINCIPLES_DOC = "docs/studystate-principles.md"

# Persisted schema ID (canonical only in 0.15.0+).
CANONICAL_COMPAT_VIEW_SCHEMA = "studystate.compatibility-view/v1"
COMPAT_VIEW_SCHEMAS = (CANONICAL_COMPAT_VIEW_SCHEMA,)

# Placeholder Git emails used in tests and unconfigured local checkouts.
CANONICAL_AGENT_EMAIL = "studystate-agent@example.invalid"
PLACEHOLDER_AGENT_EMAILS = (
    CANONICAL_AGENT_EMAIL,
    "studystate-smoke-test@example.invalid",
)

MODE_SYNC_KEYS = (
    "mode",
    "personalized",
    "public_safe",
    "template_origin",
    "template_remote",
)

VERSION_SYNC_KEYS = (
    "template_version",
    "instance_created_from_template_version",
    "instance_created_from_template_commit",
    "last_template_upgrade_version",
    "last_template_upgrade_commit",
    "upgrade_history",
)


class IdentifierConflictError(ValueError):
    """Raised when canonical and legacy marker files disagree (split-brain)."""


def is_compat_view_schema(value: Any) -> bool:
    """Return True if ``value`` is a supported compatibility-view schema ID."""
    return isinstance(value, str) and value in COMPAT_VIEW_SCHEMAS


def present_mode_paths(root: Path) -> list[Path]:
    """Existing mode marker paths under ``root``, canonical first."""
    return [root / rel for rel in MODE_PATHS if (root / rel).is_file()]


def present_version_paths(root: Path) -> list[Path]:
    """Existing template-version marker paths under ``root``, canonical first."""
    return [root / rel for rel in VERSION_PATHS if (root / rel).is_file()]


def resolve_mode_path(root: Path) -> Path:
    """Return the active mode marker path (canonical preferred, legacy fallback)."""
    canonical = root / CANONICAL_MODE_PATH
    if canonical.is_file():
        return canonical
    legacy = root / LEGACY_MODE_PATH
    if legacy.is_file():
        return legacy
    return canonical


def resolve_version_path(root: Path) -> Path:
    """Return the active template-version path (canonical preferred, legacy fallback)."""
    canonical = root / CANONICAL_VERSION_PATH
    if canonical.is_file():
        return canonical
    legacy = root / LEGACY_VERSION_PATH
    if legacy.is_file():
        return legacy
    return canonical


def detect_layout(root: Path) -> str:
    """Classify the repository's identifier layout.

    Returns one of ``"dual"``, ``"canonical"``, ``"legacy"``, ``"mixed"``,
    or ``"missing"``.
    """
    has_canon_mode = (root / CANONICAL_MODE_PATH).is_file()
    has_legacy_mode = (root / LEGACY_MODE_PATH).is_file()
    has_canon_ver = (root / CANONICAL_VERSION_PATH).is_file()
    has_legacy_ver = (root / LEGACY_VERSION_PATH).is_file()

    if not (has_canon_mode or has_legacy_mode or has_canon_ver or has_legacy_ver):
        return "missing"
    if has_canon_mode and has_legacy_mode and has_canon_ver and has_legacy_ver:
        return "dual"
    if has_canon_mode and has_canon_ver and not has_legacy_mode and not has_legacy_ver:
        return "canonical"
    if has_legacy_mode and has_legacy_ver and not has_canon_mode and not has_canon_ver:
        return "legacy"
    return "mixed"


def _extract_scalar(text: str, key: str) -> str | None:
    match = re.search(rf"^{re.escape(key)}:\s*[\"']?([^\"'\s#]+)", text, re.MULTILINE)
    return match.group(1) if match else None


def read_mode_scalar(root: Path) -> str | None:
    """Read ``mode`` without PyYAML; raise on canonical/legacy conflict."""
    paths = present_mode_paths(root)
    if not paths:
        return None
    values: list[tuple[str, str | None]] = []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        values.append((rel, _extract_scalar(path.read_text(encoding="utf-8"), "mode")))
    if len(values) == 2 and values[0][1] != values[1][1]:
        raise IdentifierConflictError(
            f"{values[0][0]} says mode={values[0][1]!r} but {values[1][0]} says mode={values[1][1]!r}; "
            "reconcile them before proceeding"
        )
    return values[0][1]


def read_template_version_scalar(root: Path) -> str:
    """Read ``template_version`` without PyYAML; raise if missing or conflicting."""
    paths = present_version_paths(root)
    if not paths:
        raise FileNotFoundError(
            f"missing {CANONICAL_VERSION_PATH} (or legacy {LEGACY_VERSION_PATH})"
        )
    values: list[tuple[str, str | None]] = []
    for path in paths:
        rel = path.relative_to(root).as_posix()
        val = _extract_scalar(path.read_text(encoding="utf-8"), "template_version")
        if not val:
            raise ValueError(f"{rel} has no template_version")
        values.append((rel, val))
    if len(values) == 2 and values[0][1] != values[1][1]:
        raise IdentifierConflictError(
            f"{values[0][0]} says template_version={values[0][1]!r} but "
            f"{values[1][0]} says template_version={values[1][1]!r}; "
            "reconcile them before proceeding"
        )
    assert values[0][1] is not None
    return values[0][1]


def check_mode_pair_consistency(canonical: dict[str, Any], legacy: dict[str, Any]) -> list[str]:
    """Return human-readable mismatches between canonical and legacy mode dicts."""
    mismatches: list[str] = []
    for key in MODE_SYNC_KEYS:
        if canonical.get(key) != legacy.get(key):
            mismatches.append(
                f"Mode marker drift on '{key}': {CANONICAL_MODE_PATH} has {canonical.get(key)!r}, "
                f"{LEGACY_MODE_PATH} has {legacy.get(key)!r}"
            )
    return mismatches


def check_version_pair_consistency(canonical: dict[str, Any], legacy: dict[str, Any]) -> list[str]:
    """Return human-readable mismatches between canonical and legacy version dicts."""
    mismatches: list[str] = []
    for key in VERSION_SYNC_KEYS:
        if canonical.get(key) != legacy.get(key):
            mismatches.append(
                f"Template version marker drift on '{key}': {CANONICAL_VERSION_PATH} has {canonical.get(key)!r}, "
                f"{LEGACY_VERSION_PATH} has {legacy.get(key)!r}"
            )
    return mismatches


def gitignore_ignores(root: Path, dirname: str, filename: str | None = None) -> bool:
    """Return True if ``.gitignore`` ignores ``dirname`` (or ``dirname/filename``)."""
    gitignore = root / ".gitignore"
    if not gitignore.is_file():
        return False
    lines = {line.strip() for line in gitignore.read_text(encoding="utf-8").splitlines()}
    bare = dirname.rstrip("/")
    candidates = {bare, f"{bare}/"}
    if filename:
        candidates.add(f"{bare}/{filename}")
    return bool(lines & candidates)


def runtime_write_dirs(root: Path) -> tuple[Path, list[Path]]:
    """Return ``(primary_dir, mirror_dirs)`` for generated runtime files.

    Phase 2 (0.15.0+) writes only to the canonical ``.studystate/`` directory
    with no legacy mirror branch.
    """
    return root / CANONICAL_RUNTIME_DIR, []


def runtime_read_path(root: Path, filename: str) -> Path:
    """Return the existing runtime file path (canonical first, legacy fallback)."""
    canon = root / CANONICAL_RUNTIME_DIR / filename
    if canon.is_file():
        return canon
    legacy = root / LEGACY_RUNTIME_DIR / filename
    if legacy.is_file():
        return legacy
    primary, _mirrors = runtime_write_dirs(root)
    return primary / filename
