# ADR-0006: Keep locally edited managed files unchanged upstream during mechanical updates

**Status:** accepted by the agent that made it; owner review pending
**Date:** 2026-12-07
**Author:** agent
**Amends:** [ADR-0002](0002-declare-ownership-and-update-instances-mechanically.md)

## Context

[ADR-0002](0002-declare-ownership-and-update-instances-mechanically.md) introduced
`state/TEMPLATE_LOCK.json` and `scripts/update_instance.py` with a two-way check for edited
`managed` files: any managed file whose digest differed from both the template and the lock
was classified as `replace_edited` (`REPLACE EDITED`), causing the update to refuse unless
the caller passed `--replace-edited` (which overwrote every `replace_edited` file).

Rehearsing a real `0.14.0 -> 0.15.0` upgrade on a customized learner instance exposed a
defect in that rule: files the instance had customized locally, **which the template had not
changed between the locked release and the new release** (`new == locked_files[rel]`), were
still classified as `REPLACE EDITED`. That created false-positive refusals alongside real
three-way conflicts and caused `--replace-edited` to destroy untouched local customizations
even though upstream had nothing new to deliver for those files.

## Decision

Amend the `scripts/update_instance.py` planning and lock-refresh rules from ADR-0002:

1. **Preserve unchanged-upstream local edits (`keep_edited`).** In `plan_files()`, when a
   `managed` file exists in both template and target and `current != new`, compare `new`
   against `locked_files[rel]` before refusing:
   - `current == locked_files[rel]`: `replace` (unedited locally; apply upstream update).
   - `new == locked_files[rel]`: `keep_edited` (`keep (edited)`, detail:
     `template unchanged since install; local edit kept`). The file is neither refused nor
     written, even when `--replace-edited` is passed for other genuine conflicts.
   - Otherwise (`current != locked_files[rel]` and `new != locked_files[rel]`):
     `replace_edited` (`REPLACE EDITED`), refusing until reconciled or `--replace-edited`.
2. **Retain the template digest in `state/TEMPLATE_LOCK.json`.** When `apply_plan()` writes
   the refreshed lock, it records `digest_file(ROOT / rel)` (the template's digest, not the
   instance's edited bytes) for every present `managed` file. Because the lock still records
   what the template ships, any later template release that actually modifies that file
   upstream will see `new != locked_files[rel]` and still refuse with `REPLACE EDITED`
   instead of silently overwriting the local edit.
3. **Exclude kept managed edits from `needs_change`.** In `run()`, `keep_edited` entries
   for `managed` files do not count as pending work once the target is on the current
   template version and lock, so `--check` exits `0` after `--apply` and a second `--apply`
   writes nothing.
4. **Keep the contract block and missing-lock guards unchanged.** An edited
   `AGENTS.md#studystate-block` and any `replace_unknown` file (no lock record) still refuse
   unless `--replace-edited` is passed.
5. **Defer the `docs/UPGRADING.md` prose update to release `0.15.1`.** `docs/UPGRADING.md`
   is a `managed` file (`core/ownership.json`), and `core/MAINTAINING.md` requires a version
   bump for any `managed` file change. Rather than editing a `managed` file under the
   already-accepted `0.15.0` version, updating `docs/UPGRADING.md` ("Read the report" table
   entries for `REPLACE EDITED` and `keep (edited)`, plus intro/flags wording) is deferred
   to release `0.15.1` (`Instance action: mechanical`). Meanwhile, `scripts/update_instance.py`
   prints the inline detail `[template unchanged since install; local edit kept]` on every
   kept managed file so the report distinguishes it from dropped-template `keep (edited)`
   lines (`[no longer in the template, but edited here; left in place]`).

## Consequences

- Upgrading a customized instance refuses only on genuine three-way conflicts (files changed
  both upstream and locally) or unrecorded files (`REPLACE UNKNOWN`), and passing
  `--replace-edited` no longer wipes out unrelated local customizations.
- Existing `state/TEMPLATE_LOCK.json` files need no migration because they already store
  template digests.
- Until `0.15.1` updates `docs/UPGRADING.md`, its "Read the report" table describes
  `keep (edited)` only for dropped template files; callers rely on the inline `[detail]`
  printed by `update_instance.py` and the `CHANGELOG.md` `## Unreleased` note.

## Alternatives Considered

- **Keep refusing on all edited managed files (original ADR-0002 rule).** Forces every
  upgrade of a customized instance to reconcile or overwrite every local edit on every
  release, even for files the template did not touch.
- **Record the instance's edited digest in `state/TEMPLATE_LOCK.json`.** Rejected: if the
  lock stored the instance's edited bytes, a later template release that changed the file
  upstream would still see `current == locked` and silently overwrite the local edit.
- **Edit `docs/UPGRADING.md` in place without bumping `0.15.0`.** Rejected: `docs/UPGRADING.md`
  is `managed`; modifying it at the same version violates `core/MAINTAINING.md` and silently
  changes the `0.15.0` managed-file hash.

## Related

- Amends: [ADR-0002](0002-declare-ownership-and-update-instances-mechanically.md)
- Implementation: `scripts/update_instance.py`, `scripts/test_update_instance.py`
- Changelog: `CHANGELOG.md` (`## Unreleased`)
