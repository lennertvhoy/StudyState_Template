"""Shared review-state helpers and FSRS-5 scheduler for StudyState.

``scripts/schedule_review.py`` writes review items and
``scripts/select_next_study_action.py`` reads them. Both need the same time
parsing, due classification, FSRS-5 memory model, and comment-preserving YAML
writes, so they live here once.

Algorithm (FSRS-5, ``fsrs-rs`` v2.0.0 19-parameter revision with linear
difficulty damping, pure standard library):

* Each item tracks two memory-state variables persisted in
  ``reviews/REVIEW_STATE.yaml``: ``stability`` (days until recall probability
  drops from 100% to 90%) and ``difficulty`` (clamped to ``[1.0, 10.0]``).
* StudyState ``(grade, confidence)`` pairs map to FSRS ratings:
  ``wrong``/``incorrect``/``partial`` -> ``1`` (Again, lapse),
  ``correct`` + ``low`` -> ``2`` (Hard),
  ``correct`` + ``medium`` -> ``3`` (Good),
  ``correct`` + ``high`` -> ``4`` (Easy).
* On a review, actual elapsed time determines retrievability ``R(t, S)``.
  Same-day reviews (``elapsed_days < 1``) use FSRS-5 short-term stability;
  multi-day reviews use FSRS-5 recall or post-lapse stability.
* Lapses (``wrong``, ``incorrect``, ``partial``) increment ``lapses``, reduce
  stability, raise difficulty, and reset ``interval_days`` to the shortest
  remediation window (``0`` for ``wrong`` + ``low``, ``1`` otherwise).
* Legacy items with ``stability: null`` or ``difficulty: null`` seed FSRS
  state automatically from ``interval_days`` and ``lapses`` on their next
  review.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timedelta

from state_io import load_yaml, parse_now, parse_timestamp, save_yaml

__all__ = [
    "DEFAULT_DESIRED_RETENTION",
    "DEFAULT_MAX_INTERVAL_DAYS",
    "FSRS_DECAY",
    "FSRS_FACTOR",
    "FSRS_WEIGHTS",
    "LAPSE_GRADES",
    "MAX_DIFFICULTY",
    "MIN_DIFFICULTY",
    "MIN_STABILITY",
    "RATING_AGAIN",
    "RATING_EASY",
    "RATING_GOOD",
    "RATING_HARD",
    "classify_due",
    "compute_interval",
    "elapsed_days_since_last_review",
    "fsrs_forget_stability",
    "fsrs_initial_difficulty",
    "fsrs_initial_stability",
    "fsrs_interval",
    "fsrs_next_difficulty",
    "fsrs_recall_stability",
    "fsrs_retrievability",
    "fsrs_short_term_stability",
    "grade_confidence_to_rating",
    "initial_review_state",
    "item_retrievability",
    "load_yaml",
    "next_interval",
    "parse_now",
    "parse_timestamp",
    "priority_rank",
    "record_review_result",
    "save_yaml",
    "update_queue_entry",
]

DEFAULT_MAX_INTERVAL_DAYS = 30
DEFAULT_DESIRED_RETENTION = 0.90
PRIORITY_RANK = {"high": 0, "normal": 1, "low": 2}
LAPSE_GRADES = {"wrong", "incorrect", "partial"}

RATING_AGAIN = 1
RATING_HARD = 2
RATING_GOOD = 3
RATING_EASY = 4

MIN_STABILITY = 0.1
MIN_DIFFICULTY = 1.0
MAX_DIFFICULTY = 10.0

# FSRS-5 power-law forgetting curve: R(t, S) = (1 + FACTOR * t / S) ** DECAY.
# With DECAY = -0.5 and FACTOR = 19/81, R(S, S) == 0.90 exactly.
FSRS_DECAY = -0.5
FSRS_FACTOR = 19.0 / 81.0

# Published FSRS-5 default 19-parameter weights (Open Spaced Repetition,
# fsrs-rs v2.0.0 revision trained with linear difficulty damping (10 - D) / 9
# and mean reversion toward D0(Easy)).
FSRS_WEIGHTS: tuple[float, ...] = (
    0.40255,   # w0:  initial stability (Again)
    1.18385,   # w1:  initial stability (Hard)
    3.173,     # w2:  initial stability (Good)
    15.69105,  # w3:  initial stability (Easy)
    7.1949,    # w4:  initial difficulty base
    0.5345,    # w5:  initial difficulty exponent
    1.4604,    # w6:  difficulty step per rating unit
    0.0046,    # w7:  difficulty mean reversion toward D0(Easy)
    1.54575,   # w8:  recall stability growth factor
    0.1192,    # w9:  recall stability damping exponent
    1.01925,   # w10: recall retrievability factor
    1.9395,    # w11: lapse stability factor
    0.11,      # w12: lapse difficulty exponent
    0.29605,   # w13: lapse stability exponent
    2.2698,    # w14: lapse retrievability factor
    0.2315,    # w15: Hard stability penalty
    2.9898,    # w16: Easy stability bonus
    0.51655,   # w17: short-term (same-day) stability exponent scale
    0.6621,    # w18: short-term (same-day) stability offset
)


def _clamp_difficulty(value: float) -> float:
    return max(MIN_DIFFICULTY, min(MAX_DIFFICULTY, value))


def _is_valid_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(float(value))


def classify_due(item: dict, now: datetime) -> str:
    """Return completed, suspended, scheduled, due, or overdue for one item."""
    status = item.get("status")
    if status in ("completed", "suspended"):
        return status
    due_at = parse_timestamp(item.get("due_at"))
    if due_at is None:
        return "scheduled"
    if due_at <= now:
        if due_at < now - timedelta(days=1):
            return "overdue"
        return "due"
    return "scheduled"


def priority_rank(item: dict) -> int:
    return PRIORITY_RANK.get(str(item.get("priority") or "normal").lower(), 1)


def grade_confidence_to_rating(grade: str, confidence: str) -> int:
    """Map StudyState (grade, confidence) to an FSRS rating in {1, 2, 3, 4}."""
    grade_norm = grade.lower()
    conf_norm = confidence.lower()
    if grade_norm in LAPSE_GRADES:
        return RATING_AGAIN
    if grade_norm == "correct":
        if conf_norm == "low":
            return RATING_HARD
        if conf_norm == "medium":
            return RATING_GOOD
        if conf_norm == "high":
            return RATING_EASY
        return RATING_GOOD
    return RATING_AGAIN


def fsrs_initial_stability(rating: int, weights: tuple[float, ...] = FSRS_WEIGHTS) -> float:
    """FSRS-5 initial stability S0(G) in days."""
    if rating not in (RATING_AGAIN, RATING_HARD, RATING_GOOD, RATING_EASY):
        raise ValueError(f"FSRS rating must be 1..4, got {rating!r}")
    return max(MIN_STABILITY, weights[rating - 1])


def fsrs_initial_difficulty(rating: int, weights: tuple[float, ...] = FSRS_WEIGHTS) -> float:
    """FSRS-5 initial difficulty D0(G) clamped to [1.0, 10.0]."""
    if rating not in (RATING_AGAIN, RATING_HARD, RATING_GOOD, RATING_EASY):
        raise ValueError(f"FSRS rating must be 1..4, got {rating!r}")
    return _clamp_difficulty(weights[4] - math.exp(weights[5] * (rating - 1)) + 1.0)


def fsrs_retrievability(elapsed_days: float, stability: float) -> float:
    """FSRS-5 recall probability R(t, S) after ``elapsed_days``."""
    if elapsed_days <= 0.0:
        return 1.0
    s = max(MIN_STABILITY, float(stability))
    return (1.0 + FSRS_FACTOR * (elapsed_days / s)) ** FSRS_DECAY


def fsrs_next_difficulty(
    difficulty: float,
    rating: int,
    weights: tuple[float, ...] = FSRS_WEIGHTS,
) -> float:
    """FSRS-5 (fsrs-rs v2.0.0) difficulty update.

    Applies linear damping ``(10 - D) / 9`` to ``delta_d = -w6 * (rating - 3)``
    followed by mean reversion toward ``D0(Easy)`` using ``w7``. The v2.0.0
    default weights (notably ``w6 = 1.4604``) were trained specifically for
    this damped step, not the undamped v1.x step.
    """
    d = _clamp_difficulty(float(difficulty))
    delta_d = -weights[6] * (rating - 3)
    d_next = d + delta_d * (10.0 - d) / 9.0
    d0_easy = fsrs_initial_difficulty(RATING_EASY, weights)
    reverted = weights[7] * d0_easy + (1.0 - weights[7]) * d_next
    return _clamp_difficulty(reverted)


def fsrs_short_term_stability(
    stability: float,
    rating: int,
    weights: tuple[float, ...] = FSRS_WEIGHTS,
) -> float:
    """FSRS-5 same-day (< 1 day elapsed) stability update."""
    s = max(MIN_STABILITY, float(stability))
    return max(MIN_STABILITY, s * math.exp(weights[17] * (rating - 3 + weights[18])))


def fsrs_recall_stability(
    difficulty: float,
    stability: float,
    retrievability: float,
    rating: int,
    weights: tuple[float, ...] = FSRS_WEIGHTS,
) -> float:
    """FSRS-5 post-recall stability S'_r for Hard (2), Good (3), or Easy (4)."""
    s = max(MIN_STABILITY, float(stability))
    d = _clamp_difficulty(float(difficulty))
    r = max(0.0, min(1.0, float(retrievability)))
    hard_penalty = weights[15] if rating == RATING_HARD else 1.0
    easy_bonus = weights[16] if rating == RATING_EASY else 1.0
    growth = (
        math.exp(weights[8])
        * (11.0 - d)
        * (s ** -weights[9])
        * (math.exp(weights[10] * (1.0 - r)) - 1.0)
        * hard_penalty
        * easy_bonus
    )
    return max(MIN_STABILITY, s * (1.0 + growth))


def fsrs_forget_stability(
    difficulty: float,
    stability: float,
    retrievability: float,
    weights: tuple[float, ...] = FSRS_WEIGHTS,
) -> float:
    """FSRS-5 post-lapse stability S'_f for Again (1), never exceeding prior stability."""
    s = max(MIN_STABILITY, float(stability))
    d = _clamp_difficulty(float(difficulty))
    r = max(0.0, min(1.0, float(retrievability)))
    post_lapse = (
        weights[11]
        * (d ** -weights[12])
        * (((s + 1.0) ** weights[13]) - 1.0)
        * math.exp(weights[14] * (1.0 - r))
    )
    return max(MIN_STABILITY, min(s, post_lapse))


def fsrs_interval(
    stability: float,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> float:
    """Continuous interval in days at which retrievability reaches ``desired_retention``."""
    if not (0.0 < desired_retention < 1.0):
        raise ValueError(f"desired_retention must be between 0 and 1, got {desired_retention!r}")
    s = max(MIN_STABILITY, float(stability))
    return (s / FSRS_FACTOR) * ((desired_retention ** (1.0 / FSRS_DECAY)) - 1.0)


def _lapse_interval(grade: str, confidence: str, max_interval_days: int) -> int:
    if grade.lower() in ("wrong", "incorrect") and confidence.lower() == "low":
        return 0
    return min(max_interval_days, 1)


def initial_review_state(
    grade: str,
    confidence: str,
    max_interval_days: int = DEFAULT_MAX_INTERVAL_DAYS,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    weights: tuple[float, ...] = FSRS_WEIGHTS,
) -> tuple[int, float, float]:
    """Compute initial ``(interval_days, stability, difficulty)`` for a new review item."""
    rating = grade_confidence_to_rating(grade, confidence)
    stability = round(fsrs_initial_stability(rating, weights), 4)
    difficulty = round(fsrs_initial_difficulty(rating, weights), 4)

    if grade.lower() in LAPSE_GRADES or rating == RATING_AGAIN:
        interval = _lapse_interval(grade, confidence, max_interval_days)
    else:
        raw_days = fsrs_interval(stability, desired_retention)
        interval = max(1, min(max_interval_days, round(raw_days)))

    return interval, stability, difficulty


def compute_interval(
    grade: str,
    confidence: str,
    lapses: int = 0,
    max_interval_days: int = DEFAULT_MAX_INTERVAL_DAYS,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> int:
    """First-schedule interval in days for a grade and confidence."""
    interval, _, _ = initial_review_state(
        grade,
        confidence,
        max_interval_days=max_interval_days,
        desired_retention=desired_retention,
    )
    if lapses > 0:
        if grade.lower() in ("wrong", "incorrect") and confidence.lower() == "low":
            return 0
        return min(interval, 1)
    return interval


def elapsed_days_since_last_review(item: dict, now: datetime) -> float:
    """Elapsed days between the item's last review (or creation) and ``now``."""
    last_reviewed = parse_timestamp(item.get("last_reviewed_at"))
    if last_reviewed is not None:
        return max(0.0, (now - last_reviewed).total_seconds() / 86400.0)

    due_at = parse_timestamp(item.get("due_at"))
    prev_interval = item.get("interval_days")
    prev_days = max(0.0, float(prev_interval)) if _is_valid_number(prev_interval) else 0.0
    if due_at is not None:
        origin = due_at - timedelta(days=prev_days)
        return max(0.0, (now - origin).total_seconds() / 86400.0)

    return prev_days


def _seed_memory_state(item: dict, weights: tuple[float, ...] = FSRS_WEIGHTS) -> tuple[float, float]:
    """Read persisted FSRS state, or seed it from legacy interval_days/lapses."""
    raw_s = item.get("stability")
    raw_d = item.get("difficulty")
    prev_interval = item.get("interval_days")
    prev_days = max(0.0, float(prev_interval)) if _is_valid_number(prev_interval) else 0.0
    prior_lapses = max(0, int(item.get("lapses") or 0))

    if _is_valid_number(raw_s) and float(raw_s) > 0.0:
        stability = max(MIN_STABILITY, float(raw_s))
    elif prev_days > 0.0:
        stability = max(MIN_STABILITY, prev_days)
    else:
        stability = fsrs_initial_stability(RATING_AGAIN, weights)

    if _is_valid_number(raw_d):
        difficulty = _clamp_difficulty(float(raw_d))
    else:
        seed_rating = RATING_AGAIN if prior_lapses > 0 else RATING_GOOD
        difficulty = fsrs_initial_difficulty(seed_rating, weights)

    return stability, difficulty


def item_retrievability(item: dict, now: datetime) -> float | None:
    """Estimated recall probability R(t, S) at ``now``, or None if uncomputable."""
    raw_s = item.get("stability")
    prev_interval = item.get("interval_days")
    if _is_valid_number(raw_s) and float(raw_s) > 0.0:
        stability = float(raw_s)
    elif _is_valid_number(prev_interval) and float(prev_interval) > 0.0:
        stability = float(prev_interval)
    elif _is_valid_number(prev_interval) and float(prev_interval) == 0.0:
        stability = fsrs_initial_stability(RATING_AGAIN)
    else:
        return None
    elapsed = elapsed_days_since_last_review(item, now)
    return fsrs_retrievability(elapsed, stability)


def next_interval(
    previous_interval: int | None,
    grade: str,
    confidence: str,
    lapses: int,
    max_interval_days: int = DEFAULT_MAX_INTERVAL_DAYS,
    *,
    stability: float | None = None,
    difficulty: float | None = None,
    elapsed_days: float | None = None,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> int:
    """FSRS-5 interval in days after reviewing an existing item."""
    if grade.lower() in LAPSE_GRADES:
        return _lapse_interval(grade, confidence, max_interval_days)

    prev_days = max(0.0, float(previous_interval or 0))
    prior_lapses = max(0, int(lapses))
    s = float(stability) if _is_valid_number(stability) and float(stability) > 0 else (
        prev_days if prev_days > 0 else fsrs_initial_stability(RATING_AGAIN)
    )
    d = _clamp_difficulty(float(difficulty)) if _is_valid_number(difficulty) else (
        fsrs_initial_difficulty(RATING_AGAIN if prior_lapses > 0 else RATING_GOOD)
    )
    elapsed = prev_days if elapsed_days is None else max(0.0, float(elapsed_days))
    rating = grade_confidence_to_rating(grade, confidence)

    if elapsed < 1.0:
        new_s = fsrs_short_term_stability(s, rating)
    else:
        r = fsrs_retrievability(elapsed, s)
        new_s = fsrs_recall_stability(d, s, r, rating)

    raw_days = fsrs_interval(new_s, desired_retention)
    return max(1, min(max_interval_days, round(raw_days)))


def record_review_result(
    item: dict,
    grade: str,
    confidence: str,
    now: datetime,
    max_interval_days: int = DEFAULT_MAX_INTERVAL_DAYS,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    weights: tuple[float, ...] = FSRS_WEIGHTS,
) -> dict:
    """Apply one completed review to ``item`` in place using FSRS-5 and return it."""
    grade_norm = grade.lower()
    rating = grade_confidence_to_rating(grade_norm, confidence)
    is_lapse = grade_norm in LAPSE_GRADES or rating == RATING_AGAIN

    stability, difficulty = _seed_memory_state(item, weights)
    elapsed = elapsed_days_since_last_review(item, now)

    lapses = int(item.get("lapses") or 0)
    if is_lapse:
        lapses += 1

    new_difficulty = fsrs_next_difficulty(difficulty, rating, weights)
    if elapsed < 1.0:
        new_stability = fsrs_short_term_stability(stability, rating, weights)
        if is_lapse:
            new_stability = max(MIN_STABILITY, min(stability, new_stability))
    else:
        retrievability = fsrs_retrievability(elapsed, stability)
        if is_lapse:
            new_stability = fsrs_forget_stability(difficulty, stability, retrievability, weights)
        else:
            new_stability = fsrs_recall_stability(difficulty, stability, retrievability, rating, weights)

    if is_lapse:
        interval = _lapse_interval(grade_norm, confidence, max_interval_days)
    else:
        raw_days = fsrs_interval(new_stability, desired_retention)
        interval = max(1, min(max_interval_days, round(raw_days)))

    item["lapses"] = lapses
    item["stability"] = round(new_stability, 4)
    item["difficulty"] = round(new_difficulty, 4)
    item["interval_days"] = interval
    item["last_reviewed_at"] = now.isoformat()
    item["due_at"] = (now + timedelta(days=interval)).isoformat()
    item["last_result"] = grade_norm
    item["status"] = "scheduled"
    return item


def update_queue_entry(text: str, item: dict) -> str:
    """Refresh one item's block in the human-readable REVIEW_QUEUE.md mirror.

    The mirror is a courtesy view; the YAML is the source of truth. If the item
    has no block, the text is returned unchanged.
    """
    review_id = item["id"]
    pattern = re.compile(
        r"(^- \*\*Review ID:\*\* " + re.escape(review_id) + r"\n)(.*?)(?=^- \*\*Review ID:\*\*|^## |\Z)",
        re.DOTALL | re.MULTILINE,
    )
    match = pattern.search(text)
    if not match:
        return text

    fields = {
        "Due date": str(item.get("due_at") or "")[:10],
        "Interval days": str(item.get("interval_days")),
        "Lapse count": str(item.get("lapses") or 0),
        "Last result": str(item.get("last_result") or ""),
    }
    body = match.group(2)
    stripped = body.rstrip("\n")
    separator = body[len(stripped):]
    lines = stripped.split("\n") if stripped else []
    seen: set[str] = set()
    for index, line in enumerate(lines):
        for label, value in fields.items():
            if line.startswith(f"- **{label}:**"):
                lines[index] = f"- **{label}:** {value}"
                seen.add(label)
    for label, value in fields.items():
        if label not in seen and value != "":
            lines.append(f"- **{label}:** {value}")
    new_body = "\n".join(lines) + (separator or "\n")
    return text[: match.start(2)] + new_body + text[match.end(2):]
