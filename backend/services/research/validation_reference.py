"""Price-only comparisons, aligned to a saved study's actual trading sessions."""
from datetime import date, timedelta
from functools import lru_cache
from math import isfinite
from time import monotonic

import requests
from sqlalchemy import select

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.services.market.daily_data_readiness import DailyDataReadiness, confirmed_daily_source
from backend.services.market.twse_splits import ETF_0050_FACTOR, ETF_0050_HALT, ETF_0050_RESUME
from backend.services.research.research_qualification import bar_issue

_NOTE = '採查詢時可取得的行情，以首日開盤換算相同本金，逐日按收盤價比較。不計配息、費稅或滑價。'
_LOCAL = '本機 0050 日線'
_SOURCES = {'0050': '臺灣證券交易所 · 0050 各日成交資訊', 'TAIEX': '臺灣證券交易所 · 發行量加權股價指數'}


def _local_prices(db, dates, captured):
    query = select(DailyPrice).join(Stock).where(
        Stock.code == '0050', DailyPrice.trade_date.between(dates[0], dates[-1]))
    return {bar.trade_date: (bar.open_price, bar.close_price) for bar in db.scalars(query)
            if confirmed_daily_source(bar, captured) and not bar_issue(bar)}


@lru_cache(maxsize=128)
def _twse_month(symbol, month, cache_window):
    """Cache only bounded public monthly tables. No account or strategy data leaves the app."""
    params = {'response': 'json', 'date': month.strftime('%Y%m%d')}
    if symbol == '0050':
        endpoint = 'afterTrading/STOCK_DAY'
        params['stockNo'] = '0050'
        title, first, last = '0050', '開盤價', '收盤價'
    else:
        endpoint = 'TAIEX/MI_5MINS_HIST'
        title, first, last = '發行量加權股價指數', '開盤指數', '收盤指數'
    response = requests.get(f'https://www.twse.com.tw/rwd/zh/{endpoint}', params=params,
                            timeout=(1, 1.5), allow_redirects=False)
    if response.status_code != 200:
        raise ValueError('TWSE unavailable')
    body = response.json()
    if (body['stat'] != 'OK' or body['date'] != params['date'] or title not in body['title']
            or not isinstance(body['fields'], list) or not 0 < len(body['data']) <= 31):
        raise ValueError('Unexpected TWSE report')
    day_col, open_col, close_col = (body['fields'].index(field) for field in ('日期', first, last))
    prices = {}
    for row in body['data']:
        year, mm, dd = map(int, row[day_col].split('/'))
        day = date(year + 1911, mm, dd)
        if day.replace(day=1) != month or day in prices:
            raise ValueError('Unexpected TWSE date')
        opening, close = (float(row[i].replace(',', '')) for i in (open_col, close_col))
        if not all(isfinite(value) and 0 < value < 1e9 for value in (opening, close)):
            raise ValueError('Invalid TWSE prices')
        prices[day] = opening, close
    return prices


def _curve(symbol, dates, prices, cash):
    first = dates[0]
    opening = prices[first][0]
    values = []
    for day in dates:
        if symbol == '0050' and ETF_0050_HALT <= day < ETF_0050_RESUME:
            # A verified suspension is the only period in which the last mark can be carried.
            close = prices[ETF_0050_HALT - timedelta(days=1)][1]
        else:
            close = prices[day][1]
        if symbol == '0050' and first < ETF_0050_HALT and day >= ETF_0050_RESUME:
            close *= ETF_0050_FACTOR
        value = cash * close / opening
        previous = values[-1] if values else cash
        if not isfinite(value) or not previous / 2 < value < previous * 2:
            raise ValueError('Unverified price discontinuity')
        values.append(value)
    return [round(value, 2) for value in values]


def build_references(db, dates, initial_cash, captured, *, symbol=None):
    """Only an explicit symbol lookup may request public TWSE data. Never write to the study."""
    on_demand = symbol is not None
    symbol = symbol or '0050'
    source = _LOCAL if symbol == '0050' else _SOURCES[symbol]
    note = _NOTE

    def result(values=None, error=None):
        item = dict(source=source, note=note, values=values)
        if error:
            item['unavailable'] = error
        return {symbol: item}

    latest = captured.date() - timedelta(days=captured.time() < DailyDataReadiness.SOURCE_EXPECTED_TIME)
    if (not dates or any(a >= b for a, b in zip(dates, dates[1:])) or dates[-1] > latest
            or (dates[-1] - dates[0]).days > 1827 or not isfinite(initial_cash) or initial_cash <= 0):
        return result(error='無法確認完整的比較期間或起始本金。')
    if symbol == '0050':
        if ETF_0050_HALT <= dates[0] < ETF_0050_RESUME:
            return result(error='首日為 0050 分割停牌期間，沒有開盤價。')
        if dates[0] < ETF_0050_HALT <= dates[-1]:
            note += '2025/6/11–17 停牌期間沿用 6/10 收盤，6/18 起按一拆四換算。'
        prices = _local_prices(db, dates, captured)
        try:
            return result(_curve(symbol, dates, prices, initial_cash))
        except (KeyError, ValueError):
            if not on_demand:
                return result(error='本機 0050 日線不足或價格異常。')

    # Use one source for the entire series. Limit network time even for five-year studies.
    source = _SOURCES[symbol]
    deadline = monotonic() + 4
    prices = {}
    try:
        for month in sorted({day.replace(day=1) for day in dates}):
            if monotonic() >= deadline:
                return result(error='證交所查詢逾時，請稍後重試。')
            prices.update(_twse_month(symbol, month, int(monotonic() // 900)))
    except (requests.RequestException, LookupError, TypeError, ValueError, AttributeError, OverflowError):
        return result(error='暫時無法確認證交所行情，請稍後重試。')
    try:
        return result(_curve(symbol, dates, prices, initial_cash))
    except (KeyError, ValueError):
        return result(error='證交所行情未涵蓋所有回測交易日或價格異常。')
