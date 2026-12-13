#!/usr/bin/env python3
"""Tests for scripts/template_release.py and the ownership guard in create_instance.py."""

from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import template_ownership as own  # noqa: E402
import testkit  # noqa: E402

ROOT = testkit.ROOT


def release(root: Path, command: str):
    return testkit.script("template_release.py", command, cwd=root, check=False)


def test_the_real_template_passes_its_own_check() -> None:
    result = release(ROOT, "check")
    assert result.returncode == 0, result.stdout + result.stderr


def test_an_unclassified_file_is_reported_and_blocks_instance_creation() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        (copy / "stray-notes.txt").write_text("scratch", encoding="utf-8", newline="\n")
        result = release(copy, "check")
        assert result.returncode == 1 and "stray-notes.txt" in result.stdout

        created = testkit.script(
            "create_instance.py", "--target", str(Path(tmp) / "Study_Stray"), "--remote", "https://example.invalid/s.git",
            cwd=copy, check=False,
        )
        assert created.returncode == 1 and "stray-notes.txt" in created.stdout
        assert not (Path(tmp) / "Study_Stray").exists(), "nothing is created when ownership is unclear"


def test_block_drift_is_caught_and_sync_repairs_it() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        core = copy / own.CORE_BLOCK_PATH
        core.write_text(core.read_text(encoding="utf-8") + "\nA new rule.\n", encoding="utf-8", newline="\n")
        result = release(copy, "check")
        assert result.returncode == 1 and "differs from core/AGENTS.studystate.md" in result.stdout

        assert release(copy, "sync").returncode == 0
        assert "A new rule." in (copy / own.AGENTS_PATH).read_text(encoding="utf-8")
        again = release(copy, "check")
        assert again.returncode == 0, again.stdout
        assert "already matches" in release(copy, "sync").stdout, "sync is idempotent"


def test_sync_changes_only_the_block() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        before = (copy / own.AGENTS_PATH).read_text(encoding="utf-8")
        block = own.find_block(before)
        core = copy / own.CORE_BLOCK_PATH
        core.write_text(core.read_text(encoding="utf-8") + "\nAnother rule.\n", encoding="utf-8", newline="\n")
        release(copy, "sync")
        after = (copy / own.AGENTS_PATH).read_text(encoding="utf-8")
        assert after[: block.start] == before[: block.start], "the ProjectState block and frontmatter are untouched"
        assert after[after.index(own.BLOCK_END):] == before[before.index(own.BLOCK_END):], "local text is untouched"


def test_version_without_changelog_or_marker_is_caught() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        current = own.template_version(copy)
        testkit.set_template_version(copy, "9.9.9")
        result = release(copy, "check")
        assert result.returncode == 1
        assert f"release {current}" in result.stdout and "template_version is 9.9.9" in result.stdout
        assert "no '## 9.9.9' entry" in result.stdout


def test_missing_instance_scaffold_is_caught() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        (copy / "core" / "instance" / "PROJECT.md").unlink()
        result = release(copy, "check")
        assert result.returncode == 1 and "core/instance/PROJECT.md is missing" in result.stdout


def test_a_new_instance_gets_instance_files_and_no_maintenance_files() -> None:
    template_state = testkit.load_yaml(ROOT / "STATE.yaml")
    current_slice_id = template_state["current_slice"]["id"]
    assert current_slice_id and current_slice_id != "bootstrap-001", current_slice_id
    template_evidence_dirs = [
        f"evidence/{p.name}"
        for p in sorted((ROOT / "evidence").iterdir())
        if p.is_dir()
    ]
    assert f"evidence/{current_slice_id}" in template_evidence_dirs, template_evidence_dirs

    with testkit.tempdir("studystate-release-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        for rel in (
            "CHANGELOG.md",
            "core",
            "docs/adr",
            "scripts/update_instance.py",
            "scripts/template_release.py",
            *template_evidence_dirs,
        ):
            assert not (inst / rel).exists(), f"{rel} is template-only and must not reach an instance"
        assert "StudyState Template" not in (inst / "PROJECT.md").read_text(encoding="utf-8")
        inst_state_text = (inst / "STATE.yaml").read_text(encoding="utf-8")
        assert "template-hardening" not in inst_state_text
        assert current_slice_id not in inst_state_text, (
            f"template current slice {current_slice_id!r} leaked into cast instance STATE.yaml"
        )
        assert (inst / "evidence" / "bootstrap-001" / "summary.md").is_file()
        assert (inst / "scripts" / "projectstate_gate.py").is_file(), "an instance carries its own gate"
        agents = (inst / "AGENTS.md").read_text(encoding="utf-8")
        assert agents.count("projectstate:managed:start") == 1 and agents.count("studystate:managed:start") == 1
        assert "Read `core/MAINTAINING.md`" not in agents, "template maintenance rules stay out of an instance"
        assert "## Local rules" in agents and "## Owner directives" in agents


def test_a_new_instance_gate_is_honest_and_the_validator_is_green() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        gate = testkit.script("projectstate_gate.py", cwd=inst, check=False)
        assert gate.returncode == 1, "a scaffold cannot honestly be validated"
        assert "WARN" not in gate.stdout, "a fresh instance starts without size warnings: " + gate.stdout
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0


def test_an_instances_own_suite_and_ci_are_green_and_self_contained() -> None:
    """Template-scenario tests cast instances from the checkout, so they cannot run inside one."""
    with testkit.tempdir("studystate-release-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        suite = testkit.script("run_tests.py", cwd=inst, check=False)
        assert suite.returncode == 0, "an instance's own test suite must pass in the instance:\n" + suite.stdout[-1500:]
        tests = sorted(p.name for p in (inst / "scripts").glob("test_*.py"))
        assert tests and not any("journey" in t or "update_instance" in t or "release" in t for t in tests), tests

        workflow = (inst / ".github" / "workflows" / "validate.yml").read_text(encoding="utf-8")
        for template_only in ("template_release", "test_instance_journey", "clock-offset", "update_instance"):
            assert template_only not in workflow, f"the instance CI must not run template-only step {template_only!r}"
        for name in re.findall(r"scripts/([\w.]+\.py)", workflow):
            assert (inst / "scripts" / name).is_file(), f"the instance CI runs scripts/{name}, which the instance lacks"


def test_every_script_is_in_the_architecture_map() -> None:
    """AGENTS.md promises that docs/architecture.md lists every script; make it true."""
    text = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    missing = [p.name for p in sorted((ROOT / "scripts").glob("*.py")) if not p.name.startswith("test_") and p.name not in text]
    assert not missing, f"scripts missing from docs/architecture.md: {missing}"


def test_mode_and_version_files_keep_their_comments() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        target = Path(tmp) / "Study_Comments"
        testkit.run(
            [sys.executable, "scripts/create_instance.py", "--target", str(target), "--remote", "https://example.invalid/c.git"],
            cwd=ROOT,
        )
        mode = (target / own.MODE_PATH).read_text(encoding="utf-8")
        assert "# StudyState mode lifecycle" in mode, "the lifecycle documentation survives"
        assert "mode: bootstrap" in mode and 'template_origin: "https://github.com/lennertvhoy/StudyState_Template.git"' in mode
        version = (target / own.VERSION_PATH).read_text(encoding="utf-8")
        assert "# StudyState template version tracking." in version
        data = testkit.load_yaml(target / own.VERSION_PATH)
        assert data["instance_created_from_template_version"] == own.template_version(ROOT)


def test_git_identity_is_not_forced_on_the_learner() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        target = Path(tmp) / "Study_Identity"
        testkit.run(
            [sys.executable, "scripts/create_instance.py", "--target", str(target), "--remote", "https://example.invalid/i.git"],
            cwd=ROOT,
        )
        configured = testkit.run(["git", "config", "--global", "user.name"], cwd=target, check=False).stdout.strip()
        local = testkit.run(["git", "config", "--local", "user.name"], cwd=target, check=False).stdout.strip()
        if configured:
            assert local == "", "a learner with a global git identity keeps it"
        else:
            assert local, "without any identity a placeholder lets the first commit succeed"


def test_a_fork_or_template_copy_under_another_name_can_cast_instances() -> None:
    """GitHub's "Use this template" lets anyone pick any name; the mode marker decides, not the remote."""
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp), "my-study-template")
        testkit.git(copy, "remote", "set-url", "origin", "https://github.com/someone/my-study.git")
        check = testkit.script("check_studystate.py", cwd=copy, check=False)
        assert check.returncode == 0, check.stdout + check.stderr
        assert "fine for a fork" in check.stdout, "the validator explains instead of failing"

        inst = testkit.make_learner_instance(Path(tmp), template=copy)
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0

        # The safeguard that matters is kept: an instance must never point at the template remote.
        testkit.git(inst, "remote", "set-url", "origin", "https://github.com/lennertvhoy/StudyState_Template.git")
        wrong = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert wrong.returncode == 1 and "cannot use the StudyState_Template remote" in wrong.stdout


def test_an_instance_can_be_cast_without_a_remote() -> None:
    """A learner with no GitHub repository yet should not have to invent a URL."""
    with testkit.tempdir("studystate-release-") as tmp:
        target = Path(tmp) / "Study_NoRemote"
        result = testkit.script("create_instance.py", "--target", str(target), cwd=ROOT, check=False)
        assert result.returncode == 0, result.stdout + result.stderr
        assert testkit.run(["git", "remote"], cwd=target).stdout.strip() == ""
        assert testkit.script("check_studystate.py", cwd=target, check=False).returncode == 0


def test_creating_inside_the_template_is_refused() -> None:
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        result = testkit.script(
            "create_instance.py", "--target", str(copy / "nested"), "--remote", "https://example.invalid/n.git",
            cwd=copy, check=False,
        )
        assert result.returncode == 1 and "outside the template checkout" in result.stdout
        assert not (copy / "nested").exists()


def test_untracked_legacy_cache_dir_passes_release_check_but_tracked_fails() -> None:
    """Stale untracked .studydd/ runtime caches do not fail release check; tracked ones still do."""
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        legacy_dir = copy / ".studydd"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "context_pack.md").write_text("# stale cache\n", encoding="utf-8", newline="\n")
        (legacy_dir / "state_cache.json").write_text("{}\n", encoding="utf-8", newline="\n")

        ok = release(copy, "check")
        assert ok.returncode == 0, ok.stdout + ok.stderr

        tracked_legacy = legacy_dir / "tracked.txt"
        tracked_legacy.write_text("tracked\n", encoding="utf-8", newline="\n")
        testkit.git(copy, "add", "-f", ".studydd/tracked.txt")
        bad = release(copy, "check")
        assert bad.returncode == 1 and ".studydd/tracked.txt" in bad.stdout


def test_untracked_legacy_cache_dir_does_not_block_instance_creation() -> None:
    """create_instance.py shares template_ownership.template_files() SKIP_DIRS filtering natively."""
    with testkit.tempdir("studystate-release-") as tmp:
        copy = testkit.copy_template(Path(tmp))
        legacy_dir = copy / ".studydd"
        legacy_dir.mkdir(parents=True, exist_ok=True)
        (legacy_dir / "context_pack.md").write_text("# stale cache\n", encoding="utf-8", newline="\n")

        target = Path(tmp) / "Study_FromCachedTemplate"
        created = testkit.script(
            "create_instance.py", "--target", str(target), "--remote", "https://example.invalid/cached.git",
            cwd=copy, check=False,
        )
        assert created.returncode == 0, created.stdout + created.stderr
        assert not (target / ".studydd").exists(), "stale untracked .studydd cache must never be copied"

        tracked_legacy = legacy_dir / "tracked.txt"
        tracked_legacy.write_text("tracked\n", encoding="utf-8", newline="\n")
        testkit.git(copy, "add", "-f", ".studydd/tracked.txt")
        blocked = testkit.script(
            "create_instance.py", "--target", str(Path(tmp) / "Study_Blocked"),
            "--remote", "https://example.invalid/blocked.git",
            cwd=copy, check=False,
        )
        assert blocked.returncode == 1 and ".studydd/tracked.txt" in blocked.stdout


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
    print("\nAll template release tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
