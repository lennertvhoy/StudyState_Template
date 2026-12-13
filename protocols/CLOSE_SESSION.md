# CLOSE_SESSION — End The Session Cleanly

> **Agent action.** Run this protocol at the end of every StudyState session.

This is a **session-boundary** operation. Full compaction and full validation are appropriate here.

## Must Do

1. **Summarize what was covered.**
   - Target ID and skills touched.
   - Questions asked.
   - Verdicts.

2. **List evidence added.**
   - Evidence IDs from `state/EVIDENCE_LOG.md`.

3. **Identify weak areas.**
   - Skills still `weak` or `blocked`.
   - Skills that were repaired or partial.

4. **Propose state updates.**
   - `state/SKILL_MAP.yaml`
   - `state/STUDY_STATE.yaml`
   - `state/STUDY_STATUS.md`
   - `sessions/SESSION_LOG.md`
   - `state/EVIDENCE_LOG.md`
   - `reviews/REVIEW_QUEUE.md`
   - `NEXT_ACTIONS.md`

5. **Compact state (session boundary).**
   - Run `python3 scripts/compact_state.py` after appending evidence and sessions.

6. **Confirm or apply authorized updates.**
   - Wait for learner confirmation unless auto-updates are authorized.

7. **Run validator.**
   - `python3 scripts/check_studystate.py`

8. **Write the next action.**
   - One clear next action in `NEXT_ACTIONS.md`.

9. **Release the writer lock.**
   - If you acquired a session writer lease (`protocols/SINGLE_WRITER_POLICY.md`), release it with `STUDYSTATE_WRITER_TOKEN=<token> python3 scripts/writer_lock.py release`.

10. **Leave a truthful handoff.**
   - repo path
   - branch
   - HEAD commit
   - pushed status
   - validation result
   - worktree status
   - changed files
   - summary of didactic and operational upgrades (template work only)
   - weak areas still open
   - next best action
   - mode used (fast path, session boundary, or deep audit)
   - files read and written

## Do Not

- Hide mistakes.
- Inflate readiness in the summary.
- Leave the worktree dirty with unreported changes.
- Push without explicit instruction.
- Run full compaction during ordinary fast-path turns.
