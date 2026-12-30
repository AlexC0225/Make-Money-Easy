"""Single-symbol daily adapters. No persistence and no exchange-calendar inference."""
import csv
import io
import math
import re
from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests

NY = ZoneInfo('America/New_York')
MAX_ROWS = 1500
FIELDS = ('open', 'high', 'low', 'close', 'volume')


class SourceUnavailable(Exception):
    pass


@dataclass(frozen=True)
class Bar:
    trade_date: date
    open_price: float
    high_price: float
    low_price: float
    close_price: float
    volume: int


def normalize_symbol(value: str):
    symbol = value.strip().upper().replace('.', '-')
    if not re.fullmatch(r'[A-Z]{1,6}(?:-[A-Z])?', symbol):
        raise ValueError('請輸入美股代碼，例如 AAPL 或 BRK.B。')
    return symbol


def _bar(day, values):
    try:
        opening, high, low, close, volume = map(float, values)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f'{day} 有空白或無效的價格、成交量。') from exc
    if (not all(math.isfinite(p) and 0.000001 <= p <= 1e9 for p in (opening, high, low, close))
            or low > min(opening, close) or high < max(opening, close)
            or not volume.is_integer() or not 0 < volume <= 1e15):
        raise ValueError(f'{day} 的高低價、開收盤價或成交量不合理，請核對日線。')
    return Bar(day, opening, high, low, close, int(volume))


def read_csv(text, symbol, today):
    try:
        reader = csv.DictReader(io.StringIO(text.lstrip('\ufeff')), strict=True)
        names = [name.strip().lower() for name in (reader.fieldnames or [])]
        if not {'date', *FIELDS}.issubset(names) or len(set(names)) != len(names):
            raise ValueError('CSV 需包含 Date,Open,High,Low,Close,Volume 且欄名不可重複。')
        reader.fieldnames = names
        bars = []
        for i, row in enumerate(reader, start=2):
            if i > MAX_ROWS + 1:
                raise ValueError(f'CSV 最多可讀取 {MAX_ROWS} 筆日線。')
            if None in row:
                raise ValueError(f'CSV 第 {i} 列欄位數不符。')
            if 'symbol' in row and normalize_symbol(row['symbol'] or '') != symbol:
                raise ValueError(f'CSV 第 {i} 列的股票代碼與查詢不同。')
            if 'currency' in row and (row['currency'] or '').strip().upper() != 'USD':
                raise ValueError(f'CSV 第 {i} 列並非美元（USD）。')
            try:
                day = date.fromisoformat(row['date'] or '')
            except ValueError as exc:
                raise ValueError(f'CSV 第 {i} 列日期需為 YYYY-MM-DD。') from exc
            if day >= today or day.weekday() >= 5:
                raise ValueError(f'{day} 需為紐約今日之前的平日日線。')
            bars.append(_bar(day, (row[field] for field in FIELDS)))
        return bars
    except csv.Error as exc:
        raise ValueError('CSV 格式錯誤，請確認分隔符號與引號。') from exc


def read_yahoo(symbol, today):
    try:
        response = requests.get(
            f'https://query1.finance.yahoo.com/v8/finance/chart/{symbol}',
            params={'interval': '1d', 'range': '2y'}, timeout=(3, 8), allow_redirects=False,
            headers={'User-Agent': 'Mozilla/5.0 (compatible; MME/1.0)'})
        if response.status_code != 200:
            raise SourceUnavailable(f'Yahoo 回應 HTTP {response.status_code}，請核對代碼、稍後重試或改用 CSV。')
        result = response.json()['chart']['result'][0]
        meta = result['meta']
        timestamps = result['timestamp']
        quote = result['indicators']['quote'][0]
        if not 0 < len(timestamps) <= MAX_ROWS or any(len(quote[k]) != len(timestamps) for k in FIELDS):
            raise SourceUnavailable('Yahoo 日線欄位長度不一致或超出範圍，請改用 CSV。')
        days = [datetime.fromtimestamp(t, NY).date() for t in timestamps]
    except (requests.RequestException, LookupError, ValueError, TypeError, OverflowError, OSError) as exc:
        raise SourceUnavailable('無法讀取 Yahoo 日線，請核對代碼、稍後重試或改用 CSV。') from exc
    if (not isinstance(meta, dict) or meta.get('symbol') != symbol or meta.get('currency') != 'USD'
            or meta.get('exchangeTimezoneName') != NY.key or meta.get('instrumentType') not in ('EQUITY', 'ETF')):
        raise ValueError('來源未能確認代碼、美元、紐約時區及股票或 ETF 類型，請核對美股代碼。')
    try:
        return [_bar(day, (quote[key][i] for key in FIELDS)) for i, day in enumerate(days) if day < today]
    except (LookupError, ValueError, TypeError) as exc:
        raise SourceUnavailable('Yahoo 日線價格或成交量有缺漏，請改用完整的 CSV。') from exc


def daily_bars(source, symbol, csv_text, today):
    bars = read_yahoo(symbol, today) if source == 'yahoo' else read_csv(csv_text, symbol, today)
    bars.sort(key=lambda bar: bar.trade_date)
    if len({bar.trade_date for bar in bars}) != len(bars):
        raise ValueError('日線日期重複，請確認來源或修正 CSV。')
    if any(bar.trade_date.weekday() >= 5 for bar in bars):
        raise ValueError('日線含週末日期，請確認美東日期。')
    return bars
