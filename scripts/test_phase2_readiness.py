#!/usr/bin/env python3
"""Tests for scripts/check_phase2_readiness.py (Phase 2 alias-retirement gate).

Covers: a fully prepared StatePort checkout plus migrated instances reports
ready; every single missing StatePort change blocks; legacy or mixed instances
block; no instance at all is unverified rather than ready; a missing StatePort
checkout exits 2; and the command writes nothing.

Fixtures are built in temporary directories, so the tests never depend on a real
StatePort checkout or on the wall clock.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import studystate_paths as sp  # noqa: E402
import testkit  # noqa: E402

ROOT = testkit.ROOT

# Content that satisfies each StatePort probe (docs/stateport-integration.md items 1-7).
STATEPORT_FILES = {
    "packages/persistent-app/src/stateport_persistent_app/template_adapters.py": (
        'MODE_PATHS = ("state/STUDYSTATE_MODE.yaml", "state/STUDYDD_MODE.yaml")\n'
        'VERSION_PATHS = ("state/STUDYSTATE_TEMPLATE_VERSION.yaml", "state/STUDYDD_TEMPLATE_VERSION.yaml")\n'
    ),
    "fixtures/template-adapters/scripts/template_actions.py": (
        'MODE = "state/STUDYSTATE_MODE.yaml"\n'
        'LEGACY_MODE = "state/STUDYDD_MODE.yaml"\n'
        "def _is_studystate(root):\n"
        "    return (root / MODE).is_file()\n"
    ),
    "fixtures/template-adapters/studystate.application.yaml": (
        "protectedPaths:\n"
        "  - state/STUDYSTATE_TEMPLATE_VERSION.yaml\n"
        "  - state/STUDYDD_TEMPLATE_VERSION.yaml\n"
    ),
    "fixtures/template-adapters/actions/studystate.yaml": (
        "contextPolicy:\n"
        "  categoryPaths:\n"
        "    study_mode: [state/STUDYSTATE_MODE.yaml, state/STUDYDD_MODE.yaml]\n"
    ),
    "packages/persistent-app/src/stateport_persistent_app/app.py": (
        '_GENERATED_IMPORT_PREFIXES = (".studystate/", ".studydd/")\n'
    ),
    "fixtures/apps/studydd/application.yaml": (
        "contextCategoryPaths:\n"
        "  generated_context: [.studystate/context_pack.md, .studydd/context_pack.md]\n"
    ),
    "scripts/demo_local_alpha.py": (
        'IGNORED = (".git", ".studystate", ".studydd")\n'
    ),
    "packages/stateport-compat/src/stateport_compat/studydd_views.py": (
        'MODE_VIEWS = ("state/STUDYSTATE_MODE.yaml", "state/STUDYDD_MODE.yaml")\n'
        'VERSION_VIEWS = ("state/STUDYSTATE_TEMPLATE_VERSION.yaml", "state/STUDYDD_TEMPLATE_VERSION.yaml")\n'
        '_VIEW_SCHEMAS = ("studystate.compatibility-view/v1", "studydd.compatibility-view/v1")\n'
    ),
    "config/terminology-policy.yaml": (
        "  - publicName: StudyState\n"
        "    legacyNames:\n"
        "      - StudyDD\n"
        "    machineIdentifiers:\n"
        "      - studystate\n"
        "      - StudyState_Template\n"
        "      - studydd\n"
    ),
    # Intentionally pinned to the frozen development-candidate contract (item 7).
    "sources/canonical/studydd.yaml": (
        "authority:\n"
        "  repository: https://github.com/lennertvhoy/StudyDD_Template.git\n"
    ),
}


def make_stateport(work: Path, name: str = "StatePort") -> Path:
    root = work / name
    for relative, text in STATEPORT_FILES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    return root


def make_instance(work: Path, name: str, layout: str) -> Path:
    """A minimal instance directory in the named identifier layout."""
    instance = work / name
    (instance / "state").mkdir(parents=True, exist_ok=True)
    mode = "mode: learner_instance\npersonalized: true\n"
    version = 'template_version: "0.14.0"\n'
    if layout in ("legacy",):
        (instance / sp.LEGACY_MODE_PATH).write_text(mode, encoding="utf-8")
        (instance / sp.LEGACY_VERSION_PATH).write_text(version, encoding="utf-8")
    elif layout == "canonical":
        (instance / sp.CANONICAL_MODE_PATH).write_text(mode, encoding="utf-8")
        (instance / sp.CANONICAL_VERSION_PATH).write_text(version, encoding="utf-8")
    elif layout == "dual":
        for rel in (sp.CANONICAL_MODE_PATH, sp.LEGACY_MODE_PATH):
            (instance / rel).write_text(mode, encoding="utf-8")
        for rel in (sp.CANONICAL_VERSION_PATH, sp.LEGACY_VERSION_PATH):
            (instance / rel).write_text(version, encoding="utf-8")
    else:  # mixed
        (instance / sp.CANONICAL_MODE_PATH).write_text(mode, encoding="utf-8")
        (instance / sp.LEGACY_VERSION_PATH).write_text(version, encoding="utf-8")
    return instance


def run_json(*args: str) -> tuple[int, dict]:
    result = testkit.script("check_phase2_readiness.py", *args, "--json", cwd=ROOT, check=False)
    payload = json.loads(result.stdout) if result.stdout.strip().startswith("{") else {}
    return result.returncode, payload


def status_of(payload: dict, check: str) -> str:
    for entry in payload.get("checks", []):
        if entry["check"] == check:
            return entry["status"]
    raise AssertionError(f"{check} missing from {[e['check'] for e in payload.get('checks', [])]}")


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def test_ready_stateport_and_migrated_instances_report_ready() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        canonical = make_instance(work, "Study_Canonical", "canonical")
        code, payload = run_json(
            "--stateport", str(stateport), "--instance", str(instance), "--instance", str(canonical)
        )
        assert code == 0, payload
        assert payload["ready"] is True
        assert all(entry["status"] in ("ready", "info") for entry in payload["checks"])
        # Every StatePort probe must be present, not silently skipped.
        assert sum(1 for entry in payload["checks"] if entry["check"].startswith("stateport.")) == 11


def test_missing_template_adapters_blocks() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        (stateport / "packages/persistent-app/src/stateport_persistent_app/template_adapters.py").write_text(
            'mode = _yaml_mapping(root, "state/STUDYDD_MODE.yaml")\n', encoding="utf-8"
        )
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 1
        assert payload["ready"] is False
        assert status_of(payload, "stateport.template-adapters-dual-read") == "blocked"


def test_missing_runtime_dir_exclusions_block() -> None:
    cases = (
        (
            "packages/persistent-app/src/stateport_persistent_app/app.py",
            '_GENERATED_IMPORT_PREFIXES = (".studydd/",)\n',
            "stateport.app-runtime-dir-exclusions",
        ),
        (
            "fixtures/apps/studydd/application.yaml",
            "contextCategoryPaths:\n  generated_context: [.studydd/context_pack.md]\n",
            "stateport.studydd-app-runtime-dir",
        ),
        (
            "scripts/demo_local_alpha.py",
            'IGNORED = (".git", ".studydd")\n',
            "stateport.demo-runtime-dir",
        ),
    )
    for rel, legacy_only, check_name in cases:
        with testkit.tempdir("studystate-phase2-") as tmp:
            work = Path(tmp)
            stateport = make_stateport(work)
            instance = make_instance(work, "Study_Ready", "dual")
            (stateport / rel).write_text(legacy_only, encoding="utf-8")
            code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
            assert code == 1, check_name
            assert payload["ready"] is False, check_name
            assert status_of(payload, check_name) == "blocked", check_name


def test_missing_compat_view_version_marker_blocks() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        (stateport / "packages/stateport-compat/src/stateport_compat/studydd_views.py").write_text(
            'MODE_VIEW = "state/STUDYSTATE_MODE.yaml"\n'
            'VERSION_VIEW = "state/STUDYDD_TEMPLATE_VERSION.yaml"\n'
            '_VIEW_SCHEMAS = ("studystate.compatibility-view/v1", "studydd.compatibility-view/v1")\n',
            encoding="utf-8",
        )
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 1
        assert payload["ready"] is False
        assert status_of(payload, "stateport.compat-view-dual-read") == "blocked"


def test_frozen_canonical_source_does_not_falsely_block() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 0, payload
        assert payload["ready"] is True
        assert all(entry["check"] != "stateport.canonical-source" for entry in payload["checks"])


def test_one_missing_stateport_change_blocks() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        # StatePort's setup action loses the canonical marker: the exact change item 3 asks for.
        (stateport / "fixtures/template-adapters/actions/studystate.yaml").write_text(
            "contextPolicy:\n  categoryPaths:\n    study_mode: [state/STUDYDD_MODE.yaml]\n", encoding="utf-8"
        )
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 1
        assert payload["ready"] is False
        assert status_of(payload, "stateport.action-context-paths") == "blocked"
        assert status_of(payload, "stateport.template-actions-detect") == "ready"


def test_legacy_checkout_blocks_with_evidence() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = work / "StatePort"
        path = stateport / "fixtures/template-adapters/scripts/template_actions.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('_yaml(root, "state/STUDYDD_MODE.yaml")\n', encoding="utf-8", newline="\n")
        instance = make_instance(work, "Study_Ready", "dual")
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 1
        entry = next(e for e in payload["checks"] if e["check"] == "stateport.template-actions-detect")
        assert entry["status"] == "blocked"
        assert "state/STUDYSTATE_MODE.yaml" in entry["detail"]
        assert any("no line contains state/STUDYSTATE_MODE.yaml" in line for line in entry["evidence"])
        dual = next(e for e in payload["checks"] if e["check"] == "stateport.template-actions-dual-read")
        assert any("template_actions.py:1 contains state/STUDYDD_MODE.yaml" in line for line in dual["evidence"])


def test_legacy_instance_blocks_with_migration_command() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Legacy", "legacy")
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 1
        entry = next(e for e in payload["checks"] if e["check"] == "instance.1")
        assert entry["status"] == "blocked"
        assert "migrate_identifiers.py" in entry["detail"]


def test_mixed_instance_blocks() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Mixed", "mixed")
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 1
        assert status_of(payload, "instance.1") == "blocked"


def test_no_instance_is_unverified_not_ready() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        stateport = make_stateport(Path(tmp))
        code, payload = run_json("--stateport", str(stateport))
        assert code == 1
        assert payload["ready"] is False
        assert status_of(payload, "instance.checkout") == "unverified"


def test_missing_stateport_exits_2() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        instance = make_instance(work, "Study_Ready", "dual")
        code, payload = run_json(
            "--stateport", str(work / "no-such-stateport"), "--instance", str(instance)
        )
        assert code == 2
        assert payload["ready"] is False
        assert status_of(payload, "stateport.checkout") == "unverified"


def test_inventory_reports_canonical_clean_template_and_detects_regressions() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "canonical")
        code, payload = run_json("--stateport", str(stateport), "--instance", str(instance))
        assert code == 0, payload
        layout_entry = next(e for e in payload["checks"] if e["check"] == "template.layout")
        assert "layout=canonical" in layout_entry["detail"], layout_entry
        inventory = next(e for e in payload["checks"] if e["check"] == "template.legacy-artifacts")
        assert inventory["status"] == "info"
        assert inventory["detail"] == "none" and inventory["evidence"] == [], inventory
        assert payload["checks"][-1]["check"] == "template.legacy-artifacts"

        # A synthetic template root that still ships legacy artifacts is still flagged accurately.
        stale_template = work / "Template_With_Legacy"
        for rel, content in (
            ("state/STUDYSTATE_MODE.yaml", "mode: template\n"),
            ("state/STUDYDD_MODE.yaml", "mode: template\n"),
            ("state/STUDYSTATE_TEMPLATE_VERSION.yaml", 'template_version: "0.14.0"\n'),
            ("state/STUDYDD_TEMPLATE_VERSION.yaml", 'template_version: "0.14.0"\n'),
            ("scripts/check_studydd.py", "# shim\n"),
            ("scripts/setup_studydd.py", "# shim\n"),
            ("docs/studydd-principles.md", "# alias\n"),
            ("scripts/test_check_studydd_examples.py", "# old test\n"),
            (".gitignore", ".studystate/\n.studydd/\n"),
            ("core/ownership.json", '{"composite": ["state/STUDYDD_TEMPLATE_VERSION.yaml"]}\n'),
            ("scripts/studystate_paths.py", 'LEGACY = "studydd.compatibility-view/v1"\n'),
        ):
            p = stale_template / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        _c2, stale_payload = run_json(
            "--root", str(stale_template), "--stateport", str(stateport), "--instance", str(instance)
        )
        stale_inv = next(e for e in stale_payload["checks"] if e["check"] == "template.legacy-artifacts")
        assert stale_inv["detail"] == "9 remaining", stale_inv
        for expected in (
            "state/STUDYDD_MODE.yaml",
            "state/STUDYDD_TEMPLATE_VERSION.yaml",
            "scripts/check_studydd.py",
            "scripts/setup_studydd.py",
            "docs/studydd-principles.md",
            "scripts/test_check_studydd_examples.py",
        ):
            assert expected in stale_inv["evidence"], (expected, stale_inv["evidence"])


def test_command_writes_nothing() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        before = tree_digest(work)
        run_json("--stateport", str(stateport), "--instance", str(instance))
        assert tree_digest(work) == before, "the readiness check must be read-only"


def test_text_report_is_readable() -> None:
    with testkit.tempdir("studystate-phase2-") as tmp:
        work = Path(tmp)
        stateport = make_stateport(work)
        instance = make_instance(work, "Study_Ready", "dual")
        result = testkit.script(
            "check_phase2_readiness.py", "--stateport", str(stateport), "--instance", str(instance),
            cwd=ROOT, check=False,
        )
        assert result.returncode == 0, result.stderr
        assert "Phase 2 alias-retirement readiness: READY" in result.stdout
        assert "stateport.template-actions-detect" in result.stdout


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
    print("\nAll Phase 2 readiness tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
