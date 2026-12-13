#!/usr/bin/env python3
"""End-to-end integration tests for the StudyState single-writer policy.

Casts real learner instances from this checkout and proves that:
- every mutating StudyState script refuses writes when another writer holds
  ``.studystate/writer.lock`` without leaving partial edits;
- the same scripts succeed when presented with the active writer's
  ``STUDYSTATE_WRITER_TOKEN`` (including nested subprocess and in-process calls)
  and leave the outer session lease intact;
- read-only scripts (``check_studystate.py``, ``build_context_pack.py``,
  ``agent_preflight.py``, ``compact_state.py --check-stale``, dry runs) keep
  working and surface the lock status clearly;
- ``update_instance.py --apply`` refuses while a target instance is locked, and
  succeeds once the lock is released;
- ``check_studystate.py`` warns on stale/corrupt locks and does not warn on active locks.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import template_ownership as own  # noqa: E402
import testkit  # noqa: E402
import writer_lock as wl  # noqa: E402

ROOT = testkit.ROOT


def run_script(
    name: str,
    *args: str,
    cwd: Path,
    token: str | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop(wl.ENV_TOKEN, None)
    if token is not None:
        env[wl.ENV_TOKEN] = token
    return subprocess.run(
        [sys.executable, str(cwd / "scripts" / name), *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_mutating_scripts_respect_session_lock_and_token() -> None:
    now = datetime.now(timezone.utc).replace(microsecond=0)

    with testkit.tempdir("studystate-lock-int-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        (inst / "targets" / testkit.TARGET_ID / "TARGET.yaml").write_text(
            f"---\nid: {testkit.TARGET_ID}\ntype: certification\ntitle: Lock test target\n"
            "volatility: volatile\nstudy_skill: it_certification\n",
            encoding="utf-8",
        )

        # Agent A acquires a session lock.
        acq = run_script(
            "writer_lock.py", "acquire", "--owner", "agent-a",
            "--purpose", "StudyState session", "--json", cwd=inst,
        )
        assert acq.returncode == 0, acq.stdout + acq.stderr
        token = json.loads(acq.stdout)["lock"]["token"]

        # Read-only tools keep working and surface the active lock.
        check_active = run_script("check_studystate.py", cwd=inst)
        assert "Stale writer lock" not in check_active.stdout

        pack = run_script("build_context_pack.py", "--task", "start_session", cwd=inst)
        assert pack.returncode == 0, pack.stdout + pack.stderr
        pack_text = (inst / ".studystate" / "context_pack.md").read_text(encoding="utf-8")
        assert "**Writer lock:** active (owner: agent-a" in pack_text, pack_text

        preflight = run_script("agent_preflight.py", cwd=inst)
        assert preflight.returncode == 0
        assert "Writer lock: ACTIVE (owner: agent-a" in preflight.stdout, preflight.stdout

        stale_check = run_script("compact_state.py", "--check-stale", cwd=inst)
        assert stale_check.returncode == 0, stale_check.stdout + stale_check.stderr

        dry_src = run_script(
            "record_source_check.py", "official-lock-test", "--target-id", testkit.TARGET_ID,
            "--outcome", "fresh", "--authority", "official", "--volatility", "volatile",
            "--checked-at", now.isoformat(), "--dry-run", cwd=inst,
        )
        assert dry_src.returncode == 0, dry_src.stdout + dry_src.stderr

        # 1. plan_learning_activity.py refuses without token, succeeds with token.
        act_path = inst / "state" / "ACTIVITY_STATE.yaml"
        before_act = digest(act_path)
        plan_blocked = run_script("plan_learning_activity.py", cwd=inst)
        assert plan_blocked.returncode == 2 and "agent-a" in plan_blocked.stderr, plan_blocked.stderr
        assert digest(act_path) == before_act, "refused plan must not modify ACTIVITY_STATE.yaml"

        plan_ok = run_script("plan_learning_activity.py", cwd=inst, token=token)
        assert plan_ok.returncode == 0 and "recent_info_check" in plan_ok.stdout, plan_ok.stdout + plan_ok.stderr
        activity_id = testkit.load_yaml(act_path)["active_activity"]["id"]
        assert activity_id

        # 2. record_activity_result.py (touches multiple files + spawns schedule_review.py + calls record_source_check)
        #    refuses without token, succeeds cleanly with token.
        ev_path = inst / "state" / "EVIDENCE_LOG.md"
        before_ev = digest(ev_path)
        rec_args = (
            "--activity-id", activity_id, "--result", "partial", "--evidence-id", "ev_lock_001",
            "--source-id", "official-lock-test", "--source-outcome", "fresh",
            "--source-authority", "official", "--source-volatility", "volatile",
            "--source-checked-at", now.isoformat(), "--source-summary", "Verified under lock.",
        )
        rec_blocked = run_script("record_activity_result.py", *rec_args, cwd=inst)
        assert rec_blocked.returncode == 2 and "agent-a" in rec_blocked.stderr, rec_blocked.stderr
        assert digest(ev_path) == before_ev

        rec_ok = run_script("record_activity_result.py", *rec_args, cwd=inst, token=token)
        assert rec_ok.returncode == 0, rec_ok.stdout + rec_ok.stderr
        assert (inst / wl.LOCK_REL_PATH).is_file(), "nested scripts must keep outer session lock held"

        # 3. record_source_check.py standalone refuses without token, succeeds with token.
        src_path = inst / "sources" / "SOURCE_STATE.yaml"
        before_src = digest(src_path)
        src_args = (
            "official-lock-test", "--target-id", testkit.TARGET_ID, "--outcome", "fresh",
            "--authority", "official", "--volatility", "volatile",
            "--checked-at", (now + timedelta(minutes=1)).isoformat(), "--summary", "Refreshed.",
        )
        src_blocked = run_script("record_source_check.py", *src_args, cwd=inst)
        assert src_blocked.returncode == 2 and "agent-a" in src_blocked.stderr
        assert digest(src_path) == before_src

        src_ok = run_script("record_source_check.py", *src_args, cwd=inst, token=token)
        assert src_ok.returncode == 0, src_ok.stdout + src_ok.stderr

        # 4. schedule_review.py refuses without token, succeeds with token.
        rev_path = inst / "reviews" / "REVIEW_STATE.yaml"
        before_rev = digest(rev_path)
        t_sched = now - timedelta(days=2)
        sched_args = (
            "--skill-id", testkit.SKILL_ID, "--evidence-id", testkit.EVIDENCE_ID,
            "--target-id", testkit.TARGET_ID, "--grade", "partial", "--confidence", "low",
            "--now", t_sched.isoformat(),
        )
        sched_blocked = run_script("schedule_review.py", *sched_args, cwd=inst)
        assert sched_blocked.returncode == 2 and "agent-a" in sched_blocked.stderr
        assert digest(rev_path) == before_rev

        sched_ok = run_script("schedule_review.py", *sched_args, cwd=inst, token=token)
        assert sched_ok.returncode == 0, sched_ok.stdout + sched_ok.stderr

        # 5. select_next_study_action.py refuses when it needs to rewrite statuses, succeeds with token,
        #    and once statuses are current a read-only call succeeds even without a token!
        before_rev = digest(rev_path)
        sel_blocked = run_script("select_next_study_action.py", "--now", now.isoformat(), cwd=inst)
        assert sel_blocked.returncode == 2 and "agent-a" in sel_blocked.stderr
        assert digest(rev_path) == before_rev

        sel_ok = run_script("select_next_study_action.py", "--now", now.isoformat(), cwd=inst, token=token)
        assert sel_ok.returncode == 0 and "review first" in sel_ok.stdout, sel_ok.stdout + sel_ok.stderr

        # Now no status changes -> read-only selector succeeds without token.
        sel_ro = run_script("select_next_study_action.py", "--now", now.isoformat(), cwd=inst)
        assert sel_ro.returncode == 0 and "review first" in sel_ro.stdout, sel_ro.stdout + sel_ro.stderr

        # 6. compact_state.py refuses without token, succeeds with token.
        comp_blocked = run_script("compact_state.py", "--force", cwd=inst)
        assert comp_blocked.returncode == 2 and "agent-a" in comp_blocked.stderr

        comp_ok = run_script("compact_state.py", "--force", cwd=inst, token=token)
        assert comp_ok.returncode == 0, comp_ok.stdout + comp_ok.stderr

        # Active lock is still held; check_studystate.py passes with no stale warning.
        healthy = run_script("check_studystate.py", cwd=inst)
        assert healthy.returncode == 0, healthy.stdout + healthy.stderr
        assert "Stale writer lock" not in healthy.stdout

        # Release the session lock.
        rel = run_script("writer_lock.py", "release", cwd=inst, token=token)
        assert rel.returncode == 0, rel.stdout + rel.stderr
        assert not (inst / wl.LOCK_REL_PATH).exists()

        # After release, ordinary unlocked script writes work again (automatic operation lock).
        comp_unlocked = run_script("compact_state.py", "--force", cwd=inst)
        assert comp_unlocked.returncode == 0, comp_unlocked.stdout + comp_unlocked.stderr
        assert not (inst / wl.LOCK_REL_PATH).exists(), "automatic operation lock must clean up on exit"


def test_init_learner_respects_writer_lock() -> None:
    with testkit.tempdir("studystate-lock-init-") as tmp:
        target = Path(tmp) / "Study_InitLock"
        created = testkit.script("create_instance.py", "--target", str(target), cwd=ROOT, check=False)
        assert created.returncode == 0, created.stdout + created.stderr

        acq = run_script("writer_lock.py", "acquire", "--owner", "agent-bootstrap", "--json", cwd=target)
        assert acq.returncode == 0
        token = json.loads(acq.stdout)["lock"]["token"]

        init_args = (
            "--name", "Kit", "--target-id", "lock-exam", "--title", "Lock Exam",
            "--skill-id", "lock-basics",
        )
        # Dry run stays read-only and succeeds.
        dry = run_script("init_learner.py", *init_args, "--dry-run", cwd=target)
        assert dry.returncode == 0, dry.stdout + dry.stderr

        # Real init without token refuses and keeps bootstrap mode intact.
        blocked = run_script("init_learner.py", *init_args, cwd=target)
        assert blocked.returncode == 2 and "agent-bootstrap" in blocked.stderr
        assert testkit.load_yaml(target / "state" / "STUDYSTATE_MODE.yaml")["mode"] == "bootstrap"

        # Real init with matching token succeeds and leaves session lock intact.
        ok = run_script("init_learner.py", *init_args, cwd=target, token=token)
        assert ok.returncode == 0, ok.stdout + ok.stderr
        assert testkit.load_yaml(target / "state" / "STUDYSTATE_MODE.yaml")["mode"] == "learner_instance"
        assert (target / wl.LOCK_REL_PATH).is_file()


def test_update_instance_respects_target_writer_lock() -> None:
    with testkit.tempdir("studystate-lock-upd-") as tmp:
        work = Path(tmp)
        inst = testkit.make_learner_instance(work)
        testkit.commit_all(inst, "baseline")

        template = testkit.copy_template(work, "Template_Next")
        (template / "protocols" / "LOCK_UPDATE_TEST.md").write_text("# Test\n", encoding="utf-8", newline="\n")
        next_version = testkit.bump_patch_version(own.template_version(template))
        testkit.set_template_version(template, next_version)
        testkit.script("template_release.py", "sync", cwd=template)
        testkit.commit_all(template, f"release {next_version}")

        # Lock the target instance as an active study session.
        acq = run_script("writer_lock.py", "acquire", "--owner", "live-tutor", "--json", cwd=inst)
        assert acq.returncode == 0
        token = json.loads(acq.stdout)["lock"]["token"]

        # Dry run succeeds and surfaces the active writer lock.
        dry = run_script("update_instance.py", "--target", str(inst), cwd=template)
        assert dry.returncode == 0, dry.stdout + dry.stderr
        assert "Writer lock: active (owner: live-tutor)" in dry.stdout, dry.stdout
        assert not (inst / "protocols" / "LOCK_UPDATE_TEST.md").exists()

        # --apply refuses while the target instance is locked.
        blocked = run_script("update_instance.py", "--target", str(inst), "--apply", cwd=template)
        assert blocked.returncode == 2 and "live-tutor" in blocked.stderr, blocked.stderr
        assert not (inst / "protocols" / "LOCK_UPDATE_TEST.md").exists()

        # Release the target lock -> --apply succeeds cleanly.
        assert run_script("writer_lock.py", "release", cwd=inst, token=token).returncode == 0
        applied = run_script("update_instance.py", "--target", str(inst), "--apply", cwd=template)
        assert applied.returncode == 0, applied.stdout + applied.stderr
        assert (inst / "protocols" / "LOCK_UPDATE_TEST.md").is_file()
        assert not (inst / wl.LOCK_REL_PATH).exists()


def test_migrate_identifiers_respects_target_writer_lock() -> None:
    with testkit.tempdir("studystate-lock-mig-") as tmp:
        work = Path(tmp)
        inst = testkit.make_learner_instance(work)
        testkit.commit_all(inst, "initial dual baseline")
        # Put instance in legacy layout first.
        rb_init = run_script("migrate_identifiers.py", "--target", str(inst), "--rollback", "--apply", cwd=ROOT)
        assert rb_init.returncode == 0, rb_init.stdout + rb_init.stderr
        testkit.commit_all(inst, "legacy baseline")

        # Lock the target instance as an active study session.
        acq = run_script("writer_lock.py", "acquire", "--owner", "live-tutor", "--json", cwd=inst)
        assert acq.returncode == 0
        token = json.loads(acq.stdout)["lock"]["token"]

        # Dry run succeeds and surfaces the active writer lock.
        dry = run_script("migrate_identifiers.py", "--target", str(inst), cwd=ROOT)
        assert dry.returncode == 0, dry.stdout + dry.stderr
        assert "Writer lock: active (owner: live-tutor)" in dry.stdout, dry.stdout
        assert not (inst / "state" / "STUDYSTATE_MODE.yaml").exists()

        # --apply refuses without the token and writes nothing (including --json).
        blocked = run_script("migrate_identifiers.py", "--target", str(inst), "--apply", "--json", cwd=ROOT)
        assert blocked.returncode == 2 and "live-tutor" in blocked.stderr, blocked.stderr
        assert blocked.stdout.strip() == "", f"refused --json --apply must not emit applied=true: {blocked.stdout!r}"
        assert not (inst / "state" / "STUDYSTATE_MODE.yaml").exists()

        # --apply with matching token succeeds and preserves the outer session lock.
        with_tok = run_script("migrate_identifiers.py", "--target", str(inst), "--apply", "--json", cwd=ROOT, token=token)
        assert with_tok.returncode == 0, with_tok.stdout + with_tok.stderr
        assert json.loads(with_tok.stdout)["applied"] is True
        assert (inst / "state" / "STUDYSTATE_MODE.yaml").is_file()
        assert (inst / wl.LOCK_REL_PATH).is_file(), "outer session lock must remain held"
        testkit.commit_all(inst, "migrated to dual")

        # --rollback --apply refuses while locked without token, succeeds after release.
        rb_blocked = run_script("migrate_identifiers.py", "--target", str(inst), "--rollback", "--apply", cwd=ROOT)
        assert rb_blocked.returncode == 2 and "live-tutor" in rb_blocked.stderr, rb_blocked.stderr
        assert (inst / "state" / "STUDYSTATE_MODE.yaml").is_file()

        assert run_script("writer_lock.py", "release", cwd=inst, token=token).returncode == 0
        rb_ok = run_script("migrate_identifiers.py", "--target", str(inst), "--rollback", "--apply", cwd=ROOT)
        assert rb_ok.returncode == 0, rb_ok.stdout + rb_ok.stderr
        assert not (inst / "state" / "STUDYSTATE_MODE.yaml").exists()
        assert not (inst / wl.LOCK_REL_PATH).exists()


def test_stale_lock_warning_and_recovery_flow() -> None:
    with testkit.tempdir("studystate-lock-stale-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        lock_file = inst / wl.LOCK_REL_PATH
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_file.write_text("{corrupt", encoding="utf-8")

        # Validator warns on stale/corrupt lock (does not block recovery checks).
        checked = run_script("check_studystate.py", cwd=inst)
        assert checked.returncode == 0, checked.stdout + checked.stderr
        assert "Stale writer lock" in checked.stdout, checked.stdout

        # Context pack and preflight also surface the stale lock.
        assert run_script("build_context_pack.py", "--task", "start_session", cwd=inst).returncode == 0
        pack_text = (inst / ".studystate" / "context_pack.md").read_text(encoding="utf-8")
        assert "**Writer lock:** stale (" in pack_text, pack_text
        assert "Writer lock: STALE (" in run_script("agent_preflight.py", cwd=inst).stdout

        # Mutating scripts refuse until break-stale clears it.
        assert run_script("compact_state.py", "--force", cwd=inst).returncode == 2

        cleared = run_script("writer_lock.py", "break-stale", cwd=inst)
        assert cleared.returncode == 0, cleared.stdout + cleared.stderr
        assert not lock_file.exists()
        assert run_script("compact_state.py", "--force", cwd=inst).returncode == 0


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
    print("\nAll writer lock integration tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
