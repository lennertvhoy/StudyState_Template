# StatePort Integration

How this template fits the StatePort framework — the local platform for
durable, user-owned Stateware applications (`StatePort` repository).

## Concept mapping

| StatePort concept | This template |
| --- | --- |
| Application | StudyState — the agent-operated study workspace |
| Template (StateSpec) | this repository, the reusable mold |
| Instance | a learner repo cast from this template (`scripts/create_instance.py`, `protocols/INSTANTIATE_TEMPLATE.md`) |
| Canonical state | `state/`, `targets/`, `reviews/`, `sources/` plain files |
| Evidence | `state/EVIDENCE_LOG.md`, session logs; `evidence/<slice>/summary.md` for repository work |
| Lifecycle modes | `template` -> `bootstrap` -> `learner_instance` in `state/STUDYSTATE_MODE.yaml` |
| Governance | validator gate (`scripts/check_studystate.py`), the ProjectState v6 gate (`scripts/projectstate_gate.py`), protocols, privacy review |

## What StatePort consumes today

- **Source mirror**: StatePort's local alpha installs instances from a mirror
  of this repository
  (`./stateport setup --source-mirror /path/to/StudyState_Template init`,
  or `STATEPORT_STUDYDD_MIRROR`). The installed identity records the exact
  source commit and digests.
- **Template adapter registry**: StatePort's
  `packages/persistent-app/src/stateport_persistent_app/template_adapters.py`
  (`TemplateAdapterRegistry` / `_studystate()`, called by `app.py`,
  `execution_host_proxy.py`, and `repository_import.py`) probes
  `state/STUDYDD_MODE.yaml` alongside `state/STUDY_STATE.yaml` during import
  and classification. Because 0.14.0 ships both `state/STUDYSTATE_MODE.yaml`
  and `state/STUDYDD_MODE.yaml` as regular files kept in lockstep (`dual`
  layout), existing StatePort checkouts continue to recognize, match, and
  import newly cast instances; `canonical`-only instances fail import with
  `TemplateAdapterError("studystate_contract_invalid")` until
  `template_adapters.py` supports dual-read resolution.
- **Template adapter actions**: StatePort's
  `fixtures/template-adapters/scripts/template_actions.py` probes
  `state/STUDYDD_MODE.yaml` as a regular non-symlink file and validates
  `mode`, `personalized`, and `state/STUDY_STATE.yaml`. Existing checkouts
  continue to validate `dual` and `legacy` instances without breakage;
  `canonical`-only instances fail with
  `required template marker is missing: state/STUDYDD_MODE.yaml` until
  `template_actions.py` supports dual-read.
- **Runtime-directory exclusions**: StatePort's
  `packages/persistent-app/src/stateport_persistent_app/app.py`
  (`_GENERATED_IMPORT_PREFIXES` and `_source_inventory`) and
  `StatePort/scripts/demo_local_alpha.py` currently exclude `.studydd/` as
  generated runtime state, not yet `.studystate/`.
- **Compatibility views**: StatePort's read-only adapter
  (`packages/stateport-compat/src/stateport_compat/studydd_views.py`) validates
  `state/STUDYDD_MODE.yaml`, `state/STUDYDD_TEMPLATE_VERSION.yaml`, and schema
  ID `studydd.compatibility-view/v1` on the lifecycle-manifest branch.
- **Naming policy**: StatePort's `config/terminology-policy.yaml` sets
  `strategy: additive_aliases_before_physical_renames`. Release 0.14.0 follows
  that strategy by shipping canonical `studystate` identifiers alongside legacy
  `studydd` compatibility aliases ([naming-and-compatibility.md](naming-and-compatibility.md)).

## Stability contract

Consumer tooling depends on these staying stable across template releases:

1. mode marker path (`state/STUDYSTATE_MODE.yaml`) and keys;
2. template-version path (`state/STUDYSTATE_TEMPLATE_VERSION.yaml`) and keys;
3. the script entry points documented in `AGENTS.md` and `docs/architecture.md` (`scripts/*_studystate.py`);
4. `.studystate/` generated-context and runtime lock paths;
5. lifecycle mode values (`template`, `bootstrap`, `learner_instance`);
6. question/review/evidence and compat-view schema identifiers (`studystate.compatibility-view/v1`);
7. the instance lock, `state/TEMPLATE_LOCK.json`, and its keys.

Breaking any of these is a versioned migration, never a side effect of prose
or feature work. `docs/UPGRADING.md` explains how an instance follows a release.

## Coordinated StatePort changes (landed on StatePort `main` before 0.15.0)

These live in the `StatePort` repository and landed on StatePort `main`
(`ea668257`) before release `0.15.0` dropped the legacy `studydd` mirrors from
`StudyState_Template`. `scripts/check_phase2_readiness.py` and
`scripts/test_stateport_contract.py --stateport-root` continue to verify them:

1. **`packages/persistent-app/src/stateport_persistent_app/template_adapters.py`**
   (and mock fixture **`apps/web/src/client/mock/adapter.ts`**):
   - Update `_studystate()` to read `state/STUDYSTATE_MODE.yaml` first with
     fallback to `state/STUDYDD_MODE.yaml`; if both exist, fail closed with
     `studystate_contract_invalid` when `mode` or `personalized` disagree.
   - Resolve `declaredVersion` from `state/STUDYSTATE_TEMPLATE_VERSION.yaml` /
     `state/STUDYDD_TEMPLATE_VERSION.yaml` (`template_version`, failing closed
     on dual mismatch) with fallback to `state/STUDY_STATE.yaml`
     `metadata.template_version`.
   - Update `TemplateAdapterRegistry` (`markerFiles`) and the web mock adapter
     fixture to reflect `state/STUDYSTATE_MODE.yaml` alongside
     `state/STUDYDD_MODE.yaml`, and extend
     `StatePort/scripts/test_template_import_lifecycle.py` to cover `legacy`,
     `dual`, `canonical`, and split-brain mode markers.
2. **`fixtures/template-adapters/scripts/template_actions.py`**:
   - Detect StudyState via `state/STUDYSTATE_MODE.yaml`, `state/STUDYDD_MODE.yaml`,
     or `state/STUDY_STATE.yaml`.
   - Read `state/STUDYSTATE_MODE.yaml` first with fallback to `state/STUDYDD_MODE.yaml`
     in both `inspect()` and `_studystate_marker_findings()`; if both exist,
     fail closed when `mode` or `personalized` disagree.
3. **`fixtures/template-adapters/studystate.application.yaml`**:
   - Add `state/STUDYSTATE_TEMPLATE_VERSION.yaml` alongside
     `state/STUDYDD_TEMPLATE_VERSION.yaml` under `protectedPaths`.
4. **`fixtures/template-adapters/actions/studystate.yaml`**:
   - Include both `state/STUDYSTATE_MODE.yaml` and `state/STUDYDD_MODE.yaml` in
     `contextPolicy.categoryPaths.study_mode` (all actions) and in
     `plan-next-session/v1` `protectedPaths` and instructions.
   - Update `setup-study/v1` instructions so the agent updates every present mode
     marker in lockstep and leaves both template-version markers untouched;
     update dependent proposal tests and fixtures
     (`StatePort/scripts/test_agent_file_change_proposals.py`,
     `apps/web/src/client/mock/adapter.ts`, and action snapshot fixtures if checked).
5. **`packages/persistent-app/src/stateport_persistent_app/app.py`**,
   **`fixtures/apps/studydd/application.yaml`**, and
   **`StatePort/scripts/demo_local_alpha.py`**:
   - Add `.studystate/` alongside `.studydd/` in `_GENERATED_IMPORT_PREFIXES`
     and `_source_inventory()` in `app.py`, in the demo file filter in
     `demo_local_alpha.py`, and in `generated_context` in
     `fixtures/apps/studydd/application.yaml`.
6. **`packages/stateport-compat/src/stateport_compat/studydd_views.py`**:
   - Accept both `studystate.compatibility-view/v1` and `studydd.compatibility-view/v1`
     schema IDs, and support dual-read resolution for `state/STUDYSTATE_MODE.yaml`
     and `state/STUDYSTATE_TEMPLATE_VERSION.yaml` alongside their legacy paths
     (failing closed if both halves exist and disagree).
   - Enforce generated-manifest ownership and non-ejectable view rules for every
     present canonical or legacy view path
     (`StatePort/scripts/test_studydd_compatibility_views.py`).
7. **`config/terminology-policy.yaml` (and frozen canonical source contracts)**:
   - Add `StudyState_Template` and `studystate` to `StudyState.machineIdentifiers`
     while retaining `studydd` and `StudyDD_Template` as compatibility aliases.
   - Keep `sources/canonical/studydd.yaml` and
     `sources/profiles/studydd-local-alpha.yaml` aligned with their pinned
     `StudyDD_Template.git` development-candidate tests
     (`StatePort/scripts/test_local_alpha_source.py`,
     `apps/web/tests/canonical-source.spec.ts`) until a versioned canonical
     release tag replaces that frozen candidate.
8. **Cross-repo verification & StatePort tests**:
   - Extend `StatePort/scripts/test_template_import_lifecycle.py`,
     `StatePort/scripts/test_actual_template_import_reuse.py`,
     `StatePort/scripts/test_agent_file_change_proposals.py`,
     `StatePort/scripts/test_template_lifecycle_journey_controller.py`,
     `StatePort/scripts/test_studydd_compatibility_views.py`,
     `StatePort/scripts/stateport_agent_harness.py`, and
     `StatePort/scripts/e2e_local/scenarios_surfaces.py` to cover `legacy`,
     `dual`, `canonical`, and split-brain conflict cases, and keep local-alpha
     source-contract tests (`StatePort/scripts/test_local_alpha_source.py`,
     `apps/web/tests/canonical-source.spec.ts`) passing.
   - Run the template's cross-repo consumer contract suite against the StatePort
     checkout:
     `python3 scripts/test_stateport_contract.py --stateport-root /path/to/StatePort`
     (exercises `template_actions.py --validate studystate`, `--action inspect`,
     `--action check`, and `TemplateAdapterRegistry().inspect()` on freshly cast
     `legacy`, `dual`, `canonical`, and split-brain conflict fixtures, plus
     canonical study-loop and rollback coverage), and verify
     `TemplateAdapterRegistry.require()` across all three layouts (`legacy`,
     `dual`, `canonical`), split-brain markers (must fail closed), and rollback
     back to `legacy`.
