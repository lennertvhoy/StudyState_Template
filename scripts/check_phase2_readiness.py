#!/usr/bin/env python3
"""Report whether the legacy ``studydd`` aliases can be retired (Phase 2). Read-only.

Phase 1 (0.14.0) shipped canonical ``studystate`` identifiers next to ``studydd``
compatibility aliases. The aliases may only be dropped once two conditions hold
(``docs/naming-and-compatibility.md``, "Phase 2 retirement gate"):

1. StatePort has landed the coordinated dual-read changes listed under
   "Coordinated StatePort changes" in ``docs/stateport-integration.md``.
2. Learner instances have migrated to ``dual`` or ``canonical`` layout and still
   validate.

This command turns that prose into probes: it reads the StatePort checkout and
the instances you name, and prints one line per precondition with the file and
line that decided it. It writes nothing, runs no validator, and needs no YAML.

Usage:

    python3 scripts/check_phase2_readiness.py --stateport ../StatePort \\
        --instance ../Study_Instance_A --instance ../Study_Instance_B
    python3 scripts/check_phase2_readiness.py --json

``--stateport`` defaults to a sibling ``StatePort`` checkout. Without at least one
``--instance`` the second precondition is reported as unverified, never as ready.

Exit codes: 0 ready to retire; 1 blocked or unverified; 2 a required checkout is
missing or unreadable. Template maintenance only: this script is not shipped to
instances.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import studystate_paths as sp  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

READY = "ready"
BLOCKED = "blocked"
UNVERIFIED = "unverified"
INFO = "info"

SUPPORTED_LAYOUTS = ("dual", "canonical")


@dataclass(frozen=True)
class Probe:
    """One file that must mention every needle before a precondition counts as met."""

    check: str
    label: str
    relative: str
    needles: tuple[str, ...]
    where: str = "stateport"


# StatePort probes, in the order of docs/stateport-integration.md items 1-7.
# Note: sources/canonical/studydd.yaml is intentionally NOT probed here because item 7
# keeps it pinned to the frozen StudyDD_Template.git development-candidate contract
# until a versioned canonical release tag replaces that candidate.
STATEPORT_PROBES = (
    Probe(
        "stateport.template-adapters-dual-read",
        "StatePort's template adapter registry reads canonical and legacy markers",
        "packages/persistent-app/src/stateport_persistent_app/template_adapters.py",
        (
            "state/STUDYSTATE_MODE.yaml",
            "state/STUDYDD_MODE.yaml",
            "state/STUDYSTATE_TEMPLATE_VERSION.yaml",
        ),
    ),
    Probe(
        "stateport.template-actions-detect",
        "StatePort detects a canonical mode marker",
        "fixtures/template-adapters/scripts/template_actions.py",
        ("state/STUDYSTATE_MODE.yaml",),
    ),
    Probe(
        "stateport.template-actions-dual-read",
        "StatePort reads both mode markers",
        "fixtures/template-adapters/scripts/template_actions.py",
        ("state/STUDYSTATE_MODE.yaml", "state/STUDYDD_MODE.yaml"),
    ),
    Probe(
        "stateport.application-protected-paths",
        "StatePort protects canonical and legacy version markers",
        "fixtures/template-adapters/studystate.application.yaml",
        ("state/STUDYSTATE_TEMPLATE_VERSION.yaml", "state/STUDYDD_TEMPLATE_VERSION.yaml"),
    ),
    Probe(
        "stateport.action-context-paths",
        "StatePort's actions carry canonical and legacy mode markers",
        "fixtures/template-adapters/actions/studystate.yaml",
        ("state/STUDYSTATE_MODE.yaml", "state/STUDYDD_MODE.yaml"),
    ),
    Probe(
        "stateport.app-runtime-dir-exclusions",
        "StatePort excludes .studystate/ alongside .studydd/ during import",
        "packages/persistent-app/src/stateport_persistent_app/app.py",
        (".studystate/", ".studydd/"),
    ),
    Probe(
        "stateport.studydd-app-runtime-dir",
        "StatePort's app fixture includes .studystate/ alongside .studydd/",
        "fixtures/apps/studydd/application.yaml",
        (".studystate/", ".studydd/"),
    ),
    Probe(
        "stateport.demo-runtime-dir",
        "StatePort's local-alpha demo filters .studystate alongside .studydd",
        "scripts/demo_local_alpha.py",
        (".studystate", ".studydd"),
    ),
    Probe(
        "stateport.compat-view-dual-read",
        "StatePort's compatibility views read canonical markers and schema",
        "packages/stateport-compat/src/stateport_compat/studydd_views.py",
        (
            "state/STUDYSTATE_MODE.yaml",
            "state/STUDYSTATE_TEMPLATE_VERSION.yaml",
            "studystate.compatibility-view/v1",
        ),
    ),
    Probe(
        "stateport.terminology-policy",
        "StatePort's naming policy lists the canonical identifiers",
        "config/terminology-policy.yaml",
        ("studystate", "StudyState_Template"),
    ),
)

# Legacy artifacts retired in Phase 2 (0.15.0); kept as probes so none reappear.
LEGACY_ARTIFACT_PATHS = (
    sp.LEGACY_MODE_PATH,
    sp.LEGACY_VERSION_PATH,
    "scripts/check_studydd.py",
    "scripts/setup_studydd.py",
    "docs/studydd-principles.md",
    "scripts/test_check_studydd_examples.py",
)
LEGACY_ARTIFACT_PROBES = (
    (".gitignore", ".studydd/", "runtime cache ignore entry"),
    ("core/ownership.json", sp.LEGACY_VERSION_PATH, "composite ownership entry"),
    ("scripts/studystate_paths.py", "studydd.compatibility-view/v1", "compat-view schema alias"),
)


@dataclass
class Result:
    check: str
    label: str
    status: str
    detail: str = ""
    evidence: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status in (READY, INFO)


def first_line(path: Path, needle: str) -> int | None:
    """1-based number of the first line containing ``needle``; None if absent or unreadable."""
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    for number, line in enumerate(text.splitlines(), 1):
        if needle in line:
            return number
    return None


def probe(root: Path, spec: Probe) -> Result:
    path = root / spec.relative
    if not path.is_file():
        return Result(spec.check, spec.label, BLOCKED, f"{spec.relative} is missing in {root}")
    missing = [needle for needle in spec.needles if first_line(path, needle) is None]
    evidence: list[str] = []
    for needle in spec.needles:
        line = first_line(path, needle)
        if line is None:
            evidence.append(f"{spec.relative}: no line contains {needle}")
        else:
            evidence.append(f"{spec.relative}:{line} contains {needle}")
    if missing:
        return Result(
            spec.check,
            spec.label,
            BLOCKED,
            f"{spec.relative} does not mention {', '.join(missing)}",
            evidence,
        )
    return Result(spec.check, spec.label, READY, f"{spec.relative} mentions all required identifiers", evidence)


def instance_result(path: Path, index: int) -> Result:
    name = f"instance.{index}"
    label = f"learner instance {path}"
    if not path.is_dir():
        return Result(name, label, BLOCKED, f"{path} is not a directory")
    try:
        layout = sp.detect_layout(path)
    except OSError as exc:  # pragma: no cover - unreadable marker
        return Result(name, label, BLOCKED, f"cannot read the layout: {exc}")
    present = [
        rel for rel in (*sp.MODE_PATHS, *sp.VERSION_PATHS) if (path / rel).is_file()
    ]
    if layout in SUPPORTED_LAYOUTS:
        return Result(name, label, READY, f"layout={layout}", present)
    if layout == "legacy":
        return Result(
            name,
            label,
            BLOCKED,
            "layout=legacy: run python3 scripts/migrate_identifiers.py --target <instance> --apply",
            present,
        )
    return Result(name, label, BLOCKED, f"layout={layout}", present)


def legacy_artifacts(root: Path) -> list[str]:
    """Human-readable list of legacy identifiers the template still ships."""
    found: list[str] = []
    for rel in LEGACY_ARTIFACT_PATHS:
        if (root / rel).exists():
            found.append(rel)
    for rel, needle, what in LEGACY_ARTIFACT_PROBES:
        if first_line(root / rel, needle) is not None:
            found.append(f"{rel}: {what}")
    return found


def template_result(root: Path) -> list[Result]:
    layout = sp.detect_layout(root)
    remaining = legacy_artifacts(root)
    results = [
        Result(
            "template.layout",
            "template identifier layout",
            INFO,
            f"layout={layout} (Phase 2 target: canonical)",
        )
    ]
    results.append(
        Result(
            "template.legacy-artifacts",
            "legacy identifiers still present in the template",
            INFO,
            f"{len(remaining)} remaining" if remaining else "none",
            remaining,
        )
    )
    return results


def collect(stateport: Path | None, instances: list[Path], root: Path) -> tuple[list[Result], list[str]]:
    problems: list[str] = []
    results: list[Result] = []

    if stateport is None:
        results.append(
            Result(
                "stateport.checkout",
                "StatePort checkout",
                UNVERIFIED,
                "no StatePort checkout found; pass --stateport <path>",
            )
        )
    elif not stateport.is_dir():
        results.append(
            Result("stateport.checkout", "StatePort checkout", UNVERIFIED, f"{stateport} is not a directory")
        )
        problems.append(f"StatePort checkout not found: {stateport}")
    else:
        results.append(Result("stateport.checkout", "StatePort checkout", INFO, str(stateport)))
        results.extend(probe(stateport, spec) for spec in STATEPORT_PROBES)

    if not instances:
        results.append(
            Result(
                "instance.checkout",
                "migrated learner instances",
                UNVERIFIED,
                "no instance checked; pass --instance <path> for every active instance",
            )
        )
    else:
        results.extend(instance_result(path, index) for index, path in enumerate(instances, 1))

    results.extend(template_result(root))
    return results, problems


def ready(results: list[Result]) -> bool:
    return all(result.ok for result in results)


def print_report(results: list[Result], stream=sys.stdout) -> None:
    verdict = "READY" if ready(results) else "BLOCKED"
    print(f"Phase 2 alias-retirement readiness: {verdict}", file=stream)
    print("", file=stream)
    for result in results:
        print(f"  [{result.status:9s}] {result.check:42s} {result.detail}", file=stream)
        for line in result.evidence:
            print(f"              {line}", file=stream)
    if ready(results):
        print("", file=stream)
        print(
            "Static probes passed. Run live behavioral verification before releasing 0.15.0:",
            file=stream,
        )
        print(
            "  python3 scripts/test_stateport_contract.py --stateport-root <path-to-StatePort>",
            file=stream,
        )
        print("Checklist and scope: core/PHASE2_RETIREMENT.md", file=stream)
    else:
        print("", file=stream)
        print("Retiring the aliases now would break the consumer or instance named above.", file=stream)
        print("Checklist and scope: core/PHASE2_RETIREMENT.md", file=stream)


def run(args: argparse.Namespace) -> int:
    root = Path(args.root).resolve()
    stateport = Path(args.stateport).resolve() if args.stateport else default_stateport(root)
    instances = [Path(path).resolve() for path in args.instance]

    results, problems = collect(stateport, instances, root)
    if args.json:
        print(
            json.dumps(
                {
                    "root": str(root),
                    "stateport": str(stateport) if stateport else None,
                    "instances": [str(path) for path in instances],
                    "ready": ready(results),
                    "checks": [asdict(result) for result in results],
                },
                indent=2,
            )
        )
    else:
        print_report(results)
    if problems:
        for problem in problems:
            print(f"Refused: {problem}", file=sys.stderr)
        return 2
    return 0 if ready(results) else 1


def default_stateport(root: Path) -> Path | None:
    """A sibling StatePort checkout next to this repository, if there is one."""
    for parent in (root.parent, root.parent.parent):
        candidate = parent / "StatePort"
        if (candidate / "fixtures" / "template-adapters").is_dir():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Report whether Phase 2 (retiring the legacy studydd aliases) can start."
    )
    parser.add_argument("--root", default=str(ROOT), help="Template checkout (default: this one)")
    parser.add_argument("--stateport", help="StatePort checkout (default: a sibling StatePort)")
    parser.add_argument(
        "--instance",
        action="append",
        default=[],
        metavar="PATH",
        help="A learner instance to check; repeat for every active instance",
    )
    parser.add_argument("--json", action="store_true", help="Print the result as JSON")
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
