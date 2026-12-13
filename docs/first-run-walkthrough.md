# First run, as a new learner

A real run from a fresh clone, on Python 3.14 with PyYAML 6.0 and git. Every command below was run and
produced the output described. Your agent runs the commands in steps 3 and 4; you only answer questions.

1. **Clone and cast** (about a minute, nothing installs):

   ```bash
   git clone https://github.com/lennertvhoy/StudyState_Template.git && cd StudyState_Template
   python3 scripts/create_instance.py --target ../Study_Me
   ```

   You get `../Study_Me` in `bootstrap` mode with a fresh Git history (no commits yet). The only
   warning is "learner profile and first target are not initialized yet". That is expected.

2. **Open `../Study_Me` in your coding agent** and paste `PROMPTS/coding_agent_start_prompt.md`.

3. **Initialize** (the agent asks five questions, then runs one command in the instance):

   ```bash
   python3 scripts/init_learner.py --name "<learner>" --target-id <id> --title "<target title>" \
       --type certification --skill-id <first-skill-id> --study-skill it_certification
   ```

   It writes `targets/<id>/TARGET.yaml`, the learner name and `active_target_id`, one pending skill, the
   first line of `NEXT_ACTIONS.md`, and sets `mode: learner_instance`. It validates with `check_studystate.py`
   and undoes everything if that fails. `--dry-run` previews; a second run is refused. The `study_skill`
   removes the "generic tutoring will be used" warning. Adding `sources/SOURCE_INDEX.md` entries stays an
   agent edit (step 6 records the check).

4. **First loop.** `python3 scripts/compact_state.py`, `build_context_pack.py --task start_session`,
   `select_next_study_action.py` ("new material is allowed"), `plan_learning_activity.py` (a retrieval
   question). One question, your answer, a graded entry appended to `state/EVIDENCE_LOG.md`, then
   `validate_touched_state.py --skill-id <id> --evidence-id <id>` ("Targeted validation passed").
   In an interactive session, the agent acquires a single-writer lease with `scripts/writer_lock.py`,
   passes `STUDYSTATE_WRITER_TOKEN` to mutating scripts, and releases the lease on close
   (`scripts/writer_lock.py release`); standalone script runs take an automatic operation lock
   (`protocols/SINGLE_WRITER_POLICY.md`).

5. **A weak answer becomes a review:** `schedule_review.py --skill-id <id> --evidence-id <id> --target-id <t>
   --grade partial --confidence low` (due in 1 day, with FSRS-5 `stability` and `difficulty` recorded).
   Later, `--review-id <rev id> --grade correct --confidence high` expands stability and the next interval.

6. **Source check** for a moderate or volatile topic: `record_source_check.py <source-id> --target-id <t>
   --outcome fresh --summary "..."`. Add `--dry-run` to preview.

7. **Close:** `compact_state.py`, `check_studystate.py` (healthy), one next action in `NEXT_ACTIONS.md`.

## Expected, not faults

- `projectstate_gate.py` stays red ("OUTCOME NOT VALIDATED") and `projectstate_verify.py --run` refuses
  ("the primary journey command is empty") until you and the agent fill `PROJECT.md` and the journey in
  `STATE.yaml`. That is the coordination core waiting for your outcome; study works without it.
- `compact_state.py` must run after you append evidence, or the validator warns the index is older.
