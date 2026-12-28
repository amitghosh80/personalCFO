"""Unit tests for home_equity_service's math: equity vs. cash-spent snapshot
and timeline, plus the chat tool dispatcher."""
from datetime import date

from app.models.home import MortgageStatement
from app.services import home_service, home_equity_service as heq
from tests.conftest import TEST_USER_ID


def _make_home(session, **overrides):
    defaults = dict(
        user_id=TEST_USER_ID,
        nickname="123 Main St",
        purchase_price_cents=50_000_000,
        purchase_date=date(2022, 6, 1),
        down_payment_cents=10_000_000,
        closing_costs_cents=800_000,
        original_loan_amount_cents=40_000_000,
        interest_rate_pct=6.12,
        loan_term_months=360,
    )
    defaults.update(overrides)
    return home_service.create_home(session, **defaults)


def _add_statement(session, home_id, **overrides):
    defaults = dict(
        home_id=home_id,
        statement_date=date(2026, 1, 1),
        servicer="Rocket Mortgage",
        loan_balance_cents=39_000_000,
        principal_paid_cents=50_000,
        interest_paid_cents=200_000,
        escrow_paid_cents=32_000,
        payment_amount_cents=282_000,
        source_file_hash="hash-1",
    )
    defaults.update(overrides)
    stmt = MortgageStatement(**defaults)
    session.add(stmt)
    session.commit()
    session.refresh(stmt)
    return stmt


# ── equity_summary ───────────────────────────────────────────────────────

def test_equity_summary_no_statements_falls_back_to_purchase_price_and_original_loan(session):
    home = _make_home(session)
    summary = heq.equity_summary(session, TEST_USER_ID, home.id)
    assert summary["home_value"] == 500000.0
    assert summary["loan_balance"] == 400000.0
    assert summary["equity"] == 100000.0
    assert summary["total_cash_spent"] == 108000.0  # down payment + closing costs
    assert summary["net_gain"] == -8000.0
    assert summary["statements_count"] == 0
    assert summary["has_value_estimate"] is False


def test_equity_summary_with_statement_and_value_estimate(session):
    home = _make_home(session)
    _add_statement(session, home.id)
    home_service.add_value_estimate(session, home.id, date(2026, 1, 15), 57_500_000, "manual")

    summary = heq.equity_summary(session, TEST_USER_ID, home.id)
    assert summary["home_value"] == 575000.0
    assert summary["loan_balance"] == 390000.0
    assert summary["equity"] == 185000.0
    # cash spent = down payment + closing costs + interest + escrow
    assert summary["total_cash_spent"] == 108000.0 + 2000.0 + 320.0
    assert summary["roi_pct"] is not None
    assert summary["has_value_estimate"] is True


def test_equity_summary_uses_latest_estimate_even_when_dated_after_last_statement(session):
    """A manual/automated value estimate added today must show up in the
    current snapshot even though the last uploaded statement is older —
    otherwise updating the home value does nothing until a new statement
    is also uploaded."""
    home = _make_home(session)
    _add_statement(session, home.id, statement_date=date(2026, 1, 1))
    home_service.add_value_estimate(session, home.id, date.today(), 60_000_000, "manual")

    summary = heq.equity_summary(session, TEST_USER_ID, home.id)
    assert summary["home_value"] == 600000.0


def test_equity_summary_roi_none_when_no_cash_spent(session):
    home = _make_home(session, down_payment_cents=0, closing_costs_cents=0)
    summary = heq.equity_summary(session, TEST_USER_ID, home.id)
    assert summary["total_cash_spent"] == 0
    assert summary["roi_pct"] is None


# ── equity_timeline ───────────────────────────────────────────────────────

def test_equity_timeline_accumulates_cash_spent_across_statements(session):
    home = _make_home(session)
    _add_statement(session, home.id, statement_date=date(2026, 1, 1), loan_balance_cents=39_000_000,
                    interest_paid_cents=200_000, escrow_paid_cents=32_000, source_file_hash="h1")
    _add_statement(session, home.id, statement_date=date(2026, 2, 1), loan_balance_cents=38_950_000,
                    interest_paid_cents=199_000, escrow_paid_cents=32_000, source_file_hash="h2")

    timeline = heq.equity_timeline(session, TEST_USER_ID, home.id)
    points = timeline["points"]
    assert len(points) == 2
    assert points[0]["cumulative_cash_spent"] == 108000.0 + 2000.0 + 320.0
    second_expected = 108000.0 + (2000.0 + 1990.0) + (320.0 + 320.0)
    assert points[1]["cumulative_cash_spent"] == round(second_expected, 2)
    # No value estimate yet — falls back to purchase price for both points.
    assert points[0]["home_value"] == 500000.0
    assert points[1]["home_value"] == 500000.0


def test_equity_timeline_uses_value_estimate_as_of_each_statement_date(session):
    home = _make_home(session)
    _add_statement(session, home.id, statement_date=date(2026, 1, 1), source_file_hash="h1")
    _add_statement(session, home.id, statement_date=date(2026, 6, 1), loan_balance_cents=38_000_000, source_file_hash="h2")
    # One estimate before both statements, one between them — each statement
    # should pick the latest estimate at or before its own date.
    home_service.add_value_estimate(session, home.id, date(2025, 12, 1), 54_000_000, "manual")
    home_service.add_value_estimate(session, home.id, date(2026, 3, 1), 56_000_000, "manual")

    timeline = heq.equity_timeline(session, TEST_USER_ID, home.id)
    points = timeline["points"]
    # Jan statement: only the Dec estimate is at-or-before it.
    assert points[0]["home_value"] == 540000.0
    # June statement: both estimates are at-or-before it — uses the later one.
    assert points[1]["home_value"] == 560000.0


def test_equity_timeline_before_any_estimate_uses_earliest_available_as_a_guess(session):
    home = _make_home(session)
    _add_statement(session, home.id, statement_date=date(2026, 1, 1), source_file_hash="h1")
    # Estimate postdates the statement — no past-or-same estimate exists yet,
    # so the earliest available estimate is used as a best guess rather than
    # assuming zero appreciation from the purchase price.
    home_service.add_value_estimate(session, home.id, date(2026, 3, 1), 56_000_000, "manual")

    timeline = heq.equity_timeline(session, TEST_USER_ID, home.id)
    assert timeline["points"][0]["home_value"] == 560000.0


# ── resolution / dispatch ────────────────────────────────────────────────

def test_equity_summary_raises_when_no_home_exists(session):
    try:
        heq.equity_summary(session, TEST_USER_ID, None)
        assert False, "expected ValueError"
    except ValueError as e:
        assert "No home" in str(e)


def test_dispatch_tool_returns_error_dict_when_no_home(session):
    result = heq.dispatch_tool(session, TEST_USER_ID, "home_equity_summary", {})
    assert "error" in result


def test_dispatch_tool_unknown_name(session):
    result = heq.dispatch_tool(session, TEST_USER_ID, "not_a_real_tool", {})
    assert result == {"error": "Unknown tool: not_a_real_tool"}


def test_dispatch_tool_happy_path(session):
    home = _make_home(session)
    result = heq.dispatch_tool(session, TEST_USER_ID, "home_equity_summary", {"home_id": home.id})
    assert "error" not in result
    assert result["home_id"] == home.id
