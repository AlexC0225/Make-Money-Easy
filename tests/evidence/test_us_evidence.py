"""Offline tests at the boundary used by the holding drawer and the CLI."""
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from backend.services.evidence import sec_evidence as sec, us_evidence as us
from backend.services.evidence.holding_evidence import public_material, revision


NOW = datetime(2026, 5, 6, 11, tzinfo=us._NY)


def stamp(day):
    return int(NOW.replace(day=day).timestamp())


def amount(day, raw, currency='USD', duration='3M'):
    return dict(asOfDate=day, periodType=duration, currencyCode=currency,
                reportedValue=dict(raw=raw, fmt='untrusted'))


def metric(field, *rows):
    return {'meta': {'symbol': ['TEST'], 'type': [field]}, field: list(rows)}


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.delenv('MME_SEC_USER_AGENT', raising=False)
    monkeypatch.setattr(us, 'datetime', type('Today', (datetime,), {'now': lambda tz: NOW}))
    monkeypatch.setattr(us, '_cache', {})
    monkeypatch.setattr(us, '_blocked_until', 0.0)
    data = SimpleNamespace(
        ticks=100, calls=[], status=200, quarter_status=200,
        chart=dict(meta=dict(symbol='TEST', currency='USD', instrumentType='EQUITY',
                             exchangeTimezoneName='America/New_York'),
                   timestamp=[stamp(4), stamp(5), stamp(6)],
                   indicators={'quote': [{'close': [20, 31.25, 999]}]},
                   events={'dividends': {'a': dict(date=stamp(4), amount=0.3),
                                         'b': dict(date=stamp(6), amount=88)}}),
        series=[metric('quarterlyOperatingRevenue', amount('2026-03-31', 1000.0),
                       amount('2025-03-31', 980), amount('2026-06-30', 123456)),
                metric('quarterlyOperatingIncome', amount('2026-03-31', -5)),
                metric('quarterlyNetIncome', amount('2026-03-31', 111, duration='12M')),
                metric('quarterlyGrossProfit', amount('2025-12-31', 222))],
    )
    monkeypatch.setattr(us, 'monotonic', lambda: data.ticks)

    def get(url, **kwargs):
        assert url.startswith('https://query1.finance.yahoo.com/')
        assert kwargs['trust_env'] is False and kwargs['follow_redirects'] is False
        assert set(kwargs['headers']) == {'User-Agent'} and '@' not in kwargs['headers']['User-Agent']
        data.calls.append(url)
        if '/chart/' in url:
            return httpx.Response(data.status, json={'chart': dict(error=None, result=[data.chart])})
        assert kwargs['params']['symbol'] == 'TEST'
        return httpx.Response(data.quarter_status, json={'timeseries': dict(error=None, result=data.series)})

    monkeypatch.setattr(us.httpx, 'get', get)
    return data


def test_clean_install_quarter_and_comparison_no_sec_or_model(provider):
    docs, issues = public_material('USD', 'test')
    assert not issues
    doc, = docs
    assert doc['kind'] == 'quarterly' and doc['published'] == '2026-03-31'
    assert doc['source'] == 'https://finance.yahoo.com/quote/TEST/financials/'
    assert doc['text'] == ('TEST 單季營業收入 1,000 USD。同期營業利益 -5 USD。'
                           '去年同期營業收入 980 USD。Yahoo Finance 財季標示日為 2026-03-31。')
    current = revision('USD', 'TEST', docs)
    doc['text'] = 'mutated'
    assert revision('USD', 'TEST', public_material('USD', 'TEST')[0]) == current
    assert len(provider.calls) == 2
    provider.ticks += 901
    provider.series[0]['quarterlyOperatingRevenue'][0]['reportedValue']['raw'] = 888
    assert revision('USD', 'TEST', public_material('USD', 'TEST')[0]) != current
    assert len(provider.calls) == 4


@pytest.mark.parametrize('reason', ['invalid_contact', 'unavailable', 'no_filing'])
def test_optional_sec_never_blocks_public_research(provider, monkeypatch, reason):
    monkeypatch.setenv('MME_SEC_USER_AGENT', 'bad-contact' if reason == 'invalid_contact' else 'App team@example.org')

    def unavailable(symbol):
        if reason == 'unavailable':
            raise sec.SECUnavailable('internal information')
        return []

    if reason != 'invalid_contact':
        monkeypatch.setattr(sec, 'sec_evidence', unavailable)
    docs, issues = public_material('USD', 'TEST')
    assert not issues and docs[0]['kind'] == 'quarterly'
    assert len(provider.calls) == 2


def test_etf_skips_company_financials_and_intraday_price(provider):
    provider.chart['meta']['instrumentType'] = 'ETF'
    docs, issues = public_material('USD', 'TEST')
    doc, = docs
    assert doc['kind'] == 'etf' and doc['published'] == '2026-05-05'
    assert doc['source'].endswith('/TEST/history/')
    assert '收盤 31.25 USD' in doc['text'] and '2026-05-04，每股配息 0.3 USD' in doc['text']
    assert '999' not in doc['text'] and '88' not in doc['text'] and 'ETF' in issues[0]
    assert len(provider.calls) == 1


@pytest.mark.parametrize('problem', ['currency', 'bool', 'conflict', 'wrong-symbol', 'new-period',
                                     'no-fundamentals', 'broken-response', 'outage'])
def test_missing_or_ambiguous_financials_only_show_market_data(provider, problem):
    revenue = provider.series[0]['quarterlyOperatingRevenue']
    if problem == 'currency':
        revenue[0]['currencyCode'] = 'JPY'
    elif problem == 'bool':
        revenue[0]['reportedValue']['raw'] = True
    elif problem == 'conflict':
        revenue.append(amount('2026-03-31', 9999))
    elif problem == 'wrong-symbol':
        provider.series[0]['meta']['symbol'] = ['OTHER']
    elif problem == 'new-period':
        provider.series[1]['quarterlyOperatingIncome'].append(amount('2026-04-30', 333))
    elif problem == 'no-fundamentals':
        provider.series = []
    elif problem == 'broken-response':
        provider.series = [None]
    else:
        provider.quarter_status = 503
    docs, issues = public_material('USD', 'TEST')
    assert docs[0]['kind'] == 'market' and '營業收入' not in docs[0]['text']
    assert '僅列出行情' in issues[0]


@pytest.mark.parametrize('patch', [dict(instrumentType='INDEX'), dict(currency='GBP'),
                                  dict(exchangeTimezoneName='Europe/London'), dict(symbol='OTHER')])
def test_wrong_market_cannot_be_presented_as_the_requested_stock(provider, patch):
    provider.chart['meta'].update(patch)
    docs, issues = public_material('USD', 'TEST')
    assert not docs and issues and len(provider.calls) == 1


@pytest.mark.parametrize('close', [0, -1, False, 'bad'])
def test_bad_quote_cannot_become_an_etf_price(provider, close):
    provider.chart['meta']['instrumentType'] = 'ETF'
    provider.chart['indicators']['quote'][0]['close'][1] = close
    assert public_material('USD', 'TEST')[0] == []


def test_market_endpoint_outage_does_not_lose_independent_financials(provider):
    provider.status = 503
    assert public_material('USD', 'TEST')[0][0]['kind'] == 'quarterly'


@pytest.mark.parametrize('events', [None, {'dividends': {'a': {'date': 'invalid'}}},
                                   {'dividends': {'a': dict(date=stamp(4), amount=2, currency='JPY')}}])
def test_invalid_optional_event_does_not_hide_a_confirmed_close(provider, events):
    provider.chart['events'] = events
    provider.chart['meta']['instrumentType'] = 'ETF'
    doc, = public_material('USD', 'TEST')[0]
    assert '收盤 31.25 USD' in doc['text'] and '配息' not in doc['text']


def test_existing_position_research_reports_an_older_quarter(provider):
    provider.series = [metric('quarterlyOperatingRevenue', amount('2025-09-30', 987))]
    docs, issues = public_material('USD', 'TEST')
    assert docs[0]['published'] == '2025-09-30' and '最新一季' in issues[0]


def test_rate_limit_stops_new_requests_and_recovers_without_settings(provider):
    provider.status = 429
    for _ in range(2):
        docs, issues = public_material('USD', 'TEST')
        assert not docs and issues and 'MME_' not in str(issues)
    assert len(provider.calls) == 1
    provider.ticks += 601
    provider.status = 200
    assert public_material('USD', 'TEST')[0][0]['kind'] == 'quarterly'


def test_network_failure_does_not_leak_internals_or_require_configuration(provider, monkeypatch):
    def broken(*a, **kw):
        raise httpx.ConnectTimeout('private error')

    monkeypatch.setattr(us.httpx, 'get', broken)
    docs, issues = public_material('USD', 'TEST')
    assert not docs and issues and 'private error' not in str(issues) and 'MME_' not in str(issues)


@pytest.mark.parametrize('symbol', ['AAPL,TEST', '../TEST', 'TEST\n', 'https://example.org', None])
def test_invalid_input_does_not_reach_either_provider(provider, symbol):
    assert not public_material('USD', symbol)[0]
    assert not provider.calls
