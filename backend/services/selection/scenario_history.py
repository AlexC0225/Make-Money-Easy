"""One-symbol, daily breakout research. Only confirmed market inputs are archived."""
from bisect import bisect_left
from calendar import monthrange
from datetime import date
from statistics import fmean

from sqlalchemy import select
import twstock

from backend.config import get_settings
from backend.db.models.stock import Stock
from backend.services.market import daily_data_readiness, daily_panel
from backend.services.market.instrument_currency import is_foreign_etf
from backend.services.market.trading_calendar_service import TradingCalendarServiceError
from backend.services.market.twse_splits import ETF_0050_RESUME
from backend.services.portfolio import personal_assets
from backend.services.portfolio.simulation_cash import personal_cash
from backend.services.selection import breakout, scenario_inputs
from backend.services.selection.opportunity_signals import LOOKBACK, TPEX, TWSE


class HistoryUnavailable(Exception):
    pass


def _capital(owner):
    try:
        cash, context = personal_cash(owner, 'TWD')
        sync = personal_assets.sync_attempt(context)
        if not context['stale'] and not (sync and (sync['failed'] or sync['status'] == 'unknown')):
            label = '一起' if owner == 'both' else owner
            return cash, 'account', f'以 {label} 最近同步的台幣現金回看過去。'
    except (personal_assets.AssetError, OSError):
        pass
    return 100_000, 'standard', '無法確認最新可用台幣現金，改用 10 萬元示例本金，未動用帳戶。'


def _history(db, stock, years, now):
    # A requested year is a calendar year, not an assumed number of sessions.
    warnings = []
    stocks = {stock.id: stock}
    try:
        dates = daily_panel.sessions(db, stocks, years * 265 + LOOKBACK + 1, now)
    except TradingCalendarServiceError:
        dates = daily_panel.sessions(db, stocks, years * 265 + LOOKBACK + 1, now, local_only=True)
        warnings.append('交易日曆暫時無法核對，使用本機紀錄。未確認的平日保留缺口。')
    if len(dates) <= LOOKBACK:
        raise HistoryUnavailable('這檔股票尚無 21 個交易日可用於放量突破驗證。')
    last = dates[-1]
    year = last.year - years
    start = date(year, last.month, min(last.day, monthrange(year, last.month)[1]))
    dates = dates[max(0, bisect_left(dates, start) - LOOKBACK):]
    if stock.code == '0050' and dates[0] < ETF_0050_RESUME <= dates[-1]:
        dates = dates[bisect_left(dates, ETF_0050_RESUME):]
        warnings.append('0050 跨越分割日，只使用 2025-06-18 起的日線，重新累積 20 天後判斷。')
    panel = daily_panel.bars(db, stocks, dates, now, price_only=True)
    bars = [panel[d].get(stock.code) for d in dates]
    # Never treat a missing session inside the requested span as an exchange holiday.
    first = next((i for i, bar in enumerate(bars) if bar), len(bars))
    if len(bars) - first <= LOOKBACK:
        raise HistoryUnavailable('收盤後確認的台股日線不足，尚無法檢查放量突破。')
    if dates[first + LOOKBACK] > start and (dates[first + LOOKBACK] - start).days > 7:
        warnings.append('可取得的日線未涵蓋所選年期，僅顯示暖機後的實際期間。')
    return dates[first:], bars[first:], warnings


def _market_inputs(db, code, years, now, data_version):
    if data_version is not None:
        result = scenario_inputs.read(code, years, data_version)
        if result is None:
            raise HistoryUnavailable('找不到這個版本的行情，請使用最新行情。')
        return result
    stock = db.scalar(select(Stock).filter_by(code=code))
    if (not stock or stock.market not in ('TSEC', 'OTC') or is_foreign_etf(code)
            or getattr(twstock.codes.get(code), 'type', None) not in ('股票', 'ETF')):
        raise HistoryUnavailable('無法核對這檔台股的交易市場或商品類型。')
    days, bars, warnings = _history(db, stock, years, now)
    if not stock.is_active:
        warnings.append('此標的目前已停用，請留意最後交易日及未平倉估值。')
    reference = {}
    benchmark = db.scalar(select(Stock).filter_by(code='0050', market='TSEC'))
    if benchmark:
        panel = daily_panel.bars(db, {benchmark.id: benchmark}, days, now)
        reference = {day.isoformat(): row['0050'].close_price for day, row in panel.items() if '0050' in row}
    return scenario_inputs.archive(stock, years, days, bars, warnings, now, reference)


def _market_groups(report, dates, reference):
    """Group by information available at the original signal, including warmup."""
    labels = {}
    for i in range(LOOKBACK, len(dates)):
        start, day = dates[i - LOOKBACK], dates[i]
        before, after = reference.get(start.isoformat()), reference.get(day.isoformat())
        if before and after and not start < ETF_0050_RESUME <= day:
            labels[day.isoformat()] = '0050 上漲' if after > before else '0050 持平或下跌'
    groups = {}
    for t in report['trades']:
        if t['status'] == 'closed' and not (t['volume_conflicts'] or t['exit_misses'] or t['unchecked_days']):
            key = labels.get(t['signal_date'], '缺比較資料')
            groups.setdefault(key, []).append(t['return_rate'])
    if not groups or set(groups) == {'缺比較資料'}:
        return []
    return [dict(label=label, closed_count=len(values), mean_return=fmean(values), worst_return=min(values))
            for label, values in groups.items()]


def history(db, code, owner, years, data_version=None):
    now = daily_data_readiness.market_now()
    data = _market_inputs(db, code, years, now, data_version)
    dates, bars = data.pop('dates'), data.pop('bars')
    reference = data.pop('reference', {})
    warnings = data['warnings']
    settings = get_settings()
    cash, source, note = _capital(owner)

    def run(start=LOOKBACK, end=None, bps=0):
        return breakout.simulate(code, dates[start-LOOKBACK:end], bars[start-LOOKBACK:end],
                                 cash, settings, slippage_bps=bps)

    report = run()
    costs = [dict(slippage_bps=bps, total_return=study['total_return'],
                  closed_count=study['closed_count'], volume_conflicts=study['volume_conflicts'])
             for bps, study in ((0, report), (10, run(bps=10)), (30, run(bps=30)))]
    n = len(dates) - LOOKBACK
    periods = []
    if n >= 4:
        split = LOOKBACK + n // 2
        periods = [run(end=split), run(start=split)]
    for sample in (report, *periods):
        sample['market_groups'] = _market_groups(sample, dates, reference)
    if report['total_return'] is None:
        warnings.append('沒有連續 21 天的有效日線，無法判斷績效。')
    elif not report['closed_count']:
        warnings.append('尚無完整買賣，期末估值無法用來判斷勝率。')
    if report['warmup_gaps'] or report['missing_days']:
        warnings.append(f"暖機缺 {report['warmup_gaps']} 天，期間缺 {report['missing_days']} 天。缺價不順延成交，持股沿用最後可得估值。")
    if report['unchecked_days']:
        warnings.append(f"有 {report['unchecked_days']} 天無法檢查退出，回測可能低估風險。")
    if any(r['volume_conflicts'] for r in [report, *periods, *costs]):
        warnings.append('至少一種模擬成交股數超過全日成交量，結果僅供查核。')
    if any(a and b and a.close_price and b.close_price and not .5 < b.close_price / a.close_price < 2
           for a, b in zip(bars, bars[1:])):
        warnings.append('相鄰交易日出現價格倍增或減半，需先核對分割、減資或行情異常。')
    if data_version:
        warnings.append('使用先前保存的日線，以本次本金與現行規則再計算。')
    return dict(**data, version=breakout.VERSION, source=TWSE if data['market'] == 'TSEC' else TPEX,
                owner=owner, capital_source=source, capital_note=note, report=report,
                periods=periods, costs=costs, fee_rate=settings.default_fee_rate, tax_rate=settings.default_tax_rate)
