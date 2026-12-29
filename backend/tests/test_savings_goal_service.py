"""Tests for savings_goal_service.py (AMI-87): accept/dismiss/undo/stop,
idempotency, 409-on-stale, the Dec-28-accept-→-January tracking start rule,
3-month close-out, 180-day dismissal expiry, and ownership via the router."""
import calendar
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session
from app.dependencies import get_current_user
from app.config import get_settings
from app.models.transaction import TransactionType
from app.services import savings_goal_service as svc
from tests.conftest import TEST_USER_ID

OTHER_USER_ID = 2


@pytest.fixture(autouse=True)
def _enable_feature_flag():
    settings = get_settings()
    original = settings.savings_recommendations_enabled
    settings.savings_recommendations_enabled = True
    yield
    settings.savings_recommendations_enabled = original


def _pad_month(make_txn, ym: str):
    year, month = ym.split("-")
    last_day = calendar.monthrange(int(year), int(month))[1]
    make_txn(day=f"{ym}-01", amount=1.0, txn_type=TransactionType.debit,
             description="PADDING", expense_category="utilities", source_file_hash=f"pad-{ym}")
    make_txn(day=f"{ym}-{last_day:02d}", amount=1.0, txn_type=TransactionType.debit,
             description="PADDING", expense_category="utilities", source_file_hash=f"pad-{ym}")


def _dining_month(make_txn, ym: str, total: float, visits: int = 5):
    _pad_month(make_txn, ym)
    per_visit = round(total / visits, 2)
    for i in range(visits):
        make_txn(day=f"{ym}-{10 + i:02d}", amount=per_visit, txn_type=TransactionType.debit,
                 description=f"LOCAL BISTRO {i}", expense_category="food_and_drink",
                 expense_subcategory="restaurant", source_file_hash=f"pad-{ym}")


def _seed_dining(make_txn):
    months = ["2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-07"]
    totals = [410.0, 380.0, 430.0, 520.0, 560.0, 540.0]
    for ym, total in zip(months, totals):
        _dining_month(make_txn, ym, total)


# ─── accept / dismiss / undo-stop (direct service calls) ──────────────────────

def test_accept_is_idempotent(make_txn):
    session = make_txn.__self_session__
    _seed_dining(make_txn)
    today = date(2026, 8, 15)

    g1 = svc.accept(session, TEST_USER_ID, "dining", today)
    g2 = svc.accept(session, TEST_USER_ID, "dining", today)
    assert g1.id == g2.id

    from sqlmodel import select
    from app.models.savings_goal import SavingsGoal
    rows = session.exec(
        select(SavingsGoal).where(SavingsGoal.user_id == TEST_USER_ID).where(SavingsGoal.status == "active")
    ).all()
    assert len(rows) == 1


def test_accept_raises_conflict_when_pattern_no_longer_qualifies(make_txn):
    session = make_txn.__self_session__
    today = date(2026, 8, 15)
    with pytest.raises(svc.GoalConflictError):
        svc.accept(session, TEST_USER_ID, "dining", today)


def test_dismiss_is_idempotent_and_keeps_original_clock(make_txn):
    session = make_txn.__self_session__
    g1 = svc.dismiss(session, TEST_USER_ID, "dining", date(2026, 1, 1))
    g2 = svc.dismiss(session, TEST_USER_ID, "dining", date(2026, 6, 1))
    assert g1.id == g2.id
    assert g1.responded_at.date() == date(2026, 1, 1)


def test_dismissal_suppresses_then_expires_after_180_days(make_txn):
    session = make_txn.__self_session__
    svc.dismiss(session, TEST_USER_ID, "dining", date(2026, 1, 1))

    assert "dining" in svc.suppressed_keys(session, TEST_USER_ID, date(2026, 3, 1))
    assert "dining" not in svc.suppressed_keys(session, TEST_USER_ID, date(2026, 8, 1))  # 180+ days later


def test_active_goal_suppresses_the_key(make_txn):
    session = make_txn.__self_session__
    _seed_dining(make_txn)
    today = date(2026, 8, 15)
    svc.accept(session, TEST_USER_ID, "dining", today)
    assert "dining" in svc.suppressed_keys(session, TEST_USER_ID, today)


def test_undo_dismissal_removes_suppression(make_txn):
    session = make_txn.__self_session__
    goal = svc.dismiss(session, TEST_USER_ID, "dining", date(2026, 1, 1))
    result = svc.undo_or_stop(session, TEST_USER_ID, goal.id)
    assert result["status"] == "deleted"
    assert "dining" not in svc.suppressed_keys(session, TEST_USER_ID, date(2026, 1, 2))


def test_stop_active_goal_does_not_resuppress(make_txn):
    session = make_txn.__self_session__
    _seed_dining(make_txn)
    today = date(2026, 8, 15)
    goal = svc.accept(session, TEST_USER_ID, "dining", today)
    result = svc.undo_or_stop(session, TEST_USER_ID, goal.id)
    assert result["status"] == "stopped"
    assert "dining" not in svc.suppressed_keys(session, TEST_USER_ID, today)


# ─── tracking state machine ────────────────────────────────────────────────────

def test_december_28_acceptance_starts_tracking_in_january(make_txn):
    session = make_txn.__self_session__
    _seed_dining(make_txn)
    acceptance_day = date(2026, 12, 28)
    goal = svc.accept(session, TEST_USER_ID, "dining", acceptance_day)

    months = svc._tracked_months(acceptance_day)
    assert months[0] == "2027-01"

    tracking = svc.recompute_tracking(session, goal, date(2026, 12, 29))
    assert tracking["state"] == "waiting"
    assert tracking["measured"] == []


def test_tracking_closes_out_after_three_measured_months(make_txn):
    session = make_txn.__self_session__
    _seed_dining(make_txn)
    acceptance_day = date(2026, 7, 20)
    goal = svc.accept(session, TEST_USER_ID, "dining", acceptance_day)
    assert goal.target_monthly_cents == 41000  # $410.00

    # Spend at/under target for the 3 tracked months (Aug, Sep, Oct).
    for ym in ("2026-08", "2026-09", "2026-10"):
        _dining_month(make_txn, ym, 400.0)

    tracking = svc.recompute_tracking(session, goal, date(2026, 11, 15))
    assert len(tracking["measured"]) == 3
    assert all(m["state"] == "met" for m in tracking["measured"])
    assert tracking["status"] == "completed"


# ─── router: enable flag, ownership, HTTP flow ─────────────────────────────────

def _override(session):
    def _dep():
        yield session
    return _dep


def _client(session, user_id=TEST_USER_ID):
    app.dependency_overrides[get_session] = _override(session)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=user_id, email=f"user{user_id}@example.com", vitals_prompt_dismissed_at=None
    )
    return TestClient(app)


def test_router_returns_disabled_status_when_flag_off(make_txn):
    get_settings().savings_recommendations_enabled = False
    client = _client(make_txn.__self_session__)
    try:
        res = client.get("/api/recommendations")
        assert res.status_code == 200
        assert res.json()["status"] == "disabled"
    finally:
        app.dependency_overrides.clear()
        get_settings().savings_recommendations_enabled = True


def test_router_accept_dismiss_and_undo_flow(make_txn):
    _seed_dining(make_txn)
    client = _client(make_txn.__self_session__)
    try:
        res = client.get("/api/recommendations")
        assert res.status_code == 200
        keys = [c["key"] for c in res.json()["recommendations"]]
        assert "dining" in keys

        res = client.post("/api/recommendations/dining/accept")
        assert res.status_code == 200
        assert res.json()["status"] == "active"

        res = client.get("/api/recommendations")
        keys = [c["key"] for c in res.json()["recommendations"]]
        assert "dining" not in keys  # now tracked, not re-suggested
        goal_ids = [g["id"] for g in res.json()["goals"]]
        assert len(goal_ids) == 1

        res = client.delete(f"/api/recommendations/goals/{goal_ids[0]}")
        assert res.status_code == 200
        assert res.json()["status"] == "stopped"
    finally:
        app.dependency_overrides.clear()


def test_router_accept_conflict_returns_409(make_txn):
    client = _client(make_txn.__self_session__)
    try:
        res = client.post("/api/recommendations/dining/accept")
        assert res.status_code == 409
    finally:
        app.dependency_overrides.clear()


def test_router_goal_ownership_is_enforced(make_txn):
    _seed_dining(make_txn)
    client = _client(make_txn.__self_session__, user_id=TEST_USER_ID)
    goal_id = None
    try:
        res = client.post("/api/recommendations/dining/accept")
        goal_id = res.json()["id"]
    finally:
        app.dependency_overrides.clear()

    other_client = _client(make_txn.__self_session__, user_id=OTHER_USER_ID)
    try:
        res = other_client.delete(f"/api/recommendations/goals/{goal_id}")
        assert res.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_clear_all_data_removes_savings_goals(make_txn):
    _seed_dining(make_txn)
    client = _client(make_txn.__self_session__)
    try:
        client.post("/api/recommendations/dining/accept")
        res = client.delete("/api/data")
        assert res.status_code == 200

        from sqlmodel import select
        from app.models.savings_goal import SavingsGoal
        remaining = make_txn.__self_session__.exec(
            select(SavingsGoal).where(SavingsGoal.user_id == TEST_USER_ID)
        ).all()
        assert remaining == []
    finally:
        app.dependency_overrides.clear()
