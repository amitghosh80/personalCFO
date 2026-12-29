from datetime import datetime, timezone
from typing import Optional

from sqlmodel import Field, SQLModel


class SavingsGoal(SQLModel, table=True):
    """A user's accept/dismiss response to a savings recommendation, and (for
    accepted goals) the baseline/target used to track results. Suggestions
    themselves are never stored — only computed on request from the ledger
    (see recommendation_engine.py) — this table exists purely to remember
    what the user decided and to recompute tracking state against it later."""

    __tablename__ = "savings_goal"

    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="app_user.id", index=True)
    recommendation_key: str = Field(index=True)
    status: str  # "active" | "dismissed" | "completed" | "stopped"
    baseline_monthly_cents: Optional[int] = Field(default=None)
    target_monthly_cents: Optional[int] = Field(default=None)
    snapshot: Optional[bytes] = Field(default=None)  # Fernet-encrypted json.dumps(card)
    responded_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    closed_at: Optional[datetime] = Field(default=None)
