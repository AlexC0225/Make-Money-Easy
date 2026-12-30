"""Single-symbol, opt-in SEC EDGAR company facts for the local research desk."""
from datetime import date, datetime
import os
import re
from threading import Lock
from time import monotonic, sleep
from zoneinfo import ZoneInfo

from email_validator import validate_email
import httpx


_TICKERS = 'https://www.sec.gov/files/company_tickers.json'
_FACTS = 'https://data.sec.gov/api/xbrl/companyfacts/CIK{:010d}.json'
_REVENUE = {
    'Revenues': '營收',
    'SalesRevenueNet': '銷售淨額',
    'RevenueFromContractWithCustomerExcludingAssessedTax': '客戶合約收入（不含代徵稅）',
    'RevenueFromContractWithCustomerIncludingAssessedTax': '客戶合約收入（含代徵稅）',
}
_PROFIT = {'GrossProfit': '毛利', 'OperatingIncomeLoss': '營業利益'}
_PERIOD_TAGS = {'Assets', 'StockholdersEquity', 'NetIncomeLoss', 'ProfitLoss', *_REVENUE, *_PROFIT}
_lock = Lock()
_next_request = 0.0
_blocked_until = 0.0
_directory = None
_reports = {}


class SECUnavailable(Exception):
    pass


def _agent():
    agent = os.getenv('MME_SEC_USER_AGENT', '')
    name, _, contact = agent.rpartition(' ')
    try:
        if not (name.strip() and len(agent) <= 250 and agent.isascii() and agent.isprintable()):
            raise ValueError
        validate_email(contact, check_deliverability=False)
    except ValueError:
        raise SECUnavailable('請在 MME_SEC_USER_AGENT 設定英文應用程式名稱與有效的聯絡信箱。') from None
    return agent


def _fetch(url, agent):
    # Calls share a lock and a throttle across both SEC hosts. Never follow redirects
    # with the contact header, inherit proxy credentials, or retry a blocked request.
    global _next_request, _blocked_until
    if monotonic() < _blocked_until:
        raise SECUnavailable('SEC 暫時限制存取，請稍後再試。')
    delay = _next_request - monotonic()
    if delay > 0:
        sleep(delay)
    _next_request = monotonic() + 0.25
    response = httpx.get(url, headers={'User-Agent': agent}, timeout=12,
                         follow_redirects=False, trust_env=False)
    if response.status_code in (403, 429):
        _blocked_until = monotonic() + 600
        raise SECUnavailable('SEC 暫時限制存取，請稍後再試。')
    if response.status_code == 404 and url != _TICKERS:
        return None
    response.raise_for_status()
    data = response.json()
    if not isinstance(data, dict) or not data:
        raise ValueError
    return data


def _cik(value):
    if not re.fullmatch(r'[0-9]{1,10}', str(value)) or not int(value):
        raise ValueError
    return int(value)


def _issuer(symbol, agent):
    global _directory
    if _directory is None or _directory[0] <= monotonic():
        tickers = {}
        for item in _fetch(_TICKERS, agent).values():
            ticker = item['ticker'].upper()
            tickers.setdefault(ticker, set()).add(_cik(item['cik_str']))
        _directory = (monotonic() + 3600, tickers)
    ids = _directory[1].get(symbol, set())
    return next(iter(ids)) if len(ids) == 1 else None


def _latest_period(gaap, today):
    # Discover the latest filing before choosing metrics. If revenue is absent
    # from this filing, do not silently substitute a prior quarter's figure.
    latest, reports = None, {}
    for tag, concept in gaap.items():
        for rows in concept['units'].values():
            for row in rows:
                if row.get('form') not in ('10-Q', '10-K', '10-Q/A', '10-K/A'):
                    continue
                filed, end = date.fromisoformat(row['filed']), date.fromisoformat(row['end'])
                if not end <= filed <= today:
                    continue
                if latest is None or filed > latest:
                    latest, reports = filed, {}
                if filed == latest:
                    periods = reports.setdefault((row['form'], row['accn']), set())
                    # Subsequent-event footnotes can have dates between fiscal
                    # close and filing day. Only primary statements set the end.
                    if tag in _PERIOD_TAGS:
                        periods.add(end)
    if len(reports) != 1:
        return None
    (form, accession), periods = reports.popitem()
    if not periods or form.endswith('/A') or not re.fullmatch(r'[0-9]{10}-[0-9]{2}-[0-9]{6}', accession):
        return None
    filed, end = latest, max(periods)
    # Exclude prior-year comparatives when the actual period is missing.
    if (filed - end).days > 180:
        return None
    return form, accession, filed, end


def _report(payload, cik):
    if not payload:
        return []
    if _cik(payload['cik']) != cik:
        raise ValueError
    gaap = payload['facts'].get('us-gaap', {})
    period = _latest_period(gaap, datetime.now(ZoneInfo('America/New_York')).date())
    if period is None:
        return []
    form, accession, filed, end = period
    days = range(80, 101) if form == '10-Q' else range(350, 381)
    # Each accession can include comparative, cumulative and quarterly rows.
    # Do not derive a fourth quarter by subtracting year-to-date data.
    values = {}
    for tag in (*_REVENUE, *_PROFIT):
        for row in gaap.get(tag, {}).get('units', {}).get('USD', []):
            if (row.get('accn') != accession or row.get('form') != form
                    or row.get('filed') != filed.isoformat() or not row.get('start')):
                continue
            start, stop = date.fromisoformat(row['start']), date.fromisoformat(row['end'])
            if (stop - start).days + 1 in days and stop <= end and type(row['val']) is int:
                values.setdefault((tag, start, stop), set()).add(row['val'])

    def metric(tag, start, stop):
        amounts = values.get((tag, start, stop), set())
        return next(iter(amounts)) if len(amounts) == 1 else None

    revenue = next((tag for tag in _REVENUE if any(k[0] == tag and k[2] == end for k in values)), None)
    starts = {start for tag, start, stop in values if tag == revenue and stop == end}
    if len(starts) != 1:
        return []
    start = starts.pop()
    value = metric(revenue, start, end)
    if value is None:
        return []
    label = '單季' if form == '10-Q' else '全年'
    text = f'{form} 於 {filed} 申報。{start} 至 {end} {label}{_REVENUE[revenue]} {value} USD。'
    for tag, name in _PROFIT.items():
        amount = metric(tag, start, end)
        if amount is not None:
            text += f'同期間{name} {amount} USD。'

    # Require the same concept, accession, currency, and comparable duration.
    prior = [(a, b) for tag, a, b in values if tag == revenue and 360 <= (end - b).days <= 372
             and abs(((end - start) - (b - a)).days) <= 1]
    if len(prior) == 1:
        a, b = prior[0]
        before = metric(revenue, a, b)
        if before is not None:
            text += f'同份申報所列 {a} 至 {b} 的{_REVENUE[revenue]}為 {before} USD。'
    source = f'https://www.sec.gov/Archives/edgar/data/{cik}/{accession}-index.html'
    return [dict(kind='filing', published=filed.isoformat(), source=source, text=text)]


def us_ticker(symbol: str) -> str:
    """Validate a single public ticker before building either provider's request."""
    if not isinstance(symbol, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9]{0,9}([.-][A-Za-z0-9]{1,4})?', symbol):
        raise ValueError('請指定單一美股代碼。')
    return symbol.upper().replace('.', '-')


def sec_evidence(symbol: str) -> list[dict]:
    """Call only for an explicit US research request. No account data or batch input."""
    try:
        ticker = us_ticker(symbol)
    except ValueError as exc:
        raise SECUnavailable(str(exc)) from None
    agent = _agent()
    with _lock:
        try:
            cik = _issuer(ticker, agent)
            if cik is None:
                return []
            if cik not in _reports or _reports[cik][0] <= monotonic():
                docs = _report(_fetch(_FACTS.format(cik), agent), cik)
                if len(_reports) >= 128:
                    _reports.pop(next(iter(_reports)))
                _reports[cik] = (monotonic() + 900, docs)
            return [doc.copy() for doc in _reports[cik][1]]
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            raise SECUnavailable('無法核對 SEC 公司資料，請稍後再試。') from None
