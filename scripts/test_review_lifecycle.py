#!/usr/bin/env python3
"""Tests for the FSRS-5 review lifecycle: schedule, review, reschedule, select.

Covers FSRS-5 math invariants, spacing/early/overdue/same-day stability updates,
difficulty bounds, desired retention and interval caps, lapse resets, legacy
null-state migration, retrievability-first selection, the REVIEW_QUEUE.md mirror,
validator checks on stability/difficulty and 0-day intervals, comment-preserving
YAML writes, and the selector's no-churn read.
"""

from __future__ import annotations

import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import review_state as rs  # noqa: E402
import schedule_review as sr  # noqa: E402
import testkit  # noqa: E402

NOW = datetime(2026, 10, 7, 10, 0, tzinfo=timezone.utc)

QUEUE = (
    "# REVIEW_QUEUE\n\n## Due now\n\n- None.\n\n## Scheduled\n\n- None.\n\n"
    "## Rules\n\n- Keep this section.\n"
)


def test_fsrs_mathematical_invariants() -> None:
    assert rs.fsrs_retrievability(0.0, 5.0) == 1.0
    assert math.isclose(rs.fsrs_retrievability(10.0, 10.0), 0.90, rel_tol=1e-9)
    assert math.isclose(rs.fsrs_interval(10.0, 0.90), 10.0, rel_tol=1e-9)
    assert rs.fsrs_interval(10.0, 0.95) < rs.fsrs_interval(10.0, 0.90) < rs.fsrs_interval(10.0, 0.85)

    stabilities = [rs.fsrs_initial_stability(r) for r in (1, 2, 3, 4)]
    difficulties = [rs.fsrs_initial_difficulty(r) for r in (1, 2, 3, 4)]
    assert stabilities == sorted(stabilities) and len(set(stabilities)) == 4
    assert difficulties == sorted(difficulties, reverse=True)
    assert all(1.0 <= d <= 10.0 for d in difficulties)


def test_fsrs5_matches_fsrs_rs_v2_reference_vectors() -> None:
    """Verify exact parity with open-spaced-repetition/fsrs-rs v2.0.0 unit tests."""
    expected_d = [6.607035, 5.7994337, 4.9918327, 4.1842318]
    for rating, exp in zip((1, 2, 3, 4), expected_d):
        got = rs.fsrs_next_difficulty(5.0, rating)
        assert math.isclose(got, exp, rel_tol=1e-5), f"rating={rating}: got {got}, expected {exp}"

    expected_recall = [25.77614, 14.121894, 60.40441, 208.97597]
    expected_forget = [1.7028502, 1.9798818, 2.3759942, 2.8885393]
    expected_short = [2.5051427, 4.199207, 7.038856, 11.798775]
    for d, r, rating, exp_rec, exp_fgt, exp_st in zip(
        (1.0, 2.0, 3.0, 4.0),
        (0.9, 0.8, 0.7, 0.6),
        (1, 2, 3, 4),
        expected_recall,
        expected_forget,
        expected_short,
    ):
        assert math.isclose(rs.fsrs_recall_stability(d, 5.0, r, rating), exp_rec, rel_tol=1e-5)
        assert math.isclose(rs.fsrs_forget_stability(d, 5.0, r), exp_fgt, rel_tol=1e-5)
        assert math.isclose(rs.fsrs_short_term_stability(5.0, rating), exp_st, rel_tol=1e-5)


def test_first_schedule_intervals_and_state_match_policy() -> None:
    assert rs.compute_interval("wrong", "low") == 0
    assert rs.compute_interval("wrong", "high") == 1
    assert rs.compute_interval("partial", "low") == 1
    assert rs.compute_interval("partial", "high") == 1
    assert rs.compute_interval("correct", "low") == 1
    assert rs.compute_interval("correct", "medium") == 3
    assert rs.compute_interval("correct", "high") == 16
    assert rs.compute_interval("correct", "high", lapses=1) == 1

    iv, s, d = rs.initial_review_state("partial", "medium")
    assert iv == 1 and s > 0 and 1.0 <= d <= 10.0


def test_spacing_effect_early_on_time_and_overdue() -> None:
    def run_review(elapsed_days: float) -> dict:
        item = {
            "id": "r",
            "interval_days": 5,
            "stability": 5.0,
            "difficulty": 5.3,
            "lapses": 0,
            "last_reviewed_at": NOW.isoformat(),
            "due_at": (NOW + timedelta(days=5)).isoformat(),
        }
        return rs.record_review_result(item, "correct", "medium", NOW + timedelta(days=elapsed_days))

    early = run_review(1.5)
    on_time = run_review(5.0)
    overdue = run_review(12.0)
    assert early["stability"] < on_time["stability"] < overdue["stability"], (
        "FSRS spacing effect: early < on-time < overdue recall stability"
    )
    assert early["interval_days"] <= on_time["interval_days"] <= overdue["interval_days"]


def test_same_day_review_uses_short_term_stability() -> None:
    item = {
        "id": "r",
        "interval_days": 0,
        "stability": rs.fsrs_initial_stability(rs.RATING_AGAIN),
        "difficulty": rs.fsrs_initial_difficulty(rs.RATING_AGAIN),
        "lapses": 0,
        "due_at": NOW.isoformat(),
    }
    rs.record_review_result(item, "correct", "medium", NOW + timedelta(hours=2))
    assert item["interval_days"] == 1
    assert item["stability"] > rs.fsrs_initial_stability(rs.RATING_AGAIN)
    assert item["stability"] < 2.0, "same-day recall grows modestly, not like a multi-day review"


def test_confidence_scales_growth_and_difficulty() -> None:
    base = {
        "id": "r",
        "interval_days": 4,
        "stability": 4.0,
        "difficulty": 5.5,
        "lapses": 0,
        "last_reviewed_at": NOW.isoformat(),
        "due_at": (NOW + timedelta(days=4)).isoformat(),
    }
    t_due = NOW + timedelta(days=4)
    hard = rs.record_review_result(dict(base), "correct", "low", t_due)
    good = rs.record_review_result(dict(base), "correct", "medium", t_due)
    easy = rs.record_review_result(dict(base), "correct", "high", t_due)

    assert hard["stability"] < good["stability"] < easy["stability"]
    assert hard["difficulty"] > base["difficulty"] > easy["difficulty"]
    assert all(1.0 <= x["difficulty"] <= 10.0 for x in (hard, good, easy))


def test_correct_recall_grows_up_to_cap_and_respects_retention() -> None:
    item = {
        "id": "r",
        "interval_days": 4,
        "stability": 4.0,
        "difficulty": 5.0,
        "lapses": 0,
        "last_reviewed_at": NOW.isoformat(),
        "due_at": (NOW + timedelta(days=4)).isoformat(),
    }
    t = NOW + timedelta(days=4)
    rs.record_review_result(item, "correct", "high", t)
    assert item["interval_days"] == 30, "default expansion is capped at 30 days"

    tighter = dict(item)
    rs.record_review_result(tighter, "correct", "medium", t + timedelta(days=30), max_interval_days=10)
    assert tighter["interval_days"] == 10, "a caller-supplied cap (for example a deadline) wins"
    assert tighter["due_at"] == (t + timedelta(days=40)).isoformat()

    high_ret = rs.record_review_result(
        {
            "id": "r",
            "interval_days": 4,
            "stability": 4.0,
            "difficulty": 5.5,
            "lapses": 0,
            "last_reviewed_at": NOW.isoformat(),
            "due_at": (NOW + timedelta(days=4)).isoformat(),
        },
        "correct",
        "medium",
        t,
        desired_retention=0.95,
    )
    default_ret = rs.record_review_result(
        {
            "id": "r",
            "interval_days": 4,
            "stability": 4.0,
            "difficulty": 5.5,
            "lapses": 0,
            "last_reviewed_at": NOW.isoformat(),
            "due_at": (NOW + timedelta(days=4)).isoformat(),
        },
        "correct",
        "medium",
        t,
        desired_retention=0.90,
    )
    assert high_ret["interval_days"] < default_ret["interval_days"]


def test_lapse_resets_interval_reduces_stability_and_recovers() -> None:
    item = {
        "id": "r",
        "interval_days": 14,
        "stability": 14.0,
        "difficulty": 5.0,
        "lapses": 0,
        "last_reviewed_at": NOW.isoformat(),
        "due_at": (NOW + timedelta(days=14)).isoformat(),
    }
    t1 = NOW + timedelta(days=14)
    rs.record_review_result(item, "partial", "medium", t1)
    assert (item["interval_days"], item["lapses"]) == (1, 1)
    assert 0 < item["stability"] < 14.0, "a lapse reduces stability"
    assert item["difficulty"] > 5.0, "a lapse raises difficulty"

    s_after_first_lapse = item["stability"]
    t2 = t1 + timedelta(days=1)
    rs.record_review_result(item, "wrong", "low", t2)
    assert (item["interval_days"], item["lapses"]) == (0, 2), "wrong + low confidence is due again today"
    assert item["stability"] <= s_after_first_lapse, "a second lapse never increases stability"

    t3 = t2 + timedelta(hours=3)
    rs.record_review_result(item, "correct", "medium", t3)
    assert item["interval_days"] >= 1
    t4 = t3 + timedelta(days=item["interval_days"])
    prev_s = item["stability"]
    rs.record_review_result(item, "correct", "high", t4)
    assert item["stability"] > prev_s, "past lapses do not cap later FSRS recovery"
    assert item["lapses"] == 2, "a correct review does not erase the lapse history"


def test_legacy_item_with_null_fsrs_fields_migrates_seamlessly() -> None:
    legacy = {
        "id": "rev_legacy",
        "interval_days": 4,
        "stability": None,
        "difficulty": None,
        "lapses": 1,
        "last_reviewed_at": NOW.isoformat(),
        "due_at": (NOW + timedelta(days=4)).isoformat(),
    }
    rs.record_review_result(legacy, "correct", "medium", NOW + timedelta(days=4))
    assert isinstance(legacy["stability"], float) and legacy["stability"] > 4.0
    assert isinstance(legacy["difficulty"], float) and 1.0 <= legacy["difficulty"] <= 10.0
    assert legacy["interval_days"] > 4

    legacy_zero = {
        "id": "rev_legacy_zero",
        "interval_days": 0,
        "stability": None,
        "difficulty": None,
        "lapses": 0,
        "due_at": NOW.isoformat(),
    }
    r_zero = rs.item_retrievability(legacy_zero, NOW + timedelta(days=2))
    assert r_zero is not None and r_zero < 0.75, "legacy 0-day item still has finite decaying retrievability"


def test_queue_insertion_keeps_items_under_scheduled() -> None:
    text = sr.add_to_queue_text(QUEUE, "rev_a", "skill_a", "ev_1", "2026-10-08T10:00:00+00:00", 1, "Prompt A")
    text = sr.add_to_queue_text(text, "rev_b", "skill_b", None, "2026-10-09T10:00:00+00:00", 2, "Prompt B")
    scheduled = text.index("## Scheduled")
    rules = text.index("## Rules")
    assert scheduled < text.index("rev_a") < text.index("rev_b") < rules, "both items sit inside ## Scheduled"
    assert "- None." in text[: scheduled], "the Due now placeholder is untouched"
    assert text.count("- None.") == 1, "the Scheduled placeholder is replaced by the first item"
    assert "- Keep this section." in text[rules:]


def test_queue_mirror_updates_after_a_review() -> None:
    text = sr.add_to_queue_text(QUEUE, "rev_a", "skill_a", "ev_1", "2026-10-08T10:00:00+00:00", 1, "Prompt A")
    text = sr.add_to_queue_text(text, "rev_b", "skill_b", None, "2026-10-09T10:00:00+00:00", 2, "Prompt B")
    item = {
        "id": "rev_a",
        "interval_days": 1,
        "stability": 0.4026,
        "difficulty": 7.1949,
        "lapses": 0,
        "due_at": "2026-10-08T10:00:00+00:00",
    }
    rs.record_review_result(item, "correct", "medium", NOW + timedelta(days=1))
    updated = rs.update_queue_entry(text, item)
    block_a = updated[updated.index("rev_a"): updated.index("rev_b")]
    assert f"- **Due date:** {item['due_at'][:10]}" in block_a
    assert f"- **Interval days:** {item['interval_days']}" in block_a
    assert "- **Last result:** correct" in block_a
    block_b = updated[updated.index("rev_b"): updated.index("## Rules")]
    assert "- **Due date:** 2026-10-09" in block_b, "other items are untouched"
    assert "- **Last result:" not in block_b
    assert rs.update_queue_entry(text, {"id": "rev_missing", "interval_days": 1}) == text


def test_yaml_header_comments_survive_a_rewrite() -> None:
    with testkit.tempdir("studystate-yaml-") as tmp:
        path = Path(tmp) / "state.yaml"
        path.write_text("---\n# Header line one\n# Header line two\n\nreview_items: []\n", encoding="utf-8")
        rs.save_yaml(path, {"review_items": [{"id": "a"}]})
        text = path.read_text(encoding="utf-8")
        assert text.startswith("# Header line one\n# Header line two\n")
        assert rs.load_yaml(path) == {"review_items": [{"id": "a"}]}


def test_zero_day_review_is_valid_state_end_to_end() -> None:
    """Regression: wrong + low confidence produced interval_days 0, which the validator rejected."""
    with testkit.tempdir("studystate-review-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        testkit.script("check_studystate.py", cwd=inst)

        out = testkit.script(
            "schedule_review.py", "--skill-id", testkit.SKILL_ID, "--evidence-id", testkit.EVIDENCE_ID,
            "--target-id", testkit.TARGET_ID, "--grade", "wrong", "--confidence", "low",
            "--now", "2026-10-07T10:00:00+00:00", cwd=inst,
        ).stdout
        assert "interval_days: 0" in out and "stability:" in out and "difficulty:" in out
        review_id = f"rev_{testkit.SKILL_ID}_20261007_100000"
        result = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert result.returncode == 0, result.stdout + result.stderr

        # Same-day review: due immediately, and the selector says review first.
        selected = testkit.script("select_next_study_action.py", "--now", "2026-10-07T10:00:00+00:00", cwd=inst).stdout
        assert "review first" in selected and review_id in selected
        assert "Estimated retrievability:" in selected
        assert "--review-id " + review_id in selected, "the selector names the command that closes the loop"


def test_full_review_cycle_end_to_end() -> None:
    with testkit.tempdir("studystate-review-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        review_path = inst / "reviews" / "REVIEW_STATE.yaml"
        schema_doc = "# Machine-readable review state for StudyState."
        assert schema_doc in review_path.read_text(encoding="utf-8"), "the template documents its schema in the file"

        t0 = datetime(2026, 10, 7, 10, 0, tzinfo=timezone.utc)
        testkit.script(
            "schedule_review.py", "--skill-id", testkit.SKILL_ID, "--evidence-id", testkit.EVIDENCE_ID,
            "--grade", "partial", "--confidence", "medium", "--now", t0.isoformat(), cwd=inst,
        )
        review_id = f"rev_{testkit.SKILL_ID}_20261007_100000"
        initial = testkit.load_yaml(review_path)["review_items"][0]
        assert initial["stability"] > 0 and 1.0 <= initial["difficulty"] <= 10.0

        # A recommendation that changes nothing must not rewrite the file.
        before = review_path.read_bytes()
        testkit.script("select_next_study_action.py", "--now", (t0 + timedelta(hours=2)).isoformat(), cwd=inst)
        assert review_path.read_bytes() == before, "reading must not dirty the worktree"

        # Due tomorrow: the selector refreshes status once and the file then changes.
        t_review = t0 + timedelta(days=1, minutes=30)
        testkit.script("select_next_study_action.py", "--now", t_review.isoformat(), cwd=inst)
        assert testkit.load_yaml(review_path)["review_items"][0]["status"] == "due"

        # Successive on-time correct recalls grow stability and intervals via FSRS-5.
        prev_interval = initial["interval_days"]
        prev_stability = initial["stability"]
        for _ in range(3):
            testkit.script(
                "schedule_review.py", "--review-id", review_id, "--grade", "correct", "--confidence", "medium",
                "--now", t_review.isoformat(), cwd=inst,
            )
            item = testkit.load_yaml(review_path)["review_items"][0]
            assert item["stability"] > prev_stability, item
            assert item["interval_days"] > prev_interval, item
            prev_interval = item["interval_days"]
            prev_stability = item["stability"]
            t_review = t_review + timedelta(days=item["interval_days"])

        assert item["lapses"] == 0 and item["last_result"] == "correct" and item["status"] == "scheduled"

        queue = (inst / "reviews" / "REVIEW_QUEUE.md").read_text(encoding="utf-8")
        assert f"- **Interval days:** {item['interval_days']}" in queue and "- **Last result:** correct" in queue
        assert queue.index(review_id) < queue.index("## Review item format"), "the item stays under Scheduled"

        # A lapse resets interval to 1 day, lowers stability, increments lapses, and validates.
        testkit.script(
            "schedule_review.py", "--review-id", review_id, "--grade", "wrong", "--confidence", "high",
            "--now", t_review.isoformat(), cwd=inst,
        )
        lapsed = testkit.load_yaml(review_path)["review_items"][0]
        assert (lapsed["interval_days"], lapsed["lapses"]) == (1, 1)
        assert lapsed["stability"] < prev_stability
        assert schema_doc in review_path.read_text(encoding="utf-8"), "the schema documentation survives rewrites"
        result = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert result.returncode == 0, result.stdout + result.stderr


def test_selector_prioritizes_lowest_retrievability_among_overdue() -> None:
    with testkit.tempdir("studystate-select-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        review_path = inst / "reviews" / "REVIEW_STATE.yaml"
        now = datetime(2026, 10, 20, 10, 0, tzinfo=timezone.utc)
        # Item A has high stability (20d) and is 3 days overdue -> high retrievability (~89%).
        # Item B has low stability (1d) and is 2 days overdue -> much lower retrievability (~76%).
        rs.save_yaml(
            review_path,
            {
                "review_items": [
                    {
                        "id": "rev_stable_older",
                        "skill_id": testkit.SKILL_ID,
                        "evidence_id": testkit.EVIDENCE_ID,
                        "target_id": testkit.TARGET_ID,
                        "due_at": (now - timedelta(days=3)).isoformat(),
                        "last_reviewed_at": (now - timedelta(days=23)).isoformat(),
                        "interval_days": 20,
                        "stability": 20.0,
                        "difficulty": 4.0,
                        "lapses": 0,
                        "priority": "normal",
                        "status": "scheduled",
                        "source": "missed_question",
                        "override_count": 0,
                    },
                    {
                        "id": "rev_fragile_fresher",
                        "skill_id": testkit.SKILL_ID,
                        "evidence_id": testkit.EVIDENCE_ID,
                        "target_id": testkit.TARGET_ID,
                        "due_at": (now - timedelta(days=2)).isoformat(),
                        "last_reviewed_at": (now - timedelta(days=3)).isoformat(),
                        "interval_days": 1,
                        "stability": 1.0,
                        "difficulty": 7.2,
                        "lapses": 1,
                        "priority": "normal",
                        "status": "scheduled",
                        "source": "missed_question",
                        "override_count": 0,
                    },
                ]
            },
        )
        out = testkit.script("select_next_study_action.py", "--now", now.isoformat(), cwd=inst).stdout
        assert "review rev_fragile_fresher" in out, f"expected lowest-retrievability item first:\n{out}"


def test_validator_checks_fsrs_stability_and_difficulty_bounds() -> None:
    with testkit.tempdir("studystate-val-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        review_path = inst / "reviews" / "REVIEW_STATE.yaml"
        base_item = {
            "id": "rev_bounds",
            "skill_id": testkit.SKILL_ID,
            "evidence_id": testkit.EVIDENCE_ID,
            "target_id": testkit.TARGET_ID,
            "due_at": "2026-10-08T10:00:00+00:00",
            "last_reviewed_at": None,
            "interval_days": 1,
            "stability": None,
            "difficulty": None,
            "lapses": 0,
            "priority": "normal",
            "status": "scheduled",
            "source": "missed_question",
            "override_count": 0,
        }
        # Legacy null values remain valid.
        rs.save_yaml(review_path, {"review_items": [dict(base_item)]})
        assert testkit.script("check_studystate.py", cwd=inst, check=False).returncode == 0

        # Non-positive stability is rejected.
        bad_s = dict(base_item, stability=0)
        rs.save_yaml(review_path, {"review_items": [bad_s]})
        res_s = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert res_s.returncode == 1 and "stability" in res_s.stdout

        # Out-of-range difficulty is rejected.
        bad_d = dict(base_item, stability=2.0, difficulty=12.5)
        rs.save_yaml(review_path, {"review_items": [bad_d]})
        res_d = testkit.script("check_studystate.py", cwd=inst, check=False)
        assert res_d.returncode == 1 and "difficulty" in res_d.stdout


def test_cli_rejects_ambiguous_unknown_and_bad_retention_requests() -> None:
    with testkit.tempdir("studystate-review-") as tmp:
        inst = testkit.make_learner_instance(Path(tmp))
        both = testkit.script(
            "schedule_review.py", "--skill-id", "a", "--review-id", "b", "--grade", "correct", "--confidence", "low",
            cwd=inst, check=False,
        )
        assert both.returncode == 2
        neither = testkit.script("schedule_review.py", "--grade", "correct", "--confidence", "low", cwd=inst, check=False)
        assert neither.returncode == 2
        bad_ret = testkit.script(
            "schedule_review.py", "--skill-id", "a", "--grade", "partial", "--confidence", "low",
            "--desired-retention", "1.2", cwd=inst, check=False,
        )
        assert bad_ret.returncode == 2
        missing = testkit.script(
            "schedule_review.py", "--review-id", "rev_nope", "--grade", "correct", "--confidence", "low",
            cwd=inst, check=False,
        )
        assert missing.returncode == 1 and "no review item" in missing.stdout


def main() -> int:
    tests = [
        test_fsrs_mathematical_invariants,
        test_fsrs5_matches_fsrs_rs_v2_reference_vectors,
        test_first_schedule_intervals_and_state_match_policy,
        test_spacing_effect_early_on_time_and_overdue,
        test_same_day_review_uses_short_term_stability,
        test_confidence_scales_growth_and_difficulty,
        test_correct_recall_grows_up_to_cap_and_respects_retention,
        test_lapse_resets_interval_reduces_stability_and_recovers,
        test_legacy_item_with_null_fsrs_fields_migrates_seamlessly,
        test_queue_insertion_keeps_items_under_scheduled,
        test_queue_mirror_updates_after_a_review,
        test_yaml_header_comments_survive_a_rewrite,
        test_zero_day_review_is_valid_state_end_to_end,
        test_full_review_cycle_end_to_end,
        test_selector_prioritizes_lowest_retrievability_among_overdue,
        test_validator_checks_fsrs_stability_and_difficulty_bounds,
        test_cli_rejects_ambiguous_unknown_and_bad_retention_requests,
    ]
    failed: list[tuple[str, BaseException]] = []
    for test in tests:
        print(f"Running {test.__name__}...")
        try:
            test()
            print("  passed")
        except BaseException as exc:  # noqa: BLE001 - report every failure, then exit non-zero
            print(f"  failed: {exc}")
            failed.append((test.__name__, exc))
    if failed:
        print("\nFailed tests:")
        for name, exc in failed:
            print(f"  - {name}: {exc}")
        return 1
    print("\nAll review lifecycle tests passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
