# Evidence: template-0152-preupgrade-rule-006

## Scope

Release `0.15.2` (`Instance action: mechanical`) ships the pre-upgrade rule that was
settled without the owner on 2026-12-07 and until now lived only in an instance's own
upgrade notes and in the template backlog: settle an instance's working tree before a
template update instead of letting the update (or `--allow-dirty`) throw it away, and
expect a hand-merged `state/STATE_MANIFEST.yaml` to conflict again on every release that
ships a new manifest.

- **`docs/UPGRADING.md` (managed).** New section "Settle the instance's working tree
  first", placed before "Update an instance" and referenced from its step 1:
  1. commit the instance's uncommitted learner records (review state, study notes,
     practice logs) rather than discarding them; `--allow-dirty` loses them;
  2. `state/STATE_MANIFEST.yaml` is `managed`, so an instance that appended its own rows
     (`# Instance rows:`) reports `keep (edited)` while the template leaves the file
     unchanged, and `REPLACE EDITED` on the first release that ships a new manifest;
     `--replace-edited` writes the template's copy over the instance rows, which are
     preserved in the pre-update commit and re-appended before the update is committed;
  3. the update then starts from that settled checkout.
- **Release `0.15.2` surface.** `state/STUDYSTATE_TEMPLATE_VERSION.yaml` bumped to
  `0.15.2`, `## 0.15.2 - 2026-12-09` (`Instance action: **mechanical**`) added to
  `CHANGELOG.md`, `README.md` status line updated, `AGENTS.md` block synced with
  `python3 scripts/template_release.py sync`, backlog item moved to `## Done` in
  `core/BACKLOG.md`.

The rule is behaviour the tool already has; this slice documents it. No script, schema,
or contract surface changed, so the release is mechanical.

## Primary journey

- Environment: Linux x86_64 workstation, system Python 3.14.10 with PyYAML 6.0.3 and git 2.56.1; clean template checkout (v0.15.2) cast into a throwaway directory.
- Command: `python3 scripts/test_instance_journey.py`
- Result: passed
- Exit code: 0
- Verified: 2026-12-13T08:04:51Z by scripts/projectstate_verify.py in 2.4s

## Secondary checks

- `python3 scripts/test_docs.py`: passed (all prose file references and relative links resolve).
- `python3 scripts/check_studystate.py`: passed (`StudyState state looks healthy.`).
- `python3 scripts/test_cross_platform_paths.py`: passed (no hardcoded machine paths; `.studystate/` gitignored).
- `python3 scripts/template_release.py check`: passed (`Template release check passed.`).
- `ruff check scripts --select F,E9`: passed (`All checks passed!`).
- `git diff --check`: clean.
- `python3 scripts/run_tests.py`: 33 of 33 test scripts passed on the real clock in 70s.
- `python3 scripts/run_tests.py --clock-offset-days 400`: 33 of 33 test scripts passed in 71s with the clock shifted 400 days ahead.

## The documented rule, checked against the tool

In a throwaway clone of this release (template cloned at `dd2e438`, one instance cast with
`scripts/create_instance.py`, one instance-manifest row appended and committed):

- with the template manifest unchanged, the instance's edited `state/STATE_MANIFEST.yaml`
  reports `keep (edited)` and `--check` exits `0`;
- after the template ships a changed manifest (`manifest_version` `1.4` -> `1.5`, synthetic
  0.15.3), the same file reports `REPLACE EDITED` and `--check` exits `2`;
- `--apply --replace-edited` writes the template's manifest over it (the instance rows are
  gone from the file) and they are still in the pre-update commit
  (`git show <commit>:state/STATE_MANIFEST.yaml`).

## Artifacts

- `STATE.yaml` and `evidence/template-0152-preupgrade-rule-006/summary.md`: current ProjectState slice record and evidence summary.
- `last-journey-run.txt`: output of the most recent verified journey run.

## Limitations

- Verified locally on Linux x86_64 (Python 3.14.10); the Windows, macOS, and Python 3.10 GitHub Actions matrix was not executed locally.
- Pushing `main` to `origin`, accepting this slice, upgrading the active canonical learner
  instances mechanically to `0.15.2`, and deciding the open PRs and unmerged
  lifecycle-manifest branches remain separate steps.
