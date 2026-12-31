from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest
import requests

from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market import intraday, taiwan_intraday


URL = '/api/v1/market/intraday'
TW = ZoneInfo('Asia/Taipei')
NY = ZoneInfo('America/New_York')
START = int(datetime(2026, 3, 6, 9, tzinfo=TW).timestamp())
END = START + 270 * 60


def chart(symbol='2330.TW', stamps=None, prices=None, volumes=None, **metadata):
    taiwan = symbol.endswith(('.TW', '.TWO'))
    meta = dict(symbol=symbol, currency='TWD' if taiwan else 'USD',
                exchangeTimezoneName=(TW if taiwan else NY).key,
                instrumentType='EQUITY', dataGranularity='1m', chartPreviousClose=99.5)
    meta.update(metadata)
    prices = prices if prices is not None else [100]
    quote = {field: prices.copy() for field in ('open', 'high', 'low', 'close')}
    if volumes is not None:
        quote['volume'] = volumes
    result = {'meta': meta, 'timestamp': stamps if stamps is not None else [START],
              'indicators': {'quote': [quote]}}
    return {'chart': {'result': [result], 'error': None}}


MISSING = {'chart': {'result': None, 'error': {'code': 'Not Found', 'description': 'private payload'}}}


@pytest.fixture
def yahoo(monkeypatch):
    intraday._snapshot.cache_clear()
    monkeypatch.setattr(intraday, '_blocked_until', 0)
    monkeypatch.setattr(taiwan_intraday, '_retry_at', 0)
    source = SimpleNamespace(clock=0, calls=[], replies=[], pages=[], page_calls=[])
    monkeypatch.setattr(intraday, 'monotonic', lambda: source.clock)
    monkeypatch.setattr(taiwan_intraday, 'monotonic', lambda: source.clock)
    monkeypatch.setattr(intraday, 'unix_time', lambda: source.now + source.clock)
    source.now = END + 86400 * 300

    def get(session, url, **kwargs):
        assert not session.trust_env
        if url.startswith('https://tw.stock.yahoo.com/quote/'):
            assert kwargs['stream'] and not kwargs['allow_redirects'] and kwargs['timeout']
            source.page_calls.append(url.rsplit('/', 1)[-1])
            if not source.pages:
                raise requests.Timeout('private payload')
            status, page = source.pages.pop(0)
            reply = requests.Response()
            reply.status_code = status
            reply._content = page.encode('utf-8')
            reply._content_consumed = True
            return reply
        assert url.startswith('https://query1.finance.yahoo.com/v8/finance/chart/')
        assert kwargs['params'] == {'interval': '1m', 'range': '1d', 'includePrePost': 'false'}
        assert not kwargs['allow_redirects'] and kwargs['timeout']
        source.calls.append(url.rsplit('/', 1)[-1])
        status, payload = source.replies.pop(0)
        if isinstance(payload, Exception):
            raise payload
        return SimpleNamespace(status_code=status, json=lambda: payload)

    monkeypatch.setattr(requests.Session, 'get', get)
    yield source
    intraday._snapshot.cache_clear()


def test_authentication_and_code_validation_precede_external_reads(raw_client, yahoo):
    assert raw_client.get(URL, params={'market': 'TW', 'symbol': '2330'}).status_code == 401
    assert not yahoo.calls


def test_invalid_code_or_unsupported_market(client, yahoo):
    for market, symbol in [('HK', '2330'), ('TW', '2330.TW'), ('TW', '00632K'), ('US', '../AAPL')]:
        assert client.get(URL, params={'market': market, 'symbol': symbol}).status_code in (400, 422)
    assert not yahoo.calls


def test_known_otc_uses_taiwan_bounds_and_preserves_source_times_without_writing(client, yahoo):
    with get_session_factory()() as db:
        db.add(Stock(code='6488', name='Test', market='OTC'))
        db.commit()
    last = START + 3 * 60 + 47
    yahoo.replies.append((200, chart(
        '6488.TWO', [START - 60, START + 60, START, START + 120, START + 180, last, END + 60],
        [98, 101, 100, None, 102, 103, 105], [1, None, 1250, 5, 5, 0, 3])))
    response = client.get(URL, params={'market': 'TW', 'symbol': '6488'})
    assert response.status_code == 200
    body = response.json()
    assert body == {
        'market': 'TW', 'symbol': '6488', 'provider_symbol': '6488.TWO', 'source': 'Yahoo Finance',
        'currency': 'TWD', 'timezone': TW.key, 'session_date': '2026-03-06',
        'session_start': START, 'session_end': END, 'as_of': last,
        'fetched_at': intraday.unix_time(), 'previous_close': 99.5, 'warning': None,
        'bars': [dict(time=stamp, open=p, high=p, low=p, close=p, volume=v) for stamp, p, v in
                 [(START, 100, 1250), (START + 60, 101, None), (last, 103, 0)]]}
    assert yahoo.calls == ['6488.TWO']


def test_unknown_ticker_falls_back_only_on_confirmed_missing_symbol(client, yahoo):
    yahoo.replies.extend([(404, MISSING), (200, chart('6488.TWO')), (404, MISSING), (404, MISSING)])
    assert client.get(URL, params={'market': 'TW', 'symbol': '6488'}).json()['provider_symbol'] == '6488.TWO'
    missing = client.get(URL, params={'market': 'TW', 'symbol': '9999'})
    assert missing.status_code == 404 and 'private payload' not in missing.text
    assert yahoo.calls == ['6488.TW', '6488.TWO', '9999.TW', '9999.TWO']
    with get_session_factory()() as db:
        assert not db.query(Stock).count()


def test_us_close_retains_zero_volume_and_uses_bars_day_across_dst(client, yahoo):
    start = int(datetime(2026, 3, 6, 9, 30, tzinfo=NY).timestamp())
    end = start + 390 * 60
    monday = int(datetime(2026, 3, 9, 9, 30, tzinfo=NY).timestamp())
    period = {'regular': {'start': monday, 'end': monday + 390 * 60}}
    yahoo.replies.append((200, chart(
        'BRK-B', [start - 86400, start, end - 60, end, end + 1, monday],
        [99, 100, 101, 102, 103, None], [10, 2, 3, 0, 0, None],
        currentTradingPeriod=period, chartPreviousClose=None)))
    result = client.get(URL, params={'market': 'US', 'symbol': 'brk.b'}).json()
    assert result['symbol'] == 'BRK-B' and yahoo.calls == ['BRK-B']
    assert result['session_date'] == '2026-03-06' and result['timezone'] == NY.key
    assert result['session_start'] == start and result['session_end'] == end == result['as_of']
    assert result['previous_close'] is None and result['currency'] == 'USD'
    assert [b['time'] for b in result['bars']] == [start, end - 60, end]
    assert result['bars'][-1]['volume'] == 0


def test_us_early_close_and_unknown_volume(yahoo):
    start = int(datetime(2026, 11, 27, 9, 30, tzinfo=NY).timestamp())
    end = start + 210 * 60
    yahoo.replies.append((200, chart('AAPL', [start, end, end + 60], [101, 102, 103])))
    result = intraday.read_chart('US', 'AAPL', None)
    assert result.session_end == result.as_of == end
    assert result.bars[-1].volume is None


@pytest.mark.parametrize('payload', [
    chart('6488.TWO'), chart(exchangeTimezoneName=NY.key), chart(currency='USD'),
    chart(dataGranularity='1d'), chart(instrumentType='CURRENCY'), chart(prices=[None]),
    chart(prices=[float('inf')]), chart(prices=[True]), chart(volumes=[]),
    chart(stamps=[END + 1]), chart(stamps=[END + 86400 * 301]),
    {'chart': {'result': [{'meta': 'private payload'}]}}, requests.Timeout('private payload'),
])
def test_bad_or_unverified_source_never_triggers_another_venue(payload, yahoo):
    yahoo.replies.append((200, payload))
    with pytest.raises(intraday.ChartUnavailable):
        intraday.read_chart('TW', '2330', None)
    assert yahoo.calls == ['2330.TW']


def test_rate_limit_throttles_provider_and_does_not_leak_upstream_errors(client, yahoo):
    yahoo.replies.extend([(429, 'private payload'), (200, chart())])
    for code in ('2330', '6488'):
        response = client.get(URL, params={'market': 'TW', 'symbol': code})
        assert response.status_code == 502 and 'Yahoo Finance' in response.text
        assert 'private payload' not in response.text
    assert yahoo.calls == ['2330.TW']
    yahoo.clock += 121
    assert client.get(URL, params={'market': 'TW', 'symbol': '2330'}).status_code == 200


def test_refresh_is_coalesced_and_failure_cache_is_bounded_to_same_ticker(yahoo):
    yahoo.replies.extend([(200, chart()), (503, None), (503, None), (503, None), (200, chart())])

    def read():
        return intraday.read_chart('TW', '2330', 'TSEC')

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda _: read(), range(8)))
    assert yahoo.calls == ['2330.TW']
    yahoo.clock += 51
    stale = read()
    assert '快取' in stale.warning and stale.fetched_at == results[0].fetched_at
    assert stale.as_of == results[0].as_of and results[0].warning is None
    assert read() == stale and len(yahoo.calls) == 2
    with pytest.raises(intraday.ChartUnavailable):
        intraday.read_chart('TW', '6488', 'OTC')
    yahoo.clock += 600
    with pytest.raises(intraday.ChartUnavailable):
        read()
    yahoo.clock += 51
    assert read().warning is None and len(yahoo.calls) == 5


def quote_page(ticker='2330.TW', *, volume='26000', stamps=None, prices=None, **metadata):
    meta = dict(range='1d', exchange='TWO' if ticker.endswith('.TWO') else 'TAI', quoteType='EQUITY',
                currentTradingPeriod={'regular': {'start': START, 'end': END}})
    meta.update(metadata)
    result = chart(ticker, stamps or [START, START + 60, START + 120, START + 180],
                   prices or [None, 100, 102, 104], [None, 12, 10, 4],
                   instrumentType=None, **meta)['chart']['result'][0]
    result['quote'] = {'volume': volume}
    return '<script>root.App.main = {"ignored":undefined,"MarketChartStore":' + json.dumps(
        {'libra': {ticker: result}}) + '};</script>'


@pytest.mark.parametrize('ticker,venue,kind', [
    ('2330.TW', 'TSEC', 'EQUITY'), ('6488.TWO', 'OTC', 'EQUITY'), ('0050.TW', 'TWSE', 'ETF'),
])
def test_tw_local_minute_ends_are_start_labelled_with_shares(yahoo, ticker, venue, kind):
    yahoo.now = START + 128
    yahoo.pages.append((200, quote_page(ticker, quoteType=kind)))
    series = intraday.read_chart('TW', ticker.split('.')[0], venue)
    assert series.source == 'Yahoo 股市' and series.provider_symbol == ticker
    assert series.as_of == START + 120 < series.fetched_at
    assert [(b.time, b.close, b.volume) for b in series.bars] == [
        (START, 100, 12000), (START + 60, 102, 10000), (START + 120, 104, 4000)]
    assert yahoo.page_calls == [ticker] and yahoo.calls == []


@pytest.mark.parametrize('page', [
    'no data', '"MarketChartStore": bad', quote_page('6488.TWO'), quote_page(currency='USD'),
    quote_page(exchange='TWO'), quote_page(dataGranularity='5m'), quote_page(quoteType='INDEX'),
    quote_page(prices=[98, 100, 102, 104]), quote_page(stamps=[START, START + 30, START + 120, START + 180]),
    quote_page(stamps=[START, START + 60, START + 60, START + 120]),
    quote_page(currentTradingPeriod={'regular': {'start': START - 86400, 'end': END - 86400}}),
])
def test_unrecognized_tw_page_uses_separately_labelled_series(yahoo, page):
    yahoo.now = START + 128
    yahoo.pages.append((200, page))
    yahoo.replies.append((200, chart()))
    result = intraday.read_chart('TW', '2330', 'TSEC')
    assert result.source == 'Yahoo Finance' and result.as_of == START
    assert len(result.bars) == 1 and yahoo.calls == ['2330.TW']


def test_volume_unit_must_be_verifiable_and_no_future_rows(yahoo):
    yahoo.now = START + 66
    yahoo.pages.append((200, quote_page(volume='26')))
    result = intraday.read_chart('TW', '2330', 'TSEC')
    assert [b.time for b in result.bars] == [START, START + 60]
    assert all(b.volume is None for b in result.bars)


def test_cached_tw_chart_does_not_move_backward_when_falling_back(yahoo):
    yahoo.now = START + 128
    yahoo.pages.extend([(200, quote_page()), (429, 'private'), (200, quote_page())])
    yahoo.replies.extend([(200, chart()), (200, chart())])
    original = intraday.read_chart('TW', '2330', 'TSEC')
    yahoo.clock = 61
    cached = intraday.read_chart('TW', '2330', 'TSEC')
    assert cached.source == 'Yahoo 股市' and cached.bars == original.bars
    assert '快取' in cached.warning and cached.fetched_at == original.fetched_at
    yahoo.clock += 61
    assert intraday.read_chart('TW', '2330', 'TSEC') == cached
    assert len(yahoo.page_calls) == 2
    yahoo.clock += 61
    yahoo.replies.append((200, chart(stamps=[START + 240])))
    recovered = intraday.read_chart('TW', '2330', 'TSEC')
    assert recovered.source == 'Yahoo Finance' and recovered.warning is None
    assert recovered.as_of == START + 240 and len(recovered.bars) == 1


def test_tw_page_only_during_taiwan_window(yahoo):
    yahoo.now = START - 60
    yahoo.replies.append((200, chart(stamps=[START - 86400])))
    intraday.read_chart('TW', '2330', 'TSEC')
    yahoo.now = START + 128
    ny_close = int(datetime(2026, 3, 5, 16, tzinfo=NY).timestamp())
    yahoo.replies.append((200, chart('AAPL', [ny_close])))
    intraday.read_chart('US', 'AAPL', None)
    assert not yahoo.page_calls
