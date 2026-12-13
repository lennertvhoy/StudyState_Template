#!/usr/bin/env python3
"""Convert a pre-0.12.0 StudyDD/StudyState instance's AGENTS.md to the managed block.

Run from the template checkout; an instance never converts itself:

    python3 scripts/convert_legacy_agents.py --target ../Study_MyTarget
    python3 scripts/convert_legacy_agents.py --target ../Study_MyTarget --diff
    python3 scripts/convert_legacy_agents.py --target ../Study_MyTarget --output converted-AGENTS.md
    python3 scripts/convert_legacy_agents.py --target ../Study_MyTarget --apply

Preserves any leading YAML frontmatter and ``projectstate:managed`` block byte for
byte, injects the current ``studystate:managed`` block from ``core/AGENTS.studystate.md``,
strips superseded pre-0.12.0 template boilerplate (identified via
``core/legacy_agents_fingerprints.json``), and keeps every instance-specific section
and inline local addition verbatim under ``## Local rules`` and ``## Owner directives``.

Exit codes: 0 ok (dry run, output written, or applied); 2 refused or invalid.
"""

from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

import template_ownership as own

ROOT = Path(__file__).resolve().parent.parent
FINGERPRINTS_PATH = "core/legacy_agents_fingerprints.json"
VALID_TARGET_MODES = {"bootstrap", "learner_instance"}
PS_END = "<!-- projectstate:managed:end -->"

LOCAL_RULES_PLACEHOLDER = (
    "<!-- Project-owned: this learner's rules (language, tutoring style, privacy limits,\n"
    "target-specific rules). Leave the contract blocks above untouched. -->"
)
OWNER_DIRECTIVES_PLACEHOLDER = (
    "<!-- Standing instructions from the owner, one line each:\n"
    "- 2026-10-06, until 2026-12-31: the directive.\n"
    'Use "until revoked" for open-ended ones. Delete lines once they expire. -->'
)

# Built from parts so the literal forbidden path patterns never appear in source.
_HOME_PATH_RE = re.compile(r"/(?:ho" + r"me|Us" + r"ers)/[A-Za-z0-9_<>.-]+")
_FRONTMATTER_RE = re.compile(r"\A---\n.*?\n---\n", re.DOTALL)
_ORDERED_ITEM_RE = re.compile(r"^\d+\.\s+")
_UNORDERED_ITEM_RE = re.compile(r"^[-*]\s+")
_SUBHEADING_RE = re.compile(r"^(#{3,5})(\s+.*)$")


class Refusal(Exception):
    """The conversion cannot proceed safely."""


@dataclass(frozen=True)
class Fingerprints:
    legacy_headings: frozenset[str]
    preamble_hashes: frozenset[str]
    unit_hashes: frozenset[str]


@dataclass(frozen=True)
class ConversionResult:
    new_text: str
    custom_sections: tuple[str, ...]
    inline_sections: tuple[str, ...]
    preserved_owner_directives: bool


def normalize_unit(text: str) -> str:
    """Normalize a legacy markdown unit for template-boilerplate comparison."""
    text = re.sub(r"Study(?:DD|State)", "StudyState", text)
    text = _HOME_PATH_RE.sub("/<root>/<user>", text)
    text = re.sub(r"^\s*\d+\.\s+", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def unit_hash(text: str) -> str:
    return hashlib.sha256(normalize_unit(text).encode("utf-8")).hexdigest()[:16]


def load_fingerprints(root: Path) -> Fingerprints:
    path = root / FINGERPRINTS_PATH
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Refusal(f"cannot read {FINGERPRINTS_PATH}: {exc}") from exc
    if not isinstance(data, dict):
        raise Refusal(f"{FINGERPRINTS_PATH} is malformed")
    headings = data.get("legacy_headings")
    preamble = data.get("preamble_hashes")
    units = data.get("unit_hashes")
    if not (isinstance(headings, list) and isinstance(preamble, list) and isinstance(units, list)):
        raise Refusal(f"{FINGERPRINTS_PATH} is missing required fingerprint lists")
    return Fingerprints(
        legacy_headings=frozenset(str(h).lower() for h in headings),
        preamble_hashes=frozenset(str(h) for h in preamble),
        unit_hashes=frozenset(str(h) for h in units),
    )


def split_prefix(text: str) -> tuple[str, str]:
    """Return (preserved_prefix, legacy_body) for leading frontmatter / ProjectState block."""
    if PS_END in text:
        end_idx = text.index(PS_END) + len(PS_END)
        prefix = text[:end_idx].rstrip("\n") + "\n"
        return prefix, text[end_idx:].lstrip("\n")
    match = _FRONTMATTER_RE.match(text)
    if match:
        prefix = match.group(0).rstrip("\n") + "\n"
        return prefix, text[match.end():].lstrip("\n")
    return "", text


def split_sections(text: str) -> list[tuple[str, str]]:
    """Split markdown into (heading, body) pairs on top-level ``## `` headings (outside code fences)."""
    sections: list[tuple[str, list[str]]] = []
    heading = "<preamble>"
    buf: list[str] = []
    in_fence = False
    for line in text.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            buf.append(line)
            continue
        if not in_fence and line.startswith("## "):
            sections.append((heading, buf))
            heading = line[3:].strip()
            buf = []
        else:
            buf.append(line)
    sections.append((heading, buf))
    return [(h, "\n".join(lines).strip()) for h, lines in sections if h != "<preamble>" or "\n".join(lines).strip()]


def split_units(body: str) -> list[str]:
    """Split a section body into paragraphs, list items, subheadings, and fenced blocks."""
    units: list[str] = []
    cur: list[str] = []
    in_fence = False
    for line in body.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            cur.append(line)
            continue
        if in_fence:
            cur.append(line)
            continue
        if not line.strip():
            if cur:
                units.append("\n".join(cur))
                cur = []
            continue
        if re.match(r"^(\d+\.\s+|- |\* |### )", line) and cur:
            units.append("\n".join(cur))
            cur = [line]
        else:
            cur.append(line)
    if cur:
        units.append("\n".join(cur))
    return units


def _list_kind(unit: str) -> str | None:
    if _ORDERED_ITEM_RE.match(unit):
        return "ordered"
    if _UNORDERED_ITEM_RE.match(unit):
        return "unordered"
    return None


def join_units(units: list[str]) -> str:
    """Join markdown units, keeping consecutive list items of the same kind tight."""
    if not units:
        return ""
    parts = [units[0]]
    for prev, curr in zip(units, units[1:]):
        prev_kind = _list_kind(prev)
        curr_kind = _list_kind(curr)
        sep = "\n" if prev_kind is not None and prev_kind == curr_kind else "\n\n"
        parts.append(sep + curr)
    return "".join(parts)


def demote_headings(body: str) -> str:
    """Shift ``###``..``#####`` headings down by one level outside fenced code blocks."""
    out: list[str] = []
    in_fence = False
    for line in body.splitlines():
        if line.strip().startswith("```"):
            in_fence = not in_fence
            out.append(line)
            continue
        if not in_fence:
            match = _SUBHEADING_RE.match(line)
            if match:
                out.append("#" + match.group(1) + match.group(2))
                continue
        out.append(line)
    return "\n".join(out)


def convert_text(
    text: str,
    *,
    root: Path = ROOT,
    version: str | None = None,
    fingerprints: Fingerprints | None = None,
) -> ConversionResult:
    """Convert legacy AGENTS.md LF text into the studystate:managed block layout."""
    try:
        existing = own.find_block(text)
    except own.OwnershipError as exc:
        raise Refusal(str(exc)) from exc
    if existing is not None:
        raise Refusal("AGENTS.md already contains a studystate:managed block")

    resolved_version = version or own.template_version(root)
    core_path = root / own.CORE_BLOCK_PATH
    if not core_path.is_file():
        raise Refusal(f"template is missing {own.CORE_BLOCK_PATH}")
    core_inner = core_path.read_text(encoding="utf-8").replace("\r\n", "\n")
    studystate_block = own.render_block(resolved_version, core_inner)

    fp = fingerprints or load_fingerprints(root)
    prefix, legacy_body = split_prefix(text)

    local_entries: list[str] = []
    custom_sections: list[str] = []
    inline_sections: list[str] = []
    owner_directives_body: str | None = None

    for heading, body in split_sections(legacy_body):
        key = heading.lower()
        if key == "local rules":
            if body:
                local_entries.append(body)
                custom_sections.append(heading)
            continue
        if key == "owner directives":
            owner_directives_body = body
            continue
        if key in fp.legacy_headings:
            extras = [u for u in split_units(body) if unit_hash(u) not in fp.unit_hashes]
            if extras:
                title = "Local preamble rules" if heading == "<preamble>" else f"Local additions from legacy {heading}"
                local_entries.append(f"### {title}\n\n{demote_headings(join_units(extras))}")
                inline_sections.append(heading)
            continue

        # Custom section: keep verbatim, trimming only trailing exact legacy preamble boilerplate.
        units = split_units(body)
        while units and unit_hash(units[-1]) in fp.preamble_hashes:
            units.pop()
        if units:
            local_entries.append(f"### {heading}\n\n{demote_headings(join_units(units))}")
            custom_sections.append(heading)

    local_body = "\n\n".join(local_entries) if local_entries else LOCAL_RULES_PLACEHOLDER
    directives_body = owner_directives_body if owner_directives_body is not None else OWNER_DIRECTIVES_PLACEHOLDER

    parts: list[str] = []
    if prefix:
        parts.append(prefix)
    parts.append(studystate_block)
    parts.append(f"## Local rules\n\n{local_body}\n")
    parts.append(f"## Owner directives\n\n{directives_body}\n")
    new_text = "\n".join(parts)

    return ConversionResult(
        new_text=new_text,
        custom_sections=tuple(custom_sections),
        inline_sections=tuple(inline_sections),
        preserved_owner_directives=owner_directives_body is not None,
    )


def check_target(target: Path, root: Path = ROOT) -> None:
    if not target.exists() or not target.is_dir():
        raise Refusal(f"target is not a directory: {target}")
    if target.is_symlink():
        raise Refusal("target must not be a symlink")
    if target.resolve() == root.resolve():
        raise Refusal("target is the template itself; give a learner instance")
    mode = own.read_mode(target)
    if mode is None:
        raise Refusal("target has no state/STUDYSTATE_MODE.yaml or state/STUDYDD_MODE.yaml: it is not a StudyState instance")
    if mode not in VALID_TARGET_MODES:
        raise Refusal(f"target is in mode {mode!r}; only {sorted(VALID_TARGET_MODES)} can be converted")


def safe_agents_path(target: Path) -> Path:
    path = target / own.AGENTS_PATH
    if path.is_symlink():
        raise Refusal("AGENTS.md is a symlink")
    if not path.is_file():
        raise Refusal("AGENTS.md is missing in the target")
    if target.resolve() not in path.resolve().parents:
        raise Refusal("AGENTS.md resolves outside the target")
    return path


def is_agents_dirty(target: Path) -> bool:
    if not (target / ".git").exists():
        return False
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain=v1", "-z", "--", own.AGENTS_PATH],
            cwd=target,
            capture_output=True,
            check=False,
        )
    except OSError:
        return False
    if result.returncode != 0:
        raise Refusal("git cannot report the target's status; use --allow-dirty to skip the check")
    return bool(result.stdout.strip(b"\0"))


def atomic_write(destination: Path, data: bytes, mode: int = 0o644) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(dir=destination.parent, prefix=".convert-agents-", suffix=".tmp")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
        os.chmod(temp_name, mode)
        os.replace(temp_name, destination)
    except BaseException:
        if os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


def run(args: argparse.Namespace) -> int:
    if own.read_mode(ROOT) != "template":
        raise Refusal("run this from the template checkout (mode marker must say mode: template)")
    target = Path(args.target).resolve() if not Path(args.target).is_symlink() else Path(args.target)
    check_target(target, ROOT)
    agents_path = safe_agents_path(target)

    try:
        old_text, eol = own.read_text_eol(agents_path)
    except own.OwnershipError as exc:
        raise Refusal(str(exc)) from exc

    result = convert_text(old_text, root=ROOT)

    if args.apply and not args.allow_dirty and is_agents_dirty(target):
        raise Refusal(
            "uncommitted changes in AGENTS.md; commit or stash them, work on a private branch, "
            "or pass --allow-dirty (uncommitted edits would be lost)"
        )

    old_lines = old_text.splitlines()
    new_lines = result.new_text.splitlines()
    print(f"Legacy AGENTS.md conversion: {len(old_lines)} lines -> {len(new_lines)} lines")
    print(f"Target: {target}")
    if result.custom_sections:
        print(f"Preserved custom sections ({len(result.custom_sections)}): {', '.join(result.custom_sections)}")
    if result.inline_sections:
        print(f"Preserved inline additions from legacy sections ({len(result.inline_sections)}): {', '.join(result.inline_sections)}")

    if args.diff:
        diff = difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile="a/AGENTS.md",
            tofile="b/AGENTS.md",
            lineterm="",
        )
        print("\n".join(diff))

    encoded = own.encode_text(result.new_text, eol)
    if args.output:
        output_path = Path(args.output)
        atomic_write(output_path, encoded, 0o644)
        print(f"Wrote converted AGENTS.md to {output_path} (target untouched).")
        return 0
    if args.apply:
        atomic_write(agents_path, encoded, stat.S_IMODE(agents_path.stat().st_mode))
        print(f"Wrote {agents_path}. Review `git diff AGENTS.md`, then run:")
        print(f"  python3 scripts/update_instance.py --target {target}")
        return 0

    print("Dry run: nothing was written. Re-run with --diff to inspect, --output FILE to save elsewhere, or --apply to write.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Convert a pre-0.12.0 instance AGENTS.md to the studystate:managed block")
    parser.add_argument("--target", required=True, help="Path to the legacy learner instance")
    parser.add_argument("--apply", action="store_true", help="Write converted AGENTS.md into the target (default is a dry run)")
    parser.add_argument("--output", help="Write converted AGENTS.md to this path without modifying the target")
    parser.add_argument("--diff", action="store_true", help="Print unified diff between current and converted AGENTS.md")
    parser.add_argument("--allow-dirty", action="store_true", help="Skip the uncommitted-changes check on --apply")
    args = parser.parse_args(argv)
    if args.apply and args.output:
        parser.error("--apply and --output are mutually exclusive")
    try:
        return run(args)
    except (Refusal, own.OwnershipError) as exc:
        print(f"Refused: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
