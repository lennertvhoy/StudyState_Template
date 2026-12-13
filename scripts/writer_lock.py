#!/usr/bin/env python3
"""Single-writer lock for StudyState repositories. Standard library only.

Prevents two coding agents or scripts from mutating one instance's state at the
same time. The runtime lock file lives at ``.studystate/writer.lock`` (gitignored)
and is created atomically with ``O_CREAT | O_EXCL``.

Two lock modes share the same lock file:

- ``session`` (default for CLI ``acquire``, TTL 1800s): a time-bounded lease
  held across a multi-turn tutoring session. The acquiring agent receives a
  one-time token and passes it via ``STUDYSTATE_WRITER_TOKEN`` when calling
  mutating StudyState scripts.
- ``operation`` (default for automatic script writes, TTL 120s): a short-lived,
  PID-tracked lock acquired and released automatically by mutating scripts when
  no session lease is active. Nested script calls inherit the token via
  ``STUDYSTATE_WRITER_TOKEN``.

Usage:
    python3 scripts/writer_lock.py acquire --owner claude-code --purpose "StudyState session"
    python3 scripts/writer_lock.py status
    python3 scripts/writer_lock.py renew --token <token>
    python3 scripts/writer_lock.py release --token <token>
    python3 scripts/writer_lock.py break-stale

Exit codes:
    0  success
    1  usage or validation error
    2  lock conflict or refusal (active lock held by another writer, stale lock
       requiring inspection, or token mismatch)
"""

from __future__ import annotations

import argparse
import contextlib
import ctypes
import hmac
import json
import os
import secrets
import socket
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parent.parent
LOCK_REL_PATH = Path(".studystate") / "writer.lock"
OP_LOCK_REL_PATH = Path(".studystate") / ".writer.lock.op"
LOCK_SCHEMA = "studystate_writer_lock_v1"

ENV_TOKEN = "STUDYSTATE_WRITER_TOKEN"
ENV_OWNER = "STUDYSTATE_WRITER_OWNER"
ENV_WAIT_SECONDS = "STUDYSTATE_LOCK_WAIT_SECONDS"

DEFAULT_SESSION_TTL = 1800
DEFAULT_OPERATION_TTL = 120
OP_GUARD_STALE_SECONDS = 10
OP_GUARD_WAIT_SECONDS = 2.0
READ_RETRY_ATTEMPTS = 5
READ_RETRY_SLEEP = 0.02

VALID_MODES = ("session", "operation")


class WriterLockError(RuntimeError):
    """Raised when a writer lock cannot be acquired, renewed, or released."""

    def __init__(self, message: str, *, exit_code: int = 2, state: str = "conflict") -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.state = state


@dataclass(frozen=True)
class LockStatus:
    """Evaluated status of ``.studystate/writer.lock``."""

    state: str  # "unlocked" | "active" | "stale"
    lock_path: Path
    record: dict[str, Any] | None = None
    stale_reason: str | None = None
    held_by_caller: bool = False
    remaining_seconds: int | None = None
    pid_alive: bool | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable view that never exposes the full token."""
        data: dict[str, Any] = {
            "state": self.state,
            "lock_path": LOCK_REL_PATH.as_posix(),
            "held_by_caller": self.held_by_caller,
        }
        if self.stale_reason is not None:
            data["stale_reason"] = self.stale_reason
        if self.remaining_seconds is not None:
            data["remaining_seconds"] = self.remaining_seconds
        if self.pid_alive is not None:
            data["pid_alive"] = self.pid_alive
        if self.record is not None:
            token = str(self.record.get("token") or "")
            data["lock"] = {
                "schema": self.record.get("schema"),
                "owner": self.record.get("owner"),
                "mode": self.record.get("mode"),
                "pid": self.record.get("pid"),
                "track_pid": bool(self.record.get("track_pid", False)),
                "host": self.record.get("host"),
                "purpose": self.record.get("purpose", ""),
                "acquired_at": self.record.get("acquired_at"),
                "heartbeat_at": self.record.get("heartbeat_at"),
                "ttl_seconds": self.record.get("ttl_seconds"),
                "expires_at": self.record.get("expires_at"),
                "token_prefix": (token[:8] + "...") if token else "",
            }
        return data


@dataclass(frozen=True)
class LockLease:
    """An active lock held by the current caller."""

    root: Path
    token: str
    record: dict[str, Any]
    inherited: bool = False


def parse_now(value: str | None) -> datetime:
    """Parse an ISO 8601 timestamp (Python 3.10 compatible) or return UTC now."""
    if not value:
        return datetime.now(timezone.utc)
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_optional(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return parse_now(value)
    except ValueError:
        return None


def current_hostname() -> str:
    return socket.gethostname() or "unknown-host"


def is_pid_alive(pid: int) -> bool:
    """Return True if ``pid`` appears to be running on the local host."""
    if not isinstance(pid, int) or pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            process_query_limited_info = 0x1000
            still_active = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(process_query_limited_info, False, pid)
            if not handle:
                # Error 5 (ACCESS_DENIED) means the process exists.
                return ctypes.GetLastError() == 5
            try:
                exit_code = ctypes.c_ulong()
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return True
                return exit_code.value == still_active
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            # Fail closed: never treat an uncertain Windows process as dead.
            return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _sanitize_text(value: str, field: str, *, allow_empty: bool = False) -> str:
    cleaned = " ".join(value.strip().split())
    if not allow_empty and not cleaned:
        raise WriterLockError(f"{field} must not be empty.", exit_code=1, state="invalid")
    return cleaned[:200]


def _lock_path(root: Path) -> Path:
    return root / LOCK_REL_PATH


def _op_lock_path(root: Path) -> Path:
    return root / OP_LOCK_REL_PATH


def _ensure_root(root: Path) -> Path:
    resolved = root.resolve()
    if not resolved.is_dir():
        raise WriterLockError(f"Repository root does not exist: {root}", exit_code=1, state="invalid")
    return resolved


def _read_lock_record(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Read and validate the JSON lock record. Returns ``(record, error_reason)``."""
    for attempt in range(READ_RETRY_ATTEMPTS):
        if not path.exists() and not path.is_symlink():
            return None, None
        if path.is_symlink():
            return None, "corrupt (lock path is a symlink)"
        try:
            raw = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None, None
        except OSError as exc:
            if attempt + 1 < READ_RETRY_ATTEMPTS:
                time.sleep(READ_RETRY_SLEEP)
                continue
            return None, f"corrupt (unreadable: {exc})"
        if not raw.strip():
            if attempt + 1 < READ_RETRY_ATTEMPTS:
                time.sleep(READ_RETRY_SLEEP)
                continue
            return None, "corrupt (empty lock file)"
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            if attempt + 1 < READ_RETRY_ATTEMPTS:
                time.sleep(READ_RETRY_SLEEP)
                continue
            return None, "corrupt (invalid JSON)"
        if not isinstance(data, dict):
            return None, "corrupt (lock payload is not a JSON object)"
        required = ("schema", "token", "owner", "mode", "acquired_at", "expires_at")
        missing = [key for key in required if not data.get(key)]
        if missing:
            return None, f"corrupt (missing fields: {', '.join(missing)})"
        if data.get("mode") not in VALID_MODES:
            return None, f"corrupt (unknown mode {data.get('mode')!r})"
        if _parse_iso_optional(data.get("expires_at")) is None:
            return None, "corrupt (invalid expires_at timestamp)"
        return data, None
    return None, "corrupt (could not read lock file)"


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".writer.lock.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _create_exclusive_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    encoded = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    fd = os.open(str(path), flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise


@contextlib.contextmanager
def _op_guard(root: Path, now: datetime) -> Iterator[None]:
    """Short-lived mutex guarding check-then-modify transitions on writer.lock."""
    op_path = _op_lock_path(root)
    op_path.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + OP_GUARD_WAIT_SECONDS
    acquired = False
    while True:
        try:
            payload = {"pid": os.getpid(), "created_at": now.isoformat()}
            _create_exclusive_json(op_path, payload)
            acquired = True
            break
        except FileExistsError:
            # Check whether the op guard itself was abandoned by a crashed process.
            try:
                raw = op_path.read_text(encoding="utf-8")
                info = json.loads(raw) if raw.strip() else {}
            except (OSError, json.JSONDecodeError):
                info = {}
            created_at = _parse_iso_optional(info.get("created_at"))
            guard_pid = info.get("pid")
            is_old = created_at is not None and (now - created_at).total_seconds() >= OP_GUARD_STALE_SECONDS
            is_dead = isinstance(guard_pid, int) and not is_pid_alive(guard_pid)
            if is_old or is_dead:
                try:
                    op_path.unlink()
                except OSError:
                    pass
                continue
            if time.monotonic() >= deadline:
                raise WriterLockError(
                    "Timed out waiting for internal lock operation guard (.studystate/.writer.lock.op).",
                    exit_code=2,
                    state="busy",
                )
            time.sleep(0.02)
    try:
        yield
    finally:
        if acquired:
            try:
                op_path.unlink()
            except OSError:
                pass


def _token_matches(record: dict[str, Any], token: str | None) -> bool:
    if not token:
        return False
    stored = str(record.get("token") or "")
    if not stored:
        return False
    return hmac.compare_digest(stored, token)


def inspect_lock(
    root: Path,
    *,
    now: datetime | None = None,
    token: str | None = None,
) -> LockStatus:
    """Inspect ``.studystate/writer.lock`` without mutating anything."""
    root = _ensure_root(root)
    eval_now = now if now is not None else datetime.now(timezone.utc)
    path = _lock_path(root)
    caller_token = token if token is not None else os.environ.get(ENV_TOKEN)

    record, error_reason = _read_lock_record(path)
    if record is None and error_reason is None:
        return LockStatus(state="unlocked", lock_path=path)
    if error_reason is not None or record is None:
        return LockStatus(
            state="stale",
            lock_path=path,
            record=record,
            stale_reason=error_reason or "corrupt",
        )

    expires_at = _parse_iso_optional(record.get("expires_at"))
    held = _token_matches(record, caller_token)
    remaining = int((expires_at - eval_now).total_seconds()) if expires_at else None

    if expires_at is not None and eval_now >= expires_at:
        return LockStatus(
            state="stale",
            lock_path=path,
            record=record,
            stale_reason="expired",
            held_by_caller=held,
            remaining_seconds=remaining,
        )

    pid_alive: bool | None = None
    track_pid = bool(record.get("track_pid", False))
    pid = record.get("pid")
    lock_host = record.get("host")
    if track_pid and isinstance(pid, int) and lock_host == current_hostname():
        pid_alive = is_pid_alive(pid)
        if not pid_alive:
            return LockStatus(
                state="stale",
                lock_path=path,
                record=record,
                stale_reason="dead_pid",
                held_by_caller=held,
                remaining_seconds=remaining,
                pid_alive=False,
            )

    return LockStatus(
        state="active",
        lock_path=path,
        record=record,
        held_by_caller=held,
        remaining_seconds=remaining,
        pid_alive=pid_alive,
    )


def _format_conflict_message(status: LockStatus) -> str:
    rec = status.record or {}
    owner = rec.get("owner") or "<unknown>"
    mode = rec.get("mode") or "unknown"
    acquired = rec.get("acquired_at") or "unknown"
    expires = rec.get("expires_at") or "unknown"
    host = rec.get("host") or "unknown"
    pid = rec.get("pid")
    pid_part = f", pid {pid}" if pid is not None else ""

    if status.state == "stale":
        reason = status.stale_reason or "stale"
        return (
            f"Write refused: stale writer lock found ({reason}; owner '{owner}', {mode} lock on {host}{pid_part}, "
            f"acquired {acquired}, expired {expires}). "
            "Inspect git status and run `python3 scripts/check_studystate.py`, then clear it with "
            "`python3 scripts/writer_lock.py break-stale`."
        )

    return (
        f"Write refused: instance is locked by '{owner}' ({mode} lock on {host}{pid_part}, "
        f"acquired {acquired}, expires {expires}). "
        f"If you hold this lock, set {ENV_TOKEN}=<token>. "
        "Otherwise wait for release or run `python3 scripts/writer_lock.py status`."
    )


def acquire_lock(
    root: Path,
    *,
    owner: str,
    mode: str = "session",
    purpose: str = "",
    ttl_seconds: int | None = None,
    pid: int | None = None,
    reclaim_stale: bool = False,
    now: datetime | None = None,
) -> LockLease:
    """Atomically acquire ``.studystate/writer.lock``."""
    root = _ensure_root(root)
    if mode not in VALID_MODES:
        raise WriterLockError(f"mode must be one of {VALID_MODES}, got {mode!r}.", exit_code=1, state="invalid")
    clean_owner = _sanitize_text(owner, "owner")
    clean_purpose = _sanitize_text(purpose, "purpose", allow_empty=True)
    ttl = ttl_seconds if ttl_seconds is not None else (DEFAULT_SESSION_TTL if mode == "session" else DEFAULT_OPERATION_TTL)
    if not isinstance(ttl, int) or ttl <= 0:
        raise WriterLockError("--ttl must be a positive integer number of seconds.", exit_code=1, state="invalid")

    eval_now = now if now is not None else datetime.now(timezone.utc)
    if mode == "operation":
        effective_pid: int | None = os.getpid() if pid is None else pid
        track_pid = effective_pid is not None
    else:
        effective_pid = pid
        track_pid = pid is not None
    if effective_pid is not None and effective_pid <= 0:
        raise WriterLockError("--pid must be a positive integer.", exit_code=1, state="invalid")

    token = secrets.token_hex(16)
    record: dict[str, Any] = {
        "schema": LOCK_SCHEMA,
        "token": token,
        "owner": clean_owner,
        "mode": mode,
        "pid": effective_pid,
        "track_pid": track_pid,
        "host": current_hostname(),
        "purpose": clean_purpose,
        "acquired_at": eval_now.isoformat(),
        "heartbeat_at": eval_now.isoformat(),
        "ttl_seconds": ttl,
        "expires_at": (eval_now + timedelta(seconds=ttl)).isoformat(),
    }
    path = _lock_path(root)

    try:
        _create_exclusive_json(path, record)
        return LockLease(root=root, token=token, record=record, inherited=False)
    except FileExistsError:
        pass

    status = inspect_lock(root, now=eval_now)
    if status.state == "stale" and reclaim_stale:
        with _op_guard(root, eval_now):
            rechecked = inspect_lock(root, now=eval_now)
            if rechecked.state == "unlocked":
                _create_exclusive_json(path, record)
                return LockLease(root=root, token=token, record=record, inherited=False)
            if rechecked.state == "stale":
                try:
                    path.unlink()
                except FileNotFoundError:
                    pass
                _create_exclusive_json(path, record)
                return LockLease(root=root, token=token, record=record, inherited=False)
            raise WriterLockError(_format_conflict_message(rechecked), exit_code=2, state=rechecked.state)

    if status.state == "unlocked":
        # Lock disappeared between FileExistsError and inspect_lock; try once more.
        try:
            _create_exclusive_json(path, record)
            return LockLease(root=root, token=token, record=record, inherited=False)
        except FileExistsError:
            status = inspect_lock(root, now=eval_now)

    raise WriterLockError(_format_conflict_message(status), exit_code=2, state=status.state)


def renew_lock(
    root: Path,
    *,
    token: str | None = None,
    ttl_seconds: int | None = None,
    purpose: str | None = None,
    now: datetime | None = None,
) -> LockLease:
    """Extend the expiry of an active lock held by ``token``."""
    root = _ensure_root(root)
    caller_token = token if token is not None else os.environ.get(ENV_TOKEN)
    if not caller_token:
        raise WriterLockError(f"Missing writer lock token (pass --token or set {ENV_TOKEN}).", exit_code=1, state="invalid")
    if ttl_seconds is not None and ttl_seconds <= 0:
        raise WriterLockError("--ttl must be a positive integer number of seconds.", exit_code=1, state="invalid")

    eval_now = now if now is not None else datetime.now(timezone.utc)
    path = _lock_path(root)

    with _op_guard(root, eval_now):
        status = inspect_lock(root, now=eval_now, token=caller_token)
        if status.state == "unlocked":
            raise WriterLockError("Cannot renew: no writer lock is currently held.", exit_code=2, state="unlocked")
        if status.record is None or not status.held_by_caller:
            raise WriterLockError("Cannot renew: writer lock is held by another writer (token mismatch).", exit_code=2, state="conflict")
        if status.state == "stale":
            raise WriterLockError(
                f"Cannot renew: your writer lock is already stale ({status.stale_reason}). "
                "Inspect state with `python3 scripts/check_studystate.py` and acquire a fresh lock.",
                exit_code=2,
                state="stale",
            )

        updated = dict(status.record)
        ttl = ttl_seconds if ttl_seconds is not None else int(updated.get("ttl_seconds") or DEFAULT_SESSION_TTL)
        updated["ttl_seconds"] = ttl
        updated["heartbeat_at"] = eval_now.isoformat()
        updated["expires_at"] = (eval_now + timedelta(seconds=ttl)).isoformat()
        if purpose is not None:
            updated["purpose"] = _sanitize_text(purpose, "purpose", allow_empty=True)
        _atomic_write_json(path, updated)
        return LockLease(root=root, token=caller_token, record=updated, inherited=False)


def release_lock(
    root: Path,
    *,
    token: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any] | None:
    """Release ``.studystate/writer.lock`` if held by ``token``. Returns released record or None if already unlocked."""
    root = _ensure_root(root)
    caller_token = token if token is not None else os.environ.get(ENV_TOKEN)
    eval_now = now if now is not None else datetime.now(timezone.utc)
    path = _lock_path(root)

    with _op_guard(root, eval_now):
        status = inspect_lock(root, now=eval_now, token=caller_token)
        if status.state == "unlocked":
            return None
        if not caller_token:
            raise WriterLockError(
                f"Refusing to release lock without token (pass --token or set {ENV_TOKEN}).",
                exit_code=2,
                state="conflict",
            )
        if status.record is None or not status.held_by_caller:
            raise WriterLockError(
                "Refusing to release: writer lock is held by another writer (token mismatch).",
                exit_code=2,
                state="conflict",
            )
        try:
            path.unlink()
        except FileNotFoundError:
            return None
        return status.record


def break_stale_lock(
    root: Path,
    *,
    force: bool = False,
    reason: str = "",
    now: datetime | None = None,
) -> tuple[bool, LockStatus]:
    """Clear a stale lock (or an active lock with explicit ``force=True`` and ``reason``)."""
    root = _ensure_root(root)
    if force and not reason.strip():
        raise WriterLockError("--force requires a non-empty --reason explaining learner confirmation.", exit_code=1, state="invalid")

    eval_now = now if now is not None else datetime.now(timezone.utc)
    path = _lock_path(root)

    with _op_guard(root, eval_now):
        status = inspect_lock(root, now=eval_now)
        if status.state == "unlocked":
            return False, status
        if status.state == "active" and not force:
            rec = status.record or {}
            raise WriterLockError(
                f"Refusing to break an active writer lock held by '{rec.get('owner')}' "
                f"(expires {rec.get('expires_at')}). Wait for release, or if the learner explicitly "
                'confirms no other agent is running, pass `--force --reason "<why>"`.',
                exit_code=2,
                state="active",
            )
        try:
            path.unlink()
        except FileNotFoundError:
            return False, LockStatus(state="unlocked", lock_path=path)
        return True, status


def _configured_wait_seconds(wait_seconds: float | None) -> float:
    if wait_seconds is not None:
        return max(0.0, float(wait_seconds))
    raw = os.environ.get(ENV_WAIT_SECONDS, "").strip()
    if not raw:
        return 0.0
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 0.0


@contextlib.contextmanager
def writer_lock(
    root: Path,
    *,
    owner: str,
    purpose: str = "",
    ttl_seconds: int = DEFAULT_OPERATION_TTL,
    token: str | None = None,
    now: datetime | None = None,
    wait_seconds: float | None = None,
) -> Iterator[LockLease]:
    """Context manager for StudyState scripts that mutate instance files.

    - If no lock exists, acquires a short-lived PID-tracked ``operation`` lock,
      exports its token into ``STUDYSTATE_WRITER_TOKEN`` for nested in-process
      and subprocess calls, and releases it on exit.
    - If a lock exists and matches ``token`` (or ``STUDYSTATE_WRITER_TOKEN``),
      verifies the lease is still active and re-enters without releasing the
      outer lock on exit.
    - Otherwise raises :class:`WriterLockError` (fail closed).
    """
    resolved_root = _ensure_root(root)
    caller_token = token if token is not None else os.environ.get(ENV_TOKEN)
    wait_budget = _configured_wait_seconds(wait_seconds)
    deadline = time.monotonic() + wait_budget

    lease: LockLease | None = None
    while True:
        eval_now = now if now is not None else datetime.now(timezone.utc)
        status = inspect_lock(resolved_root, now=eval_now, token=caller_token)
        if status.state == "active" and status.held_by_caller and status.record is not None and caller_token:
            lease = LockLease(root=resolved_root, token=caller_token, record=status.record, inherited=True)
            break
        if status.state == "stale" and status.held_by_caller:
            raise WriterLockError(
                f"Write refused: your writer lock has become stale ({status.stale_reason}). "
                "Inspect git status and run `python3 scripts/check_studystate.py`, then clear and re-acquire.",
                exit_code=2,
                state="stale",
            )
        if status.state == "unlocked":
            try:
                lease = acquire_lock(
                    resolved_root,
                    owner=owner,
                    mode="operation",
                    purpose=purpose,
                    ttl_seconds=ttl_seconds,
                    now=eval_now,
                )
                break
            except WriterLockError:
                # Lost a concurrent acquire race; fall through to wait/fail check.
                status = inspect_lock(resolved_root, now=eval_now, token=caller_token)

        # Contention: only wait briefly if the holder is a transient operation lock and wait_budget > 0.
        holder_mode = (status.record or {}).get("mode")
        if status.state == "active" and holder_mode == "operation" and time.monotonic() < deadline:
            time.sleep(0.05)
            continue
        raise WriterLockError(_format_conflict_message(status), exit_code=2, state=status.state)

    prev_env_token = os.environ.get(ENV_TOKEN)
    if not lease.inherited:
        os.environ[ENV_TOKEN] = lease.token
    try:
        yield lease
    finally:
        if not lease.inherited:
            if prev_env_token is None:
                os.environ.pop(ENV_TOKEN, None)
            else:
                os.environ[ENV_TOKEN] = prev_env_token
            try:
                release_lock(resolved_root, token=lease.token)
            except WriterLockError:
                # Best effort on exit: never mask an underlying exception if the lock was externally broken.
                pass


# --- CLI -------------------------------------------------------------------


def _print_json(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, indent=2, sort_keys=True))


def _cmd_acquire(args: argparse.Namespace) -> int:
    owner = args.owner or os.environ.get(ENV_OWNER) or ""
    if not owner:
        print(f"Error: provide --owner <agent-id> (or set {ENV_OWNER}).", file=sys.stderr)
        return 1
    now = parse_now(args.now) if args.now else None
    lease = acquire_lock(
        Path(args.root),
        owner=owner,
        mode=args.mode,
        purpose=args.purpose,
        ttl_seconds=args.ttl,
        pid=args.pid,
        reclaim_stale=args.reclaim_stale,
        now=now,
    )
    if args.json:
        _print_json({"acquired": True, "lock_path": LOCK_REL_PATH.as_posix(), "lock": lease.record})
    else:
        print("Writer lock acquired.")
        print(f"  lock_path:  {LOCK_REL_PATH.as_posix()}")
        print(f"  owner:      {lease.record['owner']}")
        print(f"  mode:       {lease.record['mode']}")
        print(f"  expires_at: {lease.record['expires_at']}")
        print(f"  token:      {lease.token}")
        print(f"  env:        {ENV_TOKEN}={lease.token}")
    return 0


def _cmd_status(args: argparse.Namespace) -> int:
    now = parse_now(args.now) if args.now else None
    status = inspect_lock(Path(args.root), now=now, token=args.token)
    if args.json:
        _print_json(status.to_public_dict())
    else:
        print(f"Writer lock status: {status.state}")
        print(f"  lock_path: {LOCK_REL_PATH.as_posix()}")
        if status.record is not None:
            rec = status.record
            print(f"  owner:      {rec.get('owner')}")
            print(f"  mode:       {rec.get('mode')}")
            print(f"  host:       {rec.get('host')}")
            if rec.get("pid") is not None:
                pid_note = ""
                if status.pid_alive is True:
                    pid_note = " (alive)"
                elif status.pid_alive is False:
                    pid_note = " (dead)"
                print(f"  pid:        {rec.get('pid')}{pid_note}")
            if rec.get("purpose"):
                print(f"  purpose:    {rec.get('purpose')}")
            print(f"  acquired:   {rec.get('acquired_at')}")
            print(f"  heartbeat:  {rec.get('heartbeat_at')}")
            print(f"  expires_at: {rec.get('expires_at')}")
            if status.remaining_seconds is not None:
                print(f"  remaining:  {status.remaining_seconds}s")
            token_prefix = (str(rec.get("token") or "")[:8] + "...") if rec.get("token") else ""
            print(f"  token:      {token_prefix}")
            print(f"  yours:      {'yes' if status.held_by_caller else 'no'}")
        if status.stale_reason:
            print(f"  stale_why:  {status.stale_reason}")

    if args.require_free and status.state != "unlocked":
        return 2
    if args.require_held and not (status.state == "active" and status.held_by_caller):
        return 2
    return 0


def _cmd_renew(args: argparse.Namespace) -> int:
    now = parse_now(args.now) if args.now else None
    lease = renew_lock(
        Path(args.root),
        token=args.token,
        ttl_seconds=args.ttl,
        purpose=args.purpose,
        now=now,
    )
    if args.json:
        public = dict(lease.record)
        public["token_prefix"] = public.pop("token")[:8] + "..."
        _print_json({"renewed": True, "lock_path": LOCK_REL_PATH.as_posix(), "lock": public})
    else:
        print("Writer lock renewed.")
        print(f"  owner:      {lease.record['owner']}")
        print(f"  heartbeat:  {lease.record['heartbeat_at']}")
        print(f"  expires_at: {lease.record['expires_at']}")
    return 0


def _cmd_release(args: argparse.Namespace) -> int:
    now = parse_now(args.now) if args.now else None
    released = release_lock(Path(args.root), token=args.token, now=now)
    if args.json:
        _print_json({"released": released is not None, "already_unlocked": released is None})
    elif released is None:
        print("No writer lock is held (already unlocked).")
    else:
        print(f"Writer lock released (owner: {released.get('owner')}).")
    return 0


def _cmd_break_stale(args: argparse.Namespace) -> int:
    now = parse_now(args.now) if args.now else None
    removed, previous = break_stale_lock(
        Path(args.root),
        force=args.force,
        reason=args.reason,
        now=now,
    )
    if args.json:
        _print_json({
            "cleared": removed,
            "forced": bool(args.force and removed),
            "reason": args.reason if args.force else "",
            "previous": previous.to_public_dict(),
        })
    elif not removed:
        print("No writer lock is present.")
    else:
        owner = (previous.record or {}).get("owner", "<unknown>")
        if args.force and previous.state == "active":
            print(f"Force-cleared active writer lock held by '{owner}' (reason: {args.reason}).")
        else:
            print(f"Cleared stale writer lock (owner: {owner}, reason: {previous.stale_reason}).")
        print("Next: inspect `git status --short` and run `python3 scripts/check_studystate.py` before writing.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage the StudyState single-writer lock (.studystate/writer.lock)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--root", default=str(ROOT), help="Repository root (default: this repo)")
        p.add_argument("--now", default=None, help="ISO 8601 timestamp override (for deterministic checks/tests)")
        p.add_argument("--json", action="store_true", help="Print machine-readable JSON output")

    p_acq = sub.add_parser("acquire", help="Acquire the writer lock")
    add_common(p_acq)
    p_acq.add_argument("--owner", default="", help=f"Writer identifier (default: ${ENV_OWNER})")
    p_acq.add_argument("--mode", choices=VALID_MODES, default="session", help="Lock mode (default: session)")
    p_acq.add_argument("--ttl", type=int, default=None, help="Lease TTL in seconds (default: 1800 session, 120 operation)")
    p_acq.add_argument("--purpose", default="", help="Short description of what this writer is doing")
    p_acq.add_argument("--pid", type=int, default=None, help="Optional persistent PID to track for liveness")
    p_acq.add_argument("--reclaim-stale", action="store_true", help="Atomically clear and replace an already-stale lock")
    p_acq.set_defaults(func=_cmd_acquire)

    p_stat = sub.add_parser("status", help="Inspect writer lock status without changing it")
    add_common(p_stat)
    p_stat.add_argument("--token", default=None, help=f"Token to verify ownership (default: ${ENV_TOKEN})")
    group = p_stat.add_mutually_exclusive_group()
    group.add_argument("--require-free", action="store_true", help="Exit 2 unless the repository is unlocked")
    group.add_argument("--require-held", action="store_true", help="Exit 2 unless the lock is active and held by your token")
    p_stat.set_defaults(func=_cmd_status)

    p_ren = sub.add_parser("renew", help="Extend the TTL of your active writer lock")
    add_common(p_ren)
    p_ren.add_argument("--token", default=None, help=f"Active writer token (default: ${ENV_TOKEN})")
    p_ren.add_argument("--ttl", type=int, default=None, help="New TTL in seconds from now (default: keep current TTL)")
    p_ren.add_argument("--purpose", default=None, help="Optionally update the recorded purpose")
    p_ren.set_defaults(func=_cmd_renew)

    p_rel = sub.add_parser("release", help="Release your writer lock")
    add_common(p_rel)
    p_rel.add_argument("--token", default=None, help=f"Active writer token (default: ${ENV_TOKEN})")
    p_rel.set_defaults(func=_cmd_release)

    p_brk = sub.add_parser("break-stale", help="Clear a stale lock (or an active lock with --force --reason)")
    add_common(p_brk)
    p_brk.add_argument("--force", action="store_true", help="Clear even an active lock (requires learner confirmation and --reason)")
    p_brk.add_argument("--reason", default="", help="Required reason when --force is used")
    p_brk.set_defaults(func=_cmd_break_stale)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except ValueError as exc:
        print(f"Error: invalid argument: {exc}", file=sys.stderr)
        return 1
    except WriterLockError as exc:
        if getattr(args, "json", False):
            _print_json({"error": str(exc), "state": exc.state, "exit_code": exc.exit_code})
        else:
            print(f"Error: {exc}", file=sys.stderr)
        return exc.exit_code


if __name__ == "__main__":
    sys.exit(main())
