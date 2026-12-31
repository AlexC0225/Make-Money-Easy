"""Describe the usable research interval before a daily simulation starts."""
from datetime import timedelta
from math import isfinite

from backend.services.market import daily_data_readiness, twse_splits
from backend.services.market.daily_data_readiness import confirmed_daily_source
from backend.services.market.trading_calendar_service import (
    TradingCalendarService, TradingCalendarServiceError, required_sessions,
)


UNIVERSE_NOTICE = '固定股票池；未提供歷史時點股票池，不能宣稱排除存活者與選樣偏差。'


def complete_prices(bar) -> bool:
    return (all(value is not None and isfinite(value) and value > 0
                for value in (bar.open_price, bar.high_price, bar.low_price, bar.close_price))
            and bar.low_price <= min(bar.open_price, bar.close_price)
            and bar.high_price >= max(bar.open_price, bar.close_price))


def _execution_sessions(spec, rows, prices, calendar, through):
    """Use one exchange calendar for preflight, orders and the benchmark, even on a gap for every code."""
    if not rows:
        return []
    observed = {row['code']: {bar.trade_date for bar in prices[row['code']]} for row in rows}
    first = min(spec.start_date, *(min(days) for days in observed.values()))
    try:
        days = required_sessions(first, through, 0, calendar, set().union(*observed.values()))
    except TradingCalendarServiceError:
        for row in rows:
            row['status'] = 'unavailable'
            row['reason_codes'].append('calendar_unavailable')
            row['reasons'].append('無法確認交易日曆，請重試預檢。')
        return []
    scheduled = set(days)
    for row in rows:
        dates = observed[row['code']]
        if dates - scheduled:
            row['status'] = 'unavailable'
            row['reason_codes'].append('off_calendar_prices')
            row['reasons'].append('日線包含交易日曆以外的日期，請先核對資料。')
        start = min(spec.start_date, min(dates))
        row['missing_dates'] = [day.isoformat() for day in days if day >= start and day not in dates]
        if row['missing_dates']:
            if row['status'] != 'unavailable':
                row['status'] = 'limited'
            row['reason_codes'].append('missing_sessions')
            row['reasons'].append('行情缺少交易日。當日委託會跳過，持有部位沿用最後估值。補足連續日線前無法檢查進出場。')
    start = min(row['effective_start'] for row in rows)
    return [day for day in days if day.isoformat() >= start]


def assess_backtest_data(spec, strategy, stocks, prices):
    rows = []
    start_indices = {}
    calendar = TradingCalendarService()
    now = daily_data_readiness.market_now()
    readiness = daily_data_readiness.DailyDataReadiness()
    latest_complete_date = now.date() - timedelta(days=now.time() < readiness.SOURCE_EXPECTED_TIME)
    try:
        completed_through = readiness.expected_date(now, min(spec.end_date, latest_complete_date))
    except TradingCalendarServiceError:
        completed_through = None

    def eligible(bar):
        if completed_through is None or bar.trade_date > completed_through:
            return False
        if bar.trade_date < now.date():
            return True
        return confirmed_daily_source(bar, now)

    eligible_prices = {code: [bar for bar in series if eligible(bar)]
                       for code, series in prices.items()}
    for code in spec.codes:
        series = eligible_prices.get(code, [])
        row = dict(code=code, name=stocks[code].name if code in stocks else None,
                   required_history=strategy.minimum_required_history, available_history=len(series),
                   warmup_rows_before_start=sum(bar.trade_date < spec.start_date for bar in series),
                   data_start=series[0].trade_date.isoformat() if series else None,
                   data_end=series[-1].trade_date.isoformat() if series else None,
                   effective_start=None, effective_end=None, status='ready', reason_codes=[], reasons=[],
                   missing_dates=[], invalid_price_dates=[], unconfirmed_dates=[], liquidity_gaps=[], nontradable_dates=[],
                   excluded_unfinished_dates=[bar.trade_date.isoformat() for bar in prices.get(code, [])
                                                                if completed_through and not eligible(bar)])
        requested_index = next((index for index, bar in enumerate(series) if bar.trade_date >= spec.start_date), None)
        if code not in stocks:
            row.update(status='unavailable', reason_codes=['stock_not_found'], reasons=['股票尚未同步。'])
        elif completed_through is None:
            row.update(status='unavailable', reason_codes=['calendar_unavailable'], reasons=['無法確認交易日曆，請重試預檢。'])
        elif len(series) < strategy.minimum_required_history:
            row.update(status='unavailable', reason_codes=['insufficient_history'],
                       reasons=[f'需要至少 {strategy.minimum_required_history} 筆暖機行情，目前只有 {len(series)} 筆。'])
        elif requested_index is None:
            row.update(status='unavailable', reason_codes=['no_effective_interval'], reasons=['要求區間內沒有可用行情。'])
        else:
            index = max(requested_index, strategy.minimum_required_history - 1)
            # Keep unrelated historical gaps outside the actual strategy inputs.
            # The report above still describes all local coverage, while the saved
            # experiment contains precisely the bars used by the engine.
            first_input = index - strategy.minimum_required_history + 1
            start_indices[code] = index - first_input
            row.update(effective_start=series[index].trade_date.isoformat(), effective_end=series[-1].trade_date.isoformat())
            if index > requested_index:
                row.update(status='limited', reason_codes=['warmup_shortened'],
                           reasons=['暖機使有效起點延後；要求區間並非完整測試期間。'])
            series = series[first_input:]
            eligible_prices[code] = series
            split_issue = twse_splits.unverified_split_reason(code, series[0].trade_date, completed_through)
            if split_issue:
                row['status'] = 'unavailable'
                row['reason_codes'].append('unverified_split')
                row['reasons'].append(split_issue)
            row['invalid_price_dates'] = [bar.trade_date.isoformat() for bar in series if not complete_prices(bar)]
            if row['invalid_price_dates']:
                invalid_closes = any(bar.close_price is None or not isfinite(bar.close_price) or bar.close_price <= 0 for bar in series)
                if invalid_closes:
                    row['status'] = 'unavailable'
                elif row['status'] != 'unavailable':
                    row['status'] = 'limited'
                row['reason_codes'].append('invalid_close' if invalid_closes else 'incomplete_prices')
                row['reasons'].append('收盤價缺損，不能可靠計算策略；請先補齊行情。' if invalid_closes else
                                      '部分日線的開高低收缺漏或不一致。缺少有效開盤價時依成交政策拒單。')
            row['unconfirmed_dates'] = [bar.trade_date.isoformat() for bar in series if not confirmed_daily_source(bar, now)]
            if row['unconfirmed_dates']:
                if row['status'] != 'unavailable':
                    row['status'] = 'limited'
                row['reason_codes'].append('unconfirmed_history')
                row['reasons'].append('部分歷史日線缺少有效的收盤後來源確認，僅作有此限制的歷史研究；不代表可執行建議已就緒。')
            for bar in series:
                missing_fields = [field for field in ('volume', 'turnover')
                                  if (value := getattr(bar, field)) is None or not isfinite(value) or value < 0]
                if missing_fields:
                    row['liquidity_gaps'].append({'date': bar.trade_date.isoformat(), 'fields': missing_fields})
                if bar.volume == 0 or bar.trading_status not in (None, 'tradable'):
                    row['nontradable_dates'].append(bar.trade_date.isoformat())
            if row['liquidity_gaps']:
                if row['status'] != 'unavailable':
                    row['status'] = 'limited'
                row['reason_codes'].append('liquidity_gaps')
                row['reasons'].append('成交量或成交額缺漏／無效，可能影響流動性訊號；缺量時依成交政策拒單，不能視為完整資料研究。')
            if strategy.name == 'donchian_20_10' and any(
                    not strategy.valid_channel(bar) for bar in series[:-1]):
                row['status'] = 'unavailable'
                row['reason_codes'].append('incomplete_channel_inputs')
                row['reasons'].append('唐奇安通道需要完整且合理的前期最高、最低與收盤價，請先補齊行情。')
            if row['nontradable_dates']:
                if row['status'] != 'unavailable':
                    row['status'] = 'limited'
                row['reason_codes'].append('nontradable_sessions')
                row['reasons'].append('包含零量或已知不可交易日期；保留資料並依成交政策拒單，不將它們當成缺值補齊。')
        rows.append(row)
    usable = [row for row in rows if row['effective_start']]
    sessions = _execution_sessions(spec, usable, eligible_prices, calendar, completed_through)
    report = dict(can_run=bool(sessions) and all(row['status'] != 'unavailable' for row in rows),
                  completed_through=completed_through.isoformat() if completed_through else None,
                  strategy_name=strategy.name, strategy_version=strategy.version,
                  requested_start=spec.start_date.isoformat(), requested_end=spec.end_date.isoformat(),
                  effective_start=min((row['effective_start'] for row in usable), default=None),
                  effective_end=max((row['effective_end'] for row in usable), default=None),
                  universe_notice=UNIVERSE_NOTICE, stocks=rows)
    return report, start_indices, eligible_prices, sessions
