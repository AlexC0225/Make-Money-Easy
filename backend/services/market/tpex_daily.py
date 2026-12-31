"""One TPEx end-of-day report for the requested OTC securities, in shares and currency units."""
from datetime import date

import requests
import twstock

from backend.schemas.stock import HistoricalPriceRead
from backend.services.market.twse_daily_report import _number
from backend.services.market.twstock_client import TwStockClientError


TPEX_DAILY_URL = 'https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes'
_FIELDS = {'代號', '名稱', '開盤', '最高', '最低', '收盤', '成交股數', '成交金額(元)', '成交筆數'}


def _eligible(code: str, day: date) -> bool:
    # A historical short name can legitimately differ after a company or fund rename.
    # Restrict by venue, security class and listing date instead of matching names.
    info = twstock.codes.get(code)
    if not info or info.market != '上櫃' or info.type not in ('股票', 'ETF'):
        return False
    try:
        return date.fromisoformat(info.start.replace('/', '-')) <= day
    except (ValueError, AttributeError):
        return False


def parse_tpex_daily(payload: dict, day: date, codes: set[str]) -> dict[str, HistoricalPriceRead]:
    if (not isinstance(payload, dict) or payload.get('stat') != 'ok'
            or payload.get('date') != day.strftime('%Y%m%d') or not isinstance(payload.get('tables'), list)):
        raise ValueError('櫃買中心尚未提供指定交易日的完整收盤報表。')
    tables = [table for table in payload['tables']
              if isinstance(table, dict) and table.get('title') == '上櫃股票行情']
    if len(tables) != 1 or tables[0].get('date') != f'{day.year - 1911}/{day:%m/%d}':
        raise ValueError('無法確認上櫃股票行情表或報表日期。')
    table = tables[0]
    fields, rows = table.get('fields'), table.get('data')
    if (not isinstance(fields, list) or not all(isinstance(field, str) for field in fields)
            or len(set(fields)) != len(fields) or not _FIELDS.issubset(fields)
            or not isinstance(rows, list) or not rows or table.get('totalCount') != len(rows)):
        raise ValueError('上櫃股票行情欄位、單位或筆數不符。')

    indices = {name: fields.index(name) for name in _FIELDS}
    expected = {code for code in codes if _eligible(code, day)}
    prices = {}
    seen = set()
    for row in rows:
        if not isinstance(row, list) or len(row) != len(fields):
            raise ValueError('上櫃股票行情列長度錯誤。')
        code = row[indices['代號']]
        if not isinstance(code, str) or not code.strip() or code.strip() in seen:
            raise ValueError('上櫃股票行情含空白或重複的證券代號。')
        code = code.strip()
        seen.add(code)
        if code not in expected:
            continue
        name = row[indices['名稱']]
        if not isinstance(name, str) or not name.strip():
            raise ValueError('上櫃股票行情缺少證券名稱。')
        opening, high, low, close = [_number(row[indices[k]]) for k in ('開盤', '最高', '最低', '收盤')]
        present = [p for p in (opening, high, low, close) if p is not None]
        if present and (min(present) <= 0 or (high is not None and high < max(present))
                        or (low is not None and low > min(present))):
            raise ValueError(f'{code} 的開高低收價格關係異常。')
        # Unlike tradingStock monthly quotes these columns are already in shares and units.
        # Odd-lot turnover can exist without a regular-session OHLC. Never substitute 均價.
        prices[code] = HistoricalPriceRead(
            trade_date=day, open_price=opening, high_price=high, low_price=low, close_price=close,
            volume=_number(row[indices['成交股數']], count=True),
            turnover=_number(row[indices['成交金額(元)']]),
            transaction_count=_number(row[indices['成交筆數']], count=True),
        )
    if not prices or len(prices) < 0.9 * len(expected):
        raise ValueError('收盤報表涵蓋不足當日預期上櫃標的的九成，整日暫不匯入。')
    return prices


def fetch_tpex_daily(day: date, codes: set[str]) -> dict[str, HistoricalPriceRead]:
    """Callers own the shared market request throttle."""
    try:
        response = requests.get(TPEX_DAILY_URL, params={'date': day.strftime('%Y/%m/%d'), 'response': 'json'},
                                timeout=(5, 20), allow_redirects=False)
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError) as exc:
        raise TwStockClientError('無法取得櫃買中心收盤報表，稍後再試。') from exc
    return parse_tpex_daily(payload, day, codes)
