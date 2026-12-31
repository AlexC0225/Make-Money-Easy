"""Read-only household holdings. Share observations are separate from the order ledger."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
import json
from pathlib import Path
import re
from time import monotonic, sleep
from typing import Literal, get_args
from zipfile import ZipFile

from backend.core.paths import DATA_DIR
from backend.core.storage import write_private_json

OWNERS = ('CCC', 'YA')
CURRENCIES = ('TWD', 'USD')
RANGES = {**{f'{owner} 現金': 'A1:E120' for owner in OWNERS},
          **{f'{owner} 證券': 'A1:F200' for owner in OWNERS}, '匯率': 'A1:A2'}
SNAPSHOT_PATH = DATA_DIR / 'private' / 'portfolio.json'
MAX_FILE_BYTES = 5 * 1024 * 1024
ZERO = Decimal(0)
ShareAnnotation = Literal['待確認', '買進', '賣出', '移轉', '拆併股或配股', '資料更正']


class AssetError(ValueError):
    pass


def _number(value, label):
    if isinstance(value, bool):
        raise AssetError(f'{label} 需要有效數字。')
    try:
        number = Decimal(str(value).strip())
    except (InvalidOperation, ValueError):
        raise AssetError(f'{label} 缺漏或公式尚未完成計算。') from None
    if not number.is_finite() or abs(number) > Decimal('1e16') or (number and abs(number) < Decimal('1e-12')):
        raise AssetError(f'{label} 超出有效範圍。')
    return number


def _text(value):
    return '' if value is None else str(value).strip()


def _rows(sheets, owner, kind, headers):
    title = f'{owner} {kind}'
    values = sheets[title]
    if not all(isinstance(row, (list, tuple)) for row in values) or len(values) < 4:
        raise AssetError(f'{title} 資料不足。')
    if list(map(_text, values[1][:len(headers)])) != headers:
        raise AssetError(f'{title} 的第 2 列欄位已變動。')
    if kind == '證券' and (not values[0] or _text(values[0][0]) != owner):
        raise AssetError(f'{title} 的帳戶名稱不符。')
    # Totals serve only as a completeness check. Some totals deliberately exclude accounts.
    ended = complete = False
    count = 0
    for index, row in enumerate(values[2:], 3):
        cells = list(row[:len(headers)]) + [None] * max(0, len(headers) - len(row))
        name, currency = map(_text, cells[:2])
        if not currency and name in ('台幣資產', '美金資產', '合計台幣', '現金水位'):
            ended = True
            complete |= name == '合計台幣'
            continue
        if ended:
            if currency or any(_text(v) for v in cells[2:5]):
                raise AssetError(f'{title} 第 {index} 列在合計後還有明細，請核對。')
            continue
        if not any(_text(v) for v in cells):
            continue
        label = f'{title} 第 {index} 列'
        if not name or currency not in CURRENCIES:
            raise AssetError(f'{label} 銀行或幣別無法識別。')
        count += 1
        yield label, currency, cells[2:]
    if not complete or not count:
        raise AssetError(f'{title} 缺少明細或合計列，保留上次快照。')


def _cash(sheets, owner):
    cash = dict.fromkeys(CURRENCIES, ZERO)
    for label, currency, values in _rows(sheets, owner, '現金', ['銀行', '幣別', '金額', '支出', '結算']):
        amount, expense, settlement = values
        # The sheet stores payments as negative changes. Never subtract them twice.
        balance = _number(amount, label) + (_number(expense, label) if _text(expense) else ZERO)
        if _text(settlement):
            settled = _number(settlement, label)
            if abs(settled - balance) > Decimal('0.01'):
                raise AssetError(f'{label} 結算與金額加支出不符。')
            balance = settled
        cash[currency] += balance
    return cash


def _positions(sheets, owner):
    header = ['銀行', '幣別', '股票', '單價', '持有數量', '金額']
    grouped = {}
    for label, currency, values in _rows(sheets, owner, '證券', header):
        symbol, price, quantity, amount = values
        shares = _number(quantity, label)
        if shares < 0:
            raise AssetError(f'{label} 目前尚未支援空頭部位。')
        if shares == 0 and _text(amount) and _number(amount, label):
            raise AssetError(f'{label} 持股為零但金額不為零。')
        if currency == 'TWD' and isinstance(symbol, (float, int)) and float(symbol).is_integer():
            symbol = str(int(symbol)).zfill(4)
        symbol = _text(symbol).upper()
        pattern = r'[0-9]{4,6}[A-Z]?' if currency == 'TWD' else r'[A-Z][A-Z0-9]{0,9}(?:[.-][A-Z0-9]{1,4})?'
        if not re.fullmatch(pattern, symbol):
            if shares == 0:
                continue  # Empty placeholders don't establish a zero for any known symbol.
            raise AssetError(f'{label} 股票代碼與幣別不符。')
        item = grouped.setdefault((currency, symbol), dict(symbol=symbol, currency=currency,
                                                           shares=ZERO, price=None, owners=[owner]))
        if shares == 0:
            continue  # Keep an explicit zero, even if the price formula is no longer available.
        unit = _number(price, label)
        if unit <= 0 or abs(unit * shares - _number(amount, label)) > Decimal('0.01'):
            raise AssetError(f'{label} 單價、股數與市值不符。')
        if item['price'] is None:
            item['price'] = unit
        elif abs(item['price'] - unit) > Decimal('0.000001'):
            raise AssetError(f'{symbol} 有不同的單價，請確認報價來源。')
        item['shares'] += shares
    return list(grouped.values())


def _summary(owner, cash, positions, fx):
    held = [item for item in positions if item['shares'] > 0]
    stocks = dict.fromkeys(CURRENCIES, ZERO)
    for item in held:
        value = item['shares'] * item['price']
        amount = value * fx if item['currency'] == 'USD' else value
        item.update(value=value, value_twd=amount)
        stocks[item['currency']] += amount
    cash_twd = cash['TWD'] + cash['USD'] * fx
    total = cash_twd + stocks['TWD'] + stocks['USD']
    ordered = sorted(held, key=lambda item: (-item['value_twd'], item['symbol']))
    for item in ordered:
        item['weight'] = item['value_twd'] / total if total > 0 else ZERO
    return dict(owner=owner, cash=cash, cash_twd=cash_twd, total_twd=total, positions=ordered,
                tw_stocks_twd=stocks['TWD'], us_stocks_twd=stocks['USD'],
                cash_ratio=cash_twd / total if total > 0 else None,
                usd_ratio=(cash['USD'] * fx + stocks['USD']) / total if total > 0 else None)


def _timestamp(value):
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            raise ValueError
        return stamp.astimezone(timezone.utc)
    except (ValueError, TypeError, OverflowError):
        raise AssetError('來源時間不正確。') from None


def _share_observation(snapshot, positions):
    # Preserve fractional quantities without converting them to binary floats.
    return dict(imported_at=snapshot['imported_at'], sheet_modified_at=snapshot['sheet_modified_at'],
                positions={owner: [dict(currency=p['currency'], symbol=p['symbol'],
                                        shares=format(Decimal(str(p['shares'])), 'f'))
                                   for p in positions[owner]] for owner in OWNERS})


def _history(snapshot):
    if not snapshot:
        return []
    if '_share_history' in snapshot:
        return snapshot['_share_history']
    # An older snapshot only recorded nonzero holdings. Don't invent zeros or trades.
    positions = {owner: snapshot['summaries'][owner]['positions'] for owner in OWNERS}
    return [_share_observation(snapshot, positions)]


def read_share_history():
    """Internal observations, oldest first. A read never persists a legacy baseline."""
    return _history(_read_snapshot())


def share_changes(previous, current):
    """Compare adjacent observations. Missing rows have unknown quantity, not zero."""
    def quantities(observation):
        return {(owner, row['currency'], row['symbol']): Decimal(row['shares'])
                for owner, rows in observation['positions'].items() for row in rows}

    before, after = quantities(previous), quantities(current)
    changes = []
    for key in sorted(before.keys() | after.keys()):
        old, new = before.get(key), after.get(key)
        if old != new:
            owner, currency, symbol = key
            changes.append(dict(owner=owner, currency=currency, symbol=symbol, before=old, after=new,
                                delta=new - old if old is not None and new is not None else None))
    return changes


@contextmanager
def _writer():
    # The host CLI (Windows) and container (Linux) share this directory, but
    # not an OS file-lock API. Never take over a possibly active writer's lock.
    SNAPSHOT_PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock = SNAPSHOT_PATH.with_suffix('.lock')
    deadline = monotonic() + 10
    while True:
        try:
            lock.mkdir(mode=0o700)
            break
        except FileExistsError:
            if monotonic() >= deadline:
                raise AssetError('資產快照仍在鎖定中，請確認同步程序狀態。') from None
            sleep(0.05)
    try:
        yield
    finally:
        lock.rmdir()


def seed_share_history():
    """Persist the existing observation once without changing its timestamps."""
    with _writer():
        old = _read_snapshot()
        if old is None or '_share_history' in old:
            return False
        old['_share_history'] = _history(old)
        write_private_json(SNAPSHOT_PATH, old)
        return True


def _save(sheets, source, modified):
    if set(sheets) != RANGES.keys():
        raise AssetError('需要兩份現金明細、兩份證券明細及匯率。')
    rates = sheets['匯率']
    if len(rates) != 2 or not all(isinstance(row, (list, tuple)) and row for row in rates) or rates[0][0] != 'USD/TWD':
        raise AssetError('無法確認美元兌台幣匯率。')
    fx = _number(rates[1][0], '美元兌台幣匯率')
    if fx <= 0:
        raise AssetError('美元兌台幣匯率須為正數。')
    positions = {owner: _positions(sheets, owner) for owner in OWNERS}
    summaries = {owner: _summary(owner, _cash(sheets, owner), positions[owner], fx) for owner in OWNERS}
    with _writer():
        now = datetime.now(timezone.utc)
        history = read_share_history()
        if modified:
            if modified > now + timedelta(minutes=5):
                raise AssetError('來源時間晚於目前時間，請確認系統時鐘。')
            # A manual Excel import carries no source timestamp.
            last = next((h['sheet_modified_at'] for h in reversed(history) if h['sheet_modified_at']), None)
            if last and _timestamp(last) > modified:
                raise AssetError('來源版本較舊，已保留較新的快照。')
        snapshot = dict(imported_at=now.isoformat(), sheet_modified_at=modified.isoformat() if modified else None,
                        usd_twd=fx, summaries=summaries, source=source)
        history.append(_share_observation(snapshot, positions))
        snapshot['_share_history'] = history
        write_private_json(SNAPSHOT_PATH, snapshot)
        return read_assets()


def import_google(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get('valueRanges'), list):
        raise AssetError('讀取結果缺少試算表範圍。')
    sheets = {}
    for item in payload['valueRanges']:
        if not isinstance(item, dict) or not isinstance(item.get('values'), list):
            raise AssetError('缺少資料列。')
        title, _, cells = str(item.get('range', '')).partition('!')
        title = title.strip("'")
        if title in sheets or title not in RANGES or cells != RANGES[title]:
            raise AssetError('讀取範圍不符或工作表重複。')
        sheets[title] = item['values']
    return _save(sheets, 'google_sheets', _timestamp(payload.get('modified_time')))


def import_xlsx(raw):
    from openpyxl import load_workbook

    try:
        with ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            if (len(raw) > MAX_FILE_BYTES or len(entries) > 512
                    or sum(e.file_size for e in entries) > 32 * 1024 ** 2
                    or any(e.flag_bits & 1 or e.filename.endswith('vbaProject.bin') for e in entries)):
                raise AssetError('工作簿過大、加密或包含巨集，請改用原始試算表的 Excel 匯出檔。')
        book = load_workbook(BytesIO(raw), read_only=True, data_only=True, keep_links=False)
        try:
            sheets = {title: [[cell.value for cell in row] for row in book[title][cells]]
                      for title, cells in RANGES.items()}
        finally:
            book.close()
    except AssetError:
        raise
    except Exception as exc:
        raise AssetError('無法讀取 Excel，請確認五個工作表均存在並重新下載。') from exc
    return _save(sheets, 'xlsx', None)


def _read_snapshot():
    try:
        raw = SNAPSHOT_PATH.read_text(encoding='utf-8')
        snapshot = json.loads(raw)
        snapshot['summaries'] = {owner: snapshot['summaries'][owner] for owner in OWNERS}
        _timestamp(snapshot['imported_at'])
        if snapshot['sheet_modified_at']:
            _timestamp(snapshot['sheet_modified_at'])
        if '_share_history' in snapshot:
            history = snapshot['_share_history']
            if not isinstance(history, list) or not history or history[-1]['imported_at'] != snapshot['imported_at']:
                raise ValueError
        return snapshot
    except FileNotFoundError:
        return None
    except (ValueError, TypeError, KeyError) as exc:
        raise AssetError('本機快照無法讀取，請重新匯入。') from exc


def read_assets():
    snapshot = _read_snapshot()
    if snapshot is None:
        return dict(snapshot=None, stale=False)
    snapshot.pop('_share_history', None)
    return dict(snapshot=snapshot, stale=snapshot_stale(snapshot))


def snapshot_stale(snapshot):
    oldest = _timestamp(snapshot['imported_at'])
    if snapshot['sheet_modified_at']:
        oldest = min(oldest, _timestamp(snapshot['sheet_modified_at']))
    return datetime.now(timezone.utc) - oldest > timedelta(hours=48)


def sync_attempt(snapshot):
    """Only expose attempt status and time, never the connector's diagnostic fields."""
    path = SNAPSHOT_PATH.with_name('sheet-sync-status.json')
    try:
        result = json.loads(path.read_text(encoding='utf-8-sig'))
        status = result['status']
        checked = _timestamp(result['checked_at'])
        if status not in ('ok', 'error') or checked > datetime.now(timezone.utc):
            raise ValueError
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AssetError):
        return dict(status='unknown', checked_at=None, failed=False)
    newer = not snapshot or checked >= _timestamp(snapshot['imported_at'])
    return dict(status=status, checked_at=checked.isoformat(), failed=status == 'error' and newer)


def _annotations_path():
    return SNAPSHOT_PATH.with_name('share-annotations.json')


def _annotations():
    try:
        notes = json.loads(_annotations_path().read_text(encoding='utf-8'))
        if not isinstance(notes, dict) or any(value not in get_args(ShareAnnotation) for value in notes.values()):
            raise AssetError('股數註記格式有誤。')
        return notes
    except FileNotFoundError:
        return {}
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise AssetError('股數註記無法讀取。') from exc


def _events(history):
    # Indices are stable because observations are append-only. The timestamp
    # distinguishes different histories if the user replaces their local file.
    for index in range(len(history) - 1, 0, -1):
        before, after = history[index - 1], history[index]
        for change in share_changes(before, after):
            key = f"{index}|{after['imported_at']}|{change['owner']}|{change['currency']}|{change['symbol']}"
            for field in ('before', 'after', 'delta'):
                if change[field] is not None:
                    change[field] = format(change[field], 'f')
            yield dict(id=key, previous_at=before['imported_at'], imported_at=after['imported_at'], **change)


def share_history_view():
    history = read_share_history()
    notes = _annotations()
    baseline = _share_observation(history[0], history[0]['positions']) if history else None
    return dict(count=len(history), baseline=baseline,
                latest_at=history[-1]['imported_at'] if history else None,
                sheet_modified_at=history[-1]['sheet_modified_at'] if history else None,
                events=[dict(event, annotation=notes.get(event['id'], '待確認')) for event in _events(history)])


def annotate_share_change(change_id: str, expected: ShareAnnotation, annotation: ShareAnnotation):
    """Only a person's explicit choice can label an observed change."""
    with _writer():
        notes = _annotations()
        if notes.get(change_id, '待確認') != expected:
            return False
        if not any(event['id'] == change_id for event in _events(read_share_history())):
            return False
        if annotation == '待確認':
            notes.pop(change_id, None)
        else:
            notes[change_id] = annotation
        write_private_json(_annotations_path(), notes)
        return True
