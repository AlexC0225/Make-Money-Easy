from datetime import date, datetime, timedelta, timezone
import json

import pytest
import requests

from backend.services.market import us_monitor as monitor, us_monitor_sources as source
from backend.services.market.us_daily import NY
from backend.services.market.us_sessions import expected_close, sessions_through
from backend.services.portfolio import personal_assets


NOW = datetime(2026, 12, 30, 18, 0, tzinfo=NY)
DAY = NOW.date()
STAMP = int(NOW.replace(hour=16).timestamp())
ARTICLE = 'https://finance.yahoo.com/news/test.html'


def _chart(code='AAPL', *, kind='EQUITY', days=None):
    days = days or sessions_through(DAY, 265)
    stamps = [int(datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY).timestamp()) for d in days]
    quote = {k: [v] * len(days) for k, v in dict(open=100, high=105, low=95, close=104, volume=55000).items()}
    return dict(chart=dict(error=None, result=[dict(
        meta=dict(symbol=code, currency='USD', instrumentType=kind, exchangeTimezoneName=NY.key,
                  regularMarketTime=STAMP, shortName=code + ' Inc.'),
        timestamp=stamps, indicators=dict(quote=[quote]),
        events={'dividends': {'1': dict(date=stamps[-1], amount=0.3)}})]))


def _movers(name, symbols):
    rows = [dict(symbol=code, market='us_market', currency='USD', exchangeTimezoneName=NY.key,
                 quoteType='EQUITY', regularMarketTime=STAMP, regularMarketChangePercent=5,
                 regularMarketVolume=20000, averageDailyVolume3Month=10000) for code in symbols]
    return dict(finance=dict(error=None, result=[dict(canonicalName=name.upper(), quotes=rows)]))


def _story(symbol='AAPL'):
    return dict(providerPublishTime=STAMP, type='STORY', title=symbol + ' reports quarterly results',
                relatedTickers=[symbol], link=ARTICLE, publisher='News')


@pytest.fixture
def feed(monkeypatch, tmp_path):
    monkeypatch.setattr(personal_assets, 'SNAPSHOT_PATH', tmp_path / 'private' / 'portfolio.json')
    case = dict(calls=[], stale=False, fail=set(), movers=['AAPL', 'MSFT'], news=[_story()])

    def get(path, params):
        if path.endswith('saved'):
            part = 'movers'
            obj = _movers(params['scrIds'], case['movers'])
        elif path.endswith('search'):
            part = 'news'
            obj = {'news': case['news']}
        else:
            code = path.split('/')[-1]
            part = 'price'
            obj = _chart(code, kind='ETF' if code == 'VT' else 'EQUITY')
            if case['stale']:
                obj['chart']['result'][0]['meta']['regularMarketTime'] -= 86400
        case['calls'].append((part, path, params))
        if part in case['fail']:
            raise requests.Timeout('not for display')
        return obj

    monkeypatch.setattr(source, 'fetch', get)
    return case


def test_ny_cutoff_including_early_close_dst_and_official_holidays():
    assert expected_close(NOW.replace(hour=16, minute=29)) == date(2026, 12, 29)
    assert expected_close(NOW.replace(hour=16, minute=30)) == DAY
    assert expected_close(datetime(2026, 7, 6, 20, 30, tzinfo=timezone.utc)) == date(2026, 7, 6)
    assert expected_close(datetime(2026, 12, 24, 13, 29, tzinfo=NY)) == date(2026, 12, 23)
    assert expected_close(datetime(2026, 12, 24, 13, 30, tzinfo=NY)) == date(2026, 12, 24)
    assert expected_close(datetime(2026, 12, 27, 17, tzinfo=NY)) == date(2026, 12, 24)
    assert expected_close(datetime(2025, 1, 9, 20, tzinfo=NY)) == date(2025, 1, 8)
    assert expected_close(datetime(2028, 1, 1, 20, tzinfo=NY)) == date(2027, 12, 31)
    assert expected_close(datetime(2030, 1, 10, 20, tzinfo=NY)) is None


def test_read_never_fetches_or_writes_and_normalizes_instruments(feed):
    report = monitor.read_us_monitor(['aapl', 'BRK.B', '../private'], now=NOW)
    assert set(report['stocks']) == {'aapl', 'BRK.B'}
    assert report['stocks']['BRK.B']['symbol'] == 'BRK-B'
    assert not report['stocks']['aapl']['bars'] and report['stocks']['aapl']['issue']
    assert not feed['calls']
    assert not personal_assets.SNAPSHOT_PATH.parent.exists()


def test_one_download_per_symbol_even_if_held_watched_and_ranked(feed):
    monitor.refresh_us_monitor(['AAPL', 'aapl', 'VT', 'BRK.B', 'BRK-B', 'bad/input'], now=NOW)
    calls = list(feed['calls'])
    symbols = ['AAPL', 'BRK-B', 'MSFT', 'VT']
    assert sorted(p.split('/')[-1] for kind, p, _ in calls if kind == 'price') == symbols
    allowed = {'movers': {'scrIds', 'count'}, 'news': {'q', 'quotesCount', 'newsCount'},
               'price': {'range', 'interval', 'events'}}
    for kind, _, params in calls:
        assert set(params) == allowed[kind]
        if kind == 'news':
            assert params['q'] in symbols
    assert 'bad/input' not in repr(calls)
    assert 'CCC' not in repr(calls) and 'YA' not in repr(calls)
    report = monitor.read_us_monitor(now=NOW)
    assert set(report['stocks']) == set(symbols)
    assert all(len(item['bars']) == 260 for item in report['stocks'].values())
    assert set(report['movers']) == {'AAPL', 'MSFT'}
    assert report['expected_date'] == DAY.isoformat()
    vt = report['stocks']['VT']
    assert vt['kind'] == 'ETF' and len(vt['bars']) == 260
    assert vt['events'][0]['kind'] == 'dividend'
    assert vt['source'].startswith('https://finance.yahoo.com/') and vt['fetched_at']
    assert not vt['issue'] and vt['bars'][-1].trade_date == DAY
    assert vt['bars'][-1].volume == 55000
    assert not personal_assets.SNAPSHOT_PATH.exists()
    monitor.refresh_us_monitor(['AAPL', 'VT', 'BRK-B'], now=NOW + timedelta(minutes=5))
    assert feed['calls'] == calls
    cached = monitor.read_us_monitor(now=NOW + timedelta(minutes=6))
    assert cached['fetched_at'] == report['fetched_at']
    assert cached['checked_at'] != report['checked_at']


def test_new_day_outage_keeps_last_known_bars_and_never_publishes_stale_movers(feed):
    monitor.refresh_us_monitor(['AAPL'], now=NOW)
    tomorrow = NOW + timedelta(days=1)
    before = monitor.read_us_monitor(now=tomorrow)
    assert not before['stocks']['AAPL']['bars'] and not before['movers']
    feed['fail'] = {'movers', 'price', 'news'}
    monitor.refresh_us_monitor(['AAPL'], now=tomorrow)
    report = monitor.read_us_monitor(now=tomorrow)
    row = report['stocks']['AAPL']
    assert not row['bars'] and row['issue']
    assert row['as_of'] == DAY.isoformat() and row['last_bars'][-1].trade_date == DAY
    assert row['event_issue'] and {ev['kind'] for ev in row['events']} == {'news', 'dividend'}
    assert 'not for display' not in repr(report)
    assert not report['movers'] and report['movers_issue']


def test_gap_in_a_window_never_bridges_or_fills_prices(feed, monkeypatch):
    days = sessions_through(DAY, 30)
    days.pop(-12)
    monkeypatch.setattr(source, 'chart', lambda symbol, now, expected: source.parse_chart(
        _chart(symbol, days=days), symbol, now, expected))
    monitor.refresh_us_monitor(['AAPL'], now=NOW)
    row = monitor.read_us_monitor(['AAPL'], now=NOW)['stocks']['AAPL']
    assert len(row['bars']) == 11 and row['history_issue']
    assert row['bars'][-1].trade_date == DAY


@pytest.mark.parametrize('field, value', [
    ('symbol', 'MSFT'), ('currency', 'TWD'), ('exchangeTimezoneName', 'Asia/Taipei'),
    ('instrumentType', 'OPTION'), ('regularMarketTime', STAMP - 4000)
])
def test_wrong_instrument_or_unconfirmed_close_rejected(field, value):
    payload = _chart()
    payload['chart']['result'][0]['meta'][field] = value
    with pytest.raises(ValueError):
        source.parse_chart(payload, 'AAPL', NOW, DAY)


def test_uses_only_verified_same_day_regular_close_when_history_is_still_pending():
    payload = _chart()
    data = payload['chart']['result'][0]
    data['indicators']['quote'][0]['close'][-1] = None
    data['meta'].update(currentTradingPeriod={'regular': {'end': STAMP}}, regularMarketTime=STAMP + 1,
                        regularMarketVolume=55000, regularMarketPrice=103.25)
    result = source.parse_chart(payload, 'AAPL', NOW, DAY)
    assert result['bars'][-1][-2] == 103.25
    assert 'regularMarketPrice' in result['close_source']
    for change in ({'regularMarketTime': STAMP - 30}, {'regularMarketTime': STAMP + 3600},
                   {'regularMarketVolume': 55001}, {'regularMarketPrice': 195},
                   {'currentTradingPeriod': {'regular': {'end': STAMP - 86400}}}):
        original = dict(data['meta'])
        data['meta'].update(change)
        with pytest.raises(ValueError):
            source.parse_chart(payload, 'AAPL', NOW, DAY)
        data['meta'] = original


def test_rejects_cross_symbol_headlines_and_untrusted_links(feed):
    feed['news'] = [_story('MSFT'), {**_story(), 'link': 'javascript:alert(1)'},
                    {**_story(), 'link': 'https://finance.yahoo.com.evil.test/fake'},
                    {**_story(), 'providerPublishTime': STAMP + 86400},
                    {**_story(), 'title': 'Unrelated press release', 'relatedTickers': ['VT', 'AAPL']},
                    _story(), _story()]
    monitor.refresh_us_monitor(['AAPL'], now=NOW)
    events = monitor.read_us_monitor(now=NOW)['stocks']['AAPL']['events']
    assert [e['source'] for e in events if e['kind'] == 'news'] == [ARTICLE]
    assert all(e['published'] == DAY.isoformat() for e in events)


def test_bad_cache_or_expired_calendar_never_claims_a_complete_review(feed):
    path = personal_assets.SNAPSHOT_PATH.with_name('us-monitor.json')
    path.parent.mkdir(parents=True)
    path.write_text('{oops', encoding='utf-8')
    assert monitor.read_us_monitor(['AAPL'], now=NOW)['stocks']['AAPL']['issue']
    path.write_text(json.dumps({'stocks': []}), encoding='utf-8')
    assert monitor.read_us_monitor(['AAPL'], now=NOW)['stocks']['AAPL']['issue']
    monitor.refresh_us_monitor(['AAPL'], now=datetime(2030, 3, 8, 20, tzinfo=NY))
    assert feed['calls'] == []


def test_partial_rankings_drop_stale_foreign_and_unconfirmed_quotes(monkeypatch):
    def get(path, params):
        name = params['scrIds']
        if name == 'most_actives':
            raise requests.Timeout('internal')
        data = _movers(name, ['AAPL', 'VT', 'S', 'MSFT', 'SPY', 'GOOG'])
        quotes = data['finance']['result'][0]['quotes']
        quotes[1]['regularMarketTime'] -= 86400
        quotes[2]['market'] = 'tw_market'
        quotes[3]['regularMarketChangePercent'] = -3.1
        quotes[4]['regularMarketTime'] -= 60
        quotes[5]['regularMarketVolume'] *= 4
        return data

    monkeypatch.setattr(source, 'fetch', get)
    movers, issue = source.movers(NOW, DAY)
    assert movers == ['GOOG', 'AAPL']
    assert '成交活躍' in issue and 'internal' not in issue


def test_news_refresh_uses_no_more_charts_and_preserves_recent_events(feed):
    monitor.refresh_us_monitor(['VT'], now=NOW)
    feed['calls'].clear()
    feed['news'] = [_story('MSFT')]
    later = NOW + timedelta(hours=4)
    monitor.refresh_us_monitor(['VT'], now=later)
    assert [part for part, _, _ in feed['calls']] == ['news'] * 3
    stocks = monitor.read_us_monitor(now=later)['stocks']
    assert stocks['AAPL']['event_as_of'] == later.isoformat()
    assert stocks['AAPL']['fetched_at'] == NOW.isoformat()
    assert {e['kind'] for e in stocks['AAPL']['events']} == {'news', 'dividend'}
    assert {e['kind'] for e in stocks['MSFT']['events']} == {'news', 'dividend'}
    after_week = monitor.read_us_monitor(now=NOW + timedelta(days=7))['stocks']['AAPL']
    assert not after_week['events'] and after_week['event_issue']


def test_news_recovers_after_short_retry_without_polluting_price_state(feed):
    feed['fail'] = {'news'}
    monitor.refresh_us_monitor(['AAPL'], now=NOW)
    row = monitor.read_us_monitor(now=NOW)['stocks']['AAPL']
    assert row['event_issue'] and row['event_as_of'] is None and not row['issue']
    feed['calls'].clear()
    feed['fail'].clear()
    monitor.refresh_us_monitor(['AAPL'], now=NOW + timedelta(minutes=14))
    assert not feed['calls']
    later = NOW + timedelta(minutes=15)
    monitor.refresh_us_monitor(['AAPL'], now=later)
    row = monitor.read_us_monitor(now=later)['stocks']['AAPL']
    assert not row['event_issue'] and row['event_as_of'] == later.isoformat()
    assert [kind for kind, _, _ in feed['calls']] == ['news', 'news']


def test_tagged_multi_company_story_must_name_ticker_or_specific_issuer(feed):
    relevant = dict(_story(), title='Apple reports iPhone demand',
                    relatedTickers=['AAPL', 'MSFT'], link='https://finance.yahoo.com/technology/apple.html')
    feed['news'] = [relevant, dict(relevant, title='Pineapple demand', link=ARTICLE)]
    events = source.news('AAPL', NOW, name='Apple Inc.')
    assert [event['source'] for event in events] == [relevant['link']]
    assert source.news('MSFT', NOW, name='Microsoft Corporation') == []


def test_public_view_never_returns_unranked_codes_and_keeps_tracking_them_privately(feed):
    monitor.refresh_us_monitor(['VT'], now=NOW)
    result = monitor.read_us_monitor(now=NOW, movers_only=True)
    assert set(result['stocks']) == {'AAPL', 'MSFT'}
    assert monitor.read_us_monitor('VT', now=NOW)['stocks']['VT']['bars']
    assert not monitor.read_us_monitor(now=NOW + timedelta(days=1), movers_only=True)['stocks']


def test_live_candle_does_not_replace_previous_confirmed_close():
    today = NOW + timedelta(days=1, hours=-8)
    days = sessions_through(DAY, 26) + [today.date()]
    payload = _chart(days=days)
    data = payload['chart']['result'][0]
    data['meta']['regularMarketTime'] = int(today.timestamp())
    data['indicators']['quote'][0]['close'][-1] = 102
    result = source.parse_chart(payload, 'AAPL', today, DAY)
    assert result['bars'][-1] == [DAY.isoformat(), 100, 105, 95, 104, 55000]
    assert len(result['bars']) == 26


def test_broken_news_format_does_not_report_a_successful_check(feed):
    feed['news'] = [{'unknown': 'provider response changed'}]
    monitor.refresh_us_monitor(['AAPL'], now=NOW)
    row = monitor.read_us_monitor(now=NOW)['stocks']['AAPL']
    assert row['bars'] and row['event_issue'] and not row['event_as_of']


def test_rate_limit_does_not_keep_requesting_other_tickers(monkeypatch):
    calls = []

    def reject(session, url, **kwargs):
        assert session.trust_env is False and kwargs['allow_redirects'] is False
        calls.append(url)
        response = requests.Response()
        response.status_code = 429
        return response

    monkeypatch.setattr(requests.Session, 'get', reject)
    monkeypatch.setattr(source, '_blocked_until', 0)
    result = monitor.refresh_us_monitor(['AAPL', 'VT'], now=NOW)
    assert len(calls) == 1
    assert result['ready'] == 0 and result['issue']
