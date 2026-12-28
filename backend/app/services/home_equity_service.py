"""Home wealth math: equity gained vs. total cash spent, over time and as a
current snapshot. Mirrors analytics.py's TOOLS/_DISPATCH/dispatch_tool pattern
so chat_service.py's tool-use loop can answer home-equity questions the same
way it answers transaction questions.

Definition of "profitable" (confirmed with the user): equity gained =
(current home value − remaining loan balance) − (down payment + closing
costs + all interest paid + all escrow/taxes/insurance paid). No opportunity-
cost/market-benchmark comparison in v1.
"""
from datetime import date as DateType
from typing import Optional

from sqlmodel import Session

from ..models.home import HomeValueEstimate
from . import home_service


def _value_as_of(estimates: list[HomeValueEstimate], as_of: DateType, fallback_cents: int) -> int:
    """Best available value for a given date: the most recent estimate on or
    before that date; if none exists yet, the earliest estimate available
    (closest guess); if there are no estimates at all, the purchase price —
    i.e. assume no appreciation until the user supplies a real value."""
    past_or_same = [e for e in estimates if e.estimated_date <= as_of]
    if past_or_same:
        return max(past_or_same, key=lambda e: e.estimated_date).value_cents
    if estimates:
        return min(estimates, key=lambda e: e.estimated_date).value_cents
    return fallback_cents


def _resolve_home_id(session: Session, user_id: int, home_id: Optional[int]) -> int:
    if home_id is not None:
        home = home_service.get_home(session, user_id, home_id)
        if home is None:
            raise ValueError(f"No home with id {home_id} for this user")
        return home.id
    homes = home_service.list_homes(session, user_id)
    if not homes:
        raise ValueError("No home has been added yet")
    if len(homes) > 1:
        raise ValueError(
            "This user has multiple homes — pass home_id to pick one: "
            + ", ".join(f"{h.id}={h.nickname}" for h in homes)
        )
    return homes[0].id


def equity_timeline(session: Session, user_id: int, home_id: Optional[int] = None) -> dict:
    resolved_id = _resolve_home_id(session, user_id, home_id)
    home = home_service.get_home(session, user_id, resolved_id)
    statements = home_service.list_mortgage_statements(session, home.id)
    estimates = home_service.list_value_estimates(session, home.id)

    points = []
    cumulative_interest_cents = 0
    cumulative_escrow_cents = 0
    for stmt in statements:
        cumulative_interest_cents += stmt.interest_paid_cents
        cumulative_escrow_cents += stmt.escrow_paid_cents
        cumulative_cash_spent_cents = (
            home.down_payment_cents
            + home.closing_costs_cents
            + cumulative_interest_cents
            + cumulative_escrow_cents
        )
        value_cents = _value_as_of(estimates, stmt.statement_date, home.purchase_price_cents)
        equity_cents = value_cents - stmt.loan_balance_cents

        points.append({
            "date": str(stmt.statement_date),
            "home_value": home_service.cents_to_dollars(value_cents),
            "loan_balance": home_service.cents_to_dollars(stmt.loan_balance_cents),
            "equity": home_service.cents_to_dollars(equity_cents),
            "cumulative_cash_spent": home_service.cents_to_dollars(cumulative_cash_spent_cents),
            "down_payment": home_service.cents_to_dollars(home.down_payment_cents),
            "closing_costs": home_service.cents_to_dollars(home.closing_costs_cents),
            "cumulative_interest_paid": home_service.cents_to_dollars(cumulative_interest_cents),
            "cumulative_escrow_paid": home_service.cents_to_dollars(cumulative_escrow_cents),
            "net_gain": home_service.cents_to_dollars(equity_cents - cumulative_cash_spent_cents),
        })

    return {"home_id": home.id, "nickname": home.nickname, "points": points}


def equity_summary(session: Session, user_id: int, home_id: Optional[int] = None) -> dict:
    resolved_id = _resolve_home_id(session, user_id, home_id)
    home = home_service.get_home(session, user_id, resolved_id)
    statements = home_service.list_mortgage_statements(session, home.id)
    estimates = home_service.list_value_estimates(session, home.id)

    # "Current" always means today — not the last statement's date — so a
    # fresh manual/automated value estimate shows up immediately even if the
    # most recent mortgage statement lags behind. Loan balance still reflects
    # the latest statement, since that only updates when a new one is
    # uploaded; there's no way to know today's exact balance otherwise.
    as_of = DateType.today()
    loan_balance_cents = (
        statements[-1].loan_balance_cents if statements else home.original_loan_amount_cents
    )
    cumulative_interest_cents = sum(s.interest_paid_cents for s in statements)
    cumulative_escrow_cents = sum(s.escrow_paid_cents for s in statements)
    cash_spent_cents = (
        home.down_payment_cents
        + home.closing_costs_cents
        + cumulative_interest_cents
        + cumulative_escrow_cents
    )
    value_cents = _value_as_of(estimates, as_of, home.purchase_price_cents)
    equity_cents = value_cents - loan_balance_cents
    net_gain_cents = equity_cents - cash_spent_cents
    roi_pct = (net_gain_cents / cash_spent_cents * 100) if cash_spent_cents else None

    return {
        "home_id": home.id,
        "nickname": home.nickname,
        "as_of": str(as_of),
        "home_value": home_service.cents_to_dollars(value_cents),
        "loan_balance": home_service.cents_to_dollars(loan_balance_cents),
        "equity": home_service.cents_to_dollars(equity_cents),
        "total_cash_spent": home_service.cents_to_dollars(cash_spent_cents),
        "cash_spent_breakdown": {
            "down_payment": home_service.cents_to_dollars(home.down_payment_cents),
            "closing_costs": home_service.cents_to_dollars(home.closing_costs_cents),
            "interest_paid": home_service.cents_to_dollars(cumulative_interest_cents),
            "escrow_paid": home_service.cents_to_dollars(cumulative_escrow_cents),
        },
        "net_gain": home_service.cents_to_dollars(net_gain_cents),
        "roi_pct": round(roi_pct, 2) if roi_pct is not None else None,
        "statements_count": len(statements),
        "has_value_estimate": bool(estimates),
    }


# ─── Anthropic tool schemas + dispatcher ──────────────────────────────────

_HOME_ID_SCHEMA = {
    "type": "integer",
    "description": "Optional — defaults to the user's only home if they have just one.",
}

TOOLS = [
    {
        "name": "home_equity_summary",
        "description": "Current home equity snapshot: home value, remaining loan balance, total cash spent to date (down payment + closing costs + all interest + all escrow/taxes/insurance paid), net gain, and ROI%. Use this for 'is my house profitable' style questions.",
        "input_schema": {"type": "object", "properties": {"home_id": _HOME_ID_SCHEMA}},
    },
    {
        "name": "home_equity_timeline",
        "description": "Home equity and cumulative cash spent over time, one point per mortgage statement uploaded. Use this for 'how has my home equity changed over time' style questions.",
        "input_schema": {"type": "object", "properties": {"home_id": _HOME_ID_SCHEMA}},
    },
]

TOOL_NAMES = {t["name"] for t in TOOLS}

_DISPATCH = {
    "home_equity_summary": lambda s, uid, a, today: equity_summary(s, uid, a.get("home_id")),
    "home_equity_timeline": lambda s, uid, a, today: equity_timeline(s, uid, a.get("home_id")),
}


def dispatch_tool(session: Session, user_id: int, name: str, tool_input: dict, today=None) -> dict:
    fn = _DISPATCH.get(name)
    if fn is None:
        return {"error": f"Unknown tool: {name}"}
    try:
        return fn(session, user_id, tool_input or {}, today)
    except Exception as e:
        return {"error": f"{type(e).__name__}: {e}"}
