"""One qualification and shortlist policy shared by research and paper entry."""
from math import isfinite

import twstock
from backend.services.market.daily_data_readiness import confirmed_daily_source
from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError


SHORTLIST_LIMIT = 20
TURNOVER_DAYS = 20
MINIMUM_TURNOVER = 100_000_000


def price_bar_issue(bar):
    """Price-based exits and charts need tradable OHLCV, not a cash turnover figure."""
    if (not all(value is not None and isfinite(value) and value > 0
                for value in (bar.open_price, bar.high_price, bar.low_price, bar.close_price))
            or bar.low_price > min(bar.open_price, bar.close_price)
            or bar.high_price < max(bar.open_price, bar.close_price)
            or bar.volume is None or not isfinite(bar.volume) or bar.volume < 0):
        return '開高低收或成交量缺漏、數值異常'
    if bar.volume == 0 or bar.trading_status not in (None, 'tradable'):
        return '無成交量或不可交易'
    return None


def bar_issue(bar):
    """Shared quality gate for each session in a screening window."""
    return price_bar_issue(bar) or (None if valid_turnover(bar) else '缺少有效成交額')


def valid_turnover(bar):
    return bar.turnover is not None and isfinite(bar.turnover) and bar.turnover >= 0


def is_liquid_day(bar):
    return (bar.turnover is not None and isfinite(bar.turnover) and bar.turnover >= MINIMUM_TURNOVER
            and bar.volume is not None and bar.volume > 0 and bar.trading_status in (None, 'tradable'))


def listed_stock(stock):
    metadata = twstock.codes.get(stock.code)
    return (stock.is_active and stock.market == 'TSEC' and metadata is not None
            and getattr(metadata, 'type', None) == '股票' and getattr(metadata, 'market', None) == '上市')


def qualification(stock, prices, readiness, minimum_history=TURNOVER_DAYS):
    metadata = twstock.codes.get(stock.code)
    result = {'eligible': False, 'reason': None, 'instrument_type': getattr(metadata, 'type', 'unknown'),
              'classification_source': 'twstock.codes', 'turnover_days': TURNOVER_DAYS,
              'minimum_daily_turnover': MINIMUM_TURNOVER}
    if not listed_stock(stock):
        result['reason'] = '精選僅納入可確認商品類型的啟用上市股票；ETF、上櫃及類型不明者不納入。'
    elif not readiness.ready:
        result['reason'] = readiness.reason
    else:
        window = [bar for bar in prices if bar.trade_date <= readiness.expected_data_date][-max(TURNOVER_DAYS, minimum_history):]
        recent = window[-TURNOVER_DAYS:]
        try:
            calendar = TradingCalendarService()
            trading_days_only = all(calendar.is_trading_day(bar.trade_date) for bar in window)
        except TradingCalendarServiceError:
            trading_days_only = False
        if len(recent) < TURNOVER_DAYS:
            result['reason'] = '精選需要至少 20 個交易日的完整日線。'
        elif not trading_days_only:
            result['reason'] = '無法確認日線均為有效交易日；請檢查交易日曆及行情資料。'
        elif not all(confirmed_daily_source(bar, readiness.checked_at) for bar in window):
            result['reason'] = '精選需要收盤後已確認來源的歷史日線。'
        elif any(bar_issue(bar) for bar in window):
            result['reason'] = '精選需要完整、有效且可交易的連續日線。'
        elif not all(is_liquid_day(bar) for bar in recent):
            result['reason'] = '最近 20 個交易日須每日成交額至少 1 億元，且有有效成交資料。'
        else:
            result.update(eligible=True, reason='上市股票、日線完整，且最近 20 個交易日每日成交額至少 1 億元。')
    return result


def shortlist(results):
    candidates = [row for row in results if row.get('qualification', {}).get('eligible')
                  and row['status'] == 'candidate' and row['signal'] == 'BUY'
                  and row.get('ranking', {}).get('status') == 'ranked']
    candidates.sort(key=lambda row: (-row['ranking']['score'], row['stock_code']))
    return {'version': 'listed_liquid_top20_v1', 'limit': SHORTLIST_LIMIT,
            'codes': [row['stock_code'] for row in candidates[:SHORTLIST_LIMIT]],
            'qualified_candidates': len(candidates),
            'notice': '每策略最多 20 檔，不補足名額；自選不免除資格，持倉另外持續監控。'}
