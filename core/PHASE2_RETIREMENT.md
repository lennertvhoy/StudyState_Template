# Phase 2: retiring the legacy `studydd` aliases (completed in 0.15.0)

Template maintenance only. Instances never receive this file; the learner-facing
rules stay in `AGENTS.md` and `docs/naming-and-compatibility.md`.

Phase 1 (0.14.0) shipped canonical `studystate` identifiers next to `studydd`
compatibility aliases. Phase 2 (0.15.0) retired those aliases after both
conditions of the Phase 2 gate held:

1. StatePort has landed the coordinated dual-read changes in
   `docs/stateport-integration.md`;
2. every active learner instance has migrated to `dual` or `canonical` layout and
   still validates.

## Is it time yet?

```bash
python3 scripts/check_phase2_readiness.py \
    --stateport ../StatePort \
    --instance ../Study_Instance_A --instance ../Study_Instance_B
```

Repeat `--instance` for every active instance. Exit `0` means ready, `1` blocked
or unverified, `2` a checkout could not be read. The command is read-only: it
reads StatePort's adapter files and each instance's marker files, runs no
validator, and needs no YAML. `--json` prints the same result for a script.

Each `stateport.*` probe maps to one numbered change in
`docs/stateport-integration.md` (items 1-7):

| Probe | Coordinated change |
| --- | --- |
| `stateport.template-adapters-dual-read` | item 1, dual-read mode and version markers in `TemplateAdapterRegistry` (`template_adapters.py`) |
| `stateport.template-actions-detect` | item 2, detect StudyState through the canonical marker (`template_actions.py`) |
| `stateport.template-actions-dual-read` | item 2, read canonical first with legacy fallback (`template_actions.py`) |
| `stateport.application-protected-paths` | item 3, protect both canonical and legacy version markers (`studystate.application.yaml`) |
| `stateport.action-context-paths` | item 4, carry both markers in StudyState action context/protection (`actions/studystate.yaml`) |
| `stateport.app-runtime-dir-exclusions` | item 5, exclude `.studystate/` alongside `.studydd/` in `app.py` |
| `stateport.studydd-app-runtime-dir` | item 5, include `.studystate/` alongside `.studydd/` in `fixtures/apps/studydd/application.yaml` |
| `stateport.demo-runtime-dir` | item 5, filter `.studystate` alongside `.studydd` in `StatePort/scripts/demo_local_alpha.py` |
| `stateport.compat-view-dual-read` | item 6, dual-read mode/version markers and schema IDs in `studydd_views.py` |
| `stateport.terminology-policy` | item 7, list canonical identifiers in `config/terminology-policy.yaml` |

Note on `sources/canonical/studydd.yaml`: per item 7 of
`docs/stateport-integration.md`, `sources/canonical/studydd.yaml` stays aligned
with StatePort's pinned `StudyDD_Template.git` development-candidate tests until
a versioned canonical release tag replaces that frozen candidate, so it is
intentionally not a blocking Phase 2 probe.

The probes prove that an identifier is named in the right file. They cannot prove
that StatePort's fallback and fail-closed behaviour work; run the template's
cross-repo consumer contract suite (item 8) against the StatePort checkout before
releasing Phase 2:

```bash
python3 scripts/test_stateport_contract.py --stateport-root ../StatePort
```

That exercises StatePort's live `template_actions.py` (`--validate studystate`,
`--action inspect`, `--action check`) and `TemplateAdapterRegistry().inspect()`
against `legacy`, `dual`, `canonical`, and `split_brain` fixtures.

## What Phase 2 removed from this template (0.15.0)

`template.legacy-artifacts` in the `scripts/check_phase2_readiness.py` report
guards against any retired artifact returning (expected: `none`, `layout=canonical`).
Retired items:

- state/STUDYDD_MODE.yaml and state/STUDYDD_TEMPLATE_VERSION.yaml (the mirrors);
- the delegating shims (check_studydd.py, setup_studydd.py) and
  test_check_studydd_examples.py (replaced by `scripts/test_check_studystate_examples.py`);
- the legacy principles alias doc (studydd-principles.md), plus its entry in
  `REQUIRED_DOC_FILES` in `scripts/check_studystate.py`;
- `scripts/studystate_paths.py`: the mirror branch of `runtime_write_dirs`, the
  legacy compat-view schema alias (`studydd.compatibility-view/v1`), and the
  `studydd-*@example.invalid` placeholders (while keeping the read-only `LEGACY_*`
  marker-path readers per the 0.15.0 decision below);
- `state/STATE_MANIFEST.yaml`: the `legacy_alias` keys and `.studydd/*` entries
  (moving the runtime lock entry to `.studystate/writer.lock`);
- `core/ownership.json`: the `composite` entry for the legacy version file;
- `.gitignore`: `.studydd/` and `.studydd/state_cache.json`;
- the lockstep dual writes in `scripts/create_instance.py`,
  `scripts/init_learner.py`, and `scripts/update_instance.py`;
- prose in `AGENTS.md` (generated from `core/AGENTS.studystate.md`), `README.md`,
  `docs/architecture.md`, `docs/UPGRADING.md`, `protocols/*`, `PROMPTS/*`;
- `scripts/test_identifier_migration.py` and the rest of the test suite, updated
  for the `canonical` template layout plus read-only `legacy` support.

## Order of work once the gate is open

1. Confirm the Phase 2 gate is open on live StatePort `main` (`check_phase2_readiness.py`
   and `test_stateport_contract.py --stateport-root`). The legacy read-only retention
   choice for 0.15.0 is settled below.
2. Change `AGENTS.md` through `core/AGENTS.studystate.md`, never by hand.
3. Remove the template mirrors, delegating shims, and write-mirror paths above while
   keeping the read-only `legacy` marker reader in `scripts/studystate_paths.py` and
   `scripts/migrate_identifiers.py`.
4. Update the lifecycle scripts, `state/STATE_MANIFEST.yaml`, and
   `core/ownership.json` in the same commit, then `template_release.py check`.
5. Rewrite the tests for the `canonical` template layout plus read-only `legacy`
   validation and migration; `run_tests.py` must pass on the real clock and at
   `--clock-offset-days 400`.
6. Release 0.15.0 with instance action **semantic** (an instance must migrate or
   be cast again; a mechanical update cannot move learner markers), then
   `template_release.py sync`.
7. Re-run `check_phase2_readiness.py`: it should report `layout=canonical` and no
   legacy artifacts. Then `test_instance_journey.py` and `projectstate_gate.py`.

## Legacy read-only support decision (0.15.0)

**Decision (2026-12-05, applied in 0.15.0):** Keep read-only `legacy`
layout support in `scripts/studystate_paths.py` and `scripts/migrate_identifiers.py`,
while removing all legacy write/mirror behavior, delegating `*_studydd.py` shims,
the legacy principles alias doc, and template-shipped `state/STUDYDD_*.yaml` files.

- **Why:** Pre-0.14.0 learner instances — including unmerged branches that have not
  yet run `migrate_identifiers.py` — remain readable, validatable, and migratable in
  one step instead of requiring a two-hop checkout of `0.14.x`. The read-only path is
  small and isolated in `scripts/studystate_paths.py`, preserves non-destructive
  upgrades, and still lets `0.15.0` ship a pure `canonical` template
  (`layout=canonical`, 0 remaining legacy artifacts in `check_phase2_readiness.py`).
- **How to change it later:** To drop read-only `legacy` support (either before
  cutting `0.15.0` or in a later `0.16.0+` release), remove the `LEGACY_*` marker
  read fallback in `scripts/studystate_paths.py`, make `scripts/migrate_identifiers.py`
  report in plain words that pre-0.14.0 instances must migrate via `0.14.x` first,
  and drop the read-only `legacy`-layout test cases.
