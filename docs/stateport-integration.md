# StatePort Integration

> **Historical note:** The `StatePort-Source` repository is now archived. `StudyState_Template` is maintained as a standalone repository; this document records the historical consumer contract and the dual-read migration completed before `0.15.0`.

How this template integrates with the archived `StatePort-Source` local runtime for durable, user-owned plain-file applications.

## Concept mapping

| StatePort concept | This template |
| --- | --- |
| Application | StudyState: the agent-operated study workspace |
| Template | this repository, the reusable mold |
| Instance | a learner repo cast from this template (`scripts/create_instance.py`, `protocols/INSTANTIATE_TEMPLATE.md`) |
| Canonical state | `state/`, `targets/`, `reviews/`, `sources/` plain files |
| Evidence | `state/EVIDENCE_LOG.md`, session logs; `evidence/<slice>/summary.md` for repository work |
| Lifecycle modes | `template` -> `bootstrap` -> `learner_instance` in `state/STUDYSTATE_MODE.yaml` |
| Governance | validator gate (`scripts/check_studystate.py`), the ProjectState v6 gate (`scripts/projectstate_gate.py`), protocols, privacy review |

## How StatePort-Source consumed this template (0.14.0 transition vs. 0.15.x)

- **Source mirror**: `StatePort-Source`'s local alpha installed instances from a mirror
  of this repository
  (`./stateport setup --source-mirror /path/to/StudyState_Template init`,
  or `STATEPORT_STUDYDD_MIRROR`), recording the exact source commit and digests.
- **Template adapter registry**: In `StatePort-Source`'s
  `packages/persistent-app/src/stateport_persistent_app/template_adapters.py`
  (`TemplateAdapterRegistry` / `_studystate()`), pre-0.15.0 builds probed only
  `state/STUDYDD_MODE.yaml`. Release `0.14.0` bridged that gap by shipping both
  `state/STUDYSTATE_MODE.yaml` and `state/STUDYDD_MODE.yaml` in lockstep (`dual`
  layout). Before `0.15.0` retired the legacy files, `StatePort-Source` `main`
  landed dual-read support (detailed below) so `canonical` (`0.15.x`) instances
  import cleanly while failing closed on split-brain markers.
- **Template adapter actions**: `StatePort-Source`'s
  `fixtures/template-adapters/scripts/template_actions.py` originally probed
  only `state/STUDYDD_MODE.yaml` as a regular non-symlink file. The coordinated
  update below added canonical `state/STUDYSTATE_MODE.yaml` resolution with
  read-only fallback to legacy markers.
- **Runtime-directory exclusions**: `StatePort-Source`'s
  `packages/persistent-app/src/stateport_persistent_app/app.py`
  (`_GENERATED_IMPORT_PREFIXES` and `_source_inventory`) and
  `StatePort-Source/scripts/demo_local_alpha.py` originally excluded only `.studydd/`; the
  pre-0.15.0 update added `.studystate/` alongside it.
- **Compatibility views**: `StatePort-Source`'s read-only adapter
  (`packages/stateport-compat/src/stateport_compat/studydd_views.py`) was
  extended from `studydd.compatibility-view/v1` to accept both canonical
  `studystate.compatibility-view/v1` and legacy markers.
- **Naming policy**: `StatePort-Source`'s `config/terminology-policy.yaml` used
  `strategy: additive_aliases_before_physical_renames`. Release `0.14.0` shipped
  additive canonical aliases alongside `studydd`, and release `0.15.0` retired the
  legacy aliases once consumers upgraded ([naming-and-compatibility.md](naming-and-compatibility.md)).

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

## Coordinated StatePort-Source changes (landed on `StatePort-Source` `main` before 0.15.0)

These live in the archived `StatePort-Source` repository and landed on `main`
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
     `StatePort-Source/scripts/test_template_import_lifecycle.py` to cover `legacy`,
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
     (`StatePort-Source/scripts/test_agent_file_change_proposals.py`,
     `apps/web/src/client/mock/adapter.ts`, and action snapshot fixtures if checked).
5. **`packages/persistent-app/src/stateport_persistent_app/app.py`**,
   **`fixtures/apps/studydd/application.yaml`**, and
   **`StatePort-Source/scripts/demo_local_alpha.py`**:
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
     (`StatePort-Source/scripts/test_studydd_compatibility_views.py`).
7. **`config/terminology-policy.yaml` (and frozen canonical source contracts)**:
   - Add `StudyState_Template` and `studystate` to `StudyState.machineIdentifiers`
     while retaining `studydd` and `StudyDD_Template` as compatibility aliases.
   - Keep `sources/canonical/studydd.yaml` and
     `sources/profiles/studydd-local-alpha.yaml` aligned with their pinned
     `StudyDD_Template.git` development-candidate tests
     (`StatePort-Source/scripts/test_local_alpha_source.py`,
     `apps/web/tests/canonical-source.spec.ts`) until a versioned canonical
     release tag replaces that frozen candidate.
8. **Cross-repo verification & StatePort-Source tests**:
   - Extend `StatePort-Source/scripts/test_template_import_lifecycle.py`,
     `StatePort-Source/scripts/test_actual_template_import_reuse.py`,
     `StatePort-Source/scripts/test_agent_file_change_proposals.py`,
     `StatePort-Source/scripts/test_template_lifecycle_journey_controller.py`,
     `StatePort-Source/scripts/test_studydd_compatibility_views.py`,
     `StatePort-Source/scripts/stateport_agent_harness.py`, and
     `StatePort-Source/scripts/e2e_local/scenarios_surfaces.py` to cover `legacy`,
     `dual`, `canonical`, and split-brain conflict cases, and keep local-alpha
     source-contract tests (`StatePort-Source/scripts/test_local_alpha_source.py`,
     `apps/web/tests/canonical-source.spec.ts`) passing.
   - Run the template's cross-repo consumer contract suite against a local
     `StatePort-Source` checkout:
     `python3 scripts/test_stateport_contract.py --stateport-root /path/to/StatePort-Source`
     (exercises `template_actions.py --validate studystate`, `--action inspect`,
     `--action check`, and `TemplateAdapterRegistry().inspect()` on freshly cast
     `legacy`, `dual`, `canonical`, and split-brain conflict fixtures, plus
     canonical study-loop and rollback coverage), and verify
     `TemplateAdapterRegistry.require()` across all three layouts (`legacy`,
     `dual`, `canonical`), split-brain markers (must fail closed), and rollback
     back to `legacy`.
