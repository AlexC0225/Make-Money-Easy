"""Validate a complete TWSE MI_INDEX response before publishing any daily prices."""

from datetime import date
import re

from backend.schemas.stock import HistoricalPriceRead


_FIELDS = {
    '證券代號', '開盤價', '最高價', '最低價', '收盤價', '成交股數', '成交金額', '成交筆數',
}


def _number(raw, *, count=False):
    value = str(raw).strip()
    if value in {'', '--', '---', '-'}:
        return None
    if not re.fullmatch(r'(?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?', value):
        raise ValueError('報表數字格式或正負號不正確。')
    value = value.replace(',', '')
    if count:
        if '.' in value or int(value) > 2_147_483_647:
            raise ValueError('成交股數或筆數超出可儲存的整數範圍。')
        return int(value)
    number = float(value)
    if number == float('inf'):
        raise ValueError('報表數值超出可儲存範圍。')
    return number


def parse_daily_report(payload: dict, day: date, codes: set[str]) -> dict[str, HistoricalPriceRead]:
    if (not isinstance(payload, dict) or payload.get('stat') != 'OK'
            or payload.get('date') != day.strftime('%Y%m%d') or not isinstance(payload.get('tables'), list)):
        raise ValueError('證交所尚未提供指定交易日的完整收盤報表。')
    tables = [table for table in payload['tables'] if isinstance(table, dict)
              and isinstance(table.get('fields'), list) and '證券代號' in table['fields']]
    if len(tables) != 1:
        raise ValueError('證交所報表須有且只有一份每日收盤行情。')
    table = tables[0]
    title_date = re.match(r'\s*(\d{2,4})年(\d{1,2})月(\d{1,2})日', str(table.get('title', '')))
    if title_date:
        year, month, number = map(int, title_date.groups())
        if date(year + 1911 if year < 1911 else year, month, number) != day:
            raise ValueError('每日收盤表標題日期與要求日期不同。')
    fields, data = table['fields'], table.get('data')
    if (not all(isinstance(field, str) for field in fields)
            or len(fields) != len(set(fields)) or not _FIELDS.issubset(fields)
            or not isinstance(data, list) or not data):
        raise ValueError('每日收盤報表缺少欄位或資料。')
    prices = {}
    seen = set()
    for raw in data:
        if not isinstance(raw, list) or len(fields) != len(raw):
            raise ValueError('每日收盤報表列長度錯誤。')
        row = dict(zip(fields, raw, strict=True))
        code = row['證券代號']
        if not isinstance(code, str) or not code.strip() or code.strip() in seen:
            raise ValueError('每日收盤報表含空白或重複的證券代號。')
        code = code.strip()
        seen.add(code)
        if code not in codes:
            continue
        opening, high, low, close = [_number(row[name]) for name in ('開盤價', '最高價', '最低價', '收盤價')]
        present = [price for price in (opening, high, low, close) if price is not None]
        if present and (min(present) <= 0 or (high is not None and high < max(present))
                        or (low is not None and low > min(present))):
            raise ValueError(f'{code} 的開高低收價格關係異常。')
        prices[code] = HistoricalPriceRead(
            trade_date=day, open_price=opening, high_price=high, low_price=low, close_price=close,
            volume=_number(row['成交股數'], count=True), turnover=_number(row['成交金額']),
            transaction_count=_number(row['成交筆數'], count=True),
        )
    # A few securities can legitimately be absent, e.g. while suspended.
    # Reject truncated feeds instead of treating a partial market as an ordinary day.
    if not prices or len(prices) < 0.9 * len(codes):
        raise ValueError('收盤報表涵蓋不足當日預期上市標的的九成，整日暫不匯入。')
    return prices
