import hashlib
import logging
from datetime import date as DateType
from decimal import Decimal
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, field_validator
from sqlmodel import Session

from ..database import get_session
from ..dependencies import get_current_user
from ..models.home import Home, MortgageStatement
from ..models.user import User
from ..services import home_service, home_value_service
from ..services.home_equity_service import equity_summary, equity_timeline

router = APIRouter(prefix="/api/homes", tags=["home"])
logger = logging.getLogger("personalcfo.home")

_MAX_AMOUNT = Decimal("100000000")  # $1M in statement-amount terms is common; cap generously


def _is_pdf(content: bytes) -> bool:
    return content[:4] == b"%PDF"


def _non_negative(v: Decimal, info) -> Decimal:
    if v < 0:
        raise ValueError(f"{info.field_name} must not be negative")
    if v > _MAX_AMOUNT:
        raise ValueError(f"{info.field_name} is implausibly large")
    return v


class HomeCreateRequest(BaseModel):
    nickname: str
    purchase_price: Decimal
    purchase_date: DateType
    down_payment: Decimal
    closing_costs: Decimal = Decimal("0")
    original_loan_amount: Decimal
    interest_rate_pct: Decimal
    loan_term_months: int

    @field_validator("purchase_price", "down_payment", "closing_costs", "original_loan_amount")
    @classmethod
    def _validate_amount(cls, v: Decimal, info) -> Decimal:
        return _non_negative(v, info)

    @field_validator("purchase_date")
    @classmethod
    def _validate_purchase_date(cls, v: DateType) -> DateType:
        if v > DateType.today():
            raise ValueError("purchase_date cannot be in the future")
        return v

    @field_validator("interest_rate_pct")
    @classmethod
    def _validate_rate(cls, v: Decimal) -> Decimal:
        if v < 0 or v > 30:
            raise ValueError("interest_rate_pct must be between 0 and 30")
        return v

    @field_validator("loan_term_months")
    @classmethod
    def _validate_term(cls, v: int) -> int:
        if v <= 0 or v > 600:
            raise ValueError("loan_term_months must be between 1 and 600")
        return v

    @field_validator("nickname")
    @classmethod
    def _validate_nickname(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("nickname must not be empty")
        return v


class HomeUpdateRequest(BaseModel):
    nickname: Optional[str] = None
    purchase_price: Optional[Decimal] = None
    purchase_date: Optional[DateType] = None
    down_payment: Optional[Decimal] = None
    closing_costs: Optional[Decimal] = None
    original_loan_amount: Optional[Decimal] = None
    interest_rate_pct: Optional[Decimal] = None
    loan_term_months: Optional[int] = None


class MortgageStatementUpdateRequest(BaseModel):
    statement_date: Optional[DateType] = None
    servicer: Optional[str] = None
    loan_balance: Optional[Decimal] = None
    principal_paid: Optional[Decimal] = None
    interest_paid: Optional[Decimal] = None
    escrow_paid: Optional[Decimal] = None
    payment_amount: Optional[Decimal] = None


class ValueEstimateRequest(BaseModel):
    estimated_date: DateType
    value: Decimal

    @field_validator("value")
    @classmethod
    def _validate_value(cls, v: Decimal, info) -> Decimal:
        return _non_negative(v, info)


def _require_home(session: Session, user_id: int, home_id: int) -> Home:
    home = home_service.get_home(session, user_id, home_id)
    if home is None:
        raise HTTPException(status_code=404, detail="Home not found")
    return home


def _home_out(home: Home) -> dict:
    return {
        "id": home.id,
        "nickname": home.nickname,
        "purchase_price": home_service.cents_to_dollars(home.purchase_price_cents),
        "purchase_date": str(home.purchase_date),
        "down_payment": home_service.cents_to_dollars(home.down_payment_cents),
        "closing_costs": home_service.cents_to_dollars(home.closing_costs_cents),
        "original_loan_amount": home_service.cents_to_dollars(home.original_loan_amount_cents),
        "interest_rate_pct": home.interest_rate_pct,
        "loan_term_months": home.loan_term_months,
        "created_at": home.created_at.isoformat() + "Z",
    }


def _statement_out(statement: MortgageStatement) -> dict:
    return {
        "id": statement.id,
        "home_id": statement.home_id,
        "statement_date": str(statement.statement_date),
        "servicer": statement.servicer,
        "loan_balance": home_service.cents_to_dollars(statement.loan_balance_cents),
        "principal_paid": home_service.cents_to_dollars(statement.principal_paid_cents),
        "interest_paid": home_service.cents_to_dollars(statement.interest_paid_cents),
        "escrow_paid": home_service.cents_to_dollars(statement.escrow_paid_cents),
        "payment_amount": (
            home_service.cents_to_dollars(statement.payment_amount_cents)
            if statement.payment_amount_cents is not None
            else None
        ),
        "parse_confidence": statement.parse_confidence,
    }


# ─── Home CRUD ──────────────────────────────────────────────────────────

@router.post("")
def create_home(
    body: HomeCreateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    home = home_service.create_home(
        session,
        current_user.id,
        nickname=body.nickname,
        purchase_price_cents=home_service.dollars_to_cents(float(body.purchase_price)),
        purchase_date=body.purchase_date,
        down_payment_cents=home_service.dollars_to_cents(float(body.down_payment)),
        closing_costs_cents=home_service.dollars_to_cents(float(body.closing_costs)),
        original_loan_amount_cents=home_service.dollars_to_cents(float(body.original_loan_amount)),
        interest_rate_pct=float(body.interest_rate_pct),
        loan_term_months=body.loan_term_months,
    )
    return _home_out(home)


@router.get("")
def list_homes(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return [_home_out(h) for h in home_service.list_homes(session, current_user.id)]


@router.get("/{home_id}")
def get_home(
    home_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return _home_out(_require_home(session, current_user.id, home_id))


@router.patch("/{home_id}")
def update_home(
    home_id: int,
    body: HomeUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    home = _require_home(session, current_user.id, home_id)
    updates = {}
    if body.nickname is not None:
        updates["nickname"] = body.nickname
    if body.purchase_price is not None:
        updates["purchase_price_cents"] = home_service.dollars_to_cents(float(body.purchase_price))
    if body.purchase_date is not None:
        updates["purchase_date"] = body.purchase_date
    if body.down_payment is not None:
        updates["down_payment_cents"] = home_service.dollars_to_cents(float(body.down_payment))
    if body.closing_costs is not None:
        updates["closing_costs_cents"] = home_service.dollars_to_cents(float(body.closing_costs))
    if body.original_loan_amount is not None:
        updates["original_loan_amount_cents"] = home_service.dollars_to_cents(float(body.original_loan_amount))
    if body.interest_rate_pct is not None:
        updates["interest_rate_pct"] = float(body.interest_rate_pct)
    if body.loan_term_months is not None:
        updates["loan_term_months"] = body.loan_term_months
    home = home_service.update_home(session, home, **updates)
    return _home_out(home)


@router.delete("/{home_id}")
def delete_home(
    home_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    home = _require_home(session, current_user.id, home_id)
    home_service.delete_home(session, home)
    return {"deleted": True}


# ─── Mortgage statements ────────────────────────────────────────────────

@router.post("/{home_id}/mortgage-statements")
async def upload_mortgage_statements(
    home_id: int,
    files: list[UploadFile] = File(...),
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    home = _require_home(session, current_user.id, home_id)
    results = []
    for upload in files:
        content = await upload.read()
        if not _is_pdf(content):
            results.append({"file": upload.filename, "error": "File must be a PDF"})
            continue
        file_hash = hashlib.sha256(content).hexdigest()
        result = home_service.save_mortgage_statement(
            session, home.id, upload.filename, content, file_hash
        )
        results.append(result)
    return {"file_results": results}


@router.get("/{home_id}/mortgage-statements")
def list_mortgage_statements(
    home_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    _require_home(session, current_user.id, home_id)
    return [
        _statement_out(s) for s in home_service.list_mortgage_statements(session, home_id)
    ]


@router.patch("/{home_id}/mortgage-statements/{statement_id}")
def update_mortgage_statement(
    home_id: int,
    statement_id: int,
    body: MortgageStatementUpdateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    _require_home(session, current_user.id, home_id)
    statement = home_service.get_mortgage_statement(session, home_id, statement_id)
    if statement is None:
        raise HTTPException(status_code=404, detail="Mortgage statement not found")

    updates = {}
    if body.statement_date is not None:
        updates["statement_date"] = body.statement_date
    if body.servicer is not None:
        updates["servicer"] = body.servicer
    if body.loan_balance is not None:
        updates["loan_balance_cents"] = home_service.dollars_to_cents(float(body.loan_balance))
    if body.principal_paid is not None:
        updates["principal_paid_cents"] = home_service.dollars_to_cents(float(body.principal_paid))
    if body.interest_paid is not None:
        updates["interest_paid_cents"] = home_service.dollars_to_cents(float(body.interest_paid))
    if body.escrow_paid is not None:
        updates["escrow_paid_cents"] = home_service.dollars_to_cents(float(body.escrow_paid))
    if body.payment_amount is not None:
        updates["payment_amount_cents"] = home_service.dollars_to_cents(float(body.payment_amount))
    statement = home_service.update_mortgage_statement(session, statement, **updates)
    return _statement_out(statement)


# ─── Home value estimates ───────────────────────────────────────────────

@router.post("/{home_id}/value-estimates")
def add_value_estimate(
    home_id: int,
    body: ValueEstimateRequest,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    _require_home(session, current_user.id, home_id)
    estimate = home_service.add_value_estimate(
        session,
        home_id,
        body.estimated_date,
        home_service.dollars_to_cents(float(body.value)),
        source="manual",
    )
    return {
        "id": estimate.id,
        "estimated_date": str(estimate.estimated_date),
        "value": home_service.cents_to_dollars(estimate.value_cents),
        "source": estimate.source,
    }


@router.post("/{home_id}/value-estimates/auto")
def fetch_automated_value_estimate(
    home_id: int,
    address: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    _require_home(session, current_user.id, home_id)
    if not home_value_service.is_configured():
        raise HTTPException(
            status_code=503,
            detail="Automated home value lookups aren't configured yet. Add a value manually for now.",
        )
    try:
        result = home_value_service.fetch_automated_estimate(address)
    except Exception as e:
        logger.warning(f"rentcast lookup failed home_id={home_id}: {e}")
        raise HTTPException(status_code=502, detail="Couldn't fetch an automated value estimate right now.")

    estimate = home_service.add_value_estimate(
        session,
        home_id,
        DateType.today(),
        home_service.dollars_to_cents(result["value"]),
        source="rentcast",
    )
    return {
        "id": estimate.id,
        "estimated_date": str(estimate.estimated_date),
        "value": home_service.cents_to_dollars(estimate.value_cents),
        "source": estimate.source,
    }


# ─── Equity timeline ────────────────────────────────────────────────────

@router.get("/{home_id}/equity-timeline")
def get_equity_timeline(
    home_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    _require_home(session, current_user.id, home_id)
    return {
        "summary": equity_summary(session, current_user.id, home_id),
        "timeline": equity_timeline(session, current_user.id, home_id)["points"],
    }
