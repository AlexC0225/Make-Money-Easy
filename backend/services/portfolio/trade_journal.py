"""Research decisions and actual user-entered observations, independent of the paper ledger."""
from datetime import date, timedelta, timezone
from math import isfinite

from sqlalchemy import select

from backend.db.models.candidate_batch import CandidateBatch
from backend.db.models.market_data import DailyPrice
from backend.services.market import daily_data_readiness
from backend.services.backtests.backtest_experiment import restore_market, strategy_manifest
from backend.services.research.candidate_market import candidate_stock_market
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source
from backend.services.research.strategy_service import StrategyService, StrategyServiceError
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


def _source_window(source, code, day, strategy):
    stocks, market = restore_market({'market': {code: source}})
    stock = stocks[code]
    bars = [bar for bar in market[code] if bar.trade_date <= day]
    if (stock.code != code or not stock.id or len(bars) < strategy.minimum_required_history
            or bars[-1].trade_date != day or any(a.trade_date >= b.trade_date for a, b in zip(bars, bars[1:]))):
        raise ValueError('無法確認原始行情與訊號日期。')
    return stock.id, bars


def candidate_evidence(session, batch_id, code):
    batch = session.scalar(select(CandidateBatch).where(CandidateBatch.id == batch_id))
    if batch is None:
        raise ValueError('只能追蹤有入選紀錄的精選股票。')
    try:
        result, snapshot = batch.result_json, batch.snapshot_json
        if code not in result['shortlist']['codes'] or code not in snapshot['shortlist']['codes']:
            raise ValueError('只能追蹤有入選紀錄的精選股票。')
        item = next((row for row in result['results'] if row['stock_code'] == code), None)
        if not item or item['status'] != 'candidate' or item['signal'] != 'BUY':
            raise ValueError('缺少入選時的買入訊號。')
        day = date.fromisoformat(item['data_readiness']['expected_data_date'])
        strategy = StrategyService(session).strategies.get(batch.strategy_name)
        if (not strategy or batch.strategy_version != strategy.version or batch.analysis_context != 'after_close'
                or strategy_manifest(strategy) != snapshot.get('strategy')):
            raise ValueError('原策略版本或參數無法確認，請重新篩選。')
        source = candidate_stock_market(session, snapshot, code)
        if not source:
            raise ValueError('精選缺少完整的原始行情，請重新篩選。')
        _source_window(source, code, day, strategy)
        rules = item['evidence']['risks']
        if not isinstance(rules, list) or not all(isinstance(rule, str) for rule in rules):
            raise ValueError('缺少原始策略規則，請重新篩選。')
        return day, dict(strategy_name=batch.strategy_name, strategy_title=result['strategy_title'],
                         strategy_version=batch.strategy_version, stock_name=item['stock_name'],
                         market=source, manifest=snapshot['strategy'], reason=item['reason'],
                         rules=rules, indicators=item['indicators'])
    except (KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        raise ValueError('原精選證據不完整，請重新篩選。') from exc


def outcome(state, entry=None, exit_fill=None, reason=None, mark=None, through=None):
    first = entry['price'] if entry else None
    last = exit_fill['price'] if exit_fill else None
    change = last / first - 1 if first and last and first > 0 and last > 0 else None
    return dict(state=state, reason=reason, entry_price=first, exit_price=last,
                entry_day=entry['trade_date'] if entry else None, exit_day=exit_fill['trade_date'] if exit_fill else None,
                gross_return=round(change, 6) if change is not None and isfinite(change) else None,
                mark=mark, through=through)


def _fill(bar):
    return dict(price=bar.open_price, trade_date=bar.trade_date.isoformat())


def _project(session, decision, now):
    evidence = decision.evidence
    strategy = StrategyService(session).get_strategy(evidence['strategy_name'])
    if strategy.version != evidence['strategy_version'] or strategy_manifest(strategy) != evidence['manifest']:
        return outcome('blocked', reason='原策略版本已變更，沒有用新規則重算。')
    stock_id, window = _source_window(evidence['market'], decision.code, decision.signal_day, strategy)
    calendar = TradingCalendarService()
    cutoff = now.date() - timedelta(days=now.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME)
    if cutoff <= decision.signal_day:
        return outcome('pending')
    rows = list(session.scalars(select(DailyPrice).where(
        DailyPrice.stock_id == stock_id, DailyPrice.trade_date > decision.signal_day,
        DailyPrice.trade_date <= cutoff).order_by(DailyPrice.trade_date)))
    by_date = {bar.trade_date: bar for bar in rows}
    entry = exit_reason = mark = through = None
    def blocked(reason):
        return outcome('blocked', entry, reason=reason, mark=mark, through=through)

    day = decision.signal_day
    while day < cutoff:
        day += timedelta(days=1)
        bar = by_date.get(day)
        try:
            if not calendar.is_trading_day(day) or (bar is None and day in calendar.confirmed_closures([day])):
                continue
        except TradingCalendarServiceError:
            return blocked(f'{day} 交易日曆無法確認，暫停追蹤。')
        if bar is None or not confirmed_daily_source(bar, now):
            return blocked(f'{day} 日線缺漏或未確認，暫停追蹤。')
        executable = (bar.volume is not None and bar.volume > 0 and bar.trading_status in (None, 'tradable')
                      and bar.open_price is not None and isfinite(bar.open_price) and bar.open_price > 0)
        if exit_reason and executable:
            return outcome('closed', entry, _fill(bar), exit_reason, through=day)
        if not entry:
            if not executable:
                return blocked(f'{day} 缺有效開盤或不可交易，原訊號未成交且不順延。')
            entry = _fill(bar)
        # A rejected exit expires at this open. Only another independent close
        # signal can authorize a later exit. Missing evidence must not create one.
        if (bar.volume is None or bar.volume < 0 or any(value is None or not isfinite(value) or value <= 0
                for value in (bar.high_price, bar.low_price, bar.close_price))
                or not bar.low_price <= bar.close_price <= bar.high_price):
            return blocked(f'{day} 日線不完整，暫停追蹤。')
        window.append(bar)
        try:
            signal = strategy.evaluate(window, position_context={
                'entry_date': date.fromisoformat(entry['trade_date']), 'entry_price': entry['price'], 'quantity': 1,
            })
        except ValueError:
            return blocked(f'{day} 行情不足以還原原策略的退出條件，暫停追蹤。')
        mark, through = bar.close_price, day
        exit_reason = signal.reason if signal.signal == 'SELL' else None
    if not entry:
        return outcome('pending')
    return outcome('exit_pending' if exit_reason else 'holding', entry, reason=exit_reason or signal.reason,
                   mark=mark, through=through)


def describe_decision(session, decision):
    now = daily_data_readiness.market_now()
    try:
        system = _project(session, decision, now)
    except (StrategyServiceError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError):
        system = outcome('blocked', reason='原策略或歷史證據無法驗證，暫停追蹤。')
    personal = outcome(decision.choice)
    if decision.fills:
        personal = outcome('closed' if len(decision.fills) == 2 else 'holding', *decision.fills)
    evidence = decision.evidence if isinstance(decision.evidence, dict) else {}
    rules = evidence.get('rules')
    if not isinstance(rules, list) or not all(isinstance(rule, str) for rule in rules):
        rules = []
    when = decision.created_at
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return dict(id=decision.id, batch_id=decision.batch_id, code=decision.code, signal_day=decision.signal_day,
                choice=decision.choice, rationale=decision.rationale, created_at=when, fills=decision.fills,
                system=system, personal=personal, recorded_later=when.astimezone(now.tzinfo).date() > decision.signal_day,
                rules=rules, **{key: evidence[key] if isinstance(evidence.get(key), str) else '未保存'
                                for key in ('strategy_name', 'strategy_title', 'strategy_version',
                                            'stock_name', 'reason')})
