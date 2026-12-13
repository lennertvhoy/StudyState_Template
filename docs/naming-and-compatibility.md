# Naming and Compatibility

StudyState is the public name of this learning application and template. It
was formerly called **StudyDD**. This aligns the template with the StatePort
naming framework (`StatePort/docs/NAMING.md`):

- **StudyState** — public product/template name (this repo).
- **StateSpec** — public name of the portable application specification
  formerly called StateDD.
- **State-Centric Engineering (SCE)** — the engineering method.
- **Stateware** — the software category: durable, inspectable state and
  governed lifecycle contracts form the application boundary; agents and
  models are opinionated execution providers.

## What changed in 0.11.0 (public naming)

- The GitHub repository was renamed from `lennertvhoy/StudyDD_Template` to
  `lennertvhoy/StudyState_Template`. GitHub redirects the old URL, so existing
  clones and recorded origins keep working.
- Public prose (README, AGENTS.md, protocols, prompts, docs, script output)
  uses StudyState.
- New learner instances record
  `https://github.com/lennertvhoy/StudyState_Template.git` as their template
  origin.

## Machine-identifier migration (Phase 1 in 0.14.0, Phase 2 in 0.15.0)

Following StatePort's compatibility strategy
(`additive_aliases_before_physical_renames`), release **0.14.0** introduced
canonical `studystate` machine identifiers alongside `studydd` compatibility
aliases. After StatePort landed dual-read support on `main` and active
instances migrated, release **0.15.0** completed Phase 2 by retiring the
template-shipped legacy aliases while retaining read-only `legacy` marker
reading and one-step migration in `scripts/migrate_identifiers.py`.

| Canonical identifier (0.15.0+) | Retired legacy alias | Role | 0.15.0 status |
| --- | --- | --- | --- |
| `state/STUDYSTATE_MODE.yaml` | state/STUDYDD_MODE.yaml | mode marker file | Canonical only in template & new casts; read-only legacy fallback |
| `state/STUDYSTATE_TEMPLATE_VERSION.yaml` | state/STUDYDD_TEMPLATE_VERSION.yaml | template version tracking | Canonical only in template & new casts; read-only legacy fallback |
| `.studystate/context_pack.md`, `.studystate/state_cache.json`, `.studystate/writer.lock` | .studydd/* | generated runtime state | `.studystate/` only (no `.studydd/` write mirror) |
| `scripts/check_studystate.py` | check_studydd.py | repo health gate | Canonical script only (validates `canonical`, `dual`, and read-only `legacy`) |
| `scripts/setup_studystate.py` | setup_studydd.py | setup helper | Canonical script only |
| `docs/studystate-principles.md` | studydd-principles.md | principles reference | Canonical doc only |
| `studystate.compatibility-view/v1` | studydd.compatibility-view/v1 | persisted compat-view schema ID | Canonical schema ID only |
| `studystate-agent@example.invalid` | studydd-agent@example.invalid | placeholder Git email | Canonical placeholder only |

### Supported layouts

`scripts/studystate_paths.py` recognizes three clean layouts:

1. **`canonical`** (0.15.0+ default) — only `state/STUDYSTATE_MODE.yaml` and
   `state/STUDYSTATE_TEMPLATE_VERSION.yaml` exist, and runtime state lives in
   `.studystate/`. Required by `init_learner.py` and `update_instance.py`.
2. **`dual`** (0.14.0 transition layout) — both `state/STUDYSTATE_*.yaml` and
   `state/STUDYDD_*.yaml` exist. Any divergence fails validation and blocks
   migrations (split-brain guard). Migrate to `canonical` in one step before
   updating to 0.15.0+.
3. **`legacy`** (pre-0.14.0 read-only) — only `state/STUDYDD_MODE.yaml` and
   `state/STUDYDD_TEMPLATE_VERSION.yaml` exist. Remains readable, validatable
   by `scripts/check_studystate.py`, and migratable in one step via
   `scripts/migrate_identifiers.py`.

### Migrating an older instance

Use `scripts/migrate_identifiers.py` (dry run by default, atomic writes,
refuses dirty trees or split-brain markers, never touches learner content):

```bash
# 1. Inspect / dry run (legacy or dual -> canonical)
python3 scripts/migrate_identifiers.py --target /path/to/instance

# 2. Apply canonical layout (0.15.0+ default)
python3 scripts/migrate_identifiers.py --target /path/to/instance --apply

# Optional emergency rollback back to legacy (preserves all edits & upgrade history)
python3 scripts/migrate_identifiers.py --target /path/to/instance --rollback          # dry run
python3 scripts/migrate_identifiers.py --target /path/to/instance --rollback --apply
```

After any migration or rollback, review `git diff` and validate with
`python3 scripts/check_studystate.py`.

### Phase 2 retirement gate

Phase 2 alias retirement completed in `0.15.0` once:

1. StatePort landed the coordinated dual-read changes listed in
   [`docs/stateport-integration.md`](stateport-integration.md); and
2. Existing learner instances migrated and verified clean validation.

`scripts/check_phase2_readiness.py` remains as a read-only regression guard
verifying `layout=canonical` and `template.legacy-artifacts: none`.

## Compatibility rules for agents

1. Prose should say StudyState and reference canonical `studystate` scripts
   and paths (`scripts/check_studystate.py`, `state/STUDYSTATE_MODE.yaml`,
   `.studystate/context_pack.md`), mentioning legacy markers only where
   read-only migration of pre-0.15.0 instances or StatePort matters.
2. Template-mode detection accepts both remote names:
   `StudyState_Template` (canonical) and `StudyDD_Template` (legacy alias).
3. On an unmigrated `dual` instance, never edit one half of a marker pair
   without updating the other; migrate to `canonical` first with
   `scripts/migrate_identifiers.py`.
4. Never use symlinks for marker files: Windows checkouts and StatePort's
   `template_actions.py` require regular files.
