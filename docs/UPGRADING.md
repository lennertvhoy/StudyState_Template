# Upgrading a learner instance

A learner instance is cast from the template and then lives on its own. When the
template improves, `scripts/update_instance.py` brings the instance up to date by
replacing exactly what the template owns and nothing the learner owns. It is a dry
run until you pass `--apply`, and it never commits. It keeps local edits to files the
template did not change and refuses to overwrite a file changed both upstream and
locally: a locally edited file the template has not changed since install stays in place
as `keep (edited)`, and one the template has also changed is refused unless you say you
have read the report (see [ADR-0006](adr/0006-keep-unchanged-upstream-edited-managed-files.md)).

Each release in the template's `CHANGELOG.md` states its **instance action**:

| Action | Meaning |
| --- | --- |
| `none` | Nothing to do. |
| `mechanical` | `update_instance.py` does it. |
| `semantic` | A person merges it once (for example the first conversion below). |

## Who owns what

`core/ownership.json` in the template classifies every file it ships:

| Class | What it is | What an update does |
| --- | --- | --- |
| `managed` | scripts, protocols, prompts, docs, study skills, examples, the CI workflow, the state manifest | replaced when the template changed and you have not edited it; local edits stay in place when the template did not change the file |
| `seeded` | learner state, targets, reviews, sessions, sources, `NEXT_ACTIONS.md`, issue templates, the vendored ProjectState gate and journey tool | copied once when the instance was cast; never touched again |
| `composite` | `AGENTS.md`, `state/STUDYSTATE_TEMPLATE_VERSION.yaml` | the template's block in `AGENTS.md` is replaced; the version file is merged key by key; everything else is yours |
| `template_only` | the template's own README, changelog, project definition, maintenance notes, update tools | never copied into an instance |

An instance's own `PROJECT.md`, `STATE.yaml`, `evidence/`, and `## Local rules` are never
touched. The ProjectState gate, journey tool (`scripts/projectstate_verify.py`), and contract block are updated with ProjectState's
own `projectstate_update.py`, not by this tool.

## Settle the instance's working tree first

An instance that has been in use is rarely clean, and the update will not write over
uncommitted changes; `--allow-dirty` would throw them away. Settle the tree before you
update, on the instance's own private branch:

1. **Commit the working tree; do not discard it.** A tree that sat for a while holds
   unique, non-regenerable learner records — review state, study notes, a practice log —
   that exist nowhere else. Commit them unedited, by the project's own rules, so a single
   `git reset` undoes it. Never use `--allow-dirty` instead.
2. **Expect a hand-merged manifest to conflict again.** `state/STATE_MANIFEST.yaml` is
   `managed`, so an instance that appended its own rows to it (marked `# Instance rows:`)
   always differs from the template's copy. Until the template changes that file the
   update reports `keep (edited)` and leaves it alone; the first release that ships a new
   manifest reports `REPLACE EDITED`, and `--replace-edited` then writes the template's
   copy over the instance's rows. That is expected, not a reason to skip the release:
   read the report, let the template's copy land, and re-append the instance rows from
   the commit in step 1 before you commit the update. The same happens on every later
   release that changes the manifest.
3. Only then start the update below from that settled checkout.

## Update an instance

Run the tool from the template checkout. An instance never updates itself.

1. Start the instance from a clean checkout on a private branch (see the section above):

   ```bash
   git -C /path/to/instance switch -c studystate/update
   ```

2. Dry run from the template checkout. It writes nothing:

   ```bash
   python3 scripts/update_instance.py --target /path/to/instance
   ```

3. Read the report (below) and resolve anything it refuses.
4. Apply:

   ```bash
   python3 scripts/update_instance.py --target /path/to/instance --apply
   ```

5. In the instance, read `git diff`, run `python3 scripts/check_studystate.py` and the
   instance's own checks, then commit.
   The tool never commits and never creates a branch.
6. Merge the branch when you are satisfied. Undoing an update means dropping the branch.

`--check` is a dry run that exits `1` when a change is needed, which suits automation.
`--json` prints the plan as JSON.

## Read the report

Each line is one file, or `AGENTS.md#studystate-block` for the block in `AGENTS.md`.

| Kind | Meaning |
| --- | --- |
| `add` | the template has a new file the instance lacks |
| `replace` | the file changed upstream and the instance still has exactly what the template installed |
| `REPLACE EDITED` | both the template and the instance changed the file since it was installed (three-way conflict) |
| `REPLACE UNKNOWN` | the instance has a different file, and there is no record of what the template installed (no lock entry) |
| `remove` | the template dropped the file and the instance still has it unedited |
| `keep (edited)` | a locally edited file the update keeps in place: the template has not changed it since install (the lock retains the template's digest, so a later upstream edit still triggers `REPLACE EDITED`, and `--replace-edited` leaves it untouched), or the template dropped the file while it was edited locally (it stays on disk, untracked, and the local edit wins) |
| `release` | the template moved ownership of the file out of `managed` (listed in `formerly_managed` in `core/ownership.json`); the file stays untouched on disk and is dropped from `state/TEMPLATE_LOCK.json` |

`keep (edited)` therefore means two things depending on the lock: a dropped
template file that the instance edited (it stays, untracked), or a `managed` file
the instance edited while the template left it unchanged since install. In the
second case the lock keeps the template's digest, so a later upstream change to
that file still shows `REPLACE EDITED` instead of quietly keeping a stale local
copy.

The tool knows what it installed because `create_instance.py` and every update record
the sha256 of each managed file in `state/TEMPLATE_LOCK.json`. Comparing the lock, the
instance, and the template tells an edit from a stale copy: when the instance edited a
managed file that the template did not change, `keep (edited)` leaves the local edit
in place (even if `--replace-edited` is passed for other conflicts), keeps the
template's digest in the lock so a later upstream change still refuses with
`REPLACE EDITED`, and lets `--check` exit `0` once the release is applied. Line endings
are ignored, so a Windows checkout does not look edited. When a release moves a file
from `managed` to `seeded` (for example `scripts/projectstate_verify.py`), keeping its
path in `formerly_managed` lets existing locked instances upgrade cleanly: the tool
neither refuses the stale lock entry nor deletes the file, and rewrites
`state/TEMPLATE_LOCK.json` without it.

## Refusals and flags

On any refusal the tool writes nothing, and the dry run exits `2` exactly when
`--apply` with the same flags would. A flag says you have read the report; it does
not make the change safe.

| Flag | Refused because | What the flag costs |
| --- | --- | --- |
| `--replace-edited` | `REPLACE EDITED` (changed both upstream and locally), `REPLACE UNKNOWN` files, or an edited contract block | the conflicting edits, which then survive only in Git history (unchanged-upstream `keep (edited)` files stay untouched) |
| `--allow-dirty` | a file the update would write has uncommitted changes, or Git cannot report status | uncommitted edits in those files are lost |

`--replace-edited` does not touch a file reported as `keep (edited)`: the update
writes nothing for it, so the local edit stays. The flag only takes the edits of a
file the template also changed, where keeping both versions is impossible.

Refusals without a flag, because the tool cannot make them safe: a target that is not
a StudyState instance (no `state/STUDYSTATE_MODE.yaml` or legacy `state/STUDYDD_MODE.yaml`),
is in `template` mode, is still in `legacy`, `dual`, or `mixed` layout (run
`scripts/migrate_identifiers.py` first), has drifted canonical vs legacy markers, or is the
template itself; a symlink in the target; an `AGENTS.md` with CR or CRLF line endings
(convert it to LF so local text can be kept byte for byte), with malformed markers, or
with no StudyState block (see "Convert an older instance"); and a template with a file
that `core/ownership.json` does not classify.

The dirty-tree guard applies only when the update would write something, so a second
`--check` right after an uncommitted `--apply` simply says there is nothing left to do.

`update_instance.py --apply` also refuses when an active or stale single-writer lock is
present (reported during dry run; inspect with `scripts/writer_lock.py status`, release
the active session or clear a stale lock with `scripts/writer_lock.py break-stale`, see
`protocols/SINGLE_WRITER_POLICY.md`).

## What it touches

It replaces the `managed` files, the StudyState block in `AGENTS.md`, and merges
`state/STUDYSTATE_TEMPLATE_VERSION.yaml` (template version, last upgrade, and one
`upgrade_history` entry; the comments and the creation origin stay). When an apply only
releases reclassified lock entries at the same template version,
the template-version file is left untouched so no identical-version
`upgrade_history` entry is recorded. It then refreshes
`state/TEMPLATE_LOCK.json`. It does not run the instance's checks or judge the result;
steps 5 and 6 are yours.

## Migrate legacy or dual `studydd` markers (0.15.0 semantic step)

Instances cast before 0.15.0 still carry legacy `state/STUDYDD_MODE.yaml` and
`state/STUDYDD_TEMPLATE_VERSION.yaml` markers (`legacy` layout pre-0.14.0, or `dual`
layout in 0.14.0). Release 0.15.0 retires the legacy aliases and requires `canonical`
layout before mechanical updates run. Migrate once in one step with
`scripts/migrate_identifiers.py`:

```bash
python3 scripts/migrate_identifiers.py --target /path/to/instance          # dry run (-> canonical)
python3 scripts/migrate_identifiers.py --target /path/to/instance --apply  # apply canonical layout
```

Review `git diff`, validate with `python3 scripts/check_studystate.py`, commit, and then
run `scripts/update_instance.py --target /path/to/instance --apply` to update managed
files and remove retired shims. See `docs/naming-and-compatibility.md` for details on
`canonical`, `dual`, and read-only `legacy` layouts.

`--apply` writes each file atomically (a temporary file renamed over the original) and
writes the lock last, so an interrupted run is finished by running `--apply` again.

## Convert an older instance (once)

An instance cast before 0.12.0 has no `studystate:managed` block in `AGENTS.md` and no
lock, so `update_instance.py` refuses it. This is the one semantic step; every release
after it is mechanical.

1. On a private branch, convert the instance's `AGENTS.md` from the template checkout
   with `scripts/convert_legacy_agents.py` (dry run first, `--diff` to inspect, `--output`
   to save elsewhere, `--apply` to write in place):

   ```bash
   python3 scripts/convert_legacy_agents.py --target /path/to/instance --diff
   python3 scripts/convert_legacy_agents.py --target /path/to/instance --apply
   ```

   The tool preserves any leading YAML frontmatter and `projectstate:managed` block byte
   for byte, injects `core/AGENTS.studystate.md` with the template's current `release=`
   marker, strips superseded pre-0.12.0 template boilerplate, and keeps every
   instance-specific section and inline local rule under `## Local rules` and
   `## Owner directives`. Review `git diff AGENTS.md` and trim any superseded legacy notes
   you no longer need.

2. If you prefer to merge `AGENTS.md` by hand instead of running the helper, copy the
   template's `core/AGENTS.studystate.md` between these markers, using the template's
   current version for `release=`, and keep only learner- or repository-specific text
   under `## Local rules` and `## Owner directives` (leaving any ProjectState v6 block
   above untouched):

   ```text
   <!-- studystate:managed:start release=<current-version> -->
   ...contents of core/AGENTS.studystate.md...
   <!-- studystate:managed:end -->
   ```
3. Run the dry run. Every template-owned file that differs from the template shows as
   `REPLACE UNKNOWN`, because there is no lock yet.
4. Read that list. A file the instance customized is the instance's decision to make:
   - a change that is generic belongs upstream, in the template;
   - a change that is specific to this learner belongs outside template-owned files
     (in `targets/`, `state/`, `## Local rules`, or a script of its own name);
   - anything else is dropped by the update.
5. When the list holds only differences you are happy to lose, apply with `--replace-edited`.
   The tool writes the lock, and later updates tell edits from stale copies.

An instance that has diverged heavily from the template, with many edited scripts, is a
fork in practice. Reconcile it by hand once, following step 4, before relying on
mechanical updates; replacing a customized validator wholesale would be the wrong
outcome, and the refusals exist to stop it.

## Truth at handoff

Report separately: what the template checkout contained (version and commit), what was
changed in the instance's working tree, the instance's own validation result, and whether
anything was committed or pushed. A local update is complete without being pushed; say so.
