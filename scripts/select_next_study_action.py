#!/usr/bin/env python3
"""Recommend the next StudyState action based on current time and review state.

Usage:
    python3 scripts/select_next_study_action.py \
        --now "2026-06-25T10:00:00+02:00"

Reading the review queue keeps each item's ``status`` current (scheduled, due,
overdue). The file is rewritten only when a status actually changed, so asking
for a recommendation does not dirty the worktree.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from review_state import (
    classify_due,
    item_retrievability,
    load_yaml,
    parse_now,
    parse_timestamp,
    priority_rank,
    save_yaml,
)
from writer_lock import WriterLockError, writer_lock

ROOT = Path(__file__).resolve().parent.parent
REVIEW_STATE_PATH = ROOT / "reviews" / "REVIEW_STATE.yaml"
SKILL_MAP_PATH = ROOT / "state" / "SKILL_MAP.yaml"


def skill_label(skill_id: str, skill_map: dict) -> str:
    for skill in skill_map.get("skills") or []:
        if skill.get("id") == skill_id:
            return skill.get("label") or skill_id
    return skill_id


def sort_key(item: dict, now) -> tuple:
    """Lowest estimated retrievability first, then earliest due, then higher priority."""
    retrievability = item_retrievability(item, now)
    r_key = round(retrievability, 4) if retrievability is not None else 1.0
    due = parse_timestamp(item.get("due_at"))
    return (r_key, due.timestamp() if due else float("inf"), priority_rank(item))


def main() -> int:
    parser = argparse.ArgumentParser(description="Select the next StudyState study action")
    parser.add_argument("--now", default=None, help="ISO 8601 timestamp with timezone")
    args = parser.parse_args()

    now = parse_now(args.now)
    review_state = load_yaml(REVIEW_STATE_PATH)
    skill_map = load_yaml(SKILL_MAP_PATH)

    items = review_state.get("review_items") or []

    changed = False
    for item in items:
        status = classify_due(item, now)
        if item.get("status") != status:
            changed = True
            break
    if changed:
        try:
            with writer_lock(
                ROOT,
                owner="script:select_next_study_action.py",
                purpose="update_review_statuses",
            ):
                review_state = load_yaml(REVIEW_STATE_PATH)
                items = review_state.get("review_items") or []
                still_changed = False
                for item in items:
                    status = classify_due(item, now)
                    if item.get("status") != status:
                        item["status"] = status
                        still_changed = True
                if still_changed:
                    save_yaml(REVIEW_STATE_PATH, review_state)
        except WriterLockError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return exc.exit_code

    due = [item for item in items if item.get("status") == "due"]
    overdue = [item for item in items if item.get("status") == "overdue"]
    total_due = len(due) + len(overdue)

    if total_due == 0:
        print("StudyState recommendation: new material is allowed.")
        print("")
        print("Due reviews: 0")
        print("Overdue reviews: 0")
        print("Recommended action: continue with the active target's next question.")
        print("Reason: no reviews are currently due or overdue.")
        return 0

    # Overdue first, then lowest estimated retrievability, earliest due, highest priority.
    candidates = sorted(overdue or due, key=lambda item: sort_key(item, now))
    chosen = candidates[0]
    chosen_id = chosen.get("id", "<unknown>")
    chosen_skill = chosen.get("skill_id", "<unknown>")
    label = skill_label(chosen_skill, skill_map)
    retrievability = item_retrievability(chosen, now)

    print("StudyState recommendation: review first.")
    print("")
    print(f"Due reviews: {len(due)}")
    print(f"Overdue reviews: {len(overdue)}")
    print(f"Recommended action: review {chosen_id} ({label}) before new material.")
    if retrievability is not None and chosen.get("stability") is not None:
        stability = float(chosen["stability"])
        difficulty = chosen.get("difficulty")
        detail = f"stability {stability:.2g}d"
        if difficulty is not None:
            detail += f", difficulty {float(difficulty):.2g}/10"
        print(f"Estimated retrievability: {round(retrievability * 100)}% ({detail})")

    if overdue:
        print("Reason: this review is overdue and has weak or stale evidence.")
    else:
        print("Reason: this review is due today and spaced retrieval is the highest-retention move.")

    print("")
    print('Override allowed:')
    print('Say "override review because <reason>" and the agent must record the override.')
    print("")
    print('Recommended by StudyState: review first. You can override, but this is the highest-retention move.')
    print("")
    print(
        "After the review, record the result with: python3 scripts/schedule_review.py "
        f"--review-id {chosen_id} --grade <wrong|partial|correct> --confidence <low|medium|high>"
    )

    return 0


if __name__ == "__main__":
    sys.exit(main())
