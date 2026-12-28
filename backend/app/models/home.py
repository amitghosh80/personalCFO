from datetime import date, datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


class Home(SQLModel, table=True):
    __tablename__ = "home"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", index=True)
    nickname: str
    purchase_price_cents: int
    purchase_date: date
    down_payment_cents: int
    closing_costs_cents: int = Field(default=0)
    original_loan_amount_cents: int
    # A plain float percentage (e.g. 6.125) — mortgage rates commonly carry
    # eighth-of-a-percent fractions, which don't fit integer basis points.
    interest_rate_pct: float
    loan_term_months: int
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MortgageStatement(SQLModel, table=True):
    __tablename__ = "mortgage_statement"

    id: Optional[int] = Field(default=None, primary_key=True)
    home_id: int = Field(foreign_key="home.id", index=True)
    statement_date: date
    servicer: Optional[str] = Field(default=None)
    loan_balance_cents: int
    principal_paid_cents: int
    interest_paid_cents: int
    escrow_paid_cents: int = Field(default=0)
    payment_amount_cents: Optional[int] = Field(default=None)
    source_file_hash: str = Field(index=True)
    parse_confidence: float = Field(default=1.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class HomeValueEstimate(SQLModel, table=True):
    __tablename__ = "home_value_estimate"

    id: Optional[int] = Field(default=None, primary_key=True)
    home_id: int = Field(foreign_key="home.id", index=True)
    estimated_date: date
    value_cents: int
    source: str
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
