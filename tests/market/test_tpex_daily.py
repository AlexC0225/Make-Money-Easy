from datetime import date
from types import SimpleNamespace

import pytest
import requests
import twstock

from backend.services.market.tpex_daily import TPEX_DAILY_URL, fetch_tpex_daily, parse_tpex_daily
from backend.services.market.twstock_client import TwStockClientError


DAY = date(2026, 12, 30)
CODES = {'1240', '00679B'}


@pytest.fixture
def payload(monkeypatch):
    monkeypatch.setattr(twstock, 'codes', {
        '00679B': SimpleNamespace(market='上櫃', type='ETF', start='2017/01/17'),
        '1240': SimpleNamespace(market='上櫃', type='股票', start='2018/08/08'),
        '00687C': SimpleNamespace(market='上櫃', type='ETF', start='2025/01/10'),
        '2330': SimpleNamespace(market='上市', type='股票', start='1994/09/05'),
    })
    fields = ['代號', '名稱', '收盤', '漲跌', '開盤', '最高', '最低', '均價', '成交股數', '成交金額(元)', '成交筆數']
    data = [
        ['00679B', '債券 ETF', '26.07', '-0.01 ', '26.09', '26.14', '26.05', '26.09',
         '10,095,697', '263,421,684', '1,488'],
        ['1240', '公司舊簡稱', '51.90', '-0.10 ', '52.10', '52.10', '51.90', '51.97', '6,100', '317,019', '8'],
        ['2330', '範圍外商品', *['---'] * 9],
    ]
    return {'stat': 'ok', 'date': '20261230', 'tables': [
        {'title': '上櫃股票行情', 'date': '115/12/30', 'totalCount': len(data), 'fields': fields, 'data': data},
        {'title': '管理股票', 'fields': fields, 'data': []},
    ]}


def test_fetches_one_public_report_and_keeps_share_and_currency_units(payload, monkeypatch):
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return payload

    def get(url, params, timeout, allow_redirects):
        calls.append(url)
        assert params == {'date': '2026/12/30', 'response': 'json'}
        assert timeout and not allow_redirects
        return Response()

    monkeypatch.setattr(requests, 'get', get)
    bars = fetch_tpex_daily(DAY, CODES | {'2330'})
    assert calls == [TPEX_DAILY_URL]
    assert bars.keys() == CODES
    assert bars['00679B'].model_dump() == dict(
        trade_date=DAY, open_price=26.09, high_price=26.14, low_price=26.05, close_price=26.07,
        volume=10_095_697, turnover=263_421_684.0, transaction_count=1488, trading_status=None)
    assert bars['1240'].volume == 6100 and bars['1240'].close_price == 51.9


def test_history_uses_labels_and_never_attaches_a_prelisting_quote(payload):
    payload['date'] = '20211230'
    table = payload['tables'][0]
    table['date'] = '110/12/30'
    table['data'][2][0] = '00687C'  # Listed in 2025.
    table['fields'].reverse()
    for row in table['data']:
        row.reverse()
    bars = parse_tpex_daily(payload, date(2021, 12, 30), CODES | {'00687C'})
    assert bars.keys() == CODES and bars['1240'].open_price == 52.10


@pytest.mark.parametrize('volume,turnover,trades', [('0', '0', '0'), ('40', '1,078', '1')])
def test_no_regular_session_price_even_if_odd_lots_traded(payload, volume, turnover, trades):
    row = payload['tables'][0]['data'][1]
    row[2:11] = [' ---', '--- ', '---', '---', '---', '26.95', volume, turnover, trades]
    bar = parse_tpex_daily(payload, DAY, CODES)['1240']
    assert bar.open_price is bar.high_price is bar.low_price is bar.close_price is None
    assert bar.volume == int(volume)


@pytest.mark.parametrize('corrupt', [
    lambda t: t.update(date='115/12/29'),
    lambda t: t.update(title='管理股票'),
    lambda t: t.update(totalCount=5),
    lambda t: t['fields'].__setitem__(8, '成交千股'),
    lambda t: t['fields'].__setitem__(9, '成交金額(仟元)'),
    lambda t: t['fields'].__setitem__(3, '收盤'),
    lambda t: t['data'][0].pop(),
    lambda t: t['data'][1].__setitem__(0, '00679B'),
    lambda t: t['data'][1].__setitem__(0, '9999'),
    lambda t: t['data'][1].__setitem__(1, ''),
    lambda t: t['data'][1].__setitem__(5, '40.00'),
    lambda t: t['data'][1].__setitem__(8, '1.5'),
    lambda t: t['data'][1].__setitem__(9, '-10'),
])
def test_rejects_wrong_table_units_truncation_missing_coverage_and_invalid_prices(payload, corrupt):
    corrupt(payload['tables'][0])
    with pytest.raises(ValueError):
        parse_tpex_daily(payload, DAY, CODES)


def test_does_not_mix_dates_or_multiple_daily_tables(payload):
    with pytest.raises(ValueError):
        parse_tpex_daily({**payload, 'date': '20261229'}, DAY, CODES)
    payload['tables'].append(payload['tables'][0])
    with pytest.raises(ValueError):
        parse_tpex_daily(payload, DAY, CODES)


def test_outage_raises_source_error_without_remote_response_body(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.Timeout('unexpected upstream details')

    monkeypatch.setattr(requests, 'get', fail)
    with pytest.raises(TwStockClientError, match='櫃買中心') as exc:
        fetch_tpex_daily(DAY, CODES)
    assert 'unexpected' not in str(exc.value)
