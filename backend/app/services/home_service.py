"""Persistence for the Home Wealth module: house details, mortgage statement
ingestion, and manual home value entries. Mirrors vitals_service.py's thin
service-behind-router style."""
from datetime import date as DateType, datetime, timezone
from typing import Optional

from sqlmodel import Session, select

from ..models.home import Home, HomeValueEstimate, MortgageStatement
from ..parsers.mortgage_statement_parser import parse_mortgage_statement
from .duplicate_detector import is_duplicate_mortgage_statement


def dollars_to_cents(value: float) -> int:
    return round(value * 100)


def cents_to_dollars(cents: int) -> float:
    return cents / 100


# ─── Home CRUD ──────────────────────────────────────────────────────────

def list_homes(session: Session, user_id: int) -> list[Home]:
    return list(session.exec(select(Home).where(Home.user_id == user_id).order_by(Home.created_at)))


def get_home(session: Session, user_id: int, home_id: int) -> Optional[Home]:
    return session.exec(
        select(Home).where(Home.id == home_id).where(Home.user_id == user_id)
    ).first()


def create_home(
    session: Session,
    user_id: int,
    nickname: str,
    purchase_price_cents: int,
    purchase_date: DateType,
    down_payment_cents: int,
    closing_costs_cents: int,
    original_loan_amount_cents: int,
    interest_rate_pct: float,
    loan_term_months: int,
) -> Home:
    home = Home(
        user_id=user_id,
        nickname=nickname,
        purchase_price_cents=purchase_price_cents,
        purchase_date=purchase_date,
        down_payment_cents=down_payment_cents,
        closing_costs_cents=closing_costs_cents,
        original_loan_amount_cents=original_loan_amount_cents,
        interest_rate_pct=interest_rate_pct,
        loan_term_months=loan_term_months,
    )
    session.add(home)
    session.commit()
    session.refresh(home)
    return home


def update_home(session: Session, home: Home, **fields) -> Home:
    for key, value in fields.items():
        if value is not None:
            setattr(home, key, value)
    home.updated_at = datetime.now(timezone.utc)
    session.add(home)
    session.commit()
    session.refresh(home)
    return home


def delete_home(session: Session, home: Home) -> None:
    for statement in session.exec(
        select(MortgageStatement).where(MortgageStatement.home_id == home.id)
    ):
        session.delete(statement)
    for estimate in session.exec(
        select(HomeValueEstimate).where(HomeValueEstimate.home_id == home.id)
    ):
        session.delete(estimate)
    session.delete(home)
    session.commit()


# ─── Mortgage statements ────────────────────────────────────────────────

def list_mortgage_statements(session: Session, home_id: int) -> list[MortgageStatement]:
    return list(
        session.exec(
            select(MortgageStatement)
            .where(MortgageStatement.home_id == home_id)
            .order_by(MortgageStatement.statement_date)
        )
    )


def save_mortgage_statement(
    session: Session, home_id: int, filename: str, content: bytes, file_hash: str
) -> dict:
    """Parse a mortgage statement PDF and persist it. Returns a per-file
    result dict (mirrors upload.py's file_results shape) — if the statement
    date can't be identified the file is rejected outright since there's no
    sensible key to store it under; every other field defaults to 0 and is
    listed in `missing_fields` so the UI can prompt a manual correction."""
    try:
        parsed = parse_mortgage_statement(content)
    except Exception as e:
        return {"file": filename, "error": f"Parse error: {e}"}

    fields = parsed["fields"]
    statement_date = fields.get("statement_date")
    if statement_date is None:
        return {
            "file": filename,
            "error": "Could not detect a statement date in this PDF — add it manually.",
        }

    if is_duplicate_mortgage_statement(session, home_id, statement_date, file_hash):
        return {
            "file": filename,
            "error": "A statement for this date (or this exact file) was already uploaded.",
            "already_imported": True,
        }

    statement = MortgageStatement(
        home_id=home_id,
        statement_date=statement_date,
        servicer=parsed.get("servicer"),
        loan_balance_cents=dollars_to_cents(fields.get("loan_balance") or 0.0),
        principal_paid_cents=dollars_to_cents(fields.get("principal_paid") or 0.0),
        interest_paid_cents=dollars_to_cents(fields.get("interest_paid") or 0.0),
        escrow_paid_cents=dollars_to_cents(fields.get("escrow_paid") or 0.0),
        payment_amount_cents=(
            dollars_to_cents(fields["payment_amount"])
            if fields.get("payment_amount") is not None
            else None
        ),
        source_file_hash=file_hash,
        parse_confidence=parsed["confidence"],
    )
    session.add(statement)
    session.commit()
    session.refresh(statement)

    return {
        "file": filename,
        "statement_id": statement.id,
        "servicer": statement.servicer,
        "statement_date": str(statement.statement_date),
        "confidence": parsed["confidence"],
        "missing_fields": parsed["missing_fields"],
    }


def get_mortgage_statement(
    session: Session, home_id: int, statement_id: int
) -> Optional[MortgageStatement]:
    return session.exec(
        select(MortgageStatement)
        .where(MortgageStatement.id == statement_id)
        .where(MortgageStatement.home_id == home_id)
    ).first()


def update_mortgage_statement(
    session: Session, statement: MortgageStatement, **fields
) -> MortgageStatement:
    for key, value in fields.items():
        if value is not None:
            setattr(statement, key, value)
    session.add(statement)
    session.commit()
    session.refresh(statement)
    return statement


# ─── Home value estimates ───────────────────────────────────────────────

def list_value_estimates(session: Session, home_id: int) -> list[HomeValueEstimate]:
    return list(
        session.exec(
            select(HomeValueEstimate)
            .where(HomeValueEstimate.home_id == home_id)
            .order_by(HomeValueEstimate.estimated_date)
        )
    )


def add_value_estimate(
    session: Session,
    home_id: int,
    estimated_date: DateType,
    value_cents: int,
    source: str,
) -> HomeValueEstimate:
    estimate = HomeValueEstimate(
        home_id=home_id,
        estimated_date=estimated_date,
        value_cents=value_cents,
        source=source,
    )
    session.add(estimate)
    session.commit()
    session.refresh(estimate)
    return estimate
