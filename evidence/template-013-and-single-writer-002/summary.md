# Evidence: template-013-and-single-writer-002

## Scope

Post-0.12.0 template evolution on top of `template-hardening-001` (`88ada3d..71e9b85`):

- **ProjectState 6.5.0 core** (`scripts/projectstate_gate.py`, `scripts/projectstate_verify.py`,
  managed block in `AGENTS.md`).
- **One-command learner initialization and onboarding** (`scripts/init_learner.py`,
  `scripts/test_init_learner.py`, `docs/first-run-walkthrough.md`, updated start prompt, and
  state compaction during `scripts/create_instance.py`).
- **FSRS-5 spaced-repetition scheduler** (`scripts/review_state.py`, `scripts/schedule_review.py`,
  `scripts/select_next_study_action.py`, `scripts/check_studydd.py`, `scripts/test_review_lifecycle.py`):
  19-parameter `fsrs-rs` v2.0.0 model behind `reviews/REVIEW_STATE.yaml` with `stability`/`difficulty`
  persistence, `--desired-retention`, same-day and elapsed-time spacing, legacy null-state migration,
  and retrievability-first due review ordering.
- **Automated legacy `AGENTS.md` conversion and ownership upgrades** (`scripts/convert_legacy_agents.py`,
  `core/legacy_agents_fingerprints.json`, `scripts/test_convert_legacy_agents.py`, `formerly_managed`
  lock release in `core/ownership.json`, `scripts/template_ownership.py`, and `scripts/update_instance.py`).
- **Template release `0.13.0` and version-agnostic release tests** (`state/STUDYDD_TEMPLATE_VERSION.yaml`,
  `CHANGELOG.md`, `scripts/testkit.py`, `scripts/test_update_instance.py`,
  `scripts/test_instance_journey.py`, `scripts/test_template_release.py`).
- **Cross-platform single-writer lock** (`scripts/writer_lock.py`, `protocols/SINGLE_WRITER_POLICY.md`,
  `scripts/test_writer_lock.py`, `scripts/test_writer_lock_integration.py`): atomic session leases,
  PID-tracked operation locks, `STUDYSTATE_WRITER_TOKEN` re-entrant propagation across mutating scripts
  and `scripts/update_instance.py --apply`, and read-only lock status surfacing.

## Primary journey

- Environment: Linux x86_64 workstation, system Python 3.14.8 with PyYAML 6.0.3 and git 2.56.0; clean template checkout (v0.13.0 plus single-writer lock) cast into a throwaway directory.
- Command: `python3 scripts/test_instance_journey.py`
- Result: passed
- Exit code: 0
- Verified: 2026-12-04T14:32:37Z by scripts/projectstate_verify.py in 2.1s

The journey runs 26 checks: casts an instance from this checkout (validator green, its own ProjectState
gate honestly red with exit 1 and no size warning, no template maintenance files copied, lock recorded);
runs a weak answer through an FSRS-5 review that becomes due, expands to a 6-day interval with
`stability`/`difficulty` recorded on correct recall, and resets to same-day on lapse while keeping the
validator and targeted validator green; verifies volatile-target source-check routing and recording;
and releases a synthetic next version (`0.13.0` -> `0.13.1`) in a template copy, verifying dry-run
non-mutation, mechanical update of managed files and contract block, preservation of learner state,
local rules, and ProjectState files, and idempotence on re-check.

## Secondary checks

- `python3 scripts/run_tests.py`: 29 of 29 test scripts passed on the real clock (Linux x86_64,
  Python 3.14.8).
- `python3 scripts/run_tests.py --clock-offset-days 400`: 29 of 29 test scripts passed with the clock
  shifted 400 days ahead.
- `python3 scripts/check_studydd.py`: passed (`StudyState state looks healthy.`).
- `python3 scripts/template_release.py check`: passed (`Template release check passed.`).
- `python3 scripts/test_cross_platform_paths.py`: passed (all 9 checks; zero machine paths in tree).
- `ruff check scripts --select F,E9`: passed (`All checks passed!`).
- `python3 scripts/projectstate_gate.py`: exits 0 after `scripts/projectstate_verify.py --run` records
  the passed journey.

## Artifacts

- `STATE.yaml` and `evidence/template-013-and-single-writer-002/summary.md`: current ProjectState slice
  record and evidence summary.
- Template changes across commits `88ada3d..71e9b85`: `scripts/review_state.py`, `scripts/init_learner.py`,
  `scripts/convert_legacy_agents.py`, `scripts/writer_lock.py`, `scripts/projectstate_gate.py`,
  `scripts/projectstate_verify.py`, `core/ownership.json`, `core/legacy_agents_fingerprints.json`,
  `core/AGENTS.studystate.md`, `protocols/SINGLE_WRITER_POLICY.md`, `docs/first-run-walkthrough.md`,
  `CHANGELOG.md`, and their unit/integration tests.
- last-journey-run.txt: output of the most recent verified journey run.

## Limitations

- Verified locally on Linux x86_64 (Python 3.14.8); the Windows, macOS, and Python 3.10 GitHub Actions
  matrix was not executed locally.
- The single-writer lock commits (`a97442a..71e9b85`) sit on top of `template_version: "0.13.0"` and are
  not yet released; existing instances will not pick them up via `update_instance.py` until the next
  version bump and changelog entry.
- Open pull requests (#5 fast-drill mode, #6 transactional hardening) and the unmerged lifecycle-manifest
  branches remain awaiting an owner decision (`core/BACKLOG.md`).
- Human acceptance is pending (`validation.human_acceptance: pending`).

## Owner decision

- Decision: accepted
- Date: 2026-12-04
- Owner words: "stop asking me ... completely done and then i will look"
- Decided by: delegate (the owner handed the choice to an agent and did not review this slice)
- Recorded by: scripts/projectstate_decide.py
- Note: the owner did not review this slice himself. Under his 2026-11-27 standing delegation to settle
  routine decisions without asking, the delegate chose accept: scripts/projectstate_verify.py --run
  recorded the primary journey as passed on 2026-12-04 (exit 0), all four acceptance criteria hold on
  disk, and re-verification on the merged 0.14.0 checkout passed test_instance_journey.py, run_tests.py
  (real clock and +400 days), check_studystate.py, check_studydd.py, template_release.py check,
  test_cross_platform_paths.py, ruff, and projectstate_gate.py. Not checked locally: Windows, macOS,
  and Python 3.10 GitHub Actions matrix jobs. Undo: revert the commit that recorded this decision (and
  re-run projectstate_decide.py with reject or waive if the owner prefers a different decision).
