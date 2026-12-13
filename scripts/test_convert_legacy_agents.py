#!/usr/bin/env python3
"""Tests for scripts/convert_legacy_agents.py: converting pre-0.12.0 AGENTS.md files."""

from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import convert_legacy_agents as conv  # noqa: E402
import template_ownership as own  # noqa: E402
import testkit  # noqa: E402

PROJECTSTATE_PREFIX = """---
repo_role: downstream_project
projectstate_version: "projectstate-template-v6"
profile: core
initialized_on: 2026-09-14
last_updated: 2026-09-14
---

<!-- projectstate:managed:start release=6.5.0 -->
# ProjectState contract

Keep this ProjectState block verbatim.
<!-- projectstate:managed:end -->
"""

VANILLA_LEGACY_BODY = """# AGENTS.md — StudyDD Agent-Operated Learning Loop

**Read this file before you act.**

StudyDD is a repo-native study brain operated by coding agents. It is not a human-facing app. A coding agent — Codex, Kimi Code, Claude Code, ChatGPT agent, or similar — runs the learning loop inside the repository.

The human says: **"Start a StudyDD session."**

The agent then runs the full lifecycle: verify, read, choose, ask, wait, grade, update, validate, hand off.

## Core Rules

### 1. The Learner's Current State Is The Source Of Truth

Ground questions, grading, and advice in `state/STUDY_STATE.yaml`, `state/SKILL_MAP.yaml`, `state/EVIDENCE_LOG.md`, `targets/`, `sessions/SESSION_LOG.md`, and `sources/SOURCE_INDEX.md`. Do not invent state. Do not ignore state.

## Session Flow

1. Read `AGENTS.md` and safety protocols.
2. Verify repo path and remote.
3. Run `python3 scripts/check_studydd.py`.

## When You Are Unsure

If the state files are missing, incomplete, or contradictory, initialize or repair them before proceeding. If the learner's goal is unclear, ask one clarifying question at a time. If you are unsure whether an answer is correct, say so and propose how to validate it against trusted sources.
"""

CUSTOMIZED_LEGACY_AGENTS = (
    PROJECTSTATE_PREFIX
    + "\n"
    + """# AGENTS.md — StudyDD Agent-Operated Learning Loop

**Read this file before you act.**

StudyDD is a repo-native study brain operated by coding agents. It is not a human-facing app. A coding agent — Codex, Kimi Code, Claude Code, ChatGPT agent, or similar — runs the learning loop inside the repository.

> **Agent role:** Local tutor instance for certification prep.

## Custom Drill Mode

Run `python3 scripts/local_drill.py` before timed checkpoints.

### Subheading inside custom section

Keep subheadings nested cleanly under Local rules.

The human says: **"Start a StudyDD session."**

The agent then runs the full lifecycle: verify, read, choose, ask, wait, grade, update, validate, hand off.

## Core Rules

### 10. Keep Answers Read-Aloud Friendly

Prefer plain language and short paragraphs. Avoid dense tables unless they clearly add value. The learner may be reading on a phone or screen-sharing.

**Voice rule:** Speak every grade once in plain sentences.

- Keep sentences short.
- Avoid code blocks in spoken text.

## Question Quality Gate

See `protocols/QUESTION_QUALITY.md`.

Also run `python3 scripts/local_plausibility.py check` after editing any card.

## Session Flow

0. Sync the remote before starting.
1. Read `AGENTS.md` and safety protocols.
2. Verify repo path and remote.

## Local Helper Notes

Keep notes concise and dated.

## Owner directives

- 2026-10-06, until revoked: Prefer concrete examples over abstract summaries.
"""
)


def _make_legacy_instance(tmp: str | Path, agents_text: str, *, crlf: bool = False) -> tuple[Path, Path]:
    tmp_path = Path(tmp)
    template = testkit.copy_template(tmp_path)
    instance = testkit.make_learner_instance(tmp_path, "Study_Legacy", template=template)
    lock_path = instance / own.LOCK_PATH
    if lock_path.is_file():
        lock_path.unlink()
    data = agents_text.replace("\n", "\r\n").encode("utf-8") if crlf else agents_text.encode("utf-8")
    (instance / own.AGENTS_PATH).write_bytes(data)
    testkit.commit_all(instance, "legacy instance before 0.12.0")
    return template, instance


def test_vanilla_legacy_instance_converts_and_unblocks_update_instance() -> None:
    with testkit.tempdir("studystate-convert-") as tmp:
        template, instance = _make_legacy_instance(tmp, VANILLA_LEGACY_BODY)
        before_bytes = (instance / own.AGENTS_PATH).read_bytes()

        # Before conversion, update_instance refuses because there is no studystate:managed block.
        refused = testkit.script("update_instance.py", "--target", str(instance), cwd=template, check=False)
        assert refused.returncode == 2 and "convert_legacy_agents.py" in refused.stderr

        # Dry run writes nothing.
        dry = testkit.script("convert_legacy_agents.py", "--target", str(instance), "--diff", cwd=template, check=False)
        assert dry.returncode == 0, dry.stdout + dry.stderr
        assert "Dry run: nothing was written" in dry.stdout
        assert "@@" in dry.stdout, "--diff must print unified diff hunks"
        assert (instance / own.AGENTS_PATH).read_bytes() == before_bytes

        # --apply writes the studystate:managed block and placeholders.
        applied = testkit.script("convert_legacy_agents.py", "--target", str(instance), "--apply", cwd=template, check=False)
        assert applied.returncode == 0, applied.stdout + applied.stderr
        converted = (instance / own.AGENTS_PATH).read_text(encoding="utf-8")
        block = own.find_block(converted)
        assert block is not None and block.release == own.template_version(template)
        assert "## Local rules" in converted and "## Owner directives" in converted
        assert "StudyDD Agent-Operated Learning Loop" not in converted

        # Re-running refuses cleanly (idempotency guard).
        rerun = testkit.script("convert_legacy_agents.py", "--target", str(instance), cwd=template, check=False)
        assert rerun.returncode == 2 and "already contains a studystate:managed block" in rerun.stderr

        # Commit converted AGENTS.md; update_instance.py now advances cleanly past AGENTS.md.
        testkit.commit_all(instance, "convert AGENTS.md to studystate block")
        upd = testkit.script("update_instance.py", "--target", str(instance), cwd=template, check=False)
        assert upd.returncode == 0, upd.stdout + upd.stderr
        assert "AGENTS.md#studystate-block" not in upd.stdout


def test_customized_legacy_instance_preserves_projectstate_custom_sections_and_inline_rules() -> None:
    with testkit.tempdir("studystate-convert-") as tmp:
        template, instance = _make_legacy_instance(tmp, CUSTOMIZED_LEGACY_AGENTS)
        out_file = Path(tmp) / "preview-AGENTS.md"

        # --output writes elsewhere without touching target.
        res = testkit.script(
            "convert_legacy_agents.py", "--target", str(instance), "--output", str(out_file), cwd=template, check=False
        )
        assert res.returncode == 0, res.stdout + res.stderr
        assert out_file.is_file()
        assert testkit.git(instance, "status", "--porcelain").strip() == "", "--output must not modify target"

        text = out_file.read_text(encoding="utf-8")
        assert text.startswith(PROJECTSTATE_PREFIX), "ProjectState prefix must survive byte-for-byte"
        block = own.find_block(text)
        assert block is not None and block.release == own.template_version(template)

        # Custom sections and inline additions all survive under ## Local rules.
        for expected in (
            "### Local preamble rules",
            "> **Agent role:** Local tutor instance for certification prep.",
            "### Custom Drill Mode",
            "Run `python3 scripts/local_drill.py` before timed checkpoints.",
            "#### Subheading inside custom section",
            "### Local additions from legacy Core Rules",
            "**Voice rule:** Speak every grade once in plain sentences.",
            "- Keep sentences short.\n- Avoid code blocks in spoken text.",
            "### Local additions from legacy Question Quality Gate",
            "Also run `python3 scripts/local_plausibility.py check` after editing any card.",
            "### Local additions from legacy Session Flow",
            "0. Sync the remote before starting.",
            "### Local Helper Notes",
            "Keep notes concise and dated.",
            "## Owner directives\n\n- 2026-10-06, until revoked: Prefer concrete examples over abstract summaries.",
        ):
            assert expected in text, f"missing expected preserved text:\n{expected}\n---\n{text}"

        # Trailing legacy preamble boilerplate inside custom section was stripped.
        assert 'The human says: **"Start a StudyDD session."**' not in text
        # Legacy standard headings were replaced by the managed block, not duplicated.
        assert "\n## Question Quality Gate\n" not in text
        assert "\n## Core Rules\n" not in text


def test_crlf_preserved_and_mixed_endings_refused() -> None:
    with testkit.tempdir("studystate-convert-") as tmp:
        template, instance = _make_legacy_instance(tmp, VANILLA_LEGACY_BODY, crlf=True)
        applied = testkit.script("convert_legacy_agents.py", "--target", str(instance), "--apply", cwd=template, check=False)
        assert applied.returncode == 0, applied.stdout + applied.stderr
        data = (instance / own.AGENTS_PATH).read_bytes()
        assert data.count(b"\r\n") == data.count(b"\n") and data.count(b"\r\n") > 10, "CRLF must round-trip cleanly"

    with testkit.tempdir("studystate-convert-") as tmp:
        template, instance = _make_legacy_instance(tmp, VANILLA_LEGACY_BODY)
        agents = instance / own.AGENTS_PATH
        agents.write_bytes(agents.read_bytes().replace(b"\n", b"\r\n", 2))
        testkit.commit_all(instance, "mixed endings")
        refused = testkit.script("convert_legacy_agents.py", "--target", str(instance), cwd=template, check=False)
        assert refused.returncode == 2 and "mixes CRLF and LF" in refused.stderr


def test_dirty_guard_and_unsafe_targets_are_refused() -> None:
    with testkit.tempdir("studystate-convert-") as tmp:
        tmp_path = Path(tmp)
        template, instance = _make_legacy_instance(tmp_path, VANILLA_LEGACY_BODY)
        agents = instance / own.AGENTS_PATH
        agents.write_text(agents.read_text(encoding="utf-8") + "\n## Unsaved Rule\n\nKeep me.\n", encoding="utf-8")

        refused = testkit.script("convert_legacy_agents.py", "--target", str(instance), "--apply", cwd=template, check=False)
        assert refused.returncode == 2 and "uncommitted changes" in refused.stderr

        allowed = testkit.script(
            "convert_legacy_agents.py", "--target", str(instance), "--apply", "--allow-dirty", cwd=template, check=False
        )
        assert allowed.returncode == 0, allowed.stdout + allowed.stderr
        assert "### Unsaved Rule" in agents.read_text(encoding="utf-8")

        # --apply and --output conflict.
        conflict = testkit.script(
            "convert_legacy_agents.py", "--target", str(instance), "--apply", "--output", str(tmp_path / "x.md"),
            cwd=template, check=False,
        )
        assert conflict.returncode == 2

        # Template itself and non-instances are refused.
        for bad_target, expected in (
            (template, "template itself"),
            (tmp_path / "missing", "not a directory"),
            (tmp_path, "not a StudyState instance"),
        ):
            res = testkit.script("convert_legacy_agents.py", "--target", str(bad_target), cwd=template, check=False)
            assert res.returncode == 2 and expected in res.stderr, (bad_target, res.stderr)

        if os.name != "nt":
            sym_instance = testkit.make_learner_instance(tmp_path, "Study_Symlink", template=template)
            outside = tmp_path / "outside.md"
            outside.write_text(VANILLA_LEGACY_BODY, encoding="utf-8")
            (sym_instance / own.AGENTS_PATH).unlink()
            (sym_instance / own.AGENTS_PATH).symlink_to(outside)
            sym_refused = testkit.script("convert_legacy_agents.py", "--target", str(sym_instance), cwd=template, check=False)
            assert sym_refused.returncode == 2 and "symlink" in sym_refused.stderr


def test_fingerprints_file_loads_and_matches_known_legacy_headings() -> None:
    fp = conv.load_fingerprints(testkit.ROOT)
    assert "<preamble>" in fp.legacy_headings
    assert "core rules" in fp.legacy_headings
    assert "session flow" in fp.legacy_headings
    assert len(fp.unit_hashes) > 100


def main() -> int:
    tests = [fn for name, fn in sorted(globals().items()) if name.startswith("test_") and callable(fn)]
    failed: list[tuple[str, BaseException]] = []
    for test in tests:
        print(f"Running {test.__name__}...")
        try:
            test()
            print("  passed")
        except BaseException as exc:  # noqa: BLE001 - report every failure, then exit non-zero
            print(f"  failed: {exc!r}")
            failed.append((test.__name__, exc))
    if failed:
        print("\nFailed tests:")
        for name, exc in failed:
            print(f"  - {name}: {exc!r}")
        return 1
    print("\nAll convert_legacy_agents tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
