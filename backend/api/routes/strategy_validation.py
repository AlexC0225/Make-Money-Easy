from datetime import timezone
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_member, simulation_cash
from backend.db.models.strategy_validation import StrategyValidationJob
from backend.db.models.user import User
from backend.schemas.strategy_validation import ValidationSubmission
from backend.services.portfolio.simulation_cash import visible_study
from backend.services.market import daily_data_readiness
from backend.services.backtests.backtest_experiment import strategy_manifest
from backend.services.market.twstock_client import TwStockClient
from backend.services.research.validation_universe import ValidationError, resolve_universe, supported_strategies
from backend.services.research.watchlist_service import WatchlistService

router = APIRouter(prefix='/strategy-validation', tags=['strategy-validation'])


def _studies(db, owner_id):
    return select(StrategyValidationJob).where(
        StrategyValidationJob.owner_id == owner_id, visible_study(db, StrategyValidationJob.request))


def summary(row):
    created = row.created_at
    return dict(id=row.id, status=row.status, request=row.request, progress=row.progress,
                created_at=created if created.tzinfo else created.replace(tzinfo=timezone.utc))


@router.get('/options')
def options(db: Session = Depends(get_db_session)):
    return [{'name': name, 'title': s.title, 'description': s.description,
             'minimum_history': s.minimum_required_history, 'version': s.version}
            for name, s in supported_strategies(db).items()]


@router.get('/evidence/{strategy_name}')
def latest_evidence(strategy_name: str, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    """Link the screener to this member's latest study of this exact rule."""
    strategy = supported_strategies(db).get(strategy_name)
    if not strategy:
        return {'evidence': None}
    manifest = strategy_manifest(strategy)
    job = StrategyValidationJob
    matches = _studies(db, member.id).where(job.status == 'succeeded',
                                job.request['strategy_name'].as_string() == strategy_name,
                                job.request['implementation_version'].as_string() == manifest['implementation_version']
                                ).order_by(job.created_at.desc(), job.id.desc())
    for row in db.scalars(matches):
        if row.request['parameters'] != manifest['parameters'] or row.request['strategy_version'] != strategy.version:
            continue
        report = row.result
        if not report or len(report.get('samples', [])) != 2:
            continue
        holdout = report['samples'][1]
        performance = holdout['performance'] or {}
        metrics = performance.get('metrics', {})
        return {'evidence': dict(
            job_id=row.id, version=strategy.version, universe_size=len(row.request['universe']),
            split=holdout['start'], end=holdout['end'], closed_trades=performance.get('closed_trade_count', 0),
            total_return=metrics.get('total_return', {}).get('value'),
            max_drawdown=metrics.get('max_drawdown', {}).get('value'),
            benchmark=holdout['benchmark']['total_return'], gaps=len(holdout['coverage_gaps']),
            slippage_bps=row.request['slippage_bps'],
        )}
    return {'evidence': None}


@router.post('', status_code=202)
def submit(plan: ValidationSubmission, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    amount, source = simulation_cash(db, plan.cash_scope,
                                     plan.initial_cash if 'initial_cash' in plan.model_fields_set else None,
                                     default=plan.initial_cash)
    strategy = supported_strategies(db).get(plan.strategy_name)
    if strategy is None:
        raise HTTPException(400, '此策略不支援收盤選股排序。')
    if plan.end_date > daily_data_readiness.market_now().date():
        raise HTTPException(400, '結束日不可晚於今日。')
    try:
        stocks = resolve_universe(db, plan.codes)
    except ValidationError as exc:
        raise HTTPException(400, str(exc)) from exc
    # Freeze universe membership before queueing. The worker reads bars at execution.
    manifest = strategy_manifest(strategy)
    exclusions = WatchlistService(db, TwStockClient()).exclusions(member.id) if plan.use_exclusions else []
    request = {**plan.model_dump(mode='json', exclude={'cash_scope'}), 'initial_cash': amount, 'universe': list(stocks),
               'exclusions': [code for code in exclusions if code in stocks],
               'implementation_version': manifest['implementation_version'], 'parameters': manifest['parameters'],
               'strategy_title': strategy.title, 'strategy_version': strategy.version}
    if source:
        request['cash_source'] = source
    active = select(StrategyValidationJob).where(
        StrategyValidationJob.owner_id == member.id, StrategyValidationJob.status.in_(['queued', 'running']))
    pending = db.scalar(active)
    if pending is not None:
        if pending.request == request:
            return summary(pending)
        raise HTTPException(409, '已有策略驗證進行中，請等候完成後再提交。')
    row = StrategyValidationJob(id=str(uuid4()), owner_id=member.id, status='queued', progress='等待背景驗證', request=request)
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        pending = db.scalar(active)
        if pending and pending.request == request:
            return summary(pending)
        if not pending:
            raise
        raise HTTPException(409, '已有策略驗證進行中，請等候完成後再提交。') from exc
    return summary(row)


@router.get('')
def recent(db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    query = _studies(db, member.id).order_by(
        StrategyValidationJob.created_at.desc(), StrategyValidationJob.id.desc()).limit(20)
    return [summary(row) for row in db.scalars(query)]


@router.get('/{job_id}')
def detail(job_id: str, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    row = db.scalar(_studies(db, member.id).where(StrategyValidationJob.id == job_id))
    if row is None:
        raise HTTPException(404, '找不到可檢視的策略驗證。')
    return {**summary(row), 'result': row.result}
