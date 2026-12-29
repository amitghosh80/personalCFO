from datetime import date

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session

from ..config import get_settings
from ..database import get_session
from ..dependencies import get_current_user
from ..models.user import User
from ..services import recommendation_engine, savings_goal_service

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])

_DISABLED_RESPONSE = {"status": "disabled", "recommendations": [], "goals": []}


@router.get("")
def get_recommendations(
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if not get_settings().savings_recommendations_enabled:
        return _DISABLED_RESPONSE

    today = date.today()
    result = recommendation_engine.get_recommendations(session, current_user.id, today)

    suppressed = savings_goal_service.suppressed_keys(session, current_user.id, today)
    result["recommendations"] = [c for c in result["recommendations"] if c["key"] not in suppressed]
    result["goals"] = savings_goal_service.list_goals_with_tracking(session, current_user.id, today)
    return result


@router.post("/{key}/accept")
def accept_recommendation(
    key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if not get_settings().savings_recommendations_enabled:
        raise HTTPException(status_code=404, detail="Savings recommendations are not enabled")
    try:
        goal = savings_goal_service.accept(session, current_user.id, key, date.today())
    except savings_goal_service.GoalConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return savings_goal_service.recompute_tracking(session, goal, date.today())


@router.post("/{key}/dismiss")
def dismiss_recommendation(
    key: str,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    if not get_settings().savings_recommendations_enabled:
        raise HTTPException(status_code=404, detail="Savings recommendations are not enabled")
    goal = savings_goal_service.dismiss(session, current_user.id, key)
    return {
        "id": goal.id,
        "key": goal.recommendation_key,
        "status": goal.status,
        "responded_at": goal.responded_at.isoformat(),
    }


@router.delete("/goals/{goal_id}")
def undo_or_stop_goal(
    goal_id: int,
    session: Session = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = savings_goal_service.undo_or_stop(session, current_user.id, goal_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Savings goal not found")
    return result
