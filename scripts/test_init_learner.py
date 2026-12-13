#!/usr/bin/env python3
"""Test scripts/init_learner.py: one command takes a cast instance from bootstrap to learner_instance."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import testkit  # noqa: E402

ARGS = ["--name", "Test Learner", "--target-id", "demo-exam", "--title", "Demo: exam", "--skill-id", "demo-basics",
        "--study-skill", "it_certification", "--language", "nl"]


def check(condition: bool, message: str) -> None:
    print(f"   {'ok  ' if condition else 'FAIL'} {message}")
    if not condition:
        raise AssertionError(message)


def snapshot(inst: Path) -> dict[str, bytes]:
    return {p.relative_to(inst).as_posix(): p.read_bytes() for p in inst.rglob("*") if p.is_file() and ".git" not in p.parts and "__pycache__" not in p.parts}


def main() -> int:
    print("StudyState init_learner test")
    with testkit.tempdir("studystate-init-") as tmp:
        work = Path(tmp)
        target = work / "Study_Init"
        testkit.run([sys.executable, "scripts/create_instance.py", "--target", str(target)], cwd=testkit.ROOT)

        before = snapshot(target)
        r = testkit.script("init_learner.py", *ARGS, "--dry-run", cwd=target)
        check(
            snapshot(target) == before and "Would write targets/demo-exam/TARGET.yaml:" in r.stdout,
            "--dry-run changes nothing and prints POSIX paths",
        )

        bad = testkit.script("init_learner.py", *ARGS[:5], "--title", "t", "--skill-id", "x", "--study-skill", "nope", cwd=target, check=False)
        check(bad.returncode == 2 and snapshot(target) == before, "an unknown study skill is refused and nothing changes")
        bad = testkit.script("init_learner.py", "--name", "A", "--target-id", "Bad Id", "--title", "t", "--skill-id", "x", cwd=target, check=False)
        check(bad.returncode == 2, "an invalid target id is refused")

        testkit.script("init_learner.py", *ARGS, cwd=target)
        check(testkit.script("check_studystate.py", cwd=target, check=False).returncode == 0, "the initialized instance passes check_studystate.py")
        mode = testkit.load_yaml(target / "state" / "STUDYSTATE_MODE.yaml")
        check(mode["mode"] == "learner_instance" and mode["personalized"] is True, "mode is learner_instance")
        state = testkit.load_yaml(target / "state" / "STUDY_STATE.yaml")
        check(state["learner"]["name"] == "Test Learner" and state["active_target_id"] == "demo-exam", "learner and active target are set")
        skills = testkit.load_yaml(target / "state" / "SKILL_MAP.yaml")["skills"]
        check([s["id"] for s in skills] == ["demo-basics"] and skills[0]["status"] == "pending", "one pending skill was written")
        check("# StudyState mode lifecycle" in (target / "state" / "STUDYSTATE_MODE.yaml").read_text(encoding="utf-8"), "STUDYSTATE_MODE.yaml kept its header comments")
        tgt = testkit.load_yaml(target / "targets" / "demo-exam" / "TARGET.yaml")
        check(tgt["title"] == "Demo: exam" and tgt["study_skill"] == "it_certification", "TARGET.yaml is written, with a colon in the title kept intact")
        check("demo-basics" in (target / "NEXT_ACTIONS.md").read_text(encoding="utf-8"), "NEXT_ACTIONS.md names the first skill")

        testkit.script("compact_state.py", cwd=target)
        out = testkit.script("select_next_study_action.py", cwd=target).stdout
        check("continue with the active target" in out, "the selector works on the initialized instance")
        again = testkit.script("init_learner.py", *ARGS, cwd=target, check=False)
        check(again.returncode == 2 and "only a bootstrap instance" in again.stderr, "a second run is refused")

        crlf_target = work / "Study_Init_CRLF"
        testkit.run([sys.executable, "scripts/create_instance.py", "--target", str(crlf_target)], cwd=testkit.ROOT)
        for rel in ("state/STUDYSTATE_MODE.yaml", "NEXT_ACTIONS.md"):
            p = crlf_target / rel
            p.write_bytes(p.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
        testkit.script("init_learner.py", *ARGS, cwd=crlf_target)
        check(
            b"\r\n" not in (crlf_target / "state" / "STUDYSTATE_MODE.yaml").read_bytes()
            and b"\r\n" not in (crlf_target / "NEXT_ACTIONS.md").read_bytes(),
            "CRLF bootstrap files initialize cleanly and normalize to LF",
        )
    prompt = (testkit.ROOT / "PROMPTS" / "coding_agent_start_prompt.md").read_text(encoding="utf-8")
    check("scripts/init_learner.py" in prompt, "the start prompt points agents at init_learner.py")
    print("\nAll init_learner checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
