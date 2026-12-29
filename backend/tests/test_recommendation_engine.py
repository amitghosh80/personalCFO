"""Tests for the Savings Recommendations engine (AMI-87): the three worked
examples from specs/Savings Recommendations.md, plus the correctness guards
the spec calls out explicitly (Uber Eats guard, subscription service-type
grouping, missing-account-statement eligible months, no double-counting,
minimum-saving thresholds, family-level cap)."""
from datetime import date

from app.models.transaction import TransactionType
from app.services import recommendation_engine as rec

TODAY = date(2026, 9, 15)


def _get(session, today=TODAY):
    return rec.get_recommendations(session, 1, today=today)


def _pad_month(make_txn, ym: str):
    """Minimal padding transaction reaching both calendar edges of `ym`, so
    month_completeness marks it complete, without affecting any pattern
    detector (category is inert for all four)."""
    year, month = ym.split("-")
    import calendar as _cal
    last_day = _cal.monthrange(int(year), int(month))[1]
    make_txn(day=f"{ym}-01", amount=1.0, txn_type=TransactionType.debit,
             description="PADDING", expense_category="utilities",
             source_file_hash=f"pad-{ym}")
    make_txn(day=f"{ym}-{last_day:02d}", amount=1.0, txn_type=TransactionType.debit,
             description="PADDING", expense_category="utilities",
             source_file_hash=f"pad-{ym}")


def _dining_month(make_txn, ym: str, total: float, visits: int = 5):
    _pad_month(make_txn, ym)
    per_visit = round(total / visits, 2)
    for i in range(visits):
        make_txn(day=f"{ym}-{10 + i:02d}", amount=per_visit, txn_type=TransactionType.debit,
                 description=f"LOCAL BISTRO {i}", expense_category="food_and_drink",
                 expense_subcategory="restaurant", source_file_hash=f"pad-{ym}")


def test_dining_worked_example_matches_spec_exactly(make_txn):
    months = ["2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-07"]
    totals = [410.0, 380.0, 430.0, 520.0, 560.0, 540.0]
    for ym, total in zip(months, totals):
        _dining_month(make_txn, ym, total)

    result = _get(make_txn.__self_session__, today=date(2026, 8, 15))
    assert result["status"] == "ok"
    dining = next(c for c in result["recommendations"] if c["key"] == "dining")
    assert dining["method"] == "lower_month"
    assert dining["recent_monthly"] == 540.0
    assert dining["target_monthly"] == 410.0
    assert dining["estimated_monthly_saving"] == 130.0
    assert dining["confidence_label"] == "high"
    assert dining["period"] == {"start": "2026-02", "end": "2026-07"}


def _rideshare_flat_months(make_txn, months, rides_per_month=18, fare=19.0):
    for ym in months:
        _pad_month(make_txn, ym)
        for i in range(rides_per_month):
            make_txn(day=f"{ym}-{(i % 27) + 1:02d}", amount=fare, txn_type=TransactionType.debit,
                     description=f"UBER TRIP {i}", expense_category="transportation",
                     expense_subcategory="rideshare", source_file_hash=f"pad-{ym}")


def test_rideshare_worked_example_matches_spec_exactly(make_txn):
    months = ["2026-06", "2026-07", "2026-08"]
    _rideshare_flat_months(make_txn, months)

    result = _get(make_txn.__self_session__, today=date(2026, 9, 15))
    assert result["status"] == "ok"
    ride = next(c for c in result["recommendations"] if c["key"] == "rideshare")
    assert ride["method"] == "fewer_purchases"
    assert ride["purchases_removed"] == 4
    assert ride["median_purchase"] == 19.0
    assert ride["estimated_monthly_saving"] == 76.0


def _subscription_month(make_txn, ym: str, day: int, merchant: str, amount: float):
    make_txn(day=f"{ym}-{day:02d}", amount=amount, txn_type=TransactionType.debit,
             description=merchant, expense_category="subscriptions",
             expense_subcategory="streaming", source_file_hash=f"sub-{ym}")


def test_subscription_overlap_worked_example_matches_spec_exactly(make_txn):
    months = ["2026-06", "2026-07", "2026-08"]
    for ym in months:
        _pad_month(make_txn, ym)
        _subscription_month(make_txn, ym, 5, "NETFLIX.COM", 17.99)
        _subscription_month(make_txn, ym, 7, "HULU 123 LLC", 10.99)
        _subscription_month(make_txn, ym, 9, "DISNEY PLUS", 7.99)

    result = _get(make_txn.__self_session__, today=date(2026, 9, 15))
    assert result["status"] == "ok"
    sub = next(c for c in result["recommendations"] if c["key"] == "subscriptions:video")
    assert sub["estimated_monthly_saving"] == 7.99
    assert sub["estimated_annual_saving"] == 95.88


def test_netflix_and_spotify_are_not_reported_as_overlap(make_txn):
    months = ["2026-06", "2026-07", "2026-08"]
    for ym in months:
        _pad_month(make_txn, ym)
        _subscription_month(make_txn, ym, 5, "NETFLIX.COM", 17.99)
        _subscription_month(make_txn, ym, 7, "SPOTIFY USA", 10.99)

    result = _get(make_txn.__self_session__, today=date(2026, 9, 15))
    keys = [c["key"] for c in result["recommendations"]]
    assert "subscriptions:video" not in keys
    assert "subscriptions:music" not in keys


def test_netflix_and_hulu_are_reported_as_overlap(make_txn):
    months = ["2026-06", "2026-07", "2026-08"]
    for ym in months:
        _pad_month(make_txn, ym)
        _subscription_month(make_txn, ym, 5, "NETFLIX.COM", 17.99)
        _subscription_month(make_txn, ym, 7, "HULU 123 LLC", 10.99)

    result = _get(make_txn.__self_session__, today=date(2026, 9, 15))
    keys = [c["key"] for c in result["recommendations"]]
    assert "subscriptions:video" in keys


def test_uber_eats_stored_as_rideshare_is_not_counted_as_a_ride(make_txn):
    """Historical row: mis-tagged as rideshare before the categorizer fix
    shipped. The engine must independently guard against this via
    is_delivery_order, regardless of the stored expense_subcategory."""
    months = ["2026-06", "2026-07", "2026-08"]
    for ym in months:
        _pad_month(make_txn, ym)
        for i in range(18):
            make_txn(day=f"{ym}-{(i % 27) + 1:02d}", amount=19.0, txn_type=TransactionType.debit,
                     description="UBER TRIP", expense_category="transportation",
                     expense_subcategory="rideshare", source_file_hash=f"pad-{ym}")
        # Mis-tagged historical delivery order stored under rideshare.
        make_txn(day=f"{ym}-28", amount=45.0, txn_type=TransactionType.debit,
                 description="UBER *EATS", expense_category="transportation",
                 expense_subcategory="rideshare", source_file_hash=f"pad-{ym}")

    result = _get(make_txn.__self_session__, today=date(2026, 9, 15))
    ride = next(c for c in result["recommendations"] if c["key"] == "rideshare")
    # 45.0 must never appear in the ride total/support set.
    session = make_txn.__self_session__
    from sqlmodel import select
    from app.models.transaction import Transaction
    eats_ids = {
        t.id for t in session.exec(select(Transaction)).all()
        if t.amount == 45.0
    }
    assert not (eats_ids & set(ride["supporting_transactions"]))


def test_missing_account_statement_month_never_serves_as_lower_month(make_txn):
    """Two cards. Card B's statement is missing for March — March looks
    artificially cheap for dining (card B's spending is just absent, not
    actually lower), and must be dropped from the pattern-eligible window
    entirely rather than ever being usable as the lower-month target."""
    for ym in ("2026-02", "2026-03", "2026-04", "2026-05"):
        _pad_month(make_txn, ym)
        for i in range(3):
            make_txn(day=f"{ym}-{10 + i:02d}", amount=50.0, txn_type=TransactionType.debit,
                     description=f"BISTRO A {i}", expense_category="food_and_drink",
                     expense_subcategory="restaurant", source_file_hash=f"cardA-{ym}",
                     institution="Chase", account_last4="1111")
    for ym in ("2026-02", "2026-04", "2026-05"):
        for i in range(3):
            make_txn(day=f"{ym}-{20 + i:02d}", amount=50.0, txn_type=TransactionType.debit,
                     description=f"BISTRO B {i}", expense_category="food_and_drink",
                     expense_subcategory="restaurant", source_file_hash=f"cardB-{ym}",
                     institution="Amex", account_last4="2222")

    session = make_txn.__self_session__
    ledger = rec.load_ledger(session, 1)
    pattern_txns = [
        t for t in ledger
        if t["expense_category"] == "food_and_drink" and t["expense_subcategory"] == "restaurant"
    ]
    global_eligible = rec._complete_months(ledger)
    assert "2026-03" in global_eligible  # globally complete (file-span check passes)
    pattern_eligible = rec._pattern_eligible_months(ledger, pattern_txns, global_eligible)
    assert "2026-03" not in pattern_eligible  # but dropped once account coverage is required

    result = _get(make_txn.__self_session__, today=date(2026, 6, 15))
    dining = next((c for c in result["recommendations"] if c["key"] == "dining"), None)
    if dining is not None and dining["method"] == "lower_month":
        assert dining["target_month"] != "2026-03"


def test_no_transaction_supports_two_patterns(make_txn):
    months = ["2026-02", "2026-03", "2026-04"]
    for ym in months:
        _pad_month(make_txn, ym)
        for i in range(5):
            make_txn(day=f"{ym}-{10 + i:02d}", amount=80.0, txn_type=TransactionType.debit,
                     description=f"BISTRO {i}", expense_category="food_and_drink",
                     expense_subcategory="restaurant", source_file_hash=f"pad-{ym}")
        for i in range(9):
            make_txn(day=f"{ym}-{1 + i:02d}", amount=5.0, txn_type=TransactionType.debit,
                     description=f"STARBUCKS {i}", expense_category="food_and_drink",
                     expense_subcategory="coffee", source_file_hash=f"pad-{ym}")
        for i in range(9):
            make_txn(day=f"{ym}-{1 + i:02d}", amount=22.0, txn_type=TransactionType.debit,
                     description="DOORDASH*ORDER", expense_category="food_and_drink",
                     expense_subcategory="restaurant", source_file_hash=f"pad-{ym}")
        for i in range(5):
            make_txn(day=f"{ym}-{15 + i:02d}", amount=19.0, txn_type=TransactionType.debit,
                     description="UBER TRIP", expense_category="transportation",
                     expense_subcategory="rideshare", source_file_hash=f"pad-{ym}")

    result = _get(make_txn.__self_session__, today=date(2026, 5, 15))
    all_ids = [tid for c in result["recommendations"] for tid in c["supporting_transactions"]]
    assert len(all_ids) == len(set(all_ids))


def test_pattern_below_minimum_saving_is_not_recommended(make_txn):
    """Dining that's flat month-to-month (no usable lower month, so the
    fewer-purchases fallback applies) with a cheap $10/visit median — even the
    fallback's floor-of-1 removal only saves $10/month, under the $15 minimum,
    so no card should be produced."""
    months = ["2026-02", "2026-03", "2026-04", "2026-05"]
    totals = [50.0, 49.0, 51.0, 50.0]
    for ym, total in zip(months, totals):
        _dining_month(make_txn, ym, total)

    result = _get(make_txn.__self_session__, today=date(2026, 6, 15))
    keys = [c["key"] for c in result["recommendations"]]
    assert "dining" not in keys


def test_family_level_cap_shows_at_most_one_card_per_family(make_txn):
    """Two subscription-overlap groups (video + music) must never both show —
    at most one subscriptions card, per the family-level cap."""
    months = ["2026-06", "2026-07", "2026-08"]
    for ym in months:
        _pad_month(make_txn, ym)
        _subscription_month(make_txn, ym, 5, "NETFLIX.COM", 17.99)
        _subscription_month(make_txn, ym, 7, "HULU 123 LLC", 10.99)
        _subscription_month(make_txn, ym, 9, "SPOTIFY USA", 12.99)
        _subscription_month(make_txn, ym, 11, "TIDAL MUSIC", 9.99)

    result = _get(make_txn.__self_session__, today=date(2026, 9, 15))
    sub_cards = [c for c in result["recommendations"] if c["family"] == "subscriptions"]
    assert len(sub_cards) <= 1


def test_insufficient_data_status_under_three_eligible_months(make_txn):
    _dining_month(make_txn, "2026-05", 500.0)
    _dining_month(make_txn, "2026-06", 500.0)
    result = _get(make_txn.__self_session__, today=date(2026, 7, 15))
    assert result["status"] == "insufficient_data"
    assert result["recommendations"] == []
