"""No external service or live portfolio required for the price comparison."""
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest
import requests

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.research import validation_reference as reference


NOW = datetime(2026, 2, 4, 18, tzinfo=ZoneInfo('Asia/Taipei'))
DAYS = [date(2026, 2, 2), date(2026, 2, 3)]


@pytest.fixture
def db(raw_client, monkeypatch):
    reference._twse_month.cache_clear()
    monkeypatch.setattr(requests, 'get', lambda *a, **kw: pytest.fail('Unexpected network lookup'))
    with get_session_factory()() as session:
        yield session
    reference._twse_month.cache_clear()


def _seed(db, bars, hour=11):
    stock = Stock(code='0050', market='TSEC', name='0050')
    db.add(stock)
    db.flush()
    for day, opening, close in bars:
        db.add(DailyPrice(stock_id=stock.id, trade_date=day, open_price=opening, close_price=close,
                          high_price=max(opening, close), low_price=min(opening, close), volume=200, turnover=12000,
                          source_fetched_at=datetime.combine(day, time(hour), timezone.utc)))
    db.flush()


def _lookup(db, symbol=None, days=DAYS, cash=1000):
    result = reference.build_references(db, days, cash, NOW, symbol=symbol)
    assert list(result) == [symbol or '0050']
    return result[symbol or '0050']


def _source(monkeypatch, rows, *, etf=False):
    urls = []

    class Response:
        status_code = 200

        def json(self):
            return dict(stat='OK', date='20260201', data=rows,
                        title='115年02月 0050 元大台灣50' if etf else '115年02月 發行量加權股價指數歷史資料',
                        fields=['日期', '開盤價', '收盤價'] if etf else ['日期', '開盤指數', '收盤指數'])

    def fetch(url, *, params, timeout, allow_redirects):
        urls.append(url)
        assert max(timeout) <= 2 and not allow_redirects
        assert params == {'date': '20260201', 'response': 'json', **({'stockNo': '0050'} if etf else {})}
        return Response()

    monkeypatch.setattr(requests, 'get', fetch)
    return urls


def test_confirmed_local_curve_uses_open_and_all_closes_without_remote_request(db):
    _seed(db, [(DAYS[0], 50, 52), (DAYS[1], 51, 50.5)])
    for key in ('0050', None):
        result = _lookup(db, key)
        assert result['values'] == [1040, 1010] and '本機' in result['source']
        assert '配息' in result['note'] and '費稅' in result['note']


def test_split_keeps_last_mark_during_verified_halt_and_adjusts_quantity(db):
    days = [date(2025, 6, n) for n in (10, 11, 17, 18)]
    _seed(db, [(days[0], 180, 188), (days[-1], 47, 48)])
    result = _lookup(db, '0050', days, 1800)
    assert result['values'] == [1880, 1880, 1880, 1920]
    assert '一拆四' in result['note']
    assert _lookup(db, '0050', days[1:])['values'] is None
    assert _lookup(db, '0050', days[-1:], 470)['values'] == [480]


def test_unconfirmed_local_series_only_replaced_as_a_whole_on_request(db, monkeypatch):
    _seed(db, [(day, 60, 60) for day in DAYS], hour=8)
    assert _lookup(db)['values'] is None
    urls = _source(monkeypatch, [['115/02/02', '100', '101'], ['115/02/03', '101', '102']], etf=True)
    result = _lookup(db, '0050')
    assert result['values'] == [1010, 1020] and '證券交易所' in result['source']
    assert len(urls) == 1 and 'STOCK_DAY' in urls[0]


def test_twse_index_aligned_by_session_public_quotes_cached_independently_of_capital(db, monkeypatch):
    urls = _source(monkeypatch, [['115/02/03', '30,001', '29,400'], ['115/02/02', '30,000', '30,300']])
    assert _lookup(db, 'TAIEX')['values'] == [1010, 980]
    assert _lookup(db, 'TAIEX', cash=500)['values'] == [505, 490]
    assert len(urls) == 1 and 'MI_5MINS_HIST' in urls[0]


@pytest.mark.parametrize('bad_row', [
    ['115/02/02', '100', '100'], ['115/02/04', '99', '98'], ['114/02/03', '99', '98'],
    ['115/02/03', 'NaN', '99'], ['115/02/03', '100', '0'], ['115/02/03', '100', '25'],
])
def test_duplicate_missing_malformed_or_discontinuous_series_never_substitutes_another_day(db, monkeypatch, bad_row):
    _source(monkeypatch, [['115/02/02', '100', '100'], bad_row])
    result = _lookup(db, 'TAIEX')
    assert result['values'] is None and result['unavailable']


def test_lookup_failure_does_not_invent_values_or_return_private_details(db, monkeypatch):
    def outage(*args, **kwargs):
        raise requests.Timeout('sensitive')

    monkeypatch.setattr(requests, 'get', outage)
    for symbol in ('0050', 'TAIEX'):
        result = _lookup(db, symbol)
        assert result['values'] is None and result['unavailable'] and 'sensitive' not in str(result)


def test_rejects_unfinished_or_unordered_dates_before_lookup(db):
    for dates in ([], DAYS[::-1], [date(2026, 2, 5)]):
        assert _lookup(db, 'TAIEX', dates)['values'] is None


def test_saved_study_reference_uses_its_own_period_and_account_without_modifying_result(client, monkeypatch):
    from tests.portfolio.test_member_portfolio import second_member
    from tests.research.test_strategy_validation import PATH, seed_validation, validate

    payload, _ = seed_validation()
    study = validate(client, payload)
    path = f"{PATH}/{study['id']}"
    monkeypatch.setattr(requests, 'get', lambda *a, **kw: pytest.fail('Unexpected network lookup'))
    for sample, marks in enumerate(([100.1, 80, 109, 108], [107, 111, 113, 115])):
        result = client.get(f'{path}/reference?symbol=0050&sample={sample}')
        assert result.status_code == 200
        assert result.json()['values'] == [round(payload['initial_cash'] * price / marks[0], 2) for price in marks]
    assert client.get(f'{path}/reference?symbol=0050&sample=2').status_code == 404
    assert client.get(f'{path}/reference?symbol=2330&sample=0').status_code == 422
    assert client.get(path).json()['result'] == study['result']
    with second_member(client)[0] as other:
        assert other.get(f'{path}/reference?symbol=0050&sample=0').status_code == 404
