"""Savings goal tracking (AMI-87): accept/dismiss/undo/stop a recommendation,
and recompute its Waiting / Met / Partly there / No change yet tracking state
from the ledger on every read. `SavingsGoal` rows remember the user's
decision and the baseline/target captured at acceptance time; the actual
spend comparison is always recomputed, never stored, so it stays correct
after re-imports or category edits."""
import calendar as _cal
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from sqlmodel import Session, select

from ..models.savings_goal import SavingsGoal
from .encryption import decrypt, encrypt
from .profile_engine import fee_subtype
from .recommendation_engine import (
    _commitment_txn_ids,
    _habit_predicate,
    _HABITS,
    _pattern_eligible_months,
    detect_commitments,
    get_candidate_by_key,
    load_ledger,
    subscription_service_type,
)
from ..models.transaction import TransactionType

_DISMISS_DAYS = 180
_TRACKED_MONTHS = 3


class GoalConflictError(Exception):
    """Raised when a recommendation no longer qualifies at accept time."""


def _dollars_to_cents(v: float) -> int:
    return round(v * 100)


def _cents_to_dollars(c: int | None) -> float:
    return (c or 0) / 100


def _first_of_next_month(d: date) -> date:
    if d.month == 12:
        return date(d.year + 1, 1, 1)
    return date(d.year, d.month + 1, 1)


def _month_end_date(ym: str) -> date:
    y, m = int(ym[:4]), int(ym[5:7])
    return date(y, m, _cal.monthrange(y, m)[1])


def _as_of(today: date) -> datetime:
    """`today` stands in for 'now' everywhere in this module, so tests can
    inject a fixed date instead of depending on wall-clock time."""
    return datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)


def _aware(dt: datetime) -> datetime:
    """SQLite silently drops tzinfo on round-trip (unlike Postgres, which
    keeps it) — every value is written as UTC here, so a naive read-back is
    always UTC too."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _tracked_months(acceptance_date: date) -> list[str]:
    start = _first_of_next_month(acceptance_date)
    months = []
    y, m = start.year, start.month
    for _ in range(_TRACKED_MONTHS):
        months.append(f"{y:04d}-{m:02d}")
        m += 1
        if m > 12:
            m = 1
            y += 1
    return months


# ─── Accept / dismiss / undo ───────────────────────────────────────────────────

def accept(session: Session, user_id: int, key: str, today: date | None = None) -> SavingsGoal:
    today = today or date.today()
    existing = session.exec(
        select(SavingsGoal)
        .where(SavingsGoal.user_id == user_id)
        .where(SavingsGoal.recommendation_key == key)
        .where(SavingsGoal.status == "active")
    ).first()
    if existing is not None:
        return existing  # idempotent — accepting twice creates no duplicate

    card = get_candidate_by_key(session, user_id, key, today)
    if card is None:
        raise GoalConflictError(f"'{key}' no longer qualifies for a savings recommendation")

    baseline = card.get("recent_monthly")
    target = card.get("target_monthly")
    if baseline is None and "groups" in card:
        # The combined subscriptions card has no recent/target-monthly pair —
        # baseline is what every overlapping merchant costs today, across all
        # groups; target is baseline minus the saving (drop the cheapest in
        # each group, keep paying for the rest).
        baseline = sum(m["monthly_equivalent"] for g in card["groups"] for m in g["merchants"])
        target = baseline - card["estimated_monthly_saving"]
    if target is None:
        target = baseline - card["estimated_monthly_saving"] if baseline is not None else None

    goal = SavingsGoal(
        user_id=user_id,
        recommendation_key=key,
        status="active",
        baseline_monthly_cents=_dollars_to_cents(baseline) if baseline is not None else None,
        target_monthly_cents=_dollars_to_cents(target) if target is not None else None,
        snapshot=encrypt(json.dumps(card)),
        responded_at=_as_of(today),
    )
    session.add(goal)
    session.commit()
    session.refresh(goal)
    return goal


def dismiss(session: Session, user_id: int, key: str, today: date | None = None) -> SavingsGoal:
    today = today or date.today()
    existing = session.exec(
        select(SavingsGoal)
        .where(SavingsGoal.user_id == user_id)
        .where(SavingsGoal.recommendation_key == key)
        .where(SavingsGoal.status == "dismissed")
    ).first()
    if existing is not None:
        return existing  # idempotent — keeps the original 180-day clock running

    goal = SavingsGoal(
        user_id=user_id,
        recommendation_key=key,
        status="dismissed",
        responded_at=_as_of(today),
    )
    session.add(goal)
    session.commit()
    session.refresh(goal)
    return goal


def undo_or_stop(session: Session, user_id: int, goal_id: int) -> dict | None:
    """Undo a dismissal (hard delete, the card reappears immediately) or stop
    an active goal (status=stopped — the pattern can still be suggested
    again later; only a live dismissal suppresses it). Returns None if the
    goal doesn't exist or isn't owned by this user."""
    goal = session.exec(
        select(SavingsGoal).where(SavingsGoal.id == goal_id).where(SavingsGoal.user_id == user_id)
    ).first()
    if goal is None:
        return None
    if goal.status == "dismissed":
        session.delete(goal)
        session.commit()
        return {"id": goal_id, "status": "deleted"}
    goal.status = "stopped"
    goal.closed_at = datetime.now(timezone.utc)
    session.add(goal)
    session.commit()
    return {"id": goal_id, "status": "stopped"}


def suppressed_keys(session: Session, user_id: int, today: date) -> set[str]:
    """Recommendation keys that must not be offered as a fresh suggestion
    right now: actively-tracked goals, and dismissals still inside their
    180-day window. Stopped/completed goals do not suppress."""
    goals = session.exec(select(SavingsGoal).where(SavingsGoal.user_id == user_id)).all()
    now = _as_of(today)
    suppressed = set()
    for g in goals:
        if g.status == "active":
            suppressed.add(g.recommendation_key)
        elif g.status == "dismissed" and now < _aware(g.responded_at) + timedelta(days=_DISMISS_DAYS):
            suppressed.add(g.recommendation_key)
    return suppressed


# ─── Tracking recompute ────────────────────────────────────────────────────────

def _pattern_txns_for_key(ledger: list[dict], key: str, commitment_ids: set[int]) -> list[dict] | None:
    if key == "dining":
        return [
            t for t in ledger
            if t["type"] == TransactionType.debit
            and t["expense_category"] == "food_and_drink"
            and t["expense_subcategory"] in ("restaurant", "fast_food")
            and t["id"] not in commitment_ids
        ]
    if key == "rideshare":
        return [
            t for t in ledger
            if t["type"] == TransactionType.debit
            and t["expense_category"] == "transportation"
            and t["expense_subcategory"] == "rideshare"
            and t["id"] not in commitment_ids
        ]
    if key == "fees":
        # Fee transactions are never commitment-eligible (not in
        # _COMMITMENT_ELIGIBLE_CATEGORIES), so no exclusion needed here.
        return [t for t in ledger if t["type"] == TransactionType.debit and fee_subtype(t["description"])]
    if key.startswith("habit:"):
        name = key.split(":", 1)[1]
        if name not in {n for n, _ in _HABITS}:
            return None
        return [
            t for t in ledger
            if t["type"] == TransactionType.debit
            and _habit_predicate(name, t)
            and t["id"] not in commitment_ids
        ]
    return None


def actual_monthly_spend(session: Session, user_id: int, key: str, year_month: str, today: date) -> float | None:
    """What the user actually spent on the tracked pattern in `year_month`,
    or None if that month isn't trustworthy to measure yet (statement not
    imported for an account that matters to this pattern)."""
    ledger = load_ledger(session, user_id)

    if key == "subscriptions":
        # Evergreen, not month-windowed: re-measure the current total cost of
        # every still-qualifying overlap group (>=2 distinct merchants) right
        # now. A group that's been resolved down to one merchant drops out of
        # the total entirely — that overlap no longer exists, by definition.
        commitments = detect_commitments(ledger, today)
        by_type: dict[str, list[dict]] = defaultdict(list)
        for c in commitments:
            if c["category"] != "subscriptions":
                continue
            desc = c["occurrences"][-1]["description"] if c["occurrences"] else c["merchant"]
            service_type = subscription_service_type(desc)
            if service_type:
                by_type[service_type].append(c)
        total = 0.0
        for group in by_type.values():
            distinct = {c["merchant_key"]: c for c in group}
            if len(distinct) >= 2:
                total += sum(c["monthly_equivalent"] for c in distinct.values())
        return total

    commitment_ids = _commitment_txn_ids(ledger, today)
    pattern_txns = _pattern_txns_for_key(ledger, key, commitment_ids)
    if pattern_txns is None:
        return None
    eligible = _pattern_eligible_months(ledger, pattern_txns, [year_month])
    if year_month not in eligible:
        return None
    return sum(t["amount"] for t in pattern_txns if t["month"] == year_month)


def _classify(baseline: float, target: float, actual: float) -> str:
    if actual <= target:
        return "met"
    planned_saving = baseline - target
    if planned_saving <= 0:
        return "no_change"
    achieved = baseline - actual
    if achieved >= 0.25 * planned_saving:
        return "partly_there"
    return "no_change"


def recompute_tracking(session: Session, goal: SavingsGoal, today: date) -> dict:
    """Pure read-path recompute. Writes through only to close the goal out
    (status=completed) once all 3 months are measured, so a later read/filter
    doesn't need to recompute from scratch to know it's done."""
    acceptance_date = goal.responded_at.date()
    months = _tracked_months(acceptance_date)
    baseline = _cents_to_dollars(goal.baseline_monthly_cents)
    target = _cents_to_dollars(goal.target_monthly_cents)

    measured = []
    for ym in months:
        if _month_end_date(ym) >= today:
            break  # month hasn't elapsed yet
        actual = actual_monthly_spend(session, goal.user_id, goal.recommendation_key, ym, today)
        if actual is None:
            continue  # not yet eligible to measure (e.g. statement not imported)
        measured.append({
            "month": ym,
            "actual_monthly": round(actual, 2),
            "state": _classify(baseline, target, actual),
        })

    state = measured[-1]["state"] if measured else "waiting"

    if len(measured) >= _TRACKED_MONTHS and goal.status == "active":
        goal.status = "completed"
        goal.closed_at = datetime.now(timezone.utc)
        session.add(goal)
        session.commit()
        session.refresh(goal)

    return {
        "id": goal.id,
        "key": goal.recommendation_key,
        "status": goal.status,
        "state": state,
        "baseline_monthly": baseline,
        "target_monthly": target,
        "tracked_months": months,
        "measured": measured,
        "snapshot": json.loads(decrypt(goal.snapshot)) if goal.snapshot else None,
        "responded_at": goal.responded_at.isoformat(),
        "closed_at": goal.closed_at.isoformat() if goal.closed_at else None,
    }


def list_goals_with_tracking(session: Session, user_id: int, today: date) -> list[dict]:
    goals = session.exec(
        select(SavingsGoal)
        .where(SavingsGoal.user_id == user_id)
        .where(SavingsGoal.status.in_(("active", "completed")))
    ).all()
    return [recompute_tracking(session, g, today) for g in goals]
