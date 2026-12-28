"""Tests for /api/homes: CRUD, mortgage statement upload/dedup/correction,
value estimates, and per-user ownership isolation."""
from datetime import date
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.main import app
from app.database import get_session
from app.dependencies import get_current_user
from app.services import home_service
from tests.conftest import TEST_USER_ID

OTHER_USER_ID = 2

HOME_PAYLOAD = {
    "nickname": "123 Main St",
    "purchase_price": 500000,
    "purchase_date": "2022-06-01",
    "down_payment": 100000,
    "closing_costs": 8000,
    "original_loan_amount": 400000,
    "interest_rate_pct": 6.125,
    "loan_term_months": 360,
}


def _override(session):
    def _dep():
        yield session
    return _dep


def _client(session, user_id=TEST_USER_ID):
    app.dependency_overrides[get_session] = _override(session)
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(
        id=user_id, email=f"user{user_id}@example.com"
    )
    return TestClient(app)


def _create_home(client, payload=None):
    res = client.post("/api/homes", json=payload or HOME_PAYLOAD)
    assert res.status_code == 200, res.text
    return res.json()


# ── Home CRUD ────────────────────────────────────────────────────────────

def test_create_and_get_home(session):
    client = _client(session)
    try:
        home = _create_home(client)
        assert home["nickname"] == "123 Main St"
        assert home["purchase_price"] == 500000
        assert home["interest_rate_pct"] == 6.125  # exercises the eighth-point fraction

        res = client.get(f"/api/homes/{home['id']}")
        assert res.status_code == 200
        assert res.json()["id"] == home["id"]
    finally:
        app.dependency_overrides.clear()


def test_create_home_rejects_future_purchase_date(session):
    client = _client(session)
    try:
        res = client.post("/api/homes", json=dict(HOME_PAYLOAD, purchase_date="2099-01-01"))
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_create_home_rejects_negative_amount(session):
    client = _client(session)
    try:
        res = client.post("/api/homes", json=dict(HOME_PAYLOAD, down_payment=-1))
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_update_home(session):
    client = _client(session)
    try:
        home = _create_home(client)
        res = client.patch(f"/api/homes/{home['id']}", json={"nickname": "Lake House"})
        assert res.status_code == 200
        assert res.json()["nickname"] == "Lake House"
        assert res.json()["purchase_price"] == 500000  # untouched fields preserved
    finally:
        app.dependency_overrides.clear()


def test_delete_home(session):
    client = _client(session)
    try:
        home = _create_home(client)
        res = client.delete(f"/api/homes/{home['id']}")
        assert res.status_code == 200
        assert client.get(f"/api/homes/{home['id']}").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_user_cannot_access_another_users_home(session):
    client_a = _client(session, user_id=TEST_USER_ID)
    try:
        home = _create_home(client_a)
    finally:
        app.dependency_overrides.clear()

    client_b = _client(session, user_id=OTHER_USER_ID)
    try:
        res = client_b.get(f"/api/homes/{home['id']}")
        assert res.status_code == 404
    finally:
        app.dependency_overrides.clear()


# ── Mortgage statement upload ────────────────────────────────────────────

_PARSED_FIELDS = {
    "statement_date": date(2026, 11, 1),
    "loan_balance": 350245.67,
    "principal_paid": 450.23,
    "interest_paid": 1205.44,
    "escrow_paid": 320.00,
    "payment_amount": 1975.67,
}


def _patch_parser(monkeypatch, fields=None, servicer="Rocket Mortgage", missing=None, confidence=1.0):
    def fake_parse(content: bytes) -> dict:
        return {
            "servicer": servicer,
            "confidence": confidence,
            "fields": fields if fields is not None else _PARSED_FIELDS,
            "missing_fields": missing or [],
        }
    monkeypatch.setattr(home_service, "parse_mortgage_statement", fake_parse)


def test_upload_mortgage_statement_rejects_non_pdf(session):
    client = _client(session)
    try:
        home = _create_home(client)
        res = client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.txt", b"not a pdf", "text/plain")},
        )
        assert res.status_code == 200
        assert res.json()["file_results"][0]["error"] == "File must be a PDF"
    finally:
        app.dependency_overrides.clear()


def test_upload_mortgage_statement_persists_parsed_fields(session, monkeypatch):
    client = _client(session)
    try:
        home = _create_home(client)
        _patch_parser(monkeypatch)
        res = client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        assert res.status_code == 200
        result = res.json()["file_results"][0]
        assert result["servicer"] == "Rocket Mortgage"
        assert result["missing_fields"] == []

        statements = client.get(f"/api/homes/{home['id']}/mortgage-statements").json()
        assert len(statements) == 1
        assert statements[0]["loan_balance"] == 350245.67
        assert statements[0]["interest_paid"] == 1205.44
    finally:
        app.dependency_overrides.clear()


def test_upload_mortgage_statement_rejects_file_without_statement_date(session, monkeypatch):
    client = _client(session)
    try:
        home = _create_home(client)
        fields = dict(_PARSED_FIELDS, statement_date=None)
        _patch_parser(monkeypatch, fields=fields, missing=["statement_date"])
        res = client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        assert res.status_code == 200
        result = res.json()["file_results"][0]
        assert "error" in result
        assert client.get(f"/api/homes/{home['id']}/mortgage-statements").json() == []
    finally:
        app.dependency_overrides.clear()


def test_upload_same_statement_twice_is_deduped(session, monkeypatch):
    client = _client(session)
    try:
        home = _create_home(client)
        _patch_parser(monkeypatch)
        content = b"%PDF-1.4 fake statement bytes"
        client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.pdf", content, "application/pdf")},
        )
        res = client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.pdf", content, "application/pdf")},
        )
        result = res.json()["file_results"][0]
        assert result.get("already_imported") is True

        statements = client.get(f"/api/homes/{home['id']}/mortgage-statements").json()
        assert len(statements) == 1
    finally:
        app.dependency_overrides.clear()


def test_update_mortgage_statement_manual_correction(session, monkeypatch):
    client = _client(session)
    try:
        home = _create_home(client)
        missing_fields = dict(_PARSED_FIELDS, escrow_paid=None)
        _patch_parser(monkeypatch, fields=missing_fields, missing=["escrow_paid"])
        client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        statement = client.get(f"/api/homes/{home['id']}/mortgage-statements").json()[0]
        assert statement["escrow_paid"] == 0

        res = client.patch(
            f"/api/homes/{home['id']}/mortgage-statements/{statement['id']}",
            json={"escrow_paid": 320.00},
        )
        assert res.status_code == 200
        assert res.json()["escrow_paid"] == 320.00
    finally:
        app.dependency_overrides.clear()


# ── Value estimates ───────────────────────────────────────────────────────

def test_add_manual_value_estimate(session):
    client = _client(session)
    try:
        home = _create_home(client)
        res = client.post(
            f"/api/homes/{home['id']}/value-estimates",
            json={"estimated_date": "2026-11-01", "value": 575000},
        )
        assert res.status_code == 200
        assert res.json()["source"] == "manual"
        assert res.json()["value"] == 575000
    finally:
        app.dependency_overrides.clear()


def test_auto_value_estimate_503_when_rentcast_not_configured(session):
    client = _client(session)
    try:
        home = _create_home(client)
        res = client.post(
            f"/api/homes/{home['id']}/value-estimates/auto",
            params={"address": "123 Main St, Springfield, IL"},
        )
        assert res.status_code == 503
    finally:
        app.dependency_overrides.clear()


# ── Equity timeline ────────────────────────────────────────────────────────

def test_equity_timeline_endpoint_reflects_statements_and_value(session, monkeypatch):
    client = _client(session)
    try:
        home = _create_home(client)
        _patch_parser(monkeypatch)
        client.post(
            f"/api/homes/{home['id']}/mortgage-statements",
            files={"files": ("statement.pdf", b"%PDF-1.4 fake", "application/pdf")},
        )
        client.post(
            f"/api/homes/{home['id']}/value-estimates",
            json={"estimated_date": "2026-11-01", "value": 575000},
        )

        res = client.get(f"/api/homes/{home['id']}/equity-timeline")
        assert res.status_code == 200
        body = res.json()
        assert body["summary"]["home_value"] == 575000
        assert body["summary"]["loan_balance"] == 350245.67
        assert len(body["timeline"]) == 1
    finally:
        app.dependency_overrides.clear()
