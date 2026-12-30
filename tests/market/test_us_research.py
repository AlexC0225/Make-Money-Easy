from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

URL = '/api/v1/us-research/analyze'


def us_csv(days=69):
    # The tiny volume and low turnover deliberately fail a Taiwan liquidity screen.
    lines = ['Date,Open,High,Low,Close,Volume,Symbol,Currency']
    d = date(2024, 1, 2)
    for i in range(days):
        if d.weekday() == 5:
            d += timedelta(days=2)
        price = 100 + i if i < 66 else 100
        lines.append(f'{d},{price},{price+1},{price-1},{price},2,AAPL,USD')
        d += timedelta(days=1)
    return '\n'.join(lines)


def analyze(client, **kwargs):
    return client.post(URL, json={'source': 'csv', 'symbol': 'aapl', 'strategy': 'trend',
                                  'csv_text': us_csv(), **kwargs})


def test_us_daily_trade_at_next_open_usd_costs_and_drawdown(client):
    response = analyze(client, capital=1000, fee_bps=10, slippage_bps=20)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['code'] == 'AAPL' and report['currency'] == 'USD'
    assert report['bars'][64]['ma60'] == pytest.approx(134.5)
    assert report['bars'][64]['ma120'] is None
    assert 'USD' in {item['unit'] for item in report['entry']['conditions']}
    perf = report['performance']
    buy, sell = perf['trades']
    assert [buy['side'], sell['side']] == ['BUY', 'SELL']
    assert buy['quantity'] == 6
    assert buy['signal_date'] == report['bars'][64]['trade_date']
    assert buy['date'] == report['bars'][65]['trade_date']
    assert sell['date'] == report['bars'][67]['trade_date']
    assert buy['price'] == pytest.approx(165 * 1.002)
    assert sell['price'] == pytest.approx(100 * .998)
    cost = 6 * (165 * 1.002 + 100 * .998) * .001
    expected = 1000 + 6 * (100 * .998 - 165 * 1.002) - cost
    assert perf['fees'] == pytest.approx(cost)
    assert perf['equity'] == pytest.approx(expected)
    assert perf['benchmark_return'] == pytest.approx((6 * (100 - 165 * 1.002 * 1.001)) / 1000)
    assert perf['max_drawdown'] == pytest.approx(1 - expected / 1000)
    assert report['holding'] is None


@pytest.mark.parametrize('strategy,key', [('trend', 'return20'), ('breakout', 'base_width'),
                                          ('pullback', 'pullback_volume')])
def test_us_strategy_evidence_and_no_manufactured_final_fill(client, strategy, key):
    result = analyze(client, csv_text=us_csv(66), strategy=strategy).json()
    assert key in {item['key'] for item in result['entry']['conditions']}
    if strategy == 'trend':
        assert result['holding']['signal'] == 'HOLD'
        assert len(result['performance']['trades']) == 1
        assert result['holding']['entry_date'] == result['bars'][-1]['trade_date']
        assert result['performance']['benchmark_return'] == pytest.approx(result['performance']['total_return'])


def test_invalid_us_input_rejected_without_silent_data_repair(client):
    for data in [us_csv(64), us_csv().replace('USD', 'TWD'), us_csv().replace('AAPL', 'MSFT'),
                 us_csv().replace(',100,', ',nan,'), us_csv() + '\n' + us_csv().splitlines()[-1]]:
        response = analyze(client, csv_text=data)
        assert response.status_code == 400, response.text
    for symbol in ('2330.TW', '2330', 'AAPL/..'):
        assert analyze(client, symbol=symbol).status_code in (400, 422)


def test_custom_period_includes_prior_close_but_no_future_fill_or_future_chart(client):
    days = [line.split(',')[0] for line in us_csv().splitlines()[1:]]
    response = analyze(client, start_date=days[66], end_date=days[66])
    assert response.status_code == 200, response.text
    data = response.json()
    perf = data['performance']
    assert perf['start_date'] == days[66]
    assert data['bars'][-1]['trade_date'] == days[66]
    assert data['bars'][-1]['ma60'] is not None
    assert len(perf['trades']) == 1
    assert perf['trades'][0]['signal_date'] == days[65]
    assert perf['trades'][0]['date'] == days[66]
    assert perf['pending'] == data['holding']['signal'] == 'SELL'
    assert analyze(client, start_date=days[65], end_date=days[64]).status_code == 400
    assert analyze(client, start_date=days[64]).status_code == 400
    assert analyze(client, start_date='2025-01-01').status_code == 400


def test_insufficient_cash_cannot_trigger_fractional_trade(client):
    perf = analyze(client, capital=1).json()['performance']
    assert perf['trades'] == []
    assert perf['unfilled'] > 0
    assert perf['benchmark_return'] == perf['total_return'] == 0


def test_exact_cent_budget_buys_full_quantity_without_binary_float_loss(client):
    source = us_csv(66).replace(',165,166,164,165,', ',164.08,166,164,165,')
    perf = analyze(client, csv_text=source, capital=16408, slippage_bps=0).json()['performance']
    assert perf['trades'][0]['quantity'] == 100
    assert perf['equity'] == 16500
    assert perf['benchmark_return'] == perf['total_return']


def test_yahoo_us_market_validation_and_unavailable_fallback(client, monkeypatch):
    rows = [row.split(',') for row in us_csv().splitlines()[1:]]
    quote = {key: [float(row[i]) for row in rows]
             for i, key in enumerate(['open', 'high', 'low', 'close', 'volume'], 1)}
    meta = {'currency': 'USD', 'symbol': 'AAPL', 'exchangeTimezoneName': 'America/New_York',
            'instrumentType': 'EQUITY'}
    timestamps = [datetime.combine(date.fromisoformat(row[0]), time(10),
                                   ZoneInfo('America/New_York')).timestamp() for row in rows]

    class Response:
        status_code = 200

        def json(self):
            return {'chart': {'result': [{'meta': meta, 'timestamp': timestamps,
                                           'indicators': {'quote': [quote]}}]}}

    def get(url, **kwargs):
        assert url.endswith('/chart/AAPL') and kwargs['allow_redirects'] is False
        assert kwargs['params']['interval'] == '1d'
        return Response()

    monkeypatch.setattr(requests, 'get', get)
    payload = {'source': 'yahoo', 'symbol': 'AAPL', 'strategy': 'trend'}
    data = client.post(URL, json=payload).json()
    assert data['bars'] == analyze(client).json()['bars']
    # Today's US session may still be in progress and its volume may be unavailable.
    timestamps.append(datetime.now(ZoneInfo('America/New_York')).timestamp())
    for values in quote.values():
        values.append(None)
    assert client.post(URL, json=payload).json()['bars'] == data['bars']
    quote['open'][20] = None
    assert client.post(URL, json=payload).status_code == 502
    meta['currency'] = 'TWD'
    assert client.post(URL, json=payload).status_code == 400
    Response.status_code = 429
    failed = client.post(URL, json=payload)
    assert failed.status_code == 502 and 'CSV' in failed.json()['detail']
