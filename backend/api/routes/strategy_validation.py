from datetime import date, timezone
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.api.deps import get_db_session, require_member, simulation_cash
from backend.config import get_settings
from backend.db.models.strategy_validation import StrategyValidationJob
from backend.db.models.stock import Stock
from backend.db.models.user import User
from backend.schemas.strategy_validation import ValidationPlan, ValidationSubmission
from backend.services.portfolio.simulation_cash import visible_study
from backend.services.market import daily_data_readiness
from backend.services.backtests.backtest_experiment import strategy_manifest
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.market.twstock_client import TwStockClient
from backend.services.research.validation_market import read_market
from backend.services.research.validation_reference import build_references
from backend.services.research.validation_replay import build_replay
from backend.services.research.validation_universe import ValidationError, resolve_universe, supported_strategies
from backend.services.research.validation_version import validation_version
from backend.services.research.watchlist_service import WatchlistService

router = APIRouter(prefix='/strategy-validation', tags=['strategy-validation'])


def _studies(db, owner_id):
    return select(StrategyValidationJob).where(
        StrategyValidationJob.owner_id == owner_id, visible_study(db, StrategyValidationJob.request))


def _newest_first(query):
    # SQLite timestamps can tie within a second. Only one job per owner can be pending.
    job = StrategyValidationJob
    return query.order_by(job.created_at.desc(), job.finished_at.desc().nulls_first(), job.id.desc())


def summary(row):
    created = row.created_at
    return dict(id=row.id, status=row.status, request=row.request, progress=row.progress,
                created_at=created if created.tzinfo else created.replace(tzinfo=timezone.utc))


def _current(row, manifest, version):
    request = row.request
    if (request.get('validation_version') != version
            or request.get('strategy_version') != manifest['version']
            or any(request.get(key) != manifest[key] for key in ('implementation_version', 'parameters'))):
        return False
    if row.status != 'succeeded':
        return True
    # An older worker could have accepted a new request without enforcing its contract.
    result = row.result or {}
    return (result.get('validation_version') == version
            and result.get('execution_policy', {}).get('slippage_bps') == request.get('slippage_bps'))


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
    version = validation_version(get_settings())
    job = StrategyValidationJob
    matches = _studies(db, member.id).where(
        job.status == 'succeeded', job.request['strategy_name'].as_string() == strategy_name,
        job.request['validation_version'].as_string() == version,
        job.request['implementation_version'].as_string() == manifest['implementation_version'])
    for row in db.scalars(_newest_first(matches)):
        if not _current(row, manifest, version):
            continue
        samples = row.result.get('samples', [])
        split = row.request.get('split_date') is not None
        if len(samples) != (2 if split else 1):
            continue
        if any(s.get('volume_conflicts', 0) > 0 or s['benchmark'].get('volume_conflicts', 0) > 0 for s in samples):
            # Do not silently substitute a previous run for an invalid latest study.
            return {'evidence': None}
        sample = samples[-1]
        performance = sample['performance'] or {}
        metrics = performance.get('metrics', {})
        return {'evidence': dict(
            job_id=row.id, version=strategy.version, universe_size=len(row.request['universe']),
            period='holdout' if split else 'full', split=sample['start'], end=sample['end'],
            closed_trades=performance.get('closed_trade_count', 0),
            total_return=metrics.get('total_return', {}).get('value'),
            max_drawdown=metrics.get('max_drawdown', {}).get('value'),
            benchmark=sample['benchmark']['total_return'], gaps=len(sample['coverage_gaps']),
            unchecked_days=sum(bool(day['unchecked_holdings']) for day in sample['days']),
            slippage_bps=row.request['slippage_bps'],
        )}
    return {'evidence': None}


@router.post('', status_code=202)
def submit(plan: ValidationSubmission, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    amount, source = simulation_cash(db, plan.cash_scope,
                                     plan.initial_cash if 'initial_cash' in plan.model_fields_set else None,
                                     default=plan.initial_cash, expected_cash=plan.expected_cash)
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
    request = {**plan.model_dump(mode='json', exclude={'cash_scope', 'expected_cash'}),
               'initial_cash': amount, 'universe': list(stocks),
               'exclusions': [code for code in exclusions if code in stocks],
               'validation_version': validation_version(get_settings()),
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
    query = _newest_first(_studies(db, member.id)).limit(20)
    return [summary(row) for row in db.scalars(query)]


def _study(job_id: str, db: Session = Depends(get_db_session), member: User = Depends(require_member)):
    row = db.scalar(_studies(db, member.id).where(StrategyValidationJob.id == job_id))
    if row is None:
        raise HTTPException(404, '找不到可檢視的策略驗證。')
    return row


@router.get('/{job_id}')
def detail(row: StrategyValidationJob = Depends(_study), db: Session = Depends(get_db_session)):
    names = {}
    if row.result:
        names = dict(db.execute(select(Stock.code, Stock.name).where(Stock.code.in_(row.request['universe']))).all())
    strategy = supported_strategies(db).get(row.request['strategy_name'])
    current = strategy is not None and _current(row, strategy_manifest(strategy), validation_version(get_settings()))
    return {**summary(row), 'result': row.result, 'stock_names': names, 'validation_current': current}


def _period(sample: int, row: StrategyValidationJob = Depends(_study)):
    samples = (row.result or {}).get('samples', [])
    if not 0 <= sample < len(samples):
        raise HTTPException(404, '找不到這段模擬結果。')
    period = samples[sample]
    return row, period, [date.fromisoformat(day['date']) for day in period['days']]


@router.get('/{job_id}/reference')
def reference(symbol: Literal['0050', 'TAIEX'], period=Depends(_period), db: Session = Depends(get_db_session)):
    """Compare only the saved market sessions. Never alter the stored simulation."""
    row, _, dates = period
    return build_references(db, dates, row.request['initial_cash'], daily_data_readiness.market_now(),
                            symbol=symbol)[symbol]


@router.get('/{job_id}/replay')
def replay(period=Depends(_period), db: Session = Depends(get_db_session)):
    """Older results only kept fills. Rebuild the chart separately using current local bars."""
    row, sample, dates = period
    if 'replay' in sample:
        return sample['replay']
    trades = sample['trades']
    codes = {trade['stock_code'] for trade in trades}
    if not codes:
        return {}
    stocks = {s.code: s for s in db.scalars(select(Stock).where(Stock.code.in_(codes)))}
    strategy = row.request['strategy_name']
    minimum = row.result['minimum_history']
    plan = ValidationPlan(strategy_name=strategy, start_date=dates[0], end_date=dates[-1])
    try:
        prices, _, _ = read_market(db, stocks, plan, minimum)
    except TradingCalendarServiceError as exc:
        raise HTTPException(409, '暫時無法確認交易日曆，請稍後再試。') from exc
    except ValidationError as exc:
        raise HTTPException(409, '無法從目前行情還原這段日線。') from exc
    return build_replay(strategy, minimum, trades, dates, prices)
