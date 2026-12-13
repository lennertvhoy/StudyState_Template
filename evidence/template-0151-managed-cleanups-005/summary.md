# Evidence: template-0151-managed-cleanups-005

## Scope

Release `0.15.1` (`Instance action: mechanical`) bundling the managed cleanups queued after `0.15.0`:

- **Single-point untracked `SKIP_DIRS` filtering (`b085d73`):**
  - Updated `scripts/template_ownership.py` (`_is_skipped_path()` and `template_files()`) to query tracked (`--cached`) and untracked (`--others --exclude-standard`) Git paths separately, skipping untracked `SKIP_DIRS` / `SKIP_NAMES` / `SKIP_SUFFIXES` entries consistently with `_walk()` while still returning explicitly tracked paths so ownership checks fail closed.
  - Removed the temporary duplicate `_tracked_files` / `_is_skipped_untracked` helpers from `scripts/update_instance.py` and `scripts/template_release.py`.
  - Added regression tests in `scripts/test_ownership.py` (`test_template_files_git_skips_untracked_caches_but_keeps_tracked`) and `scripts/test_template_release.py` (`test_untracked_legacy_cache_dir_does_not_block_instance_creation`).
- **Canonical test fixtures (`6c8d15a`):**
  - Switched temporary mode-marker fixtures in `scripts/test_learner_adaptation.py` and `scripts/test_question_quality.py` from legacy `state/STUDYDD_MODE.yaml` to canonical `state/STUDYSTATE_MODE.yaml`.
- **Upgrading documentation (`6c8b0ea`):**
  - Updated `docs/UPGRADING.md` intro, ownership table, "Read the report" table (`REPLACE EDITED`, `keep (edited)`), and `--replace-edited` wording per ADR-0006 so callers see that locally edited managed files unchanged upstream are kept in place (`keep (edited)`) while `state/TEMPLATE_LOCK.json` retains the template's digest.
- **Release `0.15.1` surface (`8687ff2`):**
  - Bumped `state/STUDYSTATE_TEMPLATE_VERSION.yaml` to `0.15.1`, added `## 0.15.1 - 2026-12-07` (`Instance action: **mechanical**`) to `CHANGELOG.md`, synced `AGENTS.md` via `python3 scripts/template_release.py sync`, updated `README.md` (`v0.15.1`), and moved the `0.15.1` item to `## Done` in `core/BACKLOG.md`.

## Primary journey

- Environment: Linux x86_64 workstation, system Python 3.14.8 with PyYAML 6.0.3 and git 2.56.0; clean template checkout (v0.15.1) cast into a throwaway directory.
- Command: `python3 scripts/test_instance_journey.py`
- Result: passed
- Exit code: 0
- Verified: 2026-12-07T09:45:04Z by scripts/projectstate_verify.py in 2.1s

## Secondary checks

- `python3 scripts/run_tests.py`: 33 of 33 test scripts passed on the real clock in 71s (Linux x86_64, Python 3.14.8).
- `python3 scripts/run_tests.py --clock-offset-days 400`: 33 of 33 test scripts passed in 71s with the clock shifted 400 days ahead.
- `python3 scripts/template_release.py check`: passed (`Template release check passed.`).
- `python3 scripts/check_studystate.py`: passed (`StudyState state looks healthy.`).
- `python3 scripts/test_docs.py`: passed (all prose file references and relative links resolve).
- `python3 scripts/test_cross_platform_paths.py`: passed (zero hardcoded machine paths in tree; `.studystate/` gitignored).
- `ruff check scripts --select F,E9`: passed (`All checks passed!`).
- `git diff --check`: clean.
- `python3 scripts/projectstate_gate.py`: exits 0 after `scripts/projectstate_verify.py --run` records the passed journey.

## Artifacts

- `STATE.yaml` and `evidence/template-0151-managed-cleanups-005/summary.md`: current ProjectState slice record and evidence summary.
- Commits `b085d73`, `6c8d15a`, `6c8b0ea`, and `8687ff2` on the release branch.
- last-journey-run.txt: output of the most recent verified journey run.

## Limitations

- Verified locally on Linux x86_64 (Python 3.14.8); the Windows, macOS, and Python 3.10 GitHub Actions matrix was not executed locally.
- Pushing `main` to `origin`, accepting this slice, upgrading active canonical learner instances mechanically to `0.15.1`, and deciding open PRs (#5 fast-drill mode, #6 transactional hardening) and unmerged lifecycle-manifest branches remain separate steps.
