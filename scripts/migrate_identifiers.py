#!/usr/bin/env python3
"""Migrate or roll back StudyState machine identifiers safely.

Transitions a StudyState repository between identifier layouts:

* ``legacy``    : ``state/STUDYDD_MODE.yaml`` + ``state/STUDYDD_TEMPLATE_VERSION.yaml``
* ``dual``      : both ``state/STUDYSTATE_*.yaml`` and ``state/STUDYDD_*.yaml`` (0.14.0 transition)
* ``canonical`` : ``state/STUDYSTATE_MODE.yaml`` + ``state/STUDYSTATE_TEMPLATE_VERSION.yaml`` (0.15.0+ default)

Usage:
    python3 scripts/migrate_identifiers.py --target .                        # dry run -> canonical
    python3 scripts/migrate_identifiers.py --target . --apply                # apply -> canonical
    python3 scripts/migrate_identifiers.py --target . --mode dual --apply    # optional dual layout
    python3 scripts/migrate_identifiers.py --target . --rollback             # dry run -> legacy
    python3 scripts/migrate_identifiers.py --target . --rollback --apply     # restore legacy layout

Default is a dry run: nothing is written until ``--apply`` is passed. Never
commits, never touches learner content (``STUDY_STATE.yaml``, ``SKILL_MAP.yaml``,
``EVIDENCE_LOG.md``, ``targets/``, ``reviews/``, ``sessions/``, ``sources/``),
and refuses if canonical and legacy marker files have drifted apart.

Exit codes: 0 ok (dry run, applied, or already in desired layout); 1 only with
``--check`` when changes are needed; 2 refused or invalid.
"""

from __future__ import annotations

import argparse
import json
import os
import stat
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import studystate_paths as sp  # noqa: E402
import template_ownership as own  # noqa: E402
from writer_lock import WriterLockError, inspect_lock, writer_lock  # noqa: E402


@dataclass
class MigrationAction:
    path: str
    kind: str  # create, update, remove
    source: str = ""
    detail: str = ""


class Refusal(Exception):
    """The migration cannot proceed safely."""


def safe_destination(target: Path, rel: str) -> Path:
    """Resolve ``rel`` inside ``target``, refusing symlinks and escapes."""
    base = target.resolve()
    destination = target / rel
    probe = destination
    while probe != target:
        if probe.is_symlink():
            raise Refusal(f"{rel} is or sits under a symlink")
        probe = probe.parent
    if base not in destination.resolve().parents:
        raise Refusal(f"{rel} resolves outside the target")
    return destination


def atomic_write(destination: Path, data: bytes, mode: int | None = None) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=destination.parent, prefix=".migrate-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        if mode is not None:
            os.chmod(temp_name, mode)
        os.replace(temp_name, destination)
    except BaseException:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def dirty_paths(target: Path, paths: list[str]) -> list[str]:
    if not paths or not (target / ".git").exists():
        return []
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z", "--", *paths],
            cwd=target,
            capture_output=True,
            check=False,
        )
    except OSError:
        return []
    if result.returncode != 0:
        raise Refusal("git cannot report the target's status; use --allow-dirty to skip the check")
    entries = [e for e in result.stdout.decode("utf-8", "replace").split("\0") if e]
    return sorted({e[3:] for e in entries if len(e) > 3})


def _check_pair_agreement(target: Path) -> None:
    """Fail closed if canonical and legacy markers both exist and disagree."""
    try:
        sp.read_mode_scalar(target)
        if sp.present_version_paths(target):
            sp.read_template_version_scalar(target)
    except (sp.IdentifierConflictError, ValueError) as exc:
        raise Refusal(str(exc)) from exc

    try:
        import yaml
    except ImportError:
        return

    canon_mode = target / sp.CANONICAL_MODE_PATH
    legacy_mode = target / sp.LEGACY_MODE_PATH
    if canon_mode.is_file() and legacy_mode.is_file():
        c_data = yaml.safe_load(canon_mode.read_text(encoding="utf-8")) or {}
        l_data = yaml.safe_load(legacy_mode.read_text(encoding="utf-8")) or {}
        drift = sp.check_mode_pair_consistency(c_data, l_data)
        if drift:
            raise Refusal("; ".join(drift))

    canon_ver = target / sp.CANONICAL_VERSION_PATH
    legacy_ver = target / sp.LEGACY_VERSION_PATH
    if canon_ver.is_file() and legacy_ver.is_file():
        c_data = yaml.safe_load(canon_ver.read_text(encoding="utf-8")) or {}
        l_data = yaml.safe_load(legacy_ver.read_text(encoding="utf-8")) or {}
        drift = sp.check_version_pair_consistency(c_data, l_data)
        if drift:
            raise Refusal("; ".join(drift))


def _plan_gitignore(target: Path, desired_layout: str) -> tuple[MigrationAction | None, str | None]:
    gitignore_path = safe_destination(target, ".gitignore")
    required_entries: list[str] = []
    if desired_layout in ("dual", "canonical"):
        required_entries.extend([".studystate/", ".studystate/state_cache.json"])
    if desired_layout in ("dual", "legacy"):
        required_entries.extend([".studydd/", ".studydd/state_cache.json"])

    if not gitignore_path.is_file():
        content = "\n".join(required_entries) + "\n"
        return MigrationAction(".gitignore", "create", detail="add runtime cache ignore entries"), content

    text, _eol = own.read_text_eol(gitignore_path)
    existing = {line.strip() for line in text.splitlines()}
    missing = [entry for entry in required_entries if entry not in existing]
    if not missing:
        return None, None

    # Insert missing runtime ignore entries at the top so they sit next to existing runtime rules.
    updated = "\n".join(missing) + "\n" + text
    return (
        MigrationAction(".gitignore", "update", detail="add " + ", ".join(missing)),
        updated,
    )


def plan_migration(target: Path, desired_layout: str) -> tuple[str, list[MigrationAction], str | None]:
    if not target.exists() or not target.is_dir():
        raise Refusal(f"target is not a directory: {target}")
    if target.is_symlink():
        raise Refusal("target must not be a symlink")

    for rel in (*sp.MODE_PATHS, *sp.VERSION_PATHS, ".gitignore"):
        safe_destination(target, rel)

    current_layout = sp.detect_layout(target)
    if current_layout == "missing":
        raise Refusal(
            f"target has no {sp.CANONICAL_MODE_PATH} or {sp.LEGACY_MODE_PATH}: it is not a StudyState repository"
        )
    if not sp.present_mode_paths(target):
        raise Refusal("target is missing both canonical and legacy mode marker files")
    if not sp.present_version_paths(target):
        raise Refusal("target is missing both canonical and legacy template-version files")

    _check_pair_agreement(target)

    # Validate line endings on existing marker files before planning writes.
    for path in sp.present_mode_paths(target) + sp.present_version_paths(target):
        try:
            own.read_text_eol(path)
        except own.OwnershipError as exc:
            raise Refusal(str(exc)) from exc

    actions: list[MigrationAction] = []
    pairs = (
        (sp.CANONICAL_MODE_PATH, sp.LEGACY_MODE_PATH, "mode marker"),
        (sp.CANONICAL_VERSION_PATH, sp.LEGACY_VERSION_PATH, "template version marker"),
    )

    for canonical_rel, legacy_rel, label in pairs:
        has_canon = (target / canonical_rel).is_file()
        has_legacy = (target / legacy_rel).is_file()

        if desired_layout == "dual":
            if not has_canon:
                actions.append(
                    MigrationAction(canonical_rel, "create", source=legacy_rel, detail=f"copy {label} from {legacy_rel}")
                )
            if not has_legacy:
                actions.append(
                    MigrationAction(legacy_rel, "create", source=canonical_rel, detail=f"copy {label} from {canonical_rel}")
                )
        elif desired_layout == "canonical":
            if not has_canon:
                actions.append(
                    MigrationAction(canonical_rel, "create", source=legacy_rel, detail=f"promote {label} from {legacy_rel}")
                )
            if has_legacy:
                actions.append(
                    MigrationAction(legacy_rel, "remove", detail=f"retire legacy {label} (canonical exists)")
                )
        elif desired_layout == "legacy":
            if not has_legacy:
                actions.append(
                    MigrationAction(legacy_rel, "create", source=canonical_rel, detail=f"restore {label} from {canonical_rel}")
                )
            if has_canon:
                actions.append(
                    MigrationAction(canonical_rel, "remove", detail=f"remove canonical {label} (rolled back to legacy)")
                )

    gitignore_action, gitignore_text = _plan_gitignore(target, desired_layout)
    if gitignore_action is not None:
        actions.append(gitignore_action)

    return current_layout, actions, gitignore_text


def apply_migration(target: Path, actions: list[MigrationAction], gitignore_text: str | None) -> None:
    # Always create/update first, then remove, so an interrupted run never loses marker files.
    creates_and_updates = [a for a in actions if a.kind in {"create", "update"}]
    removals = [a for a in actions if a.kind == "remove"]

    for action in creates_and_updates:
        destination = safe_destination(target, action.path)
        if action.path == ".gitignore":
            assert gitignore_text is not None
            eol = own.read_text_eol(destination)[1] if destination.is_file() else "\n"
            atomic_write(destination, own.encode_text(gitignore_text, eol))
            continue
        source = safe_destination(target, action.source)
        text, eol = own.read_text_eol(source)
        mode = stat.S_IMODE(source.stat().st_mode)
        atomic_write(destination, own.encode_text(text, eol), mode)

    for action in removals:
        destination = safe_destination(target, action.path)
        if destination.is_file():
            destination.unlink()


def print_report(
    target: Path, current_layout: str, desired_layout: str, actions: list[MigrationAction], apply: bool
) -> None:
    print(f"StudyState identifier migration: {current_layout} -> {desired_layout}")
    print(f"Target: {target}")
    print("")
    if not actions:
        print(f"Already in {desired_layout!r} layout. Nothing to do.")
        return
    for action in actions:
        suffix = f"  [{action.detail}]" if action.detail else ""
        print(f"  {action.kind:6s} {action.path}{suffix}")
    print("")
    print("Learner state, targets, reviews, sessions, sources, and ProjectState files are untouched.")
    if not apply:
        wl_status = inspect_lock(target)
        if wl_status.state != "unlocked":
            wl_owner = (wl_status.record or {}).get("owner", "<unknown>")
            print(f"Writer lock: {wl_status.state} (owner: {wl_owner}); --apply will refuse until released or cleared.")
        print("Dry run: nothing was written. Re-run with --apply to write.")


def run(args: argparse.Namespace) -> int:
    target = Path(args.target)
    if not target.is_symlink():
        target = target.resolve()
    desired_layout = "legacy" if args.rollback else (args.mode or "canonical")

    current_layout, actions, gitignore_text = plan_migration(target, desired_layout)
    needs_change = bool(actions)

    if needs_change and not args.allow_dirty:
        touched = sorted({a.path for a in actions})
        dirty = dirty_paths(target, touched)
        if dirty:
            if not args.json:
                print_report(target, current_layout, desired_layout, actions, args.apply)
            raise Refusal(
                "uncommitted changes in files the migration would touch: "
                + ", ".join(dirty)
                + ". Commit or stash them, or pass --allow-dirty."
            )

    applied = False
    if args.apply and needs_change:
        with writer_lock(
            target,
            owner="script:migrate_identifiers.py",
            purpose=f"migrate_identifiers:{desired_layout}",
        ):
            apply_migration(target, actions, gitignore_text)
        applied = True

    if args.json:
        print(
            json.dumps(
                {
                    "target": str(target),
                    "current_layout": current_layout,
                    "desired_layout": desired_layout,
                    "changes_needed": needs_change,
                    "applied": applied,
                    "actions": [asdict(a) for a in actions],
                },
                indent=2,
            )
        )
    else:
        print_report(target, current_layout, desired_layout, actions, args.apply)
        if applied:
            print("Applied. Review `git diff`, run validation, then commit. Nothing was committed.")
            print(f"  python3 {sp.CANONICAL_CHECK_SCRIPT}")

    if args.check and needs_change:
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Migrate or roll back StudyState machine identifiers (studydd <-> studystate)."
    )
    parser.add_argument("--target", default=".", help="Repository path to migrate (default: current directory)")
    parser.add_argument(
        "--mode",
        choices=("canonical", "dual"),
        default=None,
        help="Target identifier layout: 'canonical' (default in 0.15.0+) or 'dual' (canonical + legacy mirrors)",
    )
    parser.add_argument(
        "--rollback",
        action="store_true",
        help="Roll back to the legacy layout (state/STUDYDD_*.yaml only), preserving all current values",
    )
    parser.add_argument("--apply", action="store_true", help="Write the migration (default is a dry run)")
    parser.add_argument("--check", action="store_true", help="Dry run that exits 1 when changes are needed")
    parser.add_argument("--json", action="store_true", help="Print the migration plan as JSON")
    parser.add_argument("--allow-dirty", action="store_true", help="Skip the uncommitted-changes guard")
    args = parser.parse_args(argv)
    if args.apply and args.check:
        parser.error("--apply and --check are mutually exclusive")
    if args.rollback and args.mode is not None:
        parser.error("--rollback and --mode are mutually exclusive")
    try:
        return run(args)
    except (Refusal, own.OwnershipError, WriterLockError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
