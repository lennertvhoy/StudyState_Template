#!/usr/bin/env python3
"""Initialize a freshly cast StudyState instance in one command.

Usage (from inside the instance):
    python3 scripts/init_learner.py --name "Kit" --target-id ai-103 \
        --title "AI-103 exam" --type certification \
        --skill-id ai103-basics --skill-label "AI-103 basics" \
        [--description "..."] [--study-skill it_certification] [--language nl] [--dry-run]

It replaces the hand edits of the first-run walkthrough: it writes
``targets/<id>/TARGET.yaml``, the learner name and ``active_target_id`` in
``state/STUDY_STATE.yaml``, one pending skill in ``state/SKILL_MAP.yaml``, a
first-action line in ``NEXT_ACTIONS.md``, and sets ``state/STUDYSTATE_MODE.yaml``
to ``learner_instance``.
It refuses to run on an instance that is already initialized, validates before
it finishes, and restores every file it touched if validation fails. Standard
library plus PyYAML.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from state_io import load_yaml, save_yaml  # noqa: E402
import studystate_paths as sp  # noqa: E402
from writer_lock import WriterLockError, writer_lock  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
TARGET_TYPES = ("certification", "course", "skill", "language", "interview", "project", "other")
NEXT_ACTION = "1. Answer the first retrieval question for skill `{skill}` (run `python3 scripts/plan_learning_activity.py`)."


def fail(message: str) -> int:
    print(f"init_learner: {message}", file=sys.stderr)
    return 2


def yaml_scalar(value: str) -> str:
    import yaml

    return yaml.safe_dump(value, default_flow_style=True, width=10_000).splitlines()[0].removesuffix("...").strip()


def target_text(args: argparse.Namespace) -> str:
    lines = ["---", f"id: {args.target_id}", f"type: {args.type}", f"title: {yaml_scalar(args.title)}"]
    if args.description:
        lines.append(f"description: {yaml_scalar(args.description)}")
    if args.study_skill:
        lines.append(f"study_skill: {args.study_skill}")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Initialize a cast StudyState instance (bootstrap -> learner_instance).")
    p.add_argument("--name", required=True, help="learner name")
    p.add_argument("--target-id", required=True, help="lowercase id, e.g. ai-103")
    p.add_argument("--title", required=True, help="target title")
    p.add_argument("--type", default="certification", choices=TARGET_TYPES)
    p.add_argument("--description", default="")
    p.add_argument("--study-skill", default="", help="a folder name under study_skills/")
    p.add_argument("--skill-id", required=True, help="first skill id, e.g. ai103-basics")
    p.add_argument("--skill-label", default="", help="first skill label (default: the skill id)")
    p.add_argument("--language", default="", help="preferred language, e.g. nl")
    p.add_argument("--dry-run", action="store_true", help="show what would be written; change nothing")
    args = p.parse_args(argv)

    if not ID_RE.match(args.target_id):
        return fail("--target-id must be lowercase letters, digits and hyphens")
    if not SKILL_ID_RE.match(args.skill_id):
        return fail("--skill-id must be lowercase letters, digits, hyphens and underscores")
    if not args.name.strip() or not args.title.strip():
        return fail("--name and --title must not be empty")
    if args.study_skill and not (ROOT / "study_skills" / args.study_skill / "SKILL.md").is_file():
        return fail(f"unknown --study-skill '{args.study_skill}' (no study_skills/{args.study_skill}/SKILL.md)")

    layout = sp.detect_layout(ROOT)
    if layout == "missing" or not sp.present_mode_paths(ROOT):
        return fail(f"missing {sp.CANONICAL_MODE_PATH} (or legacy {sp.LEGACY_MODE_PATH})")
    if layout != "canonical":
        return fail(
            f"repository is in {layout!r} identifier layout; migrate to canonical first with "
            "`python3 scripts/migrate_identifiers.py --target . --apply`"
        )
    mode_path = ROOT / sp.CANONICAL_MODE_PATH
    study_path = ROOT / "state" / "STUDY_STATE.yaml"
    skills_path = ROOT / "state" / "SKILL_MAP.yaml"
    next_path = ROOT / "NEXT_ACTIONS.md"
    target_path = ROOT / "targets" / args.target_id / "TARGET.yaml"

    mode = load_yaml(mode_path)
    if mode.get("mode") != "bootstrap":
        return fail(f"{sp.CANONICAL_MODE_PATH} says mode '{mode.get('mode')}'; only a bootstrap instance can be initialized")
    if target_path.exists():
        return fail(f"{target_path.relative_to(ROOT).as_posix()} already exists")

    study = load_yaml(study_path)
    study.setdefault("learner", {})
    study["learner"]["name"] = args.name.strip()
    study["learner"]["current_context"] = f"Preparing: {args.title.strip()}"
    if args.language:
        study["learner"]["preferred_language"] = args.language
    study["active_target_id"] = args.target_id

    skill_map = load_yaml(skills_path)
    if skill_map.get("skills"):
        return fail("state/SKILL_MAP.yaml already has skills")
    skill_map["skills"] = [
        {
            "id": args.skill_id,
            "label": args.skill_label.strip() or args.skill_id,
            "status": "pending",
            "readiness": 0,
            "confidence": "low",
            "evidence": [],
        }
    ]
    # Edit the two lines in place in state/STUDYSTATE_MODE.yaml: the file's
    # lifecycle comments sit below the keys and a YAML rewrite would drop them.
    mode_text = mode_path.read_text(encoding="utf-8")
    new_mode, n1 = re.subn(r"(?m)^mode: bootstrap[ \t]*$", "mode: learner_instance", mode_text, count=1)
    new_mode, n2 = re.subn(r"(?m)^personalized: false[ \t]*$", "personalized: true", new_mode, count=1)
    if n1 != 1 or n2 != 1:
        return fail(f"{sp.CANONICAL_MODE_PATH} does not have the expected 'mode: bootstrap' and 'personalized: false' lines")

    next_text = next_path.read_text(encoding="utf-8")
    new_next, count = re.subn(
        r"(## Current next action\s*\n\s*\n)1\. .*", lambda m: m.group(1) + NEXT_ACTION.format(skill=args.skill_id), next_text, count=1
    )
    if count != 1:
        return fail("NEXT_ACTIONS.md has no '## Current next action' item to replace")

    if args.dry_run:
        print(f"Would write {target_path.relative_to(ROOT).as_posix()}:\n{target_text(args)}")
        print(f"Would set learner '{args.name}', active_target_id '{args.target_id}', pending skill '{args.skill_id}', mode learner_instance.")
        return 0

    paths = [mode_path, study_path, skills_path, next_path]
    try:
        with writer_lock(ROOT, owner="script:init_learner.py", purpose=f"init_learner:{args.target_id}"):
            backup = {path: path.read_bytes() for path in paths}
            try:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(target_text(args), encoding="utf-8", newline="\n")
                save_yaml(study_path, study)
                save_yaml(skills_path, skill_map)
                mode_path.write_text(new_mode, encoding="utf-8", newline="\n")
                next_path.write_text(new_next, encoding="utf-8", newline="\n")
                result = subprocess.run(
                    [sys.executable, str(ROOT / sp.CANONICAL_CHECK_SCRIPT)],
                    cwd=ROOT,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    check=False,
                )
                if result.returncode != 0:
                    raise RuntimeError(result.stdout + result.stderr)
            except Exception as exc:  # restore everything, then report
                for path, data in backup.items():
                    path.write_bytes(data)
                if target_path.exists():
                    target_path.unlink()
                try:
                    target_path.parent.rmdir()
                except OSError:
                    pass
                return fail(f"validation failed; nothing was changed.\n{exc}")
    except WriterLockError as exc:
        return fail(str(exc))

    print(f"Initialized learner '{args.name}' with target '{args.target_id}' and pending skill '{args.skill_id}'.")
    print("Next: python3 scripts/compact_state.py && python3 scripts/plan_learning_activity.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
