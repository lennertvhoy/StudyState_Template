# StudyState Architecture

StudyState is the human-learning member of the State template suite alongside
[ProjectState_Template](https://github.com/lennertvhoy/ProjectState_Template) and
[cognitionstate-template](https://github.com/lennertvhoy/cognitionstate-template).
See `docs/architecture.md` for the detailed script and directory map.

## Authoritative Files

- Canonical state: `state/STUDY_STATE.yaml`, `state/SKILL_MAP.yaml`, `state/LEARNER_PROFILE.yaml`, `state/STUDYSTATE_MODE.yaml`, `state/STUDYSTATE_TEMPLATE_VERSION.yaml`, `state/STATE_MANIFEST.yaml`, `state/ACTIVITY_STATE.yaml`, `reviews/REVIEW_STATE.yaml`, `sources/SOURCE_STATE.yaml`, and `targets/<id>/TARGET.yaml`.
- Append-only audit logs: `state/EVIDENCE_LOG.md`, `sessions/SESSION_LOG.md`, `reviews/REVIEW_OVERRIDES.md`, and `activities/ACTIVITY_LOG.md`.
- Contract & ownership: `AGENTS.md` (`studystate:managed` block from `core/AGENTS.studystate.md`) and `core/ownership.json` (template-only file classification).

## Derived State

- Regenerated summaries/indexes: `state/CURRENT_CONTEXT.md`, `state/EVIDENCE_INDEX.yaml`, and `sessions/SESSION_SUMMARIES.md` (via `scripts/compact_state.py`).
- Runtime-only state: `.studystate/context_pack.md` (via `scripts/build_context_pack.py`), `.studystate/state_cache.json`, and `.studystate/writer.lock` (all git-ignored), plus `state/TEMPLATE_LOCK.json` written by instance tooling.

## Evidence

- Graded answers, source freshness checks (`scripts/record_source_check.py`), and outside activities (`scripts/record_activity_result.py`) append records to `state/EVIDENCE_LOG.md` and `state/EVIDENCE_INDEX.yaml`.
- Skill readiness advances only when recorded evidence supports it; weak answers schedule FSRS-5 spaced reviews (`reviews/REVIEW_STATE.yaml`).

## Validation

- `python3 scripts/check_studystate.py` validates required files, YAML schemas, template/instance mode boundaries, source freshness, review state, and evidence references (`scripts/validate_touched_state.py` checks turn-touched IDs).
- Full template verification runs `python3 scripts/run_tests.py` and `python3 scripts/template_release.py check`. Passing validation never implies learner approval.

## Human Acceptance

- The learner owns overrides (`reviews/REVIEW_OVERRIDES.md`), study adjustments, and target selection (`AGENTS.md`); agents recommend next actions without overriding learner consent or modifying template-owned policy silently.

## Compatibility

| Aspect | Value |
|---|---|
| Supported Python | `>=3.10` (CI verified on `3.10` and `3.13`) |
| State schema version | Template `0.15.1` (`state/STUDYSTATE_TEMPLATE_VERSION.yaml`), manifest `1.4`, view `studystate.compatibility-view/v1` |
| Primary verification command | `python3 scripts/check_studystate.py` (full suite: `python3 scripts/run_tests.py`) |
| Backward-compatibility policy | Phase 2 canonical `studystate` layout with read-only legacy `studydd` marker support and one-step migration via `scripts/migrate_identifiers.py`; instances upgrade via `scripts/update_instance.py` (`docs/UPGRADING.md`). |
