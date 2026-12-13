#!/usr/bin/env python3
"""Unit and concurrency tests for scripts/writer_lock.py.

Self-contained (standard library only, throwaway temp directories) so it runs in
both the public template and every cast learner instance, on any wall clock.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import writer_lock as wl  # noqa: E402

CLI = SCRIPT_DIR / "writer_lock.py"


def run_cli(
    *args: str,
    root: Path,
    env_extra: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop(wl.ENV_TOKEN, None)
    env.pop(wl.ENV_OWNER, None)
    env.pop(wl.ENV_WAIT_SECONDS, None)
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [sys.executable, str(CLI), *args, "--root", str(root)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )


def dead_pid_on_this_host() -> int:
    """Spawn a trivial subprocess, wait for it to exit, and return its now-dead PID."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait(timeout=10)
    return proc.pid


def test_session_lock_lifecycle_and_token_redaction() -> None:
    base = datetime.now(timezone.utc).replace(microsecond=0)
    t0 = base.isoformat()
    t1 = (base + timedelta(minutes=10)).isoformat()

    with tempfile.TemporaryDirectory(prefix="studystate-lock-") as tmp:
        root = Path(tmp)

        st0 = run_cli("status", "--now", t0, "--json", root=root)
        assert st0.returncode == 0, st0.stderr
        assert json.loads(st0.stdout)["state"] == "unlocked"
        assert run_cli("status", "--require-free", "--now", t0, root=root).returncode == 0
        assert run_cli("status", "--require-held", "--now", t0, root=root).returncode == 2

        acq = run_cli(
            "acquire", "--owner", "agent-alpha", "--purpose", "StudyState session",
            "--ttl", "1800", "--now", t0, "--json", root=root,
        )
        assert acq.returncode == 0, acq.stdout + acq.stderr
        acq_data = json.loads(acq.stdout)
        token = acq_data["lock"]["token"]
        assert acq_data["acquired"] is True and len(token) >= 16
        assert (root / wl.LOCK_REL_PATH).is_file()

        # Status must NEVER expose the full token to observers.
        st_text = run_cli("status", "--now", t0, root=root)
        assert st_text.returncode == 0
        assert "agent-alpha" in st_text.stdout
        assert token not in st_text.stdout, "status output must not leak the full writer token"

        st_json = run_cli("status", "--now", t0, "--json", root=root)
        assert token not in st_json.stdout
        st_data = json.loads(st_json.stdout)
        assert st_data["state"] == "active"
        assert st_data["held_by_caller"] is False
        assert st_data["lock"]["token_prefix"] == token[:8] + "..."

        # --require-free and --require-held enforce ownership.
        assert run_cli("status", "--require-free", "--now", t0, root=root).returncode == 2
        assert run_cli("status", "--require-held", "--now", t0, root=root).returncode == 2
        assert run_cli("status", "--require-held", "--now", t0, root=root, env_extra={wl.ENV_TOKEN: "wrong"}).returncode == 2
        assert run_cli("status", "--require-held", "--now", t0, root=root, env_extra={wl.ENV_TOKEN: token}).returncode == 0

        # Renew extends expiry and updates heartbeat.
        ren = run_cli(
            "renew", "--ttl", "1800", "--purpose", "Grading turn 2",
            "--now", t1, "--json", root=root, env_extra={wl.ENV_TOKEN: token},
        )
        assert ren.returncode == 0, ren.stdout + ren.stderr
        ren_data = json.loads(ren.stdout)
        assert ren_data["renewed"] is True
        assert ren_data["lock"]["heartbeat_at"] == t1
        assert ren_data["lock"]["expires_at"] == (base + timedelta(minutes=40)).isoformat()
        assert ren_data["lock"]["purpose"] == "Grading turn 2"
        assert token not in ren.stdout

        # Release removes the lock; second release is cleanly idempotent.
        rel = run_cli("release", "--now", t1, "--json", root=root, env_extra={wl.ENV_TOKEN: token})
        assert rel.returncode == 0, rel.stdout + rel.stderr
        assert json.loads(rel.stdout)["released"] is True
        assert not (root / wl.LOCK_REL_PATH).exists()

        rel_again = run_cli("release", "--now", t1, "--json", root=root, env_extra={wl.ENV_TOKEN: token})
        assert rel_again.returncode == 0
        assert json.loads(rel_again.stdout)["already_unlocked"] is True


def test_second_writer_and_wrong_token_are_refused() -> None:
    t0 = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with tempfile.TemporaryDirectory(prefix="studystate-lock-") as tmp:
        root = Path(tmp)
        acq = run_cli("acquire", "--owner", "agent-a", "--now", t0, "--json", root=root)
        assert acq.returncode == 0
        token = json.loads(acq.stdout)["lock"]["token"]

        # Second writer cannot acquire, renew, release, or break-stale an active lock.
        acq2 = run_cli("acquire", "--owner", "agent-b", "--now", t0, root=root)
        assert acq2.returncode == 2 and "agent-a" in acq2.stderr

        ren_bad = run_cli("renew", "--token", "not-the-token", "--now", t0, root=root)
        assert ren_bad.returncode == 2

        rel_no_token = run_cli("release", "--now", t0, root=root)
        assert rel_no_token.returncode == 2

        rel_bad = run_cli("release", "--token", "not-the-token", "--now", t0, root=root)
        assert rel_bad.returncode == 2

        brk = run_cli("break-stale", "--now", t0, root=root)
        assert brk.returncode == 2 and "active" in brk.stderr

        # Lock is still intact for agent-a.
        assert run_cli("status", "--require-held", "--now", t0, root=root, env_extra={wl.ENV_TOKEN: token}).returncode == 0


def test_expired_lock_detection_break_stale_and_reclaim() -> None:
    base = datetime.now(timezone.utc).replace(microsecond=0)
    t0 = base.isoformat()
    t_expired = (base + timedelta(seconds=61)).isoformat()

    with tempfile.TemporaryDirectory(prefix="studystate-lock-") as tmp:
        root = Path(tmp)
        acq = run_cli("acquire", "--owner", "agent-old", "--ttl", "60", "--now", t0, "--json", root=root)
        assert acq.returncode == 0
        old_token = json.loads(acq.stdout)["lock"]["token"]

        st = run_cli("status", "--now", t_expired, "--json", root=root)
        data = json.loads(st.stdout)
        assert data["state"] == "stale" and data["stale_reason"] == "expired"

        # Renewing an already-expired lock fails closed.
        assert run_cli("renew", "--token", old_token, "--now", t_expired, root=root).returncode == 2

        # Acquire without --reclaim-stale fails closed and points to break-stale.
        blocked = run_cli("acquire", "--owner", "agent-new", "--now", t_expired, root=root)
        assert blocked.returncode == 2 and "break-stale" in blocked.stderr

        # Acquire with --reclaim-stale atomically replaces the stale lock.
        reclaimed = run_cli(
            "acquire", "--owner", "agent-new", "--reclaim-stale", "--now", t_expired, "--json", root=root,
        )
        assert reclaimed.returncode == 0, reclaimed.stdout + reclaimed.stderr
        new_token = json.loads(reclaimed.stdout)["lock"]["token"]
        assert new_token != old_token

        # Expire again and clear via break-stale.
        t_expired2 = (base + timedelta(seconds=2000)).isoformat()
        cleared = run_cli("break-stale", "--now", t_expired2, "--json", root=root)
        assert cleared.returncode == 0, cleared.stdout + cleared.stderr
        assert json.loads(cleared.stdout)["cleared"] is True
        assert not (root / wl.LOCK_REL_PATH).exists()


def test_dead_pid_and_remote_host_handling() -> None:
    t0 = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    dead_pid = dead_pid_on_this_host()

    with tempfile.TemporaryDirectory(prefix="studystate-lock-") as tmp:
        root = Path(tmp)
        acq = run_cli(
            "acquire", "--owner", "crashed-script", "--mode", "operation",
            "--pid", str(dead_pid), "--now", t0, "--json", root=root,
        )
        assert acq.returncode == 0

        # Same host + dead tracked PID -> stale (dead_pid).
        st = json.loads(run_cli("status", "--now", t0, "--json", root=root).stdout)
        assert st["state"] == "stale" and st["stale_reason"] == "dead_pid" and st["pid_alive"] is False

        # If the lock came from another host, local PID check must NOT falsely mark it dead.
        lock_file = root / wl.LOCK_REL_PATH
        rec = json.loads(lock_file.read_text(encoding="utf-8"))
        rec["host"] = "some-other-machine.invalid"
        lock_file.write_text(json.dumps(rec), encoding="utf-8")

        st_remote = json.loads(run_cli("status", "--now", t0, "--json", root=root).stdout)
        assert st_remote["state"] == "active", "remote-host PIDs must rely on TTL, not local os.kill"

        # Restore local host and verify break-stale clears it.
        rec["host"] = wl.current_hostname()
        lock_file.write_text(json.dumps(rec), encoding="utf-8")
        assert run_cli("break-stale", "--now", t0, root=root).returncode == 0
        assert not lock_file.exists()


def test_corrupt_lock_and_force_break_policy() -> None:
    t0 = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    with tempfile.TemporaryDirectory(prefix="studystate-lock-") as tmp:
        root = Path(tmp)
        lock_file = root / wl.LOCK_REL_PATH
        lock_file.parent.mkdir(parents=True, exist_ok=True)
        lock_file.write_text("{not valid json", encoding="utf-8")

        st = json.loads(run_cli("status", "--now", t0, "--json", root=root).stdout)
        assert st["state"] == "stale" and "corrupt" in st["stale_reason"]
        assert run_cli("acquire", "--owner", "agent-a", "--now", t0, root=root).returncode == 2
        assert run_cli("break-stale", "--now", t0, root=root).returncode == 0
        assert not lock_file.exists()

        # Active lock force-break requires --reason.
        assert run_cli("acquire", "--owner", "agent-a", "--now", t0, root=root).returncode == 0
        no_reason = run_cli("break-stale", "--force", "--now", t0, root=root)
        assert no_reason.returncode == 1
        assert lock_file.exists()

        forced = run_cli("break-stale", "--force", "--reason", "learner confirmed other terminal closed", "--now", t0, root=root)
        assert forced.returncode == 0 and "Force-cleared" in forced.stdout
        assert not lock_file.exists()


def test_context_manager_reentrancy_and_subprocess_inheritance() -> None:
    with tempfile.TemporaryDirectory(prefix="studystate-lock-") as tmp:
        root = Path(tmp)
        prev = os.environ.pop(wl.ENV_TOKEN, None)
        try:
            # 1. Auto-acquire, nested in-process re-entry, subprocess token inheritance, and cleanup.
            with wl.writer_lock(root, owner="script:outer", purpose="outer-write") as outer:
                assert outer.inherited is False
                assert (root / wl.LOCK_REL_PATH).is_file()
                assert os.environ.get(wl.ENV_TOKEN) == outer.token

                with wl.writer_lock(root, owner="script:inner", purpose="inner-write") as inner:
                    assert inner.inherited is True
                    assert inner.token == outer.token

                # Child subprocess automatically inherits STUDYSTATE_WRITER_TOKEN.
                child_code = "\n".join([
                    "import sys",
                    "from pathlib import Path",
                    f"sys.path.insert(0, {str(SCRIPT_DIR)!r})",
                    "import writer_lock as wl",
                    f"with wl.writer_lock(Path({str(root)!r}), owner='script:child') as l:",
                    "    assert l.inherited",
                    "    print('CHILD_OK')",
                ])
                child = subprocess.run(
                    [sys.executable, "-c", child_code],
                    capture_output=True, text=True, check=False,
                )
                assert child.returncode == 0 and "CHILD_OK" in child.stdout, child.stdout + child.stderr
                assert (root / wl.LOCK_REL_PATH).is_file(), "child must not release parent lock"

            assert not (root / wl.LOCK_REL_PATH).exists(), "outer exit must release auto-acquired lock"
            assert wl.ENV_TOKEN not in os.environ

            # 2. Cleanup on exception inside context manager.
            try:
                with wl.writer_lock(root, owner="script:boom"):
                    raise ValueError("boom")
            except ValueError:
                pass
            assert not (root / wl.LOCK_REL_PATH).exists()

            # 3. Session lock blocks callers without token, allows caller with token, stays held on exit.
            session = wl.acquire_lock(root, owner="agent-session", mode="session")
            try:
                blocked = False
                try:
                    with wl.writer_lock(root, owner="script:intruder"):
                        pass
                except wl.WriterLockError as exc:
                    blocked = exc.exit_code == 2 and "agent-session" in str(exc)
                assert blocked, "script without matching token must be refused"

                with wl.writer_lock(root, owner="script:authorized", token=session.token) as lease:
                    assert lease.inherited is True
                assert (root / wl.LOCK_REL_PATH).is_file(), "session lock must stay held after script finishes"

                # Caller's own expired session lock must fail closed.
                future = datetime.now(timezone.utc) + timedelta(seconds=wl.DEFAULT_SESSION_TTL + 60)
                expired_refused = False
                try:
                    with wl.writer_lock(root, owner="script:late", token=session.token, now=future):
                        pass
                except wl.WriterLockError as exc:
                    expired_refused = exc.exit_code == 2 and exc.state == "stale"
                assert expired_refused, "expired caller session lock must fail closed"
            finally:
                wl.release_lock(root, token=session.token)
        finally:
            if prev is not None:
                os.environ[wl.ENV_TOKEN] = prev


def test_concurrent_multiprocess_acquire_allows_exactly_one_winner() -> None:
    with tempfile.TemporaryDirectory(prefix="studystate-lock-race-") as tmp:
        root = Path(tmp)
        env = dict(os.environ)
        env.pop(wl.ENV_TOKEN, None)

        procs = [
            subprocess.Popen(
                [
                    sys.executable, str(CLI), "acquire",
                    "--owner", f"worker-{i}", "--json", "--root", str(root),
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
            )
            for i in range(6)
        ]
        results = [(p.communicate(timeout=20), p.returncode) for p in procs]
        winners = [(out, err) for (out, err), rc in results if rc == 0]
        losers = [(out, err) for (out, err), rc in results if rc == 2]

        assert len(winners) == 1, f"expected exactly 1 winner, got {len(winners)}: {results}"
        assert len(losers) == 5, f"expected 5 lock refusals (exit 2), got {len(losers)}: {results}"

        winner_data = json.loads(winners[0][0])["lock"]
        on_disk = json.loads((root / wl.LOCK_REL_PATH).read_text(encoding="utf-8"))
        assert on_disk["token"] == winner_data["token"]
        assert on_disk["owner"] == winner_data["owner"]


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
    print("\nAll writer lock tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
