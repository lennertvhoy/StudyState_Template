#!/usr/bin/env python3
"""Clean-instantiation positive and negative tests for StudyState_Template."""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run(cmd: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=False)


def test_clean_instantiation_passes_then_fails_on_broken_evidence() -> None:
    with tempfile.TemporaryDirectory(prefix="studystate-clean-") as tmp:
        instance = Path(tmp) / "Study_Clean"

        create_res = _run(
            [
                sys.executable,
                "scripts/create_instance.py",
                "--target",
                str(instance),
                "--remote",
                "https://github.com/example/Study_Clean.git",
            ],
            cwd=ROOT,
        )
        assert create_res.returncode == 0, create_res.stdout + create_res.stderr

        init_res = _run(
            [
                sys.executable,
                "scripts/init_learner.py",
                "--name",
                "Smoke Learner",
                "--target-id",
                "clean-smoke-target",
                "--title",
                "Clean smoke target",
                "--skill-id",
                "clean-smoke-skill",
                "--study-skill",
                "it_certification",
                "--language",
                "en",
            ],
            cwd=instance,
        )
        assert init_res.returncode == 0, init_res.stdout + init_res.stderr

        valid_res = _run([sys.executable, "scripts/check_studystate.py"], cwd=instance)
        assert valid_res.returncode == 0, valid_res.stdout + valid_res.stderr

        # Deliberately break an evidence reference invariant in SKILL_MAP.yaml.
        skill_map = instance / "state" / "SKILL_MAP.yaml"
        skill_text = skill_map.read_text(encoding="utf-8")
        broken_text = skill_text.replace("evidence: []", "evidence:\n      - ev-missing-999", 1)
        assert broken_text != skill_text, "Expected SKILL_MAP.yaml to contain 'evidence: []'"
        skill_map.write_text(broken_text, encoding="utf-8")

        broken_res = _run([sys.executable, "scripts/check_studystate.py"], cwd=instance)
        assert broken_res.returncode != 0, "Expected check_studystate.py to fail on missing evidence reference"
        assert "ev-missing-999" in (broken_res.stdout + broken_res.stderr)


def main() -> int:
    test_clean_instantiation_passes_then_fails_on_broken_evidence()
    print("PASS: StudyState clean instantiation positive and negative checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
