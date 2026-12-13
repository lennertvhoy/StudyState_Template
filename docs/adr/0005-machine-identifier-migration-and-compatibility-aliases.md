# ADR 0005: Machine-identifier migration and compatibility aliases

- **Status:** Accepted
- **Date:** 2026-12-04

## Context

Public prose and the GitHub repository moved from `StudyDD` to `StudyState` in 0.11.0,
while machine identifiers (`state/STUDYDD_MODE.yaml`,
`state/STUDYDD_TEMPLATE_VERSION.yaml`, `.studydd/`, `scripts/check_studydd.py`,
`scripts/setup_studydd.py`, `docs/studydd-principles.md`, and
`studydd.compatibility-view/v1`) kept their legacy spellings (`docs/naming-and-compatibility.md`).

Consumer tooling still depends on those legacy paths today:

1. Existing learner instances cast from 0.12.0–0.13.0 only have
   `state/STUDYDD_MODE.yaml`, `state/STUDYDD_TEMPLATE_VERSION.yaml`, and
   `.studydd/` in `.gitignore` (all `seeded` or `composite` files that
   `scripts/update_instance.py` never deletes or renames).
2. StatePort's live template adapter (`fixtures/template-adapters/scripts/template_actions.py`,
   `fixtures/template-adapters/studystate.application.yaml`, and
   `packages/stateport-compat/src/stateport_compat/studydd_views.py`) reads
   `state/STUDYDD_MODE.yaml` directly as a regular non-symlink file and follows
   `strategy: additive_aliases_before_physical_renames` (`StatePort/config/terminology-policy.yaml`).

A single-step rename that deletes the legacy files before StatePort and learner instances
adopt dual-read support would immediately break both.

## Decision

Execute the `studydd` -> `studystate` machine-identifier migration in two versioned phases:

### Phase 1 (release 0.14.0 — additive canonical identifiers + compatibility aliases)

1. Introduce a stdlib-only resolver (`scripts/studystate_paths.py`) as the single source of
   truth for canonical and legacy identifiers across all scripts, supporting three layouts:
   `legacy` (`STUDYDD_*` only), `dual` (both `STUDYSTATE_*` and `STUDYDD_*`, kept in
   lockstep), and `canonical` (`STUDYSTATE_*` only).
2. Ship canonical scripts and docs with zero-duplication compatibility aliases (regular
   files, never symlinks, so Windows checkouts and symlink-refusing adapters work):
   - `scripts/check_studystate.py` with alias `scripts/check_studydd.py`
   - `scripts/setup_studystate.py` with alias `scripts/setup_studydd.py`
   - `docs/studystate-principles.md` with alias `docs/studydd-principles.md`
   - `studystate.compatibility-view/v1` with alias `studydd.compatibility-view/v1`
3. Ship the template and newly cast instances in `dual` layout (`state/STUDYSTATE_MODE.yaml`
   + `state/STUDYDD_MODE.yaml`, `state/STUDYSTATE_TEMPLATE_VERSION.yaml` +
   `state/STUDYDD_TEMPLATE_VERSION.yaml`, `.gitignore` ignoring both `.studystate/` and
   `.studydd/`). All template writers (`create_instance.py`, `init_learner.py`,
   `update_instance.py`) keep present canonical and legacy files in lockstep.
4. Fail closed on split-brain drift: whenever both canonical and legacy marker files exist
   and disagree on lifecycle or version fields, `check_studystate.py`, `update_instance.py`,
   `template_release.py check`, and `migrate_identifiers.py` refuse to proceed.
5. Ship `scripts/migrate_identifiers.py` (dry run by default, `--apply`, `--mode dual|canonical`,
   `--rollback`, `--check`, `--json`) so existing instances can upgrade from `legacy` to
   `dual` or `canonical` and roll back to `legacy` without losing learner edits, comments,
   or upgrade history.
6. Preserve clean `git status` on unmigrated `legacy` instances: `compact_state.py` and
   `build_context_pack.py` only write `.studystate/` when `.studystate/` is gitignored or
   the layout is `dual`/`canonical`.

### Phase 2 (future minor/major release — after StatePort and instances adopt dual-read)

Retire the legacy `studydd` mirrors (`state/STUDYDD_*.yaml`, `.studydd/`,
`scripts/*_studydd.py`, `docs/studydd-principles.md`) only after:

1. StatePort's template adapter, compatibility views, and terminology policy accept
   canonical `studystate` paths and schema IDs (`docs/stateport-integration.md`).
2. Active learner instances have run `scripts/migrate_identifiers.py --mode canonical --apply`
   and passed validation.

## Consequences

- Every canonical `studystate` script, path, and schema ID works immediately in 0.14.0.
- Every legacy `studydd` script, path, and schema ID continues to work unchanged.
- Existing 0.12.0/0.13.0 instances upgrade mechanically via `update_instance.py` with zero
  breakage and zero untracked cache dirt, then opt into `STUDYSTATE_*` markers with one
  reversible command.
- StatePort's existing `template_actions.py` continues to validate newly cast instances
  while StatePort lands its coordinated dual-read update.
- Split-brain edits between `STUDYSTATE_*` and `STUDYDD_*` are caught deterministically.
