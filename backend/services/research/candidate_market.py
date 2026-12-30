"""Read daily bars in bounded groups and retain immutable candidate inputs.

Small batches keep their original inline JSON. Larger batches reference compressed
blocks of up to 64 consecutive prices, deduplicated across all strategies and runs.
Each reference is a digest of the exact bytes that are retained, not a lookup into
the live daily price table.
"""

from collections import defaultdict, namedtuple
from functools import lru_cache
from hashlib import sha256
import json
import zlib

from sqlalchemy import select, union_all
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from backend.db.models.candidate_prices import CandidatePriceSlice
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.services.backtests.backtest_experiment import STOCK_FIELDS, PRICE_FIELDS, capture_price, content_version, json_value


_Bar = namedtuple('MarketBar', PRICE_FIELDS)
# Hundreds of securities share the same trading date and report timestamp.
_iso = lru_cache(maxsize=8192)(json_value)
_BLOCK_SIZE = 64
_GROUP_SIZE = 32
INLINE_LIMIT = 20
SLICED = 'price_slices_v1'


def market_series(session, codes, through=None, *, window=None):
    """Query scalar columns, keeping at most one group in memory.

    For entry-only scans each subquery can seek to the last N sessions in the
    (stock_id, trade_date) index. Full research snapshots retain all history.
    """
    stocks = {stock.code: stock for stock in session.scalars(select(Stock).where(Stock.code.in_(codes)))}
    columns = [DailyPrice.stock_id, *(getattr(DailyPrice, key) for key in PRICE_FIELDS)]
    query = select(*columns)
    if through is not None:
        query = query.where(DailyPrice.trade_date <= through)
    for offset in range(0, len(codes), _GROUP_SIZE):
        group = codes[offset:offset + _GROUP_SIZE]
        ids = [stocks[code].id for code in group if code in stocks]
        rows = defaultdict(list)
        if ids:
            if window:
                latest = query.order_by(DailyPrice.trade_date.desc()).limit(window)
                statement = union_all(*(select(latest.where(DailyPrice.stock_id == sid).subquery())
                                        for sid in ids))
            else:
                statement = query.where(DailyPrice.stock_id.in_(ids)).order_by(
                    DailyPrice.stock_id, DailyPrice.trade_date)
            for row in session.connection().execute(statement):
                rows[row[0]].append(_Bar(*row[1:]))
        for code in group:
            stock = stocks.get(code)
            bars = rows[stock.id] if stock else []
            if window:
                bars.sort(key=lambda bar: bar.trade_date)
            yield code, stock, bars


def _encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()


def _pack(bars):
    # Dates and timestamps are always the first and last columns in PRICE_FIELDS.
    # Only encode values in each block; their field names are fixed by the format.
    try:
        return _encode([(_iso(bar.trade_date), *bar[1:-1], _iso(bar.source_fetched_at)) for bar in bars])
    except ValueError:
        # Preserve the existing non-finite-value evidence format for legacy bars.
        return _encode([capture_price(bar) for bar in bars])


def capture_market(stock, bars, *, sliced=False, blocks=None):
    entry = {
        'stock': {field: getattr(stock, field) for field in STOCK_FIELDS},
        'source': 'stored_daily_prices', 'adjustment': 'unknown',
    }
    if not sliced:
        return {**entry, 'prices': [capture_price(bar) for bar in bars]}
    digests = []
    for offset in range(0, len(bars), _BLOCK_SIZE):
        raw = _pack(bars[offset:offset + _BLOCK_SIZE])
        digest = sha256(raw).hexdigest()
        digests.append(digest)
        if blocks is not None:
            blocks[digest] = raw
    return {**entry, 'price_slices': digests}


def store_slices(session, blocks):
    if not blocks:
        return
    table = CandidatePriceSlice.__table__
    insert = sqlite_insert if session.get_bind().dialect.name == 'sqlite' else pg_insert
    existing = set(session.scalars(select(table.c.digest).where(table.c.digest.in_(blocks))))
    values = [{'digest': digest, 'compressed_prices': zlib.compress(raw, level=1)}
              for digest, raw in blocks.items() if digest not in existing]
    if values:
        session.execute(insert(table).on_conflict_do_nothing(index_elements=['digest']), values)
    blocks.clear()


def _read_blocks(session, digests):
    pending = list(set(digests))
    for offset in range(0, len(pending), 256):
        yield from session.execute(select(CandidatePriceSlice.digest, CandidatePriceSlice.compressed_prices)
                                   .where(CandidatePriceSlice.digest.in_(pending[offset:offset + 256])))


def _expand(entry, blocks):
    digests = entry['price_slices']
    if not isinstance(digests, list) or not all(isinstance(digest, str) for digest in digests):
        raise ValueError('行情分段索引不完整。')
    prices = []
    for digest in digests:
        raw = zlib.decompress(blocks[digest])
        if sha256(raw).hexdigest() != digest:
            raise ValueError('原候選行情分段內容不一致。')
        prices.extend(dict(zip(PRICE_FIELDS, row, strict=True)) if isinstance(row, list) else row
                      for row in json.loads(raw))
    return {**{k: v for k, v in entry.items() if k != 'price_slices'}, 'prices': prices}


def candidate_stock_market(session, snapshot, code):
    """Restore just one stock. Never substitute current bars for missing evidence."""
    market = snapshot.get('market', {})
    if (not isinstance(market, dict) or not isinstance(market.get(code), dict)
            or content_version(market) != snapshot.get('data_version')):
        return None
    entry = market[code]
    if snapshot.get('price_storage') != SLICED:
        return entry
    try:
        return _expand(entry, dict(_read_blocks(session, entry['price_slices'])))
    except (KeyError, TypeError, ValueError, zlib.error):
        return None


def invalid_archives(session, snapshot, codes):
    """Find damaged inputs in bounded groups before declaring a candidate usable."""
    if snapshot.get('price_storage') != SLICED:
        return set()
    market = snapshot['market']
    if content_version(market) != snapshot.get('data_version'):
        return set(codes)
    references = {code: market.get(code, {}).get('price_slices', []) for code in codes}
    valid = set()
    for digest, compressed in _read_blocks(session, (key for keys in references.values() for key in keys)):
        try:
            if sha256(zlib.decompress(compressed)).hexdigest() == digest:
                valid.add(digest)
        except zlib.error:
            continue
    return {code for code, values in references.items() if not valid.issuperset(values)}


def stream_snapshot(session, snapshot):
    """Serve the public JSON shape without materializing millions of price objects."""
    header = {k: v for k, v in snapshot.items() if k != 'market'}
    yield _encode(header)[:-1] + b',"market":{'
    market = list(snapshot['market'].items())
    for offset in range(0, len(market), _GROUP_SIZE):
        group = market[offset:offset + _GROUP_SIZE]
        blocks = dict(_read_blocks(session, (key for _, entry in group for key in entry['price_slices'])))
        for index, (code, entry) in enumerate(group, start=offset):
            yield (b',' if index else b'') + _encode(code) + b':' + _encode(_expand(entry, blocks))
    yield b'}}'
