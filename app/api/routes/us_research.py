from fastapi import APIRouter, Depends, HTTPException

from app.api.deps import require_member
from app.services.us_daily import SourceUnavailable
from app.services.us_research import Study, analyze

router = APIRouter(prefix='/us-research', tags=['us-research'])


@router.post('/analyze')
def daily_analysis(study: Study, member=Depends(require_member)):
    try:
        return analyze(study)
    except SourceUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
