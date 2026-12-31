from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest
import requests

from backend.services.market.us_sessions import session_close, supports_year
from tests.accounts.test_local_mode import connect, workspace

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

URL = '/api/v1/us-research/analyze'
QUOTE = '/api/v1/us-research/quote'
REFERENCE = '/api/v1/us-research/reference'


def us_csv(days=204, start=date(2024, 1, 2)):
    # The tiny volume and low turnover deliberately fail a Taiwan liquidity screen.
    lines = ['Date,Open,High,Low,Close,Volume,Symbol,Currency']
    d = start
    for i in range(days):
        while d.weekday() >= 5 or (supports_year(d.year) and not session_close(d)):
            d += timedelta(days=1)
        price = 100 + max(i - 135, 0) if i < 201 else 100
        lines.append(f'{d},{price},{price+1},{price-1},{price},2,AAPL,USD')
        d += timedelta(days=1)
    return '\n'.join(lines)


def analyze(client, **kwargs):
    return client.post(URL, json={'source': 'csv', 'symbol': 'aapl', 'strategy': 'sma200_trend',
                                  'csv_text': us_csv(), **kwargs})


def test_us_daily_trade_at_next_open_usd_costs_and_drawdown(client):
    response = analyze(client, capital=1000, fee_bps=10, slippage_bps=20)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report['code'] == 'AAPL' and report['currency'] == 'USD'
    policy = report['execution_policy']
    assert policy['currency'] == 'USD' and policy['execution_timing'] == 'next_market_open'
    assert policy['fee_rate'] == 0.001 and policy['slippage_bps'] == 20
    assert policy['calendar'] == 'NYSE' and policy['tax_rate'] == 0
    assert report['bars'][199]['ma60'] == pytest.approx(134.5)
    assert report['bars'][64]['ma120'] is None
    assert 'USD' in {item['unit'] for item in report['entry']['conditions']}
    perf = report['performance']
    buy, sell = perf['trades']
    assert [buy['side'], sell['side']] == ['BUY', 'SELL']
    assert buy['quantity'] == 6
    assert buy['signal_date'] == report['bars'][199]['trade_date']
    assert buy['date'] == report['bars'][200]['trade_date']
    assert sell['date'] == report['bars'][202]['trade_date']
    assert buy['price'] == pytest.approx(165 * 1.002)
    assert sell['price'] == pytest.approx(100 * .998)
    cost = 6 * (165 * 1.002 + 100 * .998) * .001
    expected = 1000 + 6 * (100 * .998 - 165 * 1.002) - cost
    assert perf['fees'] == pytest.approx(cost)
    assert perf['equity'] == pytest.approx(expected)
    curve = perf['curve']
    assert [point['date'] for point in curve] == [bar['trade_date'] for bar in report['bars'][200:]]
    net_cash = 1000 - 6 * 165 * 1.002 * 1.001
    assert [point['equity'] for point in curve] == pytest.approx([
        net_cash + 6 * 165, net_cash + 6 * 100, expected, expected,
    ])
    assert perf['benchmark_return'] == pytest.approx((6 * (100 - 165 * 1.002 * 1.001)) / 1000)
    assert perf['max_drawdown'] == pytest.approx(1 - expected / 1000)
    assert report['holding'] is None


@pytest.mark.parametrize('index', [80, 200, 202])
def test_us_missing_day_stops_before_using_a_later_open_or_crossing_a_warmup_gap(client, index):
    lines = us_csv().splitlines()
    missing = lines.pop(index + 1).split(',')[0]
    response = analyze(client, csv_text='\n'.join(lines))
    assert response.status_code == 400
    assert missing in response.json()['detail'] and '缺少' in response.json()['detail']


def test_us_closed_days_and_unconfirmed_history_are_distinct(client):
    data = us_csv(25, start=date(2024, 6, 4))
    result = analyze(client, csv_text=data, strategy='donchian_20_10')
    assert result.status_code == 200, result.text
    assert result.json()['execution_policy']['calendar'] == 'NYSE'
    closed = analyze(client, csv_text=data.replace('2024-07-05', '2024-07-04'), strategy='donchian_20_10')
    assert closed.status_code == 400 and '休市' in closed.json()['detail']
    lines = us_csv(start=date(2022, 1, 3)).splitlines()
    dated = analyze(client, csv_text='\n'.join(lines)).json()
    assert dated['execution_policy']['calendar'] == 'weekday_fallback'
    missing = lines.pop(201).split(',')[0]
    response = analyze(client, csv_text='\n'.join(lines))
    assert response.status_code == 400
    assert missing in response.json()['detail'] and '無法確認' in response.json()['detail']


def test_us_study_checks_only_its_warmup_through_its_requested_end(client):
    lines = us_csv(210).splitlines()
    start, end = [lines[i].split(',')[0] for i in (204, 205)]
    missing_at_end = lines.pop(206).split(',')[0]
    lines.pop(2)
    source = '\n'.join(lines)
    assert analyze(client, csv_text=source, start_date=start, end_date=end).status_code == 200
    response = analyze(client, csv_text=source, start_date=start, end_date=missing_at_end)
    assert response.status_code == 400 and missing_at_end in response.json()['detail']


@pytest.mark.parametrize('strategy,days', [('sma200_trend', 201), ('donchian_20_10', 22),
                                          ('momentum_12_1', 254)])
def test_us_strategy_evidence_and_no_manufactured_final_fill(client, strategy, days):
    result = analyze(client, csv_text=us_csv(days), strategy=strategy).json()
    assert strategy in {item['key'] for item in result['entry']['conditions']}
    assert result['minimum_history'] == days - 1
    if strategy == 'sma200_trend':
        assert result['holding']['signal'] == 'HOLD'
        assert len(result['performance']['trades']) == 1
        assert result['holding']['entry_date'] == result['bars'][-1]['trade_date']
        assert result['performance']['benchmark_return'] == pytest.approx(result['performance']['total_return'])


def test_invalid_us_input_rejected_without_silent_data_repair(client):
    for data in [us_csv(64), us_csv().replace('USD', 'TWD'), us_csv().replace('AAPL', 'MSFT'),
                 us_csv().replace(',100,', ',nan,'), us_csv() + '\n' + us_csv().splitlines()[-1]]:
        response = analyze(client, csv_text=data)
        assert response.status_code == 400, response.text
        assert 'performance' not in response.json() and 'bars' not in response.json()
    for symbol in ('2330.TW', '2330', 'AAPL/..'):
        assert analyze(client, symbol=symbol).status_code in (400, 422)


def test_custom_period_includes_prior_close_but_no_future_fill_or_future_chart(client):
    days = [line.split(',')[0] for line in us_csv().splitlines()[1:]]
    response = analyze(client, start_date=days[201], end_date=days[201])
    assert response.status_code == 200, response.text
    data = response.json()
    perf = data['performance']
    assert perf['start_date'] == days[201]
    assert perf['curve'] == [{'date': days[201], 'equity': perf['equity']}]
    assert data['bars'][-1]['trade_date'] == days[201]
    assert data['bars'][-1]['ma60'] is not None
    assert len(perf['trades']) == 1
    assert perf['trades'][0]['signal_date'] == days[200]
    assert perf['trades'][0]['date'] == days[201]
    assert perf['pending'] == data['holding']['signal'] == 'SELL'
    assert analyze(client, start_date=days[200], end_date=days[199]).status_code == 400
    assert analyze(client, start_date=days[199]).status_code == 400
    assert analyze(client, start_date='2025-01-01').status_code == 400


def test_insufficient_cash_cannot_trigger_fractional_trade(client):
    perf = analyze(client, capital=1).json()['performance']
    assert perf['trades'] == []
    assert perf['unfilled'] > 0
    assert perf['benchmark_return'] == perf['total_return'] == 0
    assert all(point['equity'] == 1 for point in perf['curve'])


def test_us_reference_queries_only_requested_market_etf_and_is_independent_of_csv(client, monkeypatch):
    from backend.services.market.us_daily import Bar, SourceUnavailable
    from backend.services.market import us_research

    read = us_research.daily_bars
    symbols = []

    def daily(source, symbol, csv_text, today):
        if source == 'csv':
            return read(source, symbol, csv_text, today)
        assert source == 'yahoo' and not csv_text
        symbols.append(symbol)
        if symbol == 'QQQ':
            raise SourceUnavailable('Yahoo 暫時無法連線')
        return [Bar(date(2025, 6, 9), 103, 105, 100, 101, 123)]

    monkeypatch.setattr(us_research, 'daily_bars', daily)
    assert client.get(REFERENCE, params={'symbol': 'AAPL'}).status_code == 422
    assert client.get(REFERENCE, params={'symbol': 'SPY'}).json() == {
        'symbol': 'SPY', 'source': 'yahoo',
        'bars': [{'trade_date': '2025-06-09', 'open_price': 103, 'close_price': 101}],
    }
    assert client.get(REFERENCE, params={'symbol': 'QQQ'}).status_code == 502
    assert analyze(client).status_code == 200
    assert symbols == ['SPY', 'QQQ']


def test_exact_cent_budget_buys_full_quantity_without_binary_float_loss(client):
    source = us_csv(201).replace(',165,166,164,165,', ',164.08,166,164,165,')
    perf = analyze(client, csv_text=source, capital=16408, slippage_bps=0).json()['performance']
    assert perf['trades'][0]['quantity'] == 100
    assert perf['equity'] == 16500
    assert perf['benchmark_return'] == perf['total_return']


@pytest.mark.parametrize('strategy,minimum', [('sma200_trend', 200), ('donchian_20_10', 21), ('momentum_12_1', 253)])
def test_quote_only_needs_signal_history_and_never_simulates_or_reads_cash(workspace, monkeypatch, strategy, minimum):
    def forbidden(*args, **kwargs):
        pytest.fail('A CSV chart attempted to access a portfolio, simulate orders or fetch Yahoo prices')

    monkeypatch.setattr('backend.services.market.us_research._simulate', forbidden)
    monkeypatch.setattr('backend.services.market.us_daily.read_yahoo', forbidden)
    monkeypatch.setattr('backend.services.portfolio.personal_assets.read_assets', forbidden)
    data = us_csv(minimum + 2)
    dates = [line.split(',')[0] for line in data.splitlines()[1:]]
    payload = dict(source='csv', symbol='aapl', strategy=strategy, csv_text=data, end_date=dates[minimum - 1])
    with connect() as client:
        response = client.post(QUOTE, json=payload)
        assert response.status_code == 200, response.text
        chart = response.json()
        assert chart['symbol'] == chart['code'] == 'AAPL'
        assert chart['source'] == 'csv' and chart['currency'] == 'USD'
        assert chart['strategy'] == chart['entry']['conditions'][0]['key'] == strategy
        assert chart['entry']['conditions'][0]['unit'] == 'USD'
        assert chart['minimum_history'] == len(chart['bars']) == minimum
        assert chart['readiness']['latest_data_date'] == chart['bars'][-1]['trade_date'] == payload['end_date']
        assert not {'performance', 'capital', 'cash_source', 'holding', 'holding_strategy', 'costs',
                    'fee_bps', 'slippage_bps'}.intersection(chart)
        short = client.post(QUOTE, json={**payload, 'end_date': dates[minimum - 2]})
        assert short.status_code == 400 and str(minimum) in short.json()['detail']
        for field in ({'cash_scope': 'CCC'}, {'capital': 1000}, {'slippage_bps': 1}):
            assert client.post(QUOTE, json={**payload, **field}).status_code == 422


@pytest.mark.parametrize('endpoint', [URL, QUOTE])
def test_yahoo_us_market_validation_and_unavailable_fallback(client, monkeypatch, endpoint):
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
    payload = {'source': 'yahoo', 'symbol': 'AAPL', 'strategy': 'sma200_trend'}
    data = client.post(endpoint, json=payload).json()
    csv = analyze(client).json()
    assert data['bars'] == csv['bars'] and data['entry'] == csv['entry']
    assert data['source'] == 'yahoo'
    # Today's US session may still be in progress and its volume may be unavailable.
    timestamps.append(datetime.now(ZoneInfo('America/New_York')).timestamp())
    for values in quote.values():
        values.append(None)
    assert client.post(endpoint, json=payload).json()['bars'] == data['bars']
    quote['open'][20] = None
    assert client.post(endpoint, json=payload).status_code == 502
    meta['currency'] = 'TWD'
    assert client.post(endpoint, json=payload).status_code == 400
    meta['currency'] = 'USD'
    quote['open'][20] = float(rows[20][1])
    Response.status_code = 429
    failed = client.post(endpoint, json=payload)
    assert failed.status_code == 502 and 'CSV' in failed.json()['detail']
