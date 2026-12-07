from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.security import require_permissions
from app.database import get_db
from app.i18n import error_detail, localized
from app.models import Task, User
from app.schemas import ScoringSettings
from app.services.scoring import (
    DEFAULT_SCORING_FORMULA,
    FormulaError,
    evaluate_formula,
    score_variables,
    validate_formula,
)

router = APIRouter(tags=["settings"])


@router.get("/api/settings/scoring", response_model=ScoringSettings)
def get_scoring_settings(
    user: User = Depends(require_permissions("settings:read")),
) -> ScoringSettings:
    return ScoringSettings(scoring_formula=user.scoring_formula or DEFAULT_SCORING_FORMULA)


@router.put("/api/settings/scoring", response_model=ScoringSettings)
def update_scoring_settings(
    payload: ScoringSettings,
    db: Session = Depends(get_db),
    user: User = Depends(require_permissions("settings:write")),
) -> ScoringSettings:
    try:
        validate_formula(payload.scoring_formula)
    except FormulaError as error:
        raise HTTPException(status_code=422, detail=error_detail(error)) from error
    tasks = db.scalars(
        select(Task).where(
            Task.user_id == user.id,
            Task.priority > 0,
            Task.finished_at.is_(None),
        )
    ).all()
    now = datetime.now(UTC)
    for task in tasks:
        if task.abandoned_by_task_id is not None:
            continue
        try:
            evaluate_formula(payload.scoring_formula, score_variables(task, now))
        except FormulaError as error:
            raise HTTPException(
                status_code=422,
                detail=localized(
                    "api.formulaCannotScoreTask", value1=task.id, value2=error_detail(error)
                ),
            ) from error
    user.scoring_formula = payload.scoring_formula
    db.commit()
    return payload
