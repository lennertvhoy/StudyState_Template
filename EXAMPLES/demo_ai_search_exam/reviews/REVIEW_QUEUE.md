# REVIEW_QUEUE — Spaced Repetition

> **Agent-maintained.** Add review items only when evidence shows a weak, partial, repaired, or shaky answer.

## Due now
- **Review ID:** rev_demo-search-basics_20260624_100000
- **Skill ID:** demo-search-basics
- **Evidence ID:** ev_demo_001
- **Prompt:** Describe a concrete hybrid-retrieval scenario and explain why it beats either search alone.
- **Due date:** 2026-06-25
- **Interval days:** 1

## Scheduled

- None.


## Review item format

Each review item should include:

- **Review ID:**
- **Target ID:**
- **Skill ID:**
- **Evidence ID:**
- **Prompt:**
- **Due date:**
- **Interval days:**
- **Confidence/ease:**
- **Lapse count:**
- **Last result:**
- **Mistake type:** (see `protocols/MISTAKE_TAXONOMY.md`)
- **Review mode:** recall / scenario / explain / troubleshoot / choose-best

## Rules

- Schedule a review after every partial, incorrect, unclear, repaired, or shaky answer.
- Do not schedule a review for a single confident correct answer on a fresh skill.
- First interval after a weak answer: 0 or 1 day (see `protocols/SCHEDULE_REVIEW.md`).
- Correct recall expands `stability` and `interval_days` via FSRS-5 (default 90% desired retention, capped by `--max-interval-days` or 30 days).
- Correct but low-confidence recall is scored as FSRS Hard: difficulty rises and interval growth stays conservative.
- Lapse (`wrong`, `incorrect`, or `partial`): increment the lapse count, lower FSRS stability, raise difficulty, and reset the interval to its shortest window (0 or 1 day).
- Record every completed review with `python3 scripts/schedule_review.py --review-id <id> --grade ... --confidence ...`.
- Choose a review mode that differs from the original question mode when possible.
