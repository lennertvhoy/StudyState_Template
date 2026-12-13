# SINGLE_WRITER_POLICY — One Writer Per Instance

> **Agent rule.** Only one coding agent or script may write to a StudyState instance at a time. Reading is always allowed; writing requires holding the writer lock.

## Principle

StudyState stores canonical learning state in plain YAML and Markdown files (`state/SKILL_MAP.yaml`, `state/STUDY_STATE.yaml`, `state/EVIDENCE_LOG.md`, `reviews/REVIEW_STATE.yaml`, `sources/SOURCE_STATE.yaml`, `state/ACTIVITY_STATE.yaml`, `NEXT_ACTIONS.md`). Two agents writing to the same checkout concurrently will silently overwrite each other or leave cross-file evidence out of sync.

The single-writer lock lives at `.studystate/writer.lock` (gitignored runtime state, created atomically with `O_CREAT | O_EXCL`, and managed by `scripts/writer_lock.py`, standard library only, cross-platform).

## Two lock modes

1. **Session lease (`mode: session`, default 30 minutes):**
   - Acquired at session start (`protocols/START_SESSION.md`) and held across the turns of an interactive tutoring session.
   - `acquire` returns a one-time secret `token`. Pass it as `STUDYSTATE_WRITER_TOKEN=<token>` when invoking mutating StudyState scripts, and renew on long sessions (`renew`).
   - `status` never prints the full token (only an 8-character prefix) so another agent inspecting the repository cannot impersonate the active writer.
2. **Operation lock (`mode: operation`, default 2 minutes, PID-tracked):**
   - Acquired and released automatically by mutating StudyState scripts (`scripts/schedule_review.py`, `scripts/record_source_check.py`, `scripts/record_activity_result.py`, `scripts/plan_learning_activity.py`, `scripts/select_next_study_action.py` when review statuses change, `scripts/compact_state.py`, `scripts/init_learner.py`, `scripts/update_instance.py --apply`, and `scripts/migrate_identifiers.py --apply`) whenever no session lease is active.
   - Nested script calls inherit `STUDYSTATE_WRITER_TOKEN` automatically and never release an outer session or parent lock.

## Session workflow

### 1. At session start

Check the lock before mutating anything:

```bash
python3 scripts/writer_lock.py status
```

- **If unlocked:** acquire a session lease before writing state:
  ```bash
  python3 scripts/writer_lock.py acquire --owner <agent-id> --purpose "StudyState session"
  ```
  Save the printed token for the session and export or prefix `STUDYSTATE_WRITER_TOKEN=<token>` on every mutating StudyState command.
- **If held by another active writer:** stop writing. Report the active owner, start time, and expiry to the learner. You may still run read-only inspection (`scripts/check_studystate.py`, `scripts/build_context_pack.py`, `scripts/agent_preflight.py`, `scripts/compact_state.py --check-stale`, or `--dry-run` commands).

### 2. During the session

- Before manual edits to canonical state or audit logs (`protocols/UPDATE_STATE.md`), verify your token still holds the lock:
  ```bash
  STUDYSTATE_WRITER_TOKEN=<token> python3 scripts/writer_lock.py status --require-held
  ```
- For sessions longer than 20 minutes, extend the lease before it expires:
  ```bash
  STUDYSTATE_WRITER_TOKEN=<token> python3 scripts/writer_lock.py renew
  ```

### 3. At session close

After final compaction and `python3 scripts/check_studystate.py` (`protocols/CLOSE_SESSION.md`), release the lock:

```bash
STUDYSTATE_WRITER_TOKEN=<token> python3 scripts/writer_lock.py release
```

## Stale and abandoned lock recovery

A lock is **stale** when any of these holds:

- its TTL expired (`now >= expires_at`);
- its tracked process PID exited on the same host (`dead_pid`; locks from another host rely on TTL so local PID checks never misfire across synced drives);
- the lock file is empty or invalid JSON (`corrupt`).

StudyState scripts fail closed on a stale lock rather than silently overwriting potentially half-written state. Recover in three steps:

1. Inspect the worktree and state health:
   ```bash
   git status --short
   python3 scripts/check_studystate.py
   ```
2. Clear the stale lock:
   ```bash
   python3 scripts/writer_lock.py break-stale
   ```
3. Acquire a fresh session lock (or re-run your command) once the repository is verified healthy.

## Emergency override of an active lock

Never break an **active** lock on your own initiative. Only if the learner explicitly confirms that no other agent or session is running against this checkout:

```bash
python3 scripts/writer_lock.py break-stale --force --reason "<learner confirmation and reason>"
```

Record the override in the session handoff.

## Template updates and read-only checks

- `scripts/update_instance.py` and `scripts/migrate_identifiers.py` (dry run) report an active writer lock on the target instance without modifying files; `--apply` acquires the target instance's writer lock and refuses while another study session holds it.
- `scripts/build_context_pack.py` and `scripts/agent_preflight.py` surface the current writer lock status without counting `.studystate/writer.lock` against the start-up file budget.
- `scripts/check_studystate.py` allows unlocked and active locks, and warns when a stale or corrupt lock is present.
- Never commit `.studystate/writer.lock` (`.studystate/` is gitignored).
