#!/usr/bin/env python3
"""Tests for the Phase 2 canonical StudyState layout and read-only legacy migration.

Covers:
- canonical layout detection, canonical-only compat-view schema ID, and absence of
  all retired Phase 1 legacy artifacts;
- read-only validation of pre-0.14.0 ``legacy`` instances by ``check_studystate.py``;
- fail-closed refusal of ``update_instance.py`` and ``init_learner.py`` on ``legacy``
  and ``dual`` layouts with exact migration guidance;
- one-step forward migration (``legacy -> canonical``, ``dual -> canonical``),
  mechanical upgrade cleanup of retired 0.14.0 shims from an older lock, and
  reversible ``--rollback`` preserving learner edits, upgrade history, and comments;
- split-brain drift refusal across validator, updater, release check, and migration CLI;
- dirty-tree guard, CRLF preservation, and canonical agent-facing docs.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import studystate_paths as sp  # noqa: E402
import template_ownership as own  # noqa: E402
import testkit  # noqa: E402

ROOT = testkit.ROOT


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_legacy_instance(work: Path, name: str = "Study_Legacy") -> Path:
    """Cast an instance and roll it back to pre-0.14.0 legacy layout (STUDYDD_* + .studydd/ only)."""
    inst = testkit.make_learner_instance(work, name=name)
    testkit.commit_all(inst, "initial canonical cast")
    rb = testkit.script("migrate_identifiers.py", "--target", str(inst), "--rollback", "--apply", cwd=ROOT, check=False)
    assert rb.returncode == 0, rb.stdout + rb.stderr
    shutil.rmtree(inst / sp.CANONICAL_RUNTIME_DIR, ignore_errors=True)
    gitignore = inst / ".gitignore"
    lines = [
        line
        for line in gitignore.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith(".studystate")
    ]
    gitignore.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    testkit.commit_all(inst, "legacy pre-0.14.0 layout")
    assert sp.detect_layout(inst) == "legacy"
    return inst


def test_schema_id_and_layout_detection() -> None:
    assert sp.is_compat_view_schema("studystate.compatibility-view/v1")
    assert not sp.is_compat_view_schema("studydd.compatibility-view/v1")
    assert not sp.is_compat_view_schema("unknown.view/v1")
    assert not sp.is_compat_view_schema(None)

    assert sp.detect_layout(ROOT) == "canonical"

    with testkit.tempdir("studystate-layout-") as tmp:
        empty = Path(tmp) / "empty"
        empty.mkdir()
        assert sp.detect_layout(empty) == "missing"

        (empty / "state").mkdir()
        (empty / sp.CANONICAL_MODE_PATH).write_text("mode: bootstrap\n", encoding="utf-8")
        (empty / sp.LEGACY_VERSION_PATH).write_text('template_version: "0.15.0"\n', encoding="utf-8")
        assert sp.detect_layout(empty) == "mixed"


def test_retired_legacy_artifacts_are_absent_and_no_runtime_mirror() -> None:
    for rel in (
        sp.LEGACY_MODE_PATH,
        sp.LEGACY_VERSION_PATH,
        "scripts/check_studydd.py",
        "scripts/setup_studydd.py",
        "docs/studydd-principles.md",
        "scripts/test_check_studydd_examples.py",
    ):
        assert not (ROOT / rel).exists(), f"retired legacy artifact still present: {rel}"

    assert (ROOT / sp.CANONICAL_CHECK_SCRIPT).is_file()
    assert (ROOT / sp.CANONICAL_SETUP_SCRIPT).is_file()
    assert (ROOT / sp.CANONICAL_PRINCIPLES_DOC).is_file()
    assert sp.gitignore_ignores(ROOT, ".studystate")
    assert not sp.gitignore_ignores(ROOT, ".studydd")
    assert sp.runtime_write_dirs(ROOT) == (ROOT / ".studystate", [])
    assert sp.PLACEHOLDER_AGENT_EMAILS == (
        "studystate-agent@example.invalid",
        "studystate-smoke-test@example.invalid",
    )


def test_legacy_instance_read_only_validation_and_one_step_migration() -> None:
    with testkit.tempdir("studystate-mig-legacy-") as tmp:
        work = Path(tmp)
        inst = make_legacy_instance(work)
        learner_files = [
            "state/STUDY_STATE.yaml",
            "state/SKILL_MAP.yaml",
            "state/EVIDENCE_LOG.md",
            "reviews/REVIEW_STATE.yaml",
            "targets/kit-target/TARGET.yaml",
        ]
        before = {rel: digest(inst / rel) for rel in learner_files}

        # Read-only validation still passes on a pre-0.14.0 legacy instance with a migration hint.
        chk = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert chk.returncode == 0, chk.stdout + chk.stderr
        assert "migrate_identifiers.py" in chk.stdout

        # update_instance.py fails closed on legacy layout and prints the exact migration command.
        upd_refused = testkit.script("update_instance.py", "--target", str(inst), cwd=ROOT, check=False)
        assert upd_refused.returncode == 2
        assert "migrate_identifiers.py" in upd_refused.stderr

        # Dry run writes nothing; --check exits 1.
        dry = testkit.script("migrate_identifiers.py", "--target", str(inst), cwd=ROOT, check=False)
        assert dry.returncode == 0 and "legacy -> canonical" in dry.stdout and "Dry run: nothing was written" in dry.stdout
        assert testkit.git(inst, "status", "--porcelain") == ""
        chk_mig = testkit.script("migrate_identifiers.py", "--target", str(inst), "--check", cwd=ROOT, check=False)
        assert chk_mig.returncode == 1

        # One-step legacy -> canonical migration succeeds without touching learner state.
        applied = testkit.script("migrate_identifiers.py", "--target", str(inst), "--apply", cwd=ROOT, check=False)
        assert applied.returncode == 0, applied.stdout + applied.stderr
        assert sp.detect_layout(inst) == "canonical"
        assert (inst / sp.CANONICAL_MODE_PATH).is_file() and not (inst / sp.LEGACY_MODE_PATH).exists()
        assert (inst / sp.CANONICAL_VERSION_PATH).is_file() and not (inst / sp.LEGACY_VERSION_PATH).exists()
        assert sp.gitignore_ignores(inst, ".studystate")
        assert {rel: digest(inst / rel) for rel in learner_files} == before
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0

        # Idempotent re-run.
        assert testkit.script("migrate_identifiers.py", "--target", str(inst), "--check", cwd=ROOT, check=False).returncode == 0
        testkit.commit_all(inst, "migrated legacy -> canonical")

        # Simulate retired 0.14.0 managed shims present in the instance and lock:
        # update_instance.py cleanly removes them during the 0.15.0 update.
        retired_shims = (
            "scripts/check_studydd.py",
            "scripts/setup_studydd.py",
            "docs/studydd-principles.md",
            "scripts/test_check_studydd_examples.py",
        )
        lock = own.read_lock(inst)
        assert lock is not None
        for rel in retired_shims:
            p = inst / rel
            p.write_text("# retired 0.14.0 shim\n", encoding="utf-8", newline="\n")
            lock["files"][rel] = own.digest_file(p)
        lock["template_version"] = "0.14.0"
        (inst / own.LOCK_PATH).write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8", newline="\n")
        testkit.commit_all(inst, "simulate pre-0.15.0 retired shims in lock")

        upd = testkit.script("update_instance.py", "--target", str(inst), "--apply", cwd=ROOT, check=False)
        assert upd.returncode == 0, upd.stdout + upd.stderr
        for rel in retired_shims:
            assert not (inst / rel).exists(), f"update_instance must remove retired managed shim {rel}"
        assert {rel: digest(inst / rel) for rel in learner_files} == before
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0


def test_dual_layout_refusal_migration_and_rollback_preserves_changes() -> None:
    with testkit.tempdir("studystate-mig-dual-") as tmp:
        work = Path(tmp)
        target = work / "Study_Bootstrap_Dual"
        testkit.script("create_instance.py", "--target", str(target), cwd=ROOT)
        assert sp.detect_layout(target) == "canonical"
        testkit.commit_all(target, "bootstrap canonical")

        # Transition bootstrap instance to dual layout: init_learner and update_instance must refuse it.
        to_dual = testkit.script(
            "migrate_identifiers.py", "--target", str(target), "--mode", "dual", "--apply", cwd=ROOT, check=False
        )
        assert to_dual.returncode == 0, to_dual.stdout + to_dual.stderr
        assert sp.detect_layout(target) == "dual"
        testkit.commit_all(target, "dual layout")

        init_refused = testkit.script(
            "init_learner.py",
            "--name", "Dual Learner",
            "--target-id", "dual-exam",
            "--title", "Dual Exam",
            "--skill-id", "dual-basics",
            cwd=target,
            check=False,
        )
        assert init_refused.returncode == 2 and "migrate_identifiers.py" in init_refused.stderr

        upd_refused = testkit.script("update_instance.py", "--target", str(target), cwd=ROOT, check=False)
        assert upd_refused.returncode == 2 and "migrate_identifiers.py" in upd_refused.stderr

        # One-step dual -> canonical restores canonical layout so init_learner and updates succeed.
        to_canon = testkit.script("migrate_identifiers.py", "--target", str(target), "--apply", cwd=ROOT, check=False)
        assert to_canon.returncode == 0, to_canon.stdout + to_canon.stderr
        assert sp.detect_layout(target) == "canonical"
        assert not (target / sp.LEGACY_MODE_PATH).exists()
        assert not (target / sp.LEGACY_VERSION_PATH).exists()

        init_ok = testkit.script(
            "init_learner.py",
            "--name", "Canon Learner",
            "--target-id", "canon-exam",
            "--title", "Canon Exam",
            "--skill-id", "canon-basics",
            cwd=target,
            check=False,
        )
        assert init_ok.returncode == 0, init_ok.stdout + init_ok.stderr
        assert testkit.load_yaml(target / sp.CANONICAL_MODE_PATH)["mode"] == "learner_instance"
        assert testkit.script("check_studystate.py", cwd=target, check=False).returncode == 0

        # Context pack writes .studystate/ only (never .studydd/).
        shutil.rmtree(target / sp.LEGACY_RUNTIME_DIR, ignore_errors=True)
        testkit.script("compact_state.py", cwd=target)
        pack = testkit.script("build_context_pack.py", "--task", "start_session", cwd=target)
        assert "Output: .studystate/context_pack.md" in pack.stdout
        assert (target / ".studystate" / "context_pack.md").is_file()
        assert not (target / ".studydd").exists()
        testkit.commit_all(target, "initialized canonical")

        # Update canonical instance from a newer synthetic template.
        template = testkit.copy_template(work, "Template_Next")
        next_ver = testkit.bump_patch_version(own.template_version(template))
        testkit.set_template_version(template, next_ver)
        testkit.script("template_release.py", "sync", cwd=template)
        testkit.commit_all(template, f"release {next_ver}")
        upd = testkit.script("update_instance.py", "--target", str(target), "--apply", cwd=template, check=False)
        assert upd.returncode == 0, upd.stdout + upd.stderr
        assert own.template_version(target) == next_ver
        testkit.commit_all(target, f"updated canonical to {next_ver}")

        # Rollback canonical -> legacy preserves learner_instance mode, version, history, and comments.
        rb_dry = testkit.script("migrate_identifiers.py", "--target", str(target), "--rollback", "--json", cwd=ROOT, check=False)
        assert rb_dry.returncode == 0
        payload = json.loads(rb_dry.stdout)
        assert payload["desired_layout"] == "legacy" and payload["changes_needed"] is True and payload["applied"] is False

        rb = testkit.script("migrate_identifiers.py", "--target", str(target), "--rollback", "--apply", cwd=ROOT, check=False)
        assert rb.returncode == 0, rb.stdout + rb.stderr
        assert sp.detect_layout(target) == "legacy"
        assert testkit.load_yaml(target / sp.LEGACY_MODE_PATH)["mode"] == "learner_instance"
        assert testkit.load_yaml(target / sp.LEGACY_MODE_PATH)["personalized"] is True
        assert testkit.load_yaml(target / sp.LEGACY_VERSION_PATH)["template_version"] == next_ver
        assert testkit.load_yaml(target / sp.LEGACY_VERSION_PATH)["upgrade_history"]
        assert "# StudyState template version tracking." in (target / sp.LEGACY_VERSION_PATH).read_text(encoding="utf-8")
        assert testkit.script("check_studystate.py", cwd=target, check=False).returncode == 0


def test_split_brain_drift_fails_closed() -> None:
    with testkit.tempdir("studystate-split-") as tmp:
        work = Path(tmp)
        inst = testkit.make_learner_instance(work)
        testkit.commit_all(inst, "clean canonical")
        assert (
            testkit.script(
                "migrate_identifiers.py", "--target", str(inst), "--mode", "dual", "--apply", cwd=ROOT, check=False
            ).returncode
            == 0
        )
        testkit.commit_all(inst, "clean dual")

        # Introduce mode split-brain: edit only the legacy file.
        legacy_mode = inst / sp.LEGACY_MODE_PATH
        data = testkit.load_yaml(legacy_mode)
        data["mode"] = "bootstrap"
        testkit.save_yaml(legacy_mode, data)

        chk = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert chk.returncode == 1 and "Mode marker drift" in chk.stdout
        upd = testkit.script("update_instance.py", "--target", str(inst), cwd=ROOT, check=False)
        assert upd.returncode == 2
        mig = testkit.script("migrate_identifiers.py", "--target", str(inst), "--allow-dirty", cwd=ROOT, check=False)
        assert mig.returncode == 2

        # Introduce version split-brain in a template copy by planting a conflicting legacy version file.
        template = testkit.copy_template(work, "Template_Split")
        canon_ver = (template / sp.CANONICAL_VERSION_PATH).read_text(encoding="utf-8")
        (template / sp.LEGACY_VERSION_PATH).write_text(
            canon_ver.replace(own.template_version(template), "9.9.9", 1),
            encoding="utf-8",
            newline="\n",
        )
        rel_chk = testkit.script("template_release.py", "check", cwd=template, check=False)
        assert rel_chk.returncode == 1
        tpl_chk = testkit.script("check_studystate.py", cwd=template, check=False)
        assert tpl_chk.returncode == 1 and "Template version marker drift" in tpl_chk.stdout


def test_dirty_tree_guard_and_crlf_preservation() -> None:
    with testkit.tempdir("studystate-mig-dirty-") as tmp:
        work = Path(tmp)
        inst = make_legacy_instance(work)

        # Convert legacy files to CRLF and commit.
        for rel in (sp.LEGACY_MODE_PATH, sp.LEGACY_VERSION_PATH, ".gitignore"):
            p = inst / rel
            p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        testkit.commit_all(inst, "crlf legacy")

        # Dirty .gitignore blocks migration without --allow-dirty.
        gi = inst / ".gitignore"
        gi.write_bytes(gi.read_bytes() + b"# scratch\r\n")
        refused = testkit.script("migrate_identifiers.py", "--target", str(inst), "--apply", cwd=ROOT, check=False)
        assert refused.returncode == 2 and "uncommitted changes" in refused.stderr

        allowed = testkit.script(
            "migrate_identifiers.py", "--target", str(inst), "--apply", "--allow-dirty", cwd=ROOT, check=False
        )
        assert allowed.returncode == 0, allowed.stdout + allowed.stderr
        assert sp.detect_layout(inst) == "canonical"
        assert b"\r\n" in (inst / sp.CANONICAL_MODE_PATH).read_bytes(), "CRLF preserved on created canonical mode file"
        assert b"\r\n" in (inst / ".gitignore").read_bytes(), "CRLF preserved on updated .gitignore"


def test_agent_facing_docs_use_canonical_identifiers() -> None:
    """Enforce docs/naming-and-compatibility.md rule 1 across managed agent-facing prose.

    Guards against regressions where prompts, protocols, study skills, or guides still
    reference retired legacy shims or legacy runtime lock/cache paths.
    """
    retired_tokens = (
        "check_studydd.py",
        "setup_studydd.py",
        "studydd-principles.md",
        "studydd-agent@example.invalid",
        ".studydd/writer.lock",
    )
    checked_files: list[Path] = [
        ROOT / "NEXT_ACTIONS.md",
        ROOT / "CONTRIBUTING.md",
        ROOT / "SECURITY.md",
        ROOT / ".github" / "pull_request_template.md",
        ROOT / "docs" / "setup.md",
        ROOT / "docs" / "agent-native-quickstart.md",
        ROOT / "docs" / "demo-walkthrough.md",
        ROOT / "docs" / "first-run-walkthrough.md",
        *sorted((ROOT / "docs").glob("how-to-use-with-*.md")),
        *sorted((ROOT / "PROMPTS").glob("*.md")),
        *sorted((ROOT / "protocols").glob("*.md")),
        *sorted((ROOT / "study_skills").rglob("*.md")),
    ]
    legacy_paired_tokens = (
        ("state/STUDYDD_MODE.yaml", "state/STUDYSTATE_MODE.yaml"),
        ("state/STUDYDD_TEMPLATE_VERSION.yaml", "state/STUDYSTATE_TEMPLATE_VERSION.yaml"),
        (".studydd/", ".studystate/"),
    )
    offenders: list[str] = []
    for path in checked_files:
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(ROOT).as_posix()
        for token in retired_tokens:
            if token in text:
                offenders.append(f"{rel} still references retired {token}")
        for legacy_tok, canon_tok in legacy_paired_tokens:
            if legacy_tok in text and canon_tok not in text:
                offenders.append(f"{rel} references {legacy_tok} without canonical {canon_tok}")
    assert not offenders, "Retired legacy identifiers remain in agent-facing docs:\n  " + "\n  ".join(offenders)

    for rel in (
        "PROMPTS/create_new_instance_from_template.md",
        "protocols/INSTANTIATE_TEMPLATE.md",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "state/STUDYSTATE_MODE.yaml" in text, f"{rel} must reference state/STUDYSTATE_MODE.yaml"
        assert "init_learner.py" in text, f"{rel} must point at scripts/init_learner.py"

    assert "scripts/check_studystate.py" in (ROOT / "study_skills" / "README.md").read_text(encoding="utf-8")
    assert "scripts/setup_studystate.py" in (ROOT / "docs" / "setup.md").read_text(encoding="utf-8")


def main() -> int:
    tests = [fn for name, fn in sorted(globals().items()) if name.startswith("test_") and callable(fn)]
    failed: list[tuple[str, BaseException]] = []
    for test in tests:
        print(f"Running {test.__name__}...")
        try:
            test()
            print("  passed")
        except BaseException as exc:  # noqa: BLE001
            print(f"  failed: {exc!r}")
            failed.append((test.__name__, exc))
    if failed:
        print("\nFailed tests:")
        for name, exc in failed:
            print(f"  - {name}: {exc!r}")
        return 1
    print("\nAll identifier migration tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
