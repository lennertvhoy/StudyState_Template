# Changelog

Notable changes to the StudyState template. Every release states its **instance
action**, what an existing learner instance has to do:

- `none`: nothing.
- `mechanical`: `python3 scripts/update_instance.py` does it (see `docs/UPGRADING.md`).
- `semantic`: a person merges it once.

Older history is in Git (`git log`) and the pull requests of the repository. The
pre-0.12.0 evidence bundles and design plans were removed from the tree; they are
at the local tag `pre-v6-core` (`git show pre-v6-core:Evidence/`).

## Unreleased

Instance action: **none**.

## 0.15.2 - 2026-12-09

Instance action: **mechanical**. Run `python3 scripts/update_instance.py --target <instance>` (dry
run), review the plan, and re-run with `--apply` (see `docs/UPGRADING.md`). It changes only
template-owned `managed` files, so an instance already on `0.15.1` canonical needs no manual step.

### Changed

- `docs/UPGRADING.md` (`managed`): new "Settle the instance's working tree first" section, before
  the update steps. It makes the pre-upgrade rule explicit: commit the instance's uncommitted
  learner records before updating instead of discarding them with `--allow-dirty`, and expect an
  instance that appended its own rows to `state/STATE_MANIFEST.yaml` to report `REPLACE EDITED` on
  the first release that ships a new manifest, with those rows re-appended from the pre-update
  commit.
- The StudyState version is `0.15.2`.

## 0.15.1 - 2026-12-07

Instance action: **mechanical**. Run `python3 scripts/update_instance.py --target <instance>` (dry
run), review the plan, and re-run with `--apply` (see `docs/UPGRADING.md`). Instances still in
`legacy` or `dual` layout must complete the `0.15.0` canonical migration
(`python3 scripts/migrate_identifiers.py --target <instance> --apply`) first. It changes only
template-owned `managed` files, so an instance already on `0.15.0` canonical needs no manual step.

### Changed

- `scripts/update_instance.py` (`template_only`, [ADR-0006](docs/adr/0006-keep-unchanged-upstream-edited-managed-files.md),
  amending [ADR-0002](docs/adr/0002-declare-ownership-and-update-instances-mechanically.md)) and
  `docs/UPGRADING.md` (`managed`): locally edited `managed` files that the template has not changed
  since install (`new == locked`) are kept in place as `keep (edited)` (`template unchanged since
  install; local edit kept`) instead of tripping `REPLACE EDITED` or being overwritten by
  `--replace-edited`. `state/TEMPLATE_LOCK.json` retains the template's digest so a later upstream
  edit to that file still refuses with `REPLACE EDITED`, and `--check` exits `0` once the release
  is applied. `--replace-edited` leaves files kept in place untouched. Updated `docs/UPGRADING.md`
  intro, ownership table, "Read the report" rows (`REPLACE EDITED`, both `keep (edited)` cases,
  the retained digest), and `--replace-edited` wording to match.
- `scripts/template_ownership.py` (`managed`): moved untracked `SKIP_DIRS` / `SKIP_NAMES` /
  `SKIP_SUFFIXES` filtering into single-point `template_files()`, through the new public
  `is_skipped_path()`, so Git-backed ownership checks ignore stale untracked caches (such as a
  leftover pre-0.15.0 `.studydd/` directory) consistently with `_walk()` across
  `scripts/test_ownership.py`, `scripts/create_instance.py`, `scripts/update_instance.py`, and
  `scripts/template_release.py` while still failing closed on any explicitly tracked path
  (including a tracked file inside a cache directory) or other unclassified untracked file;
  removed the temporary duplicate helpers from `scripts/update_instance.py` and
  `scripts/template_release.py`.
- `scripts/test_learner_adaptation.py` and `scripts/test_question_quality.py` (`managed`): switched
  temporary test fixtures from legacy `state/STUDYDD_MODE.yaml` to canonical
  `state/STUDYSTATE_MODE.yaml`.
- The StudyState version is `0.15.1`.

## 0.15.0 - 2026-12-07

Instance action: **semantic**. Release `0.15.0` retires the legacy `studydd` compatibility
aliases shipped in `0.14.0` (Phase 2) after StatePort landed dual-read support on `main`
(`ea668257`). Existing learner instances in `legacy` or `dual` layout must migrate to the
canonical layout once before running mechanical updates:

1. `python3 scripts/migrate_identifiers.py --target <instance> --apply` (dry run first without
   `--apply`), review `git diff`, validate with `python3 scripts/check_studystate.py`, and commit.
2. `python3 scripts/update_instance.py --target <instance> --apply` to update managed files,
   remove retired shims, and advance `state/STUDYSTATE_TEMPLATE_VERSION.yaml` to `0.15.0`.

Read-only `legacy` marker detection remains in `scripts/studystate_paths.py`,
`scripts/check_studystate.py`, and `scripts/migrate_identifiers.py` so pre-0.14.0 instances stay
readable, validatable, and migratable in one step without checking out `0.14.x`.

### Removed

- Retired the 9 Phase 1 legacy artifacts from the template:
  - `state/STUDYDD_MODE.yaml` and `state/STUDYDD_TEMPLATE_VERSION.yaml` mirrors;
  - `scripts/check_studydd.py`, `scripts/setup_studydd.py` delegating shims, and
    `scripts/test_check_studydd_examples.py` (replaced by `scripts/test_check_studystate_examples.py`);
  - `docs/studydd-principles.md`;
  - `.studydd/` and `.studydd/state_cache.json` entries in `.gitignore`;
  - `state/STUDYDD_TEMPLATE_VERSION.yaml` composite entry in `core/ownership.json`;
  - legacy `studydd.compatibility-view/v1` schema alias, `studydd-*@example.invalid`
    placeholders, and `.studydd/` write-mirror branch in `scripts/studystate_paths.py`.
- Removed `legacy_alias` / `canonical_path` and `.studydd/*` entries from
  `state/STATE_MANIFEST.yaml` (bumped to manifest v1.4) and removed lockstep dual writes from
  `create_instance.py`, `init_learner.py`, and `update_instance.py`.

### Changed

- Moved the single-writer lock (`scripts/writer_lock.py`, `protocols/SINGLE_WRITER_POLICY.md`,
  `state/STATE_MANIFEST.yaml`, `scripts/check_studystate.py`) from `.studydd/writer.lock` to
  `.studystate/writer.lock`.
- `scripts/create_instance.py` now casts instances directly in `canonical` layout
  (`state/STUDYSTATE_MODE.yaml`, `state/STUDYSTATE_TEMPLATE_VERSION.yaml`, `.studystate/`).
- `scripts/migrate_identifiers.py` now defaults to `--mode canonical` (one-step `legacy`/`dual`
  -> `canonical`); `scripts/init_learner.py` and `scripts/update_instance.py` fail closed on
  non-canonical layouts with the exact migration command.
- Updated `scripts/check_phase2_readiness.py` (with `scripts/test_phase2_readiness.py`),
  `core/PHASE2_RETIREMENT.md`, `core/AGENTS.studystate.md`, `AGENTS.md`, CI workflow, docs,
  prompts, protocols, and the test suite for canonical `0.15.0`.
- The StudyState version is `0.15.0`.

## 0.14.0 - 2026-12-04

Instance action: **mechanical** (plus optional `scripts/migrate_identifiers.py` for seeded
marker files). Run `python3 scripts/update_instance.py --target <instance>` (dry run) and
`--apply`; pre-0.14.0 instances keep working on their legacy `state/STUDYDD_*.yaml` markers
with zero untracked cache files, and can adopt canonical `state/STUDYSTATE_*.yaml` markers
and `.studystate/` (or roll back) at any time with
`python3 scripts/migrate_identifiers.py --target <instance> --apply` (see
`docs/naming-and-compatibility.md` and `docs/UPGRADING.md`).

### Added

- **Machine-identifier migration (Phase 1 — canonical identifiers + compatibility aliases)**
  (`scripts/studystate_paths.py`, `scripts/check_studystate.py`, `scripts/setup_studystate.py`,
  `scripts/migrate_identifiers.py`, `state/STUDYSTATE_MODE.yaml`,
  `state/STUDYSTATE_TEMPLATE_VERSION.yaml`, `docs/studystate-principles.md`,
  `docs/adr/0005-machine-identifier-migration-and-compatibility-aliases.md`,
  `scripts/test_identifier_migration.py`):
  - Introduces stdlib-only `scripts/studystate_paths.py` supporting `legacy`, `dual`, and
    `canonical` layouts, dual-read resolution, split-brain drift detection, and schema ID
    alias matching (`studystate.compatibility-view/v1` and `studydd.compatibility-view/v1`).
  - Ships canonical `scripts/check_studystate.py`, `scripts/setup_studystate.py`, and
    `docs/studystate-principles.md` while keeping `scripts/check_studydd.py`,
    `scripts/setup_studydd.py`, and `docs/studydd-principles.md` as zero-duplication
    compatibility aliases.
  - Ships `state/STUDYSTATE_MODE.yaml` and `state/STUDYSTATE_TEMPLATE_VERSION.yaml` alongside
    synced `state/STUDYDD_*.yaml` mirrors (`dual` layout) so newly cast instances work with
    both canonical tooling and existing StatePort adapters.
  - Adds `scripts/migrate_identifiers.py` (dry run by default, `--apply`,
    `--mode dual|canonical`, `--rollback`, `--check`, `--json`, atomic writes, dirty-tree and
    split-brain guards) to upgrade or roll back instances without touching learner state.
  - Adds `.studystate/` and `.studystate/state_cache.json` to `.gitignore` alongside
    `.studydd/`; `build_context_pack.py` and `compact_state.py` write `.studystate/` (and
    mirror `.studydd/` when gitignored) without dirtying unmigrated legacy instances.
- **Cross-platform single-writer policy and lock** (`scripts/writer_lock.py`,
  `protocols/SINGLE_WRITER_POLICY.md`, `.studydd/writer.lock`, `scripts/test_writer_lock.py`,
  `scripts/test_writer_lock_integration.py`): prevents concurrent agent sessions from corrupting
  learner state with atomic `O_CREAT | O_EXCL` session leases and PID-tracked operation locks,
  constant-time token verification (`hmac.compare_digest`), `STUDYSTATE_WRITER_TOKEN` re-entrant
  propagation across mutating scripts and `scripts/update_instance.py --apply`, and explicit
  recovery commands (`acquire`, `renew`, `release`, `status`, `break-stale`).

### Changed

- Updated lifecycle and runtime scripts (`template_ownership.py`, `template_release.py`,
  `create_instance.py`, `update_instance.py`, `init_learner.py`, `convert_legacy_agents.py`,
  `build_context_pack.py`, `compact_state.py`, `check_environment.py`, `agent_preflight.py`,
  `plan_learning_activity.py`, `record_source_check.py`, `plan_state_update.py`,
  `agent_privacy_check.py`, `run_demo_replay.py`) to resolve canonical and legacy identifiers
  through `scripts/studystate_paths.py` and keep present marker pairs in lockstep.
- Updated `state/STATE_MANIFEST.yaml` (v1.3) and `core/ownership.json` to classify canonical
  and legacy marker pairs (`composite` for both version files; `legacy_alias` /
  `canonical_path` metadata in the manifest).
- Updated `core/AGENTS.studystate.md`, `AGENTS.md`, CI workflows, `docs/naming-and-compatibility.md`,
  `docs/stateport-integration.md` (with the coordinated StatePort dual-read checklist),
  `docs/architecture.md`, `docs/UPGRADING.md`, `docs/setup.md`, `docs/agent-native-quickstart.md`,
  `docs/demo-walkthrough.md`, `docs/first-run-walkthrough.md`, `docs/how-to-use-with-*.md`,
  `PROMPTS/*`, `protocols/*`, `study_skills/*`, `NEXT_ACTIONS.md`, `CONTRIBUTING.md`,
  `SECURITY.md`, `.github/pull_request_template.md`, `core/MAINTAINING.md`, and `README.md` to
  use canonical `studystate` identifiers and keep dual mode markers in lockstep during
  instantiation.
- Enforced the single-writer lock across all mutating scripts (`scripts/compact_state.py`,
  `scripts/init_learner.py`, `scripts/plan_learning_activity.py`,
  `scripts/record_activity_result.py`, `scripts/record_source_check.py`,
  `scripts/schedule_review.py`, `scripts/select_next_study_action.py`,
  `scripts/update_instance.py --apply`) and switched `scripts/state_io.py` (`save_yaml`) to atomic
  temp-file plus `os.replace` writes.
- Surfaced active and stale lock status in read-only tools (`scripts/build_context_pack.py`,
  `scripts/agent_preflight.py`, `scripts/check_studydd.py`) and updated
  `core/AGENTS.studystate.md`, `AGENTS.md`, `state/STATE_MANIFEST.yaml`, `core/ownership.json`,
  `docs/architecture.md`, and the session/state-write protocols (`protocols/START_SESSION.md`,
  `protocols/CLOSE_SESSION.md`, `protocols/STATE_WRITE_POLICY.md`, `protocols/UPDATE_STATE.md`,
  `protocols/README.md`).
- The StudyState version is `0.14.0`.

## 0.13.0 - 2026-12-04

Instance action: **mechanical**. Run `python3 scripts/update_instance.py --target <instance>` (dry
run), review the plan, and re-run with `--apply` (see `docs/UPGRADING.md`). Instances cast before
0.12.0 still need the one-time `AGENTS.md` conversion first, now automated by
`scripts/convert_legacy_agents.py`.

### Added

- **FSRS-5 spaced-repetition scheduler** (`scripts/review_state.py`, `scripts/schedule_review.py`,
  `scripts/select_next_study_action.py`, `scripts/check_studydd.py`): replaces the fixed
  interval-doubling map with the 19-parameter FSRS-5 (`fsrs-rs` v2.0.0) memory model behind the
  existing `reviews/REVIEW_STATE.yaml` surface. Populates and validates `stability` and
  `difficulty`, supports `--desired-retention` (default `0.90`) and `--max-interval-days`
  (default `30`), handles same-day short-term and elapsed-time spacing curves, migrates legacy
  null-state items transparently on the next review, orders due reviews by lowest retrievability
  first, and verifies exact parity against `fsrs-rs` v2.0.0 reference vectors.
- **One-command learner initialization** (`scripts/init_learner.py`, `scripts/test_init_learner.py`):
  initializes a freshly cast `bootstrap` instance atomically (writing `targets/<id>/TARGET.yaml`,
  learner profile, first pending skill, `NEXT_ACTIONS.md`, and `mode: learner_instance`, running
  `check_studydd.py` with rollback on failure, supporting `--dry-run`, and refusing a second run).
  `PROMPTS/coding_agent_start_prompt.md` now routes bootstrap initialization through this script.
- **Automated pre-0.12.0 `AGENTS.md` conversion helper** (`scripts/convert_legacy_agents.py`,
  `core/legacy_agents_fingerprints.json`, `scripts/test_convert_legacy_agents.py`): converts legacy
  instances lacking a `studystate:managed` block while preserving ProjectState blocks, local rules,
  owner directives, line endings, and file permissions (dry run by default, `--diff`, `--output`,
  `--apply`).
- **First-run learner walkthrough** (`docs/first-run-walkthrough.md`, indexed in `docs/README.md`).
- **`formerly_managed` ownership releases** (`core/ownership.json`, `scripts/template_ownership.py`,
  `scripts/update_instance.py`): reclassifying a managed file to seeded drops its stale lock entry
  during updates without deleting or overwriting the file in existing instances.

### Changed

- Moved `scripts/projectstate_verify.py` from `managed` to `seeded` (and listed it in
  `formerly_managed`), so ProjectState tools are updated via `projectstate_update.py` rather than
  overwritten by StudyState updates.
- Updated the template's own ProjectState coordination core to release `6.5.0`.
- Updated protocols, guides, study skills, and the public demo fixture for FSRS-5,
  `init_learner.py`, `convert_legacy_agents.py`, and `formerly_managed` lock releases.
- Made version-bump tests (`scripts/test_update_instance.py`, `scripts/test_instance_journey.py`,
  `scripts/test_template_release.py`, `scripts/testkit.py`) version-agnostic by deriving synthetic
  next versions from `state/STUDYDD_TEMPLATE_VERSION.yaml`.
- The StudyState version is `0.13.0`.

### Fixed

- `scripts/compact_state.py`: sorts due reviews chronologically instead of lexicographically and
  preserves multi-line `NEXT_ACTIONS.md` entries (`scripts/test_compact_state.py`).
- `scripts/create_instance.py`: compacts state on instance creation and fixes Windows path
  portability alongside `scripts/init_learner.py`.
- `scripts/update_instance.py`: prints the managed-file report even when refusing a pre-0.12.0
  instance without a `studystate:managed` block; skips rewriting `state/STUDYDD_TEMPLATE_VERSION.yaml`
  on release-only lock refreshes at the same template version; ignores agent scratch directories
  (`.claude`, `.opencode`) during template walks.

## 0.12.0 - 2026-10-07

Instance action: **semantic, once**. An instance cast before 0.12.0 has no
`studystate:managed` block in `AGENTS.md`, so `update_instance.py` refuses it. Merge
the block by hand as `docs/UPGRADING.md` ("Convert an older instance") describes;
every later release is then `mechanical`.

### Fixed

- **A documented scheduler call produced state the validator rejects.** `schedule_review.py`
  gives a wrong, low-confidence answer a same-day interval of `0`, as
  `protocols/SCHEDULE_REVIEW.md` says, but `check_studydd.py` required `interval_days > 0`
  and failed the repository. Zero is now valid.
- **Reviews could be created but never completed.** Nothing recorded a finished review or
  grew an interval, although the docs promised "double the interval". `schedule_review.py
  --review-id` now records the result: a correct recall doubles (cap 30 days or
  `--max-interval-days`), a shaky one repeats, a lapse resets and counts.
- **Source checks could be demanded but never recorded.** The router sent a stale target to
  `recent_info_check`, but nothing wrote the result back. `record_source_check.py` (from the
  open pull request for the source-check completion flow) now does, and
  `record_activity_result.py` can call it.
- `select_next_study_action.py` rewrote `reviews/REVIEW_STATE.yaml` on every call, dropping
  its comments. It now writes only when a status changed, keeps the header comments, sorts
  by due instant instead of by string, and names the command that closes the review.
- `build_context_pack.py` used `Any` without importing it; unused names and imports removed.
- Several tests recorded a fixed June date and then judged freshness on the real clock, so
  they could only pass within 30 days of that date. They now build timestamps relative to now.
- `create_instance.py` re-dumped the mode and version files and lost their lifecycle
  comments, forced a placeholder git identity onto the learner's commits, and copied the
  template's maintenance history (about 550 KB, with a private home path in it) into every
  instance. It no longer does any of these.
- CI never ran `test_create_instance.py`; it listed tests by hand. It now runs all of them.
- **The fast-path check could not pass.** `UPDATE_STATE.md` says to validate the touched evidence
  ID without compacting, but `validate_touched_state.py --evidence-id` looked only in the derived
  index that only compaction builds, so a fresh append always failed. It now falls back to one
  targeted parse of the audit log.
- **An instance inherited tests and CI that cannot pass inside it.** Of 20 test scripts shipped to
  an instance, 13 failed there (they cast instances from the checkout, which needs `mode: template`),
  and the copied CI ran them. Template-scenario tests and the template's CI are now `template_only`;
  an instance gets its own five tests and a small CI (`core/instance/validate.yml`).
- The onboarding docs told people to clone the template, open it in an agent, and say "initialize
  this copy", which a template-mode agent must refuse. They now start by casting an instance.
- Prose said "StudyDD" in files merged from older work; it says StudyState.
- **A fork, or a copy made with GitHub's "Use this template" button under another name, was
  rejected.** `check_studydd.py` errored and `create_instance.py` refused unless the remote was named
  `StudyState_Template`. The mode marker decides now; the remote name only adds caution (an instance
  pointing at the template remote is still an error).
- `create_instance.py --remote` is optional, so a learner with no repository yet need not invent a URL.

### Added

- **ProjectState v6 core** for the template itself: `PROJECT.md`, `STATE.yaml`,
  `evidence/<slice>/summary.md`, the vendored gate, and the managed contract block.
  New instances start with the same core, as honest placeholders.
- **A short contract.** `AGENTS.md` shrank from 33 KB, with a 58-file "Required First
  Actions" list (about 42,000 tokens, against a declared budget of 20 files), to a
  contract of about 115 lines. Start-up reads the context pack. The duplicated sections
  already lived in `protocols/`; material that did not moved to `docs/architecture.md`
  and `docs/worked-state-update.md`; `protocols/README.md` indexes the protocols.
- **Mechanical instance updates.** `core/ownership.json` classifies every file (`managed`,
  `seeded`, `composite`, `template_only`); `create_instance.py` records a lock of what it
  installed; `update_instance.py` (dry run by default) replaces only unedited template-owned
  files and the StudyState block in `AGENTS.md`, and refuses on local edits.
- The template/instance boundary (`boundary:` in `state/STATE_MANIFEST.yaml`, from the open
  pull request), now an **error** when learner data appears in the template.
- `scripts/run_tests.py` (discovers every test, refuses a test file that would pass without
  running; `--clock-offset-days N` runs the suite in the future and verifies the shift took effect), `scripts/template_release.py` (`check`, `sync`), `scripts/state_io.py`
  (comment-preserving state writes), and `scripts/review_state.py`.
- `scripts/test_instance_journey.py`, the primary journey: cast, study, review, source
  check, template change, update.
- `scripts/test_startup_budget.py` fails if a contract, prompt, or doc tells an agent to read
  everything, if the contract and `PERFORMANCE_BUDGET.yaml` disagree, if a protocol is missing from
  `protocols/README.md`, or if a fresh instance's start-up reading outgrows its budget.
- `SECURITY.md`, a documentation integrity test (`scripts/test_docs.py`: relative links and named files must
  exist), and a CI badge in the README.
- `.gitattributes` pins LF; the tools preserve a uniformly CRLF `AGENTS.md` and refuse mixed endings.
- `docs/UPGRADING.md`, `docs/architecture.md`, `docs/worked-state-update.md`, and ADRs.

### Changed

- `test_cross_platform_paths.py` scans every file in the tree for machine paths, with no
  exemptions.
- The five session prompts and the start prompt no longer tell agents to read the
  58-file list.
- The StudyState version is `0.12.0`.

### Removed

- `Evidence/` (97 files) and `docs/superpowers/` (7 files): historical records of how the
  template was built, containing machine paths. They remain in Git history.
