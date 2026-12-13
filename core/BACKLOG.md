# Template backlog

The roadmap for the template itself. Template-only: it is never copied into a learner instance, whose
own strategic backlog is `state/STUDY_BACKLOG.md`. The one current slice and its exact next action live
in `STATE.yaml`; this file holds work that is not immediate.

## Needs an owner decision

- **fast-drill mode** (open pull request): a lightweight checkpoint speed layer for question drills. A
  1,100-line script plus a spec, written against the older template. Merge, rework, or close.
- **lifecycle manifest and portable actions** (unmerged branches): instance layout contract, compatibility
  views, typed actions, transactional proposal writers. StatePort's adapter binds to that line, not to what is on
  `main`. Decide whether `main` converges on it, or StatePort adapts to `main`. This slice's ownership and lock
  files (`core/ownership.json`, `state/TEMPLATE_LOCK.json`) were designed to coexist with it.
- **transactional hardening** (open work-in-progress pull request): state-transition boundaries. Same question.
- **source-check completion** (open pull request): ported by hand in 0.12.0 with its tests fixed; the pull request
  is superseded and can be closed.

## Next

No immediate template maintenance items queued; open product choices remain under `## Needs an owner decision`.

## Add-ons

- `addon-telegram-study-bot`: daily review prompts, answer capture, reminders, low-energy study mode.
- `addon-containerized-studystate`: Docker, Podman, or devcontainer setup for portable local execution.

## Done

- 0.15.1 (2026-12-07): mechanical release bundling ADR-0006 `keep (edited)` and three-way
  `REPLACE EDITED` documentation in `docs/UPGRADING.md`, canonical `STUDYSTATE_MODE.yaml` fixtures
  in `scripts/test_learner_adaptation.py` and `scripts/test_question_quality.py`, and single-point
  untracked `SKIP_DIRS` filtering in `scripts/template_ownership.py` (`template_files()`),
  removing the temporary duplicate helpers from `scripts/update_instance.py` and
  `scripts/template_release.py`.
- 0.15.0 rollout (2026-12-07): completed the `0.15.0` migration sequence (template `.studydd/`
  pre-step cleanup plus active learner instance migrations to `canonical` layout and `0.15.0`
  under Decisions 1 and 2 — mechanical upgrade for standard/bootstrap instances and dedicated
  instance-scoped porting plus three-way `REPLACE EDITED` reconciliation for customized instances,
  with `scripts/update_instance.py --check` passing cleanly via ADR-0006 `keep (edited)`).
  `StudyState_Template` `main` and StatePort `main` (`ea668257`) remain local-only until the owner
  decides to push; upgraded `<=0.14.0` template checkouts still need the `.studydd/` cache removal
  pre-step (`CHANGELOG.md` `## Unreleased`) until `0.15.1` ships single-point `SKIP_DIRS` filtering.
- 0.15.0: Machine-identifier migration (Phase 2 alias retirement): retired the 9 remaining legacy
  `studydd` template artifacts (STUDYDD_* mirrors, delegating check/setup shims, legacy principles
  alias, `.studydd/` `.gitignore` entries, legacy composite ownership entry, compat-view schema alias,
  and `.studydd/` write mirror), moved the single-writer lock to `.studystate/writer.lock`,
  updated `create_instance.py`/`init_learner.py`/`update_instance.py` for canonical-only writes
  with fail-closed semantic-upgrade guidance on non-canonical instances, defaulted
  `migrate_identifiers.py` to `--mode canonical`, and kept read-only legacy marker reading so
  pre-0.14.0 instances remain validatable and migratable in one step. Verified against StatePort
  `main` (`ea668257`, 10/10 probes, 4/4 consumer contract).
- 0.14.0: Machine-identifier migration (Phase 1): canonical `studystate` paths, scripts, and schema IDs
  (`state/STUDYSTATE_MODE.yaml`, `state/STUDYSTATE_TEMPLATE_VERSION.yaml`, `.studystate/`,
  `scripts/check_studystate.py`, `scripts/setup_studystate.py`, `docs/studystate-principles.md`,
  `studystate.compatibility-view/v1`) shipped alongside `studydd` compatibility aliases, stdlib-only
  `scripts/studystate_paths.py` dual-read/split-brain resolver, reversible `scripts/migrate_identifiers.py`
  (`legacy` <-> `dual` <-> `canonical`, with `--rollback`), `scripts/test_identifier_migration.py`,
  ADR-0005, and coordinated StatePort dual-read integration contract (`docs/stateport-integration.md`).
- Unreleased (on `main` after 0.13.0): single-writer policy (`scripts/writer_lock.py`,
  `protocols/SINGLE_WRITER_POLICY.md`, `.studydd/writer.lock`) with atomic `O_CREAT | O_EXCL`
  session leases and PID-tracked operation locks, constant-time token verification and
  `STUDYSTATE_WRITER_TOKEN` re-entrant propagation across all mutating scripts and
  `scripts/update_instance.py --apply`, atomic `state_io.save_yaml` writes, stale-lock recovery
  (`break-stale`), lock status surfacing in context packs/preflight/validator, and unit plus
  end-to-end integration tests (`scripts/test_writer_lock.py`, `scripts/test_writer_lock_integration.py`).
- 0.13.0: FSRS-5 spaced-repetition scheduler behind the existing `reviews/REVIEW_STATE.yaml` surface
  (`stability`/`difficulty` populated and validated, `--desired-retention`, same-day short-term and
  elapsed-time spacing curves, legacy null-state migration, `fsrs-rs` v2.0.0 reference-vector parity
  tests, and retrievability-first review selection in `select_next_study_action.py`); one-command
  instance initialization (`scripts/init_learner.py`); automated pre-0.12.0 `AGENTS.md` conversion
  (`scripts/convert_legacy_agents.py`); `formerly_managed` lock release for reclassified files
  (`scripts/projectstate_verify.py`); chronological review sorting and multi-line next-action
  preservation in `scripts/compact_state.py`; ProjectState 6.5.0 core; version-agnostic release tests.
- 0.12.0: ProjectState v6 core; short contract; ownership, lock, and mechanical updates; review and
  source-check loops closed; template/instance boundary enforced; tests discovered and clock-independent;
  Windows, macOS, Ubuntu, and Python 3.10 CI green (`88ada3d`, run `37668563214`, after `97988e9` fixed
  Windows backslash paths).
