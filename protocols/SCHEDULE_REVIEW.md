# SCHEDULE_REVIEW — Schedule Spaced Repetition

> **Agent action.** Add review items when evidence shows weakness.

## When To Schedule

Schedule a review when:

- answer is partial
- answer is incorrect
- answer is unclear and later resolved
- answer was repaired after a hint
- answer was correct but shaky or lucky
- the skill has not been tested in a long time and readiness may be stale

Do not schedule a review for:

- a single confident correct answer on a freshly learned skill
- a `confirmed` skill with recent strong evidence

## How To Schedule

Use `scripts/schedule_review.py` to create a machine-readable item in `reviews/REVIEW_STATE.yaml` and a human-readable mirror in `reviews/REVIEW_QUEUE.md`.

Example:

```bash
python3 scripts/schedule_review.py \
  --skill-id skill_example \
  --evidence-id ev_001 \
  --target-id target_example \
  --grade partial \
  --confidence low \
  --now "2026-06-24T18:30:00+02:00"
```

`due_at` must be a timezone-aware ISO 8601 timestamp.

## Record A Review Result

When the learner has reviewed an existing item, record the outcome. Do not
create a second item and do not edit `reviews/REVIEW_STATE.yaml` by hand.

```bash
python3 scripts/schedule_review.py \
  --review-id rev_skill_example_20260624_183000 \
  --grade correct \
  --confidence high
```

The script updates `last_reviewed_at`, `due_at`, `interval_days`, `stability`,
`difficulty`, `lapses`, and `last_result` in `reviews/REVIEW_STATE.yaml`, and
refreshes the item's block in `reviews/REVIEW_QUEUE.md`.
`select_next_study_action.py` prints this command for the item it recommends.
Pass `--max-interval-days N` when the target's deadline should cap the interval,
and `--desired-retention R` (default `0.90`, range `0.50`–`0.99`) when a tighter
or looser recall target is needed.

## Review Item Format

```markdown
- **Review ID:** R-YYYYMMDD-<target>-NNN
- **Target ID:**
- **Skill ID:**
- **Evidence ID:**
- **Prompt:**
- **Due date:**
- **Interval days:**
- **Confidence/ease:**
- **Lapse count:**
- **Last result:**
- **Mistake type:**
- **Review mode:** recall / scenario / explain / troubleshoot / choose-best
```

## Interval Guidance

The scheduler uses **FSRS-5** (Free Spaced Repetition Scheduler v5, `fsrs-rs`
v2.0.0 19-parameter default weights with linear difficulty damping
`(10 - D) / 9` and mean reversion toward `D0(Easy)`) behind
`reviews/REVIEW_STATE.yaml`. Every scheduled item tracks `stability` (days
until recall probability drops from 100% to 90%) and `difficulty` (`1.0` to
`10.0`), alongside `interval_days`, `lapses`, and `last_reviewed_at`.

StudyState `(grade, confidence)` maps to FSRS ratings:

- `wrong` / `incorrect` + `low`: **Again** (lapse) — same day (`0` days)
- `wrong` / `incorrect` + `medium` or `high`: **Again** (lapse) — `1` day
- `partial` (any confidence): **Again** (lapse) — `1` day
- `correct` + `low`: **Hard** — first schedule `1` day (`S0 ≈ 1.18d`, difficulty rises)
- `correct` + `medium`: **Good** — first schedule `3` days (`S0 ≈ 3.17d`)
- `correct` + `high`: **Easy** — first schedule `16` days (`S0 ≈ 15.69d`, capped by `--max-interval-days`)

When a review is recorded:

- Elapsed time since `last_reviewed_at` (or original creation time on the first review) determines current retrievability `R(t, S)`.
- Multi-day (`>= 1` day) correct recalls grow `stability` along the FSRS-5 recall curve: on-time and overdue recalls grow more than early reviews, **Hard** applies the hard penalty and raises difficulty, **Easy** applies the easy bonus and lowers difficulty.
- Same-day (`< 1` day) reviews apply the FSRS-5 short-term stability update instead of inflating long-term stability.
- The next interval is derived from `stability` and `--desired-retention` (default `0.90`, where `interval ≈ stability`), clamped to `[1, --max-interval-days]` (default cap `30` days).
- `partial` or `wrong` / `incorrect` is a lapse: `lapses` increments, `stability` drops to FSRS-5 post-lapse stability (never increasing), `difficulty` rises, and `interval_days` resets to `0` (`wrong` + `low`) or `1` (`wrong` + `medium`/`high`, or `partial`).
- Legacy items with `stability: null` or `difficulty: null` seed their FSRS state automatically from `interval_days` and `lapses` on their next review.

`interval_days: 0` is valid: it means due again the same day.

## Review Mode Selection

- **recall** — definition, list, or fact.
- **scenario** — application in a realistic situation.
- **explain** — why and how something works.
- **troubleshoot** — diagnose and fix a problem.
- **choose-best** — select the best option among plausible distractors.

Choose a different mode than the original evidence when possible.
