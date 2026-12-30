"""Offline SEC fixtures. No contact address or request is sent to an external host."""
from copy import deepcopy

import httpx
import pytest

from backend.services.evidence import sec_evidence as sec


ACCESSION = '0000000042-24-000003'


def fact(value, **overrides):
    row = dict(val=value, accn=ACCESSION, form='10-Q', start='2024-07-01',
               end='2024-09-30', filed='2024-10-25', fp='Q3')
    return {**row, **overrides}


def usd(*rows):
    return {'units': {'USD': list(rows)}}


@pytest.fixture
def source(monkeypatch):
    directory = {'0': {'ticker': 'TEST-A', 'cik_str': 42}, '1': {'ticker': 'TEST', 'cik_str': 42}}
    gaap = {
        'Revenues': usd(fact(123), fact(95, start='2023-07-01', end='2023-09-30'),
                        fact(333, start='2024-01-01')),
        'GrossProfit': usd(fact(42), fact(137, start='2024-01-01')),
        'OperatingIncomeLoss': usd(fact(-7), fact(19, start='2023-07-01', end='2023-09-30')),
    }
    payload = {'cik': 42, 'facts': {'us-gaap': gaap}}
    state = dict(directory=directory, payload=payload, gaap=gaap, calls=[], status=200, ticks=100)

    def get(url, **kwargs):
        assert kwargs['headers'] == {'User-Agent': 'UnitTest team@example.org'}
        assert kwargs['timeout'] > 0
        assert not kwargs['follow_redirects'] and not kwargs['trust_env']
        assert url in ('https://www.sec.gov/files/company_tickers.json',
                       'https://data.sec.gov/api/xbrl/companyfacts/CIK0000000042.json')
        state['calls'].append((url, state['ticks']))
        data = state['directory'] if url == sec._TICKERS else state['payload']
        status = 200 if url == sec._TICKERS else state['status']
        return httpx.Response(status, json=data, request=httpx.Request('GET', url))

    monkeypatch.setenv('MME_SEC_USER_AGENT', 'UnitTest team@example.org')
    monkeypatch.setattr(sec.httpx, 'get', get)
    monkeypatch.setattr(sec, '_reports', {})
    monkeypatch.setattr(sec, '_directory', None)
    monkeypatch.setattr(sec, '_next_request', 0)
    monkeypatch.setattr(sec, '_blocked_until', 0)
    monkeypatch.setattr(sec, 'monotonic', lambda: state['ticks'])
    monkeypatch.setattr(sec, 'sleep', lambda delay: state.update(ticks=state['ticks']+delay))
    return state


def test_single_quarter_excludes_cumulative_and_cites_exact_filing(source):
    source['gaap']['PaymentsForRepurchaseOfCommonStock'] = usd(fact(5, start='2024-10-01', end='2024-10-15'))
    assert sec.sec_evidence('test.a') == [{
        'kind': 'filing', 'published': '2024-10-25',
        'source': f'https://www.sec.gov/Archives/edgar/data/42/{ACCESSION}-index.html',
        'text': '10-Q 於 2024-10-25 申報。2024-07-01 至 2024-09-30 單季營收 123 USD。'
                '同期間毛利 42 USD。同期間營業利益 -7 USD。'
                '同份申報所列 2023-07-01 至 2023-09-30 的營收為 95 USD。',
    }]
    assert len(source['calls']) == 2
    assert source['calls'][1][1] - source['calls'][0][1] >= 0.1


def test_annual_filing_separated_from_current_quarter_and_different_period_profits(source):
    annual = fact(555, form='10-K', accn='0000000042-25-000001', fp='FY',
                  filed='2025-02-21', start='2024-01-01', end='2024-12-31')
    source['gaap']['RevenueFromContractWithCustomerExcludingAssessedTax'] = usd(
        annual, dict(annual, start='2024-10-01', val=131))
    source['gaap']['GrossProfit'] = usd(dict(annual, start='2024-01-02', val=54))
    doc, = sec.sec_evidence('TEST')
    assert doc['published'] == '2025-02-21'
    assert doc['text'] == '10-K 於 2025-02-21 申報。2024-01-01 至 2024-12-31 全年客戶合約收入（不含代徵稅） 555 USD。'


def test_never_infer_missing_period_or_cross_filing_numbers(source):
    source['gaap']['Revenues'] = usd(fact(123), fact(567, start='2023-07-12', end='2023-09-30'),
                                      fact(787, start='2023-07-01', end='2023-09-30',
                                           accn='0000000042-23-000003', filed='2023-10-25'))
    source['gaap']['GrossProfit'] = usd(fact(0))
    source['gaap']['OperatingIncomeLoss'] = usd(fact(-1), fact(-2))
    doc, = sec.sec_evidence('TEST')
    assert doc['text'].endswith('單季營收 123 USD。同期間毛利 0 USD。')


@pytest.mark.parametrize('revenue', [
    usd(fact(123, start='2024-01-01')), usd(fact(123), fact(124)), usd(fact(True)),
    usd(fact(123, filed='2999-01-02')), usd(fact(123, accn='malformed')),
    usd(fact(123, form='10-Q/A')), usd(fact(123, form='8-K')), usd(),
    {'units': {'CAD': [fact(123)]}},
])
def test_unsupported_or_ambiguous_evidence_returns_nothing(source, revenue):
    source['gaap']['Revenues'] = revenue
    assert sec.sec_evidence('TEST') == []


def test_newer_filing_without_revenue_never_reuses_prior_filing(source):
    source['gaap']['Assets'] = usd(fact(2000, end='2024-12-31', filed='2025-02-01',
                                        form='10-K', accn='0000000042-25-000001'))
    assert sec.sec_evidence('TEST') == []


def test_refresh_expired_report_and_same_issuer_cache_isolation(source):
    result = sec.sec_evidence('TEST')
    pristine = deepcopy(result)
    result[0]['text'] = 'corrupted'
    assert sec.sec_evidence('test-a') == pristine
    assert len(source['calls']) == 2
    source.update(status=500, ticks=source['ticks'] + 901)
    with pytest.raises(sec.SECUnavailable):
        sec.sec_evidence('TEST')
    assert len(source['calls']) == 3


@pytest.mark.parametrize('agent', ['', 'app only', 'team@example.org', 'app hello@invalid',
                                   'app\r\nBAD team@example.org', '中文 team@example.org'])
def test_contact_required_before_requests(source, agent, monkeypatch):
    monkeypatch.setenv('MME_SEC_USER_AGENT', agent)
    with pytest.raises(sec.SECUnavailable, match='MME_SEC_USER_AGENT'):
        sec.sec_evidence('TEST')
    assert not source['calls']


@pytest.mark.parametrize('symbol', ['', 'AB,CD', '台股', '1234', 'http://example.org', 'TEST\n', None])
def test_invalid_symbol_cannot_trigger_lookup(source, symbol):
    with pytest.raises(sec.SECUnavailable):
        sec.sec_evidence(symbol)
    assert not source['calls']


def test_missing_or_ambiguous_ticker_never_requests_facts(source):
    source['directory']['2'] = {'ticker': 'TEST', 'cik_str': 99}
    assert sec.sec_evidence('UNKNOWN') == sec.sec_evidence('TEST') == []
    assert len(source['calls']) == 1


@pytest.mark.parametrize('status', [429, 403])
def test_rate_limit_does_not_retry_or_fall_back(source, status):
    source['status'] = status
    for _ in range(2):
        with pytest.raises(sec.SECUnavailable):
            sec.sec_evidence('TEST')
    assert len(source['calls']) == 2


def test_404_has_no_filing(source):
    source['status'] = 404
    assert sec.sec_evidence('TEST') == []


def test_untrusted_metadata_cannot_appear_in_evidence(source):
    source['payload']['cik'] = 84
    with pytest.raises(sec.SECUnavailable):
        sec.sec_evidence('TEST')
    source['payload']['cik'] = 42
    source['gaap']['Revenues']['units']['USD'][0]['accn'] = 'https://example.org/'
    assert sec.sec_evidence('TEST') == []
