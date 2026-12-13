#!/usr/bin/env python3
"""Consumer contract tests for StudyState <-> StatePort identifier layouts.

Exercises the full stability contract documented in ``docs/stateport-integration.md``
and ``docs/naming-and-compatibility.md`` across all consumer-relevant layouts:

- ``canonical`` : 0.15.0+ default (``STUDYSTATE_*`` only; ``.studystate/`` runtime dir)
- ``dual``      : 0.14.0 transition layout (``STUDYSTATE_*`` + ``STUDYDD_*`` kept in lockstep)
- ``legacy``    : pre-0.14.0 read-only layout (``STUDYDD_*`` only; ``.studydd/`` runtime dir)
- ``split_brain``: intentional canonical/legacy disagreement (must fail closed)

Default execution (no flags, discovered by ``scripts/run_tests.py`` and CI) is
completely self-contained and clock-independent.

Optional cross-repo verification::

    python3 scripts/test_stateport_contract.py --stateport-root /path/to/StatePort

When ``--stateport-root`` (or ``STATEPORT_COMPAT_ROOT``) is supplied, this script
also invokes StatePort's live ``fixtures/template-adapters/scripts/template_actions.py``
and ``TemplateAdapterRegistry().inspect()`` against freshly cast fixtures in all
four layouts, proving that ``legacy``, ``dual``, and ``canonical`` pass while
``split_brain`` fails closed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import studystate_paths as sp  # noqa: E402
import template_ownership as own  # noqa: E402
import testkit  # noqa: E402

ROOT = testkit.ROOT
T0 = datetime(2026, 10, 7, 10, 0, tzinfo=timezone.utc)


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_consumer_fixtures(work: Path) -> dict[str, Path]:
    """Cast four initialized instances covering every StatePort consumer layout."""
    fixtures: dict[str, Path] = {}

    canonical = testkit.make_learner_instance(work, name="Study_Consumer_Canonical")
    testkit.script("compact_state.py", cwd=canonical)
    testkit.script("build_context_pack.py", "--task", "start_session", cwd=canonical)
    testkit.commit_all(canonical, "canonical consumer fixture")
    assert sp.detect_layout(canonical) == "canonical"
    fixtures["canonical"] = canonical

    dual = testkit.make_learner_instance(work, name="Study_Consumer_Dual")
    testkit.commit_all(dual, "bootstrap before dual layout")
    mig = testkit.script(
        "migrate_identifiers.py",
        "--target",
        str(dual),
        "--mode",
        "dual",
        "--apply",
        cwd=ROOT,
        check=False,
    )
    assert mig.returncode == 0, mig.stdout + mig.stderr
    testkit.script("compact_state.py", cwd=dual)
    testkit.script("build_context_pack.py", "--task", "start_session", cwd=dual)
    testkit.commit_all(dual, "dual consumer fixture")
    assert sp.detect_layout(dual) == "dual"
    fixtures["dual"] = dual

    legacy = testkit.make_learner_instance(work, name="Study_Consumer_Legacy")
    testkit.commit_all(legacy, "bootstrap before legacy rollback")
    rb = testkit.script(
        "migrate_identifiers.py",
        "--target",
        str(legacy),
        "--rollback",
        "--apply",
        cwd=ROOT,
        check=False,
    )
    assert rb.returncode == 0, rb.stdout + rb.stderr
    shutil.rmtree(legacy / sp.CANONICAL_RUNTIME_DIR, ignore_errors=True)
    gitignore = legacy / ".gitignore"
    filtered = [
        line
        for line in gitignore.read_text(encoding="utf-8").splitlines()
        if not line.strip().startswith(".studystate")
    ]
    gitignore.write_text("\n".join(filtered) + "\n", encoding="utf-8", newline="\n")
    # Pre-0.14.0 legacy fixtures store their generated pack under .studydd/ (read-only fallback in 0.15.0).
    legacy_rt = legacy / sp.LEGACY_RUNTIME_DIR
    legacy_rt.mkdir(parents=True, exist_ok=True)
    (legacy_rt / sp.CONTEXT_PACK_FILENAME).write_text("# Legacy context pack fixture\n", encoding="utf-8")
    testkit.commit_all(legacy, "legacy consumer fixture")
    assert sp.detect_layout(legacy) == "legacy"
    fixtures["legacy"] = legacy

    split = testkit.make_learner_instance(work, name="Study_Consumer_SplitBrain")
    testkit.commit_all(split, "canonical baseline before split-brain")
    assert (
        testkit.script(
            "migrate_identifiers.py",
            "--target",
            str(split),
            "--mode",
            "dual",
            "--apply",
            cwd=ROOT,
            check=False,
        ).returncode
        == 0
    )
    testkit.commit_all(split, "dual baseline before split-brain")
    legacy_mode = split / sp.LEGACY_MODE_PATH
    legacy_data = testkit.load_yaml(legacy_mode)
    legacy_data["mode"] = "bootstrap"
    legacy_data["personalized"] = False
    testkit.save_yaml(legacy_mode, legacy_data)
    testkit.commit_all(split, "intentional split-brain mode conflict")
    assert sp.detect_layout(split) == "dual"
    fixtures["split_brain"] = split

    return fixtures


def test_canonical_layout_full_study_journey() -> None:
    """Prove a freshly cast canonical (0.15.0+) instance runs the entire learning and upgrade loop."""
    with testkit.tempdir("studystate-canon-journey-") as tmp:
        work = Path(tmp)
        inst = work / "Study_Canonical_Journey"
        testkit.script("create_instance.py", "--target", str(inst), cwd=ROOT)
        assert sp.detect_layout(inst) == "canonical"
        assert (inst / sp.CANONICAL_MODE_PATH).is_file()
        assert not (inst / sp.CANONICAL_MODE_PATH).is_symlink()
        assert not (inst / sp.LEGACY_MODE_PATH).exists()
        assert (inst / sp.CANONICAL_VERSION_PATH).is_file()
        assert not (inst / sp.CANONICAL_VERSION_PATH).is_symlink()
        assert not (inst / sp.LEGACY_VERSION_PATH).exists()
        testkit.commit_all(inst, "initial canonical cast")

        init = testkit.script(
            "init_learner.py",
            "--name",
            "Canonical Learner",
            "--target-id",
            testkit.TARGET_ID,
            "--title",
            "Canonical Journey Target",
            "--skill-id",
            testkit.SKILL_ID,
            cwd=inst,
            check=False,
        )
        assert init.returncode == 0, init.stdout + init.stderr
        assert not (inst / sp.LEGACY_MODE_PATH).exists(), "init_learner must not recreate legacy mode marker"
        mode_data = testkit.load_yaml(inst / sp.CANONICAL_MODE_PATH)
        assert mode_data["mode"] == "learner_instance" and mode_data["personalized"] is True
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0

        # Ensure an evidence entry exists for validate_touched_state and review scheduling.
        ev_log = inst / "state" / "EVIDENCE_LOG.md"
        ev_text = ev_log.read_text(encoding="utf-8")
        if testkit.EVIDENCE_ID not in ev_text:
            ev_log.write_text(
                ev_text.rstrip()
                + f"\n\n- **Date:** 2026-10-07\n- **Target ID:** {testkit.TARGET_ID}\n"
                + f"- **Skill ID:** {testkit.SKILL_ID}\n- **Question ID:** Q-CANON-001\n"
                + f"- **Evidence ID:** {testkit.EVIDENCE_ID}\n"
                + "- **Question summary:** Canonical journey check.\n"
                + "- **Learner answer summary:** Partly right.\n"
                + "- **Verdict:** partial\n- **Explanation:** Canonical fixture.\n"
                + "- **Confidence:** low\n",
                encoding="utf-8",
                newline="\n",
            )

        # Study loop: plan -> schedule weak review -> due -> complete -> source check -> compact -> pack.
        plan = testkit.script("plan_learning_activity.py", cwd=inst).stdout
        assert "StudyState recommendation:" in plan

        testkit.script(
            "schedule_review.py",
            "--skill-id",
            testkit.SKILL_ID,
            "--evidence-id",
            testkit.EVIDENCE_ID,
            "--target-id",
            testkit.TARGET_ID,
            "--grade",
            "partial",
            "--confidence",
            "low",
            "--now",
            T0.isoformat(),
            cwd=inst,
        )
        review_id = f"rev_{testkit.SKILL_ID}_20261007_100000"
        due = testkit.script(
            "select_next_study_action.py",
            "--now",
            (T0 + timedelta(hours=25)).isoformat(),
            cwd=inst,
        ).stdout
        assert "review first" in due and review_id in due

        done_at = T0 + timedelta(hours=25)
        testkit.script(
            "schedule_review.py",
            "--review-id",
            review_id,
            "--grade",
            "correct",
            "--confidence",
            "high",
            "--now",
            done_at.isoformat(),
            cwd=inst,
        )
        item = testkit.load_yaml(inst / "reviews" / "REVIEW_STATE.yaml")["review_items"][0]
        assert item["interval_days"] > 1 and item["last_result"] == "correct"

        # Shift review due date well into the future relative to the active (possibly offset) clock.
        reviews_path = inst / "reviews" / "REVIEW_STATE.yaml"
        reviews = testkit.load_yaml(reviews_path)
        reviews["review_items"][0]["due_at"] = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
        testkit.save_yaml(reviews_path, reviews)

        checked_at = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
        testkit.script(
            "record_source_check.py",
            "canon-official",
            "--target-id",
            testkit.TARGET_ID,
            "--outcome",
            "fresh",
            "--authority",
            "official",
            "--volatility",
            "volatile",
            "--checked-at",
            checked_at,
            "--summary",
            "Canonical layout official check.",
            cwd=inst,
        )

        # Compact + build context pack must write .studystate/ only (not .studydd/ context/cache).
        shutil.rmtree(inst / sp.LEGACY_RUNTIME_DIR, ignore_errors=True)
        testkit.script("compact_state.py", cwd=inst)
        pack = testkit.script("build_context_pack.py", "--task", "start_session", cwd=inst)
        assert "Output: .studystate/context_pack.md" in pack.stdout
        assert (inst / sp.CANONICAL_RUNTIME_DIR / sp.CONTEXT_PACK_FILENAME).is_file()
        assert (inst / sp.CANONICAL_RUNTIME_DIR / sp.STATE_CACHE_FILENAME).is_file()
        assert not (inst / sp.LEGACY_RUNTIME_DIR / sp.CONTEXT_PACK_FILENAME).exists()
        assert not (inst / sp.LEGACY_RUNTIME_DIR / sp.STATE_CACHE_FILENAME).exists()

        testkit.script(
            "validate_touched_state.py",
            "--skill-id",
            testkit.SKILL_ID,
            "--evidence-id",
            testkit.EVIDENCE_ID,
            cwd=inst,
        )
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0
        testkit.commit_all(inst, "canonical study loop complete")

        learner_files = [
            "state/STUDY_STATE.yaml",
            "state/SKILL_MAP.yaml",
            "state/EVIDENCE_LOG.md",
            "reviews/REVIEW_STATE.yaml",
            "sources/SOURCE_STATE.yaml",
        ]
        before = {rel: _digest(inst / rel) for rel in learner_files}

        # Mechanical update from a newer template keeps canonical layout intact.
        template = testkit.copy_template(work, "Template_Canon_Next")
        next_ver = testkit.bump_patch_version(own.template_version(template))
        testkit.set_template_version(template, next_ver)
        testkit.script("template_release.py", "sync", cwd=template)
        testkit.commit_all(template, f"release {next_ver}")

        upd = testkit.script("update_instance.py", "--target", str(inst), "--apply", cwd=template, check=False)
        assert upd.returncode == 0, upd.stdout + upd.stderr
        assert sp.detect_layout(inst) == "canonical", "update_instance must keep canonical layout"
        assert not (inst / sp.LEGACY_MODE_PATH).exists()
        assert not (inst / sp.LEGACY_VERSION_PATH).exists()
        assert own.template_version(inst) == next_ver
        assert {rel: _digest(inst / rel) for rel in learner_files} == before
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0
        testkit.commit_all(inst, f"updated canonical to {next_ver}")

        # Rollback back to legacy preserves learner state, mode, and upgrade history.
        rb = testkit.script(
            "migrate_identifiers.py", "--target", str(inst), "--rollback", "--apply", cwd=ROOT, check=False
        )
        assert rb.returncode == 0, rb.stdout + rb.stderr
        assert sp.detect_layout(inst) == "legacy"
        assert testkit.load_yaml(inst / sp.LEGACY_MODE_PATH)["mode"] == "learner_instance"
        assert testkit.load_yaml(inst / sp.LEGACY_VERSION_PATH)["template_version"] == next_ver
        assert {rel: _digest(inst / rel) for rel in learner_files} == before
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0


def test_consumer_layout_matrix_invariants() -> None:
    """Verify every consumer layout invariant and fail-closed refusal (split-brain and symlinks)."""
    with testkit.tempdir("studystate-matrix-") as tmp:
        work = Path(tmp)
        fixtures = build_consumer_fixtures(work)

        for layout in ("legacy", "dual", "canonical"):
            inst = fixtures[layout]
            assert sp.detect_layout(inst) == layout
            assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0, layout

            for marker in sp.present_mode_paths(inst) + sp.present_version_paths(inst):
                assert marker.is_file() and not marker.is_symlink(), f"{layout}: {marker} must be regular file"

            study_state = testkit.load_yaml(inst / "state" / "STUDY_STATE.yaml")
            assert isinstance(study_state.get("targets"), list)
            assert isinstance(study_state.get("workflow"), dict)
            assert study_state.get("active_target_id") == testkit.TARGET_ID
            assert (inst / "NEXT_ACTIONS.md").is_file()
            assert (inst / "PROJECT.md").is_file() and (inst / "STATE.yaml").is_file()

        # Split-brain fixture must fail closed across every validator and lifecycle script.
        split = fixtures["split_brain"]
        chk = testkit.script("check_studystate.py", cwd=split, check=False)
        assert chk.returncode == 1 and "Mode marker drift" in chk.stdout
        assert testkit.script("update_instance.py", "--target", str(split), cwd=ROOT, check=False).returncode == 2
        assert (
            testkit.script(
                "migrate_identifiers.py", "--target", str(split), "--rollback", "--allow-dirty", cwd=ROOT, check=False
            ).returncode
            == 2
        )

        # Symlinked compatibility marker must fail closed (docs/naming-and-compatibility.md rule 4).
        sym_inst = work / "Study_Symlink_Marker"
        shutil.copytree(fixtures["dual"], sym_inst)
        legacy_mode = sym_inst / sp.LEGACY_MODE_PATH
        legacy_mode.unlink()
        try:
            legacy_mode.symlink_to("STUDYSTATE_MODE.yaml")
        except (OSError, NotImplementedError):
            # Symlink creation may require elevated privileges on some Windows setups.
            return
        sym_chk = testkit.script("check_studystate.py", cwd=sym_inst, check=False)
        assert sym_chk.returncode == 1 and "not a symlink" in sym_chk.stdout
        sym_mig = testkit.script(
            "migrate_identifiers.py", "--target", str(sym_inst), "--mode", "canonical", "--allow-dirty", cwd=ROOT, check=False
        )
        assert sym_mig.returncode == 2 and "symlink" in sym_mig.stderr.lower()


def test_compat_view_schema_and_runtime_dir_contract() -> None:
    """Verify canonical compat-view schema ID and .studystate/ runtime rules with read-only legacy fallback."""
    assert sp.CANONICAL_COMPAT_VIEW_SCHEMA == "studystate.compatibility-view/v1"
    assert sp.is_compat_view_schema(sp.CANONICAL_COMPAT_VIEW_SCHEMA)
    for invalid in ("", None, 1, "studydd.compatibility-view/v1", "studystate.compatibility-view/v2", "other/v1"):
        assert not sp.is_compat_view_schema(invalid)

    with testkit.tempdir("studystate-runtime-") as tmp:
        work = Path(tmp)
        fixtures = build_consumer_fixtures(work)

        # Dual: writes .studystate/ only (no .studydd/ mirror in 0.15.0+); canonical is read first.
        dual = fixtures["dual"]
        assert sp.gitignore_ignores(dual, ".studystate")
        assert sp.runtime_write_dirs(dual) == (dual / ".studystate", [])
        assert not (dual / ".studydd" / "context_pack.md").exists()
        assert sp.runtime_read_path(dual, sp.CONTEXT_PACK_FILENAME) == dual / ".studystate" / "context_pack.md"

        # Canonical: .studystate/ only, gitignored; no .studydd/ context pack.
        canonical = fixtures["canonical"]
        assert sp.gitignore_ignores(canonical, ".studystate")
        assert (canonical / ".studystate" / "context_pack.md").is_file()
        assert not (canonical / ".studydd").exists()
        assert sp.runtime_read_path(canonical, sp.CONTEXT_PACK_FILENAME) == canonical / ".studystate" / "context_pack.md"

        # Legacy: read-only fallback still locates pre-0.14.0 .studydd/context_pack.md.
        legacy = fixtures["legacy"]
        assert sp.gitignore_ignores(legacy, ".studydd")
        assert (legacy / ".studydd" / "context_pack.md").is_file()
        assert not (legacy / ".studystate").exists()
        assert sp.runtime_read_path(legacy, sp.CONTEXT_PACK_FILENAME) == legacy / ".studydd" / "context_pack.md"


def verify_stateport_consumer(stateport_root: Path) -> None:
    """Exercise StatePort's live template_actions.py and TemplateAdapterRegistry against all 4 fixtures."""
    actions_script = stateport_root / "fixtures" / "template-adapters" / "scripts" / "template_actions.py"
    persistent_src = stateport_root / "packages" / "persistent-app" / "src"
    if not actions_script.is_file():
        raise AssertionError(f"StatePort template_actions.py not found under {stateport_root}")
    if not persistent_src.is_dir():
        raise AssertionError(f"StatePort persistent-app source not found under {stateport_root}")

    env = dict(os.environ)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    package_srcs = [str(p) for p in sorted((stateport_root / "packages").glob("*/src")) if p.is_dir()]
    existing_pp = env.get("PYTHONPATH", "")
    if existing_pp:
        package_srcs.append(existing_pp)
    env["PYTHONPATH"] = os.pathsep.join(package_srcs)

    with testkit.tempdir("studystate-stateport-probe-") as tmp:
        fixtures = build_consumer_fixtures(Path(tmp))

        for layout in ("legacy", "dual", "canonical"):
            inst = fixtures[layout]
            val = subprocess.run(
                [sys.executable, str(actions_script), "--root", str(inst), "--validate", "studystate"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert val.returncode == 0, f"{layout}: template_actions --validate failed: {val.stdout}{val.stderr}"

            insp = subprocess.run(
                [sys.executable, str(actions_script), "--root", str(inst), "--action", "inspect"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert insp.returncode == 0, f"{layout}: template_actions --action inspect failed: {insp.stdout}{insp.stderr}"
            insp_payload = json.loads(insp.stdout)
            assert insp_payload["summary"]["templateKind"] == "studystate", insp_payload
            assert insp_payload["summary"]["mode"] == "learner_instance", insp_payload

            chk = subprocess.run(
                [sys.executable, str(actions_script), "--root", str(inst), "--action", "check"],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert chk.returncode == 0, f"{layout}: template_actions --action check failed: {chk.stdout}{chk.stderr}"
            chk_payload = json.loads(chk.stdout)
            assert chk_payload["verdict"] != "invalid", f"{layout}: check returned invalid: {chk_payload}"

            reg = subprocess.run(
                [
                    sys.executable,
                    "-c",
                    (
                        "import json, sys; from pathlib import Path; "
                        "from stateport_persistent_app.template_adapters import TemplateAdapterRegistry; "
                        "print(json.dumps(TemplateAdapterRegistry().inspect(Path(sys.argv[1]))))"
                    ),
                    str(inst),
                ],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert reg.returncode == 0, f"{layout}: TemplateAdapterRegistry().inspect failed: {reg.stdout}{reg.stderr}"
            reg_payload = json.loads(reg.stdout)
            assert reg_payload["adapterId"] == "studystate", reg_payload
            assert reg_payload["declaredVersion"] == own.template_version(ROOT), (
                f"{layout}: expected declaredVersion {own.template_version(ROOT)!r}, got {reg_payload!r}"
            )

        # Split-brain must fail closed in both template_actions and TemplateAdapterRegistry.
        split = fixtures["split_brain"]
        split_val = subprocess.run(
            [sys.executable, str(actions_script), "--root", str(split), "--validate", "studystate"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert split_val.returncode != 0, (
            f"split_brain: template_actions --validate unexpectedly passed: {split_val.stdout}{split_val.stderr}"
        )

        split_chk = subprocess.run(
            [sys.executable, str(actions_script), "--root", str(split), "--action", "check"],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert split_chk.returncode == 0, split_chk.stdout + split_chk.stderr
        assert json.loads(split_chk.stdout)["verdict"] == "invalid", split_chk.stdout

        split_reg = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys\n"
                    "from pathlib import Path\n"
                    "from stateport_persistent_app.template_adapters import TemplateAdapterError, TemplateAdapterRegistry\n"
                    "try:\n"
                    "    TemplateAdapterRegistry().inspect(Path(sys.argv[1]))\n"
                    "except TemplateAdapterError as exc:\n"
                    "    print(exc.code)\n"
                    "    sys.exit(0)\n"
                    "sys.exit(1)\n"
                ),
                str(split),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert split_reg.returncode == 0 and "studystate_contract_invalid" in split_reg.stdout, (
            f"split_brain: TemplateAdapterRegistry did not fail closed: {split_reg.stdout}{split_reg.stderr}"
        )

        # Split-brain version markers must also fail closed in TemplateAdapterRegistry.
        split_ver = Path(tmp) / "Study_Consumer_SplitVersion"
        shutil.copytree(fixtures["dual"], split_ver)
        legacy_ver_path = split_ver / sp.LEGACY_VERSION_PATH
        legacy_ver = testkit.load_yaml(legacy_ver_path)
        legacy_ver["template_version"] = "0.0.0-conflict"
        testkit.save_yaml(legacy_ver_path, legacy_ver)
        split_ver_reg = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sys\n"
                    "from pathlib import Path\n"
                    "from stateport_persistent_app.template_adapters import TemplateAdapterError, TemplateAdapterRegistry\n"
                    "try:\n"
                    "    TemplateAdapterRegistry().inspect(Path(sys.argv[1]))\n"
                    "except TemplateAdapterError as exc:\n"
                    "    print(exc.code)\n"
                    "    sys.exit(0)\n"
                    "sys.exit(1)\n"
                ),
                str(split_ver),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert split_ver_reg.returncode == 0 and "studystate_contract_invalid" in split_ver_reg.stdout, (
            f"split_version: TemplateAdapterRegistry did not fail closed: {split_ver_reg.stdout}{split_ver_reg.stderr}"
        )

        # Runtime-dir exclusions (item 5) and compatibility-view dual-read (item 6).
        extra = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "from stateport_persistent_app import app as sp_app\n"
                    "from stateport_compat import studydd_views as sv\n"
                    "assert '.studystate/' in sp_app._GENERATED_IMPORT_PREFIXES, sp_app._GENERATED_IMPORT_PREFIXES\n"
                    "assert '.studydd/' in sp_app._GENERATED_IMPORT_PREFIXES, sp_app._GENERATED_IMPORT_PREFIXES\n"
                    "assert 'state/STUDYSTATE_MODE.yaml' in sv.COMPATIBILITY_VIEW_PATHS, sv.COMPATIBILITY_VIEW_PATHS\n"
                    "assert 'state/STUDYSTATE_TEMPLATE_VERSION.yaml' in sv.COMPATIBILITY_VIEW_PATHS, sv.COMPATIBILITY_VIEW_PATHS\n"
                    "payload = sv._view_payload(\n"
                    "    {'schema_version': 'studystate.compatibility-view/v1', 'view_version': 1, 'source_digest': 'sha256:abc', 'mode': 'template'},\n"
                    "    'state/STUDYSTATE_MODE.yaml',\n"
                    "    'sha256:abc',\n"
                    ")\n"
                    "assert payload == {'mode': 'template'}, payload\n"
                ),
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert extra.returncode == 0, f"runtime-dir/compat-view dual-read check failed: {extra.stdout}{extra.stderr}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StudyState <-> StatePort consumer contract tests")
    parser.add_argument(
        "--stateport-root",
        default=os.environ.get("STATEPORT_COMPAT_ROOT", ""),
        help="Optional path to a StatePort checkout to run live cross-repo dual-read checks against",
    )
    args = parser.parse_args(argv)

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

    if args.stateport_root:
        sp_root = Path(args.stateport_root).resolve()
        print(f"Running verify_stateport_consumer({sp_root.name})...")
        try:
            verify_stateport_consumer(sp_root)
            print("  passed")
        except BaseException as exc:  # noqa: BLE001
            print(f"  failed: {exc!r}")
            failed.append(("verify_stateport_consumer", exc))

    if failed:
        print("\nFailed tests:")
        for name, exc in failed:
            print(f"  - {name}: {exc!r}")
        return 1
    print("\nAll StatePort consumer contract tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
