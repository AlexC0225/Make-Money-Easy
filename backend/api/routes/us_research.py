from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from backend.api.deps import get_db_session, require_member, simulation_cash
from backend.services.market.us_daily import SourceUnavailable
from backend.services.market.us_research import QuoteRequest, Study, analyze, quote, reference

router = APIRouter(prefix='/us-research', tags=['us-research'])


def _read_daily(operation, spec):
    try:
        return operation(spec)
    except SourceUnavailable as exc:
        raise HTTPException(502, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post('/quote')
def daily_quote(request: QuoteRequest, member=Depends(require_member)):
    return _read_daily(quote, request)


@router.get('/reference')
def daily_reference(symbol: Literal['SPY', 'QQQ'], member=Depends(require_member)):
    return _read_daily(reference, symbol)


@router.post('/analyze')
def daily_analysis(study: Study, db=Depends(get_db_session), member=Depends(require_member)):
    capital, source = simulation_cash(db, study.cash_scope,
                                      study.capital if 'capital' in study.model_fields_set else None,
                                      currency='USD', default=study.capital, expected_cash=study.expected_cash)
    report = _read_daily(analyze, study.model_copy(update={'capital': capital}))
    if source:
        report['cash_source'] = source
    return report
