"""Savings Recommendations engine (AMI-87).

Deterministic, evidence-based spending-pattern detection over the user's own
transactions: dining, subscription overlap, rideshare, and frequent small
purchases (coffee/delivery/convenience/marketplace). Every number traces back
to `supporting_transactions` — nothing here uses outside prices or generic
budgeting advice. `today` is always injectable so results are reproducible in
tests.

This module never touches the `savings_goal` table; `get_recommendations`
returns suggestions only. Goal tracking (accept/dismiss/tracker state) lives
in `savings_goal_service.py`, which calls back into the helpers here to
recompute a single key's numbers server-side.
"""
import calendar
import statistics
from collections import defaultdict
from datetime import date

from sqlmodel import Session

from ..config import get_settings
from ..models.transaction import TransactionType
from .analytics import load_ledger, month_completeness, uncategorized_status
from .expense_categorizer import is_delivery_order, subscription_service_type
from .profile_engine import detect_commitments

_MIN_SAVING = 15.0
_MIN_SAVING_SUBSCRIPTION = 5.0
_CONFIDENCE_FLOOR = 0.55
_MAX_CARDS = 3

_MIN_DINING_VISITS_PER_MONTH = 4
_MIN_RIDES_PER_MONTH = 4
_MIN_HABIT_PURCHASES_PER_MONTH = 8
_HABIT_MEDIAN_CAP = 30.0
_MIN_TRANSIT_FARES_FOR_CONTEXT = 4


# ─── Shared helpers ────────────────────────────────────────────────────────────

def _conf_label(c: float) -> str:
    """Mirrors profile_engine._conf_label's thresholds exactly, duplicated
    locally since this codebase has no precedent for importing another
    module's private helper by name."""
    if c >= 0.80:
        return "high"
    if c >= 0.55:
        return "medium"
    return "low"


def _complete_months(ledger: list[dict]) -> list[str]:
    completeness = month_completeness(ledger)
    return sorted(m for m, complete in completeness.items() if complete)


def _month_label(ym: str) -> str:
    _, m = ym.split("-")
    return calendar.month_name[int(m)]


def _accounts_for(txns: list[dict]) -> set[tuple]:
    accounts = {(t["institution"], t["account_last4"]) for t in txns}
    accounts.discard((None, None))  # no identity recorded — can't verify, don't penalize
    return accounts


def _pattern_eligible_months(
    ledger: list[dict], pattern_txns: list[dict], candidate_months: list[str]
) -> list[str]:
    """candidate_months are already globally complete (month_completeness).
    Additionally require every account that ever contributes a transaction to
    this pattern to have at least one transaction (of any kind) in a given
    month — otherwise a missing card statement would masquerade as a cheap
    month and manufacture a false saving."""
    accounts = _accounts_for(pattern_txns)
    if not accounts:
        return candidate_months
    present_by_month: dict[str, set] = defaultdict(set)
    for t in ledger:
        present_by_month[t["month"]].add((t["institution"], t["account_last4"]))
    return [m for m in candidate_months if accounts.issubset(present_by_month.get(m, set()))]


def _commitment_txn_ids(ledger: list[dict], today: date) -> set[int]:
    commitments = detect_commitments(ledger, today)
    return {tid for c in commitments for tid in c["supporting_transaction_ids"]}


def _score_confidence(months_available: int, n_supporting: int, pct_uncat: float, method: str) -> float:
    pts = 0.0
    pts += 0.30 if months_available >= 6 else (0.15 if months_available >= 3 else 0.0)
    pts += 0.25 if n_supporting >= 8 else (0.15 if n_supporting >= 4 else 0.0)
    pts += 0.25 if pct_uncat < 0.05 else (0.15 if pct_uncat <= 0.10 else 0.0)
    pts += 0.20 if method in ("lower_month", "subscription_price") else 0.10
    return min(pts, 1.0)


# ─── Estimation methods ────────────────────────────────────────────────────────

def _lower_month_estimate(monthly_totals: dict[str, float], window: list[str]) -> dict | None:
    """Preferred method: target the user's own lower month. Returns None if no
    usable lower month exists, so the caller can fall back to
    `_fewer_purchases_estimate`."""
    if len(window) < 3:
        return None
    recent_months = window[-3:]
    recent_avg = statistics.mean(monthly_totals[m] for m in recent_months)
    if recent_avg <= 0:
        return None
    ranked = sorted(window, key=lambda m: monthly_totals[m])
    target_month = ranked[1] if len(window) >= 4 else ranked[0]
    target = monthly_totals[target_month]
    if target < 0.5 * recent_avg:
        return None  # suspiciously low — probably a one-off, not representative
    saving = recent_avg - target
    if saving <= 0:
        return None  # the "lower" month isn't actually lower than the recent average
    return {
        "method": "lower_month",
        "recent_monthly": round(recent_avg, 2),
        "target_monthly": round(target, 2),
        "target_month": target_month,
        "saving": saving,
    }


def _fewer_purchases_estimate(recent_txns: list[dict], months_in_window: int) -> dict | None:
    """Fallback method: reduce purchase count by 1-in-4 (rounded down, minimum
    one), saving = purchases removed * median purchase."""
    if months_in_window <= 0 or not recent_txns:
        return None
    monthly_count = len(recent_txns) / months_in_window
    removed = max(1, int(monthly_count // 4))
    median_amt = statistics.median(t["amount"] for t in recent_txns)
    saving = removed * median_amt
    return {
        "method": "fewer_purchases",
        "purchases_removed": removed,
        "median_purchase": round(median_amt, 2),
        "saving": saving,
    }


def _build_pattern_card(
    key: str,
    family: str,
    noun: str,
    pattern_txns_all: list[dict],
    window: list[str],
    pct_uncat: float,
    min_saving: float,
) -> dict | None:
    """Shared estimate/confidence/copy logic for dining, rideshare, and the
    four frequent-purchase habits."""
    monthly_totals: dict[str, float] = defaultdict(float)
    for t in pattern_txns_all:
        if t["month"] in window:
            monthly_totals[t["month"]] += t["amount"]
    for m in window:
        monthly_totals.setdefault(m, 0.0)

    recent_months = window[-3:]
    recent_txns = [t for t in pattern_txns_all if t["month"] in recent_months]

    estimate = _lower_month_estimate(monthly_totals, window)
    if estimate is None:
        estimate = _fewer_purchases_estimate(recent_txns, len(recent_months))
    if estimate is None or estimate["saving"] < min_saving:
        return None

    supporting = (
        [t for t in pattern_txns_all if t["month"] in window]
        if estimate["method"] == "lower_month"
        else recent_txns
    )
    confidence = _score_confidence(len(window), len(supporting), pct_uncat, estimate["method"])
    if confidence < _CONFIDENCE_FLOOR:
        return None

    saving = round(estimate["saving"], 2)
    card = {
        "key": key,
        "family": family,
        "method": estimate["method"],
        "estimated_monthly_saving": saving,
        "period": {"start": window[0], "end": window[-1]},
        "confidence": round(confidence, 2),
        "confidence_label": _conf_label(confidence),
        "supporting_transactions": [t["id"] for t in supporting],
    }
    if estimate["method"] == "lower_month":
        card["recent_monthly"] = estimate["recent_monthly"]
        card["target_monthly"] = estimate["target_monthly"]
        card["target_month"] = estimate["target_month"]
        card["title"] = f"{noun}: about ${saving:.0f}/month less"
        card["explanation"] = (
            f"You've averaged ${estimate['recent_monthly']:.2f}/month on {noun.lower()} over the last 3 "
            f"complete months. In {_month_label(estimate['target_month'])} you spent ${estimate['target_monthly']:.2f}."
        )
    else:
        card["purchases_removed"] = estimate["purchases_removed"]
        card["median_purchase"] = estimate["median_purchase"]
        monthly_count = round(len(recent_txns) / len(recent_months), 1) if recent_months else 0.0
        card["title"] = f"{noun}: about ${saving:.0f}/month less"
        card["explanation"] = (
            f"You've averaged about {monthly_count} {noun.lower()} purchases/month recently. Cutting back by "
            f"{estimate['purchases_removed']} would save about ${saving:.2f}/month, based on your "
            f"${estimate['median_purchase']:.2f} median purchase."
        )
    return card


# ─── Pattern detectors ─────────────────────────────────────────────────────────

def _dining_candidate(
    ledger: list[dict], global_eligible: list[str], pct_uncat: float, commitment_ids: set[int]
) -> dict | None:
    pattern_txns_all = [
        t for t in ledger
        if t["type"] == TransactionType.debit
        and t["expense_category"] == "food_and_drink"
        and t["expense_subcategory"] in ("restaurant", "fast_food")
        and not is_delivery_order(t["description"])
        and t["id"] not in commitment_ids
    ]
    months = _pattern_eligible_months(ledger, pattern_txns_all, global_eligible)
    window = months[-6:]
    if len(window) < 3:
        return None
    recent_months = window[-3:]
    recent_txns = [t for t in pattern_txns_all if t["month"] in recent_months]
    if len(recent_txns) / len(recent_months) < _MIN_DINING_VISITS_PER_MONTH:
        return None

    card = _build_pattern_card("dining", "dining", "Dining out", pattern_txns_all, window, pct_uncat, _MIN_SAVING)
    if card is None:
        return None

    groceries = [
        t for t in ledger
        if t["type"] == TransactionType.debit
        and t["expense_category"] == "food_and_drink"
        and t["expense_subcategory"] == "groceries"
        and t["month"] in window
    ]
    if groceries:
        card["grocery_context"] = {
            "total": round(sum(t["amount"] for t in groceries), 2),
            "note": "Shown before any extra groceries — fewer restaurant meals usually means more groceries.",
        }
    return card


def _rideshare_candidate(
    ledger: list[dict], global_eligible: list[str], pct_uncat: float, commitment_ids: set[int]
) -> dict | None:
    pattern_txns_all = [
        t for t in ledger
        if t["type"] == TransactionType.debit
        and t["expense_category"] == "transportation"
        and t["expense_subcategory"] == "rideshare"
        and not is_delivery_order(t["description"])  # guard against historical Uber Eats mis-tags
        and t["id"] not in commitment_ids
    ]
    months = _pattern_eligible_months(ledger, pattern_txns_all, global_eligible)
    window = months[-6:]
    if len(window) < 3:
        return None
    recent_months = window[-3:]
    recent_txns = [t for t in pattern_txns_all if t["month"] in recent_months]
    if len(recent_txns) / len(recent_months) < _MIN_RIDES_PER_MONTH:
        return None

    card = _build_pattern_card("rideshare", "rideshare", "Rideshare", pattern_txns_all, window, pct_uncat, _MIN_SAVING)
    if card is None:
        return None

    transit_txns = [
        t for t in ledger
        if t["type"] == TransactionType.debit
        and t["expense_category"] == "transportation"
        and t["expense_subcategory"] == "public_transit"
        and t["month"] in window
    ]
    if len(transit_txns) >= _MIN_TRANSIT_FARES_FOR_CONTEXT:
        card["transit_context"] = {
            "median_fare": round(statistics.median(t["amount"] for t in transit_txns), 2),
            "fare_count": len(transit_txns),
        }
    return card


_HABITS: list[tuple[str, str]] = [
    ("coffee", "Coffee"),
    ("delivery", "Delivery"),
    ("convenience", "Convenience store trips"),
    ("marketplace", "Online marketplace purchases"),
]


def _habit_predicate(name: str, t: dict) -> bool:
    if name == "coffee":
        return t["expense_category"] == "food_and_drink" and t["expense_subcategory"] == "coffee"
    if name == "delivery":
        return (
            t["expense_category"] == "food_and_drink"
            and t["expense_subcategory"] in ("restaurant", "fast_food")
            and is_delivery_order(t["description"])
        )
    if name == "convenience":
        return t["expense_category"] == "shopping" and t["expense_subcategory"] == "convenience_store"
    if name == "marketplace":
        return t["expense_category"] == "shopping" and t["expense_subcategory"] == "online_marketplace"
    return False


def _habit_candidates(
    ledger: list[dict], global_eligible: list[str], pct_uncat: float, commitment_ids: set[int]
) -> list[dict]:
    candidates = []
    for name, noun in _HABITS:
        pattern_txns_all = [
            t for t in ledger
            if t["type"] == TransactionType.debit
            and _habit_predicate(name, t)
            and t["id"] not in commitment_ids
        ]
        months = _pattern_eligible_months(ledger, pattern_txns_all, global_eligible)
        window = months[-6:]
        if len(window) < 3:
            continue
        recent_months = window[-3:]
        recent_txns = [t for t in pattern_txns_all if t["month"] in recent_months]
        if len(recent_txns) / len(recent_months) < _MIN_HABIT_PURCHASES_PER_MONTH:
            continue
        if name != "delivery" and recent_txns:
            if statistics.median(t["amount"] for t in recent_txns) > _HABIT_MEDIAN_CAP:
                continue

        card = _build_pattern_card(f"habit:{name}", "habit", noun, pattern_txns_all, window, pct_uncat, _MIN_SAVING)
        if card:
            candidates.append(card)
    return candidates


def _subscription_candidates(ledger: list[dict], today: date, pct_uncat: float) -> list[dict]:
    commitments = detect_commitments(ledger, today)
    sub_commitments = [c for c in commitments if c["category"] == "subscriptions"]

    by_type: dict[str, list[dict]] = defaultdict(list)
    for c in sub_commitments:
        desc = c["occurrences"][-1]["description"] if c["occurrences"] else c["merchant"]
        service_type = subscription_service_type(desc)
        if service_type:
            by_type[service_type].append(c)

    candidates = []
    for service_type, group in by_type.items():
        distinct = {c["merchant_key"]: c for c in group}
        if len(distinct) < 2:
            continue
        merchants = sorted(distinct.values(), key=lambda c: c["monthly_equivalent"])
        cheapest = merchants[0]
        saving = cheapest["monthly_equivalent"]
        if saving < _MIN_SAVING_SUBSCRIPTION:
            continue

        supporting_ids = [tid for c in merchants for tid in c["supporting_transaction_ids"]]
        months_available = len({occ["date"][:7] for c in merchants for occ in c["occurrences"]})
        confidence = _score_confidence(months_available, len(supporting_ids), pct_uncat, "subscription_price")
        if confidence < _CONFIDENCE_FLOOR:
            continue

        type_display = service_type.replace("_", " ").title()
        listing = ", ".join(
            f"{c['merchant']} (${c['amount_per_period']:.2f}/{c['cadence']})" for c in merchants
        )
        candidates.append({
            "key": f"subscriptions:{service_type}",
            "family": "subscriptions",
            "method": "subscription_price",
            "service_type": service_type,
            "title": f"{type_display} subscriptions: about ${saving:.2f}/month less",
            "explanation": (
                f"You're paying for {len(merchants)} {type_display.lower()} subscriptions: {listing}. "
                f"The cheapest, {cheapest['merchant']}, costs ${saving:.2f}/month (${saving * 12:.2f}/year)."
            ),
            "merchants": [
                {"merchant": c["merchant"], "monthly_equivalent": c["monthly_equivalent"], "cadence": c["cadence"]}
                for c in merchants
            ],
            "estimated_monthly_saving": round(saving, 2),
            "estimated_annual_saving": round(saving * 12, 2),
            "period": None,
            "confidence": round(confidence, 2),
            "confidence_label": _conf_label(confidence),
            "supporting_transactions": supporting_ids,
        })
    return candidates


# ─── Top-level entry points ────────────────────────────────────────────────────

def _all_candidates(session: Session, user_id: int, today: date) -> tuple[list[dict], dict]:
    """Every qualifying candidate across all four families, uncapped and
    un-deduped by family. `meta` carries the status dict for an early gate
    (insufficient_data/needs_review); empty dict means candidates is usable."""
    ledger = load_ledger(session, user_id)

    global_eligible = _complete_months(ledger)
    if len(global_eligible) < 3:
        return [], {"status": "insufficient_data", "months_needed": 3 - len(global_eligible)}

    unc = uncategorized_status(session, user_id)
    if unc["over"]:
        return [], {"status": "needs_review"}
    pct_uncat = unc["pct_count"]

    commitment_ids = _commitment_txn_ids(ledger, today)

    candidates: list[dict] = []
    dining = _dining_candidate(ledger, global_eligible, pct_uncat, commitment_ids)
    if dining:
        candidates.append(dining)
    rideshare = _rideshare_candidate(ledger, global_eligible, pct_uncat, commitment_ids)
    if rideshare:
        candidates.append(rideshare)
    candidates.extend(_subscription_candidates(ledger, today, pct_uncat))
    candidates.extend(_habit_candidates(ledger, global_eligible, pct_uncat, commitment_ids))
    return candidates, {}


def get_recommendations(session: Session, user_id: int, today: date | None = None) -> dict:
    today = today or date.today()
    candidates, meta = _all_candidates(session, user_id, today)
    if meta:
        return {**meta, "recommendations": [], "goals": []}

    candidates.sort(key=lambda c: c["estimated_monthly_saving"] * c["confidence"], reverse=True)

    selected: list[dict] = []
    seen_families: set[str] = set()
    for c in candidates:
        if c["family"] in seen_families:
            continue
        selected.append(c)
        seen_families.add(c["family"])
        if len(selected) == _MAX_CARDS:
            break

    status = "ok" if selected else "none_found"
    # "goals" is always empty here — tracked-goal state is computed by
    # savings_goal_service, which reads SavingsGoal rows this module never
    # touches, and merges them into the API response at the router layer.
    return {"status": status, "recommendations": selected, "goals": []}


def get_candidate_by_key(session: Session, user_id: int, key: str, today: date | None = None) -> dict | None:
    """Recompute a single recommendation's current numbers server-side,
    regardless of whether it would make the top-3 cut today. Used by
    savings_goal_service on accept — never trust client-submitted amounts."""
    today = today or date.today()
    candidates, meta = _all_candidates(session, user_id, today)
    if meta:
        return None
    return next((c for c in candidates if c["key"] == key), None)


# ─── Ask CFO tool ───────────────────────────────────────────────────────────────

TOOLS = [
    {
        "name": "savings_recommendations",
        "description": (
            "Evidence-backed savings suggestions computed from the user's own "
            "transactions (dining, subscription overlap, rideshare, frequent small "
            "purchases). Use for 'how can I spend less / save money' questions. "
            "Never invent suggestions beyond what this tool returns."
        ),
        "input_schema": {"type": "object", "properties": {}},
    },
]
TOOL_NAMES = {t["name"] for t in TOOLS}


def dispatch_tool(session: Session, user_id: int, name: str, tool_input: dict, today: date | None = None) -> dict:
    if name not in TOOL_NAMES:
        return {"error": f"Unknown tool: {name}"}
    if not get_settings().savings_recommendations_enabled:
        return {"status": "disabled", "recommendations": [], "goals": []}
    try:
        return get_recommendations(session, user_id, today)
    except Exception as e:  # surfaced to the model, never crashes the loop
        return {"error": f"{type(e).__name__}: {e}"}
