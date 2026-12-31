"""Watchlist reads use only synthetic database and private-cache observations."""
from datetime import timedelta
import json

import pytest

from backend.api.deps import get_twstock_client
from backend.db.models.watchlist import WatchlistItem
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.market.us_sessions import expected_close, sessions_through
from backend.services.portfolio import personal_assets
from tests.accounts.test_local_mode import connect, workspace
from tests.market.test_stocks import FakeTwStockClient
from tests.portfolio.test_holding_technicals import NOW, _history
from tests.portfolio.test_member_portfolio import second_member


URL = '/api/v1/watchlist/quotes'


def test_quotes_are_scoped_to_the_requesting_member(client):
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    with second_member(client)[0] as other:
        assert client.post('/api/v1/watchlist', json={'code': '2330', 'note': 'private'}).status_code == 201
        assert other.get(URL).json() == []
        assert other.get(URL + '?user_id=1').status_code == 404
        quote, = client.get(URL).json()
        assert quote['market'] == 'TW' and quote['code'] == '2330'
        assert quote['issue'] and quote['close'] is None and 'note' not in quote


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_local_quotes_only_compare_consecutive_completed_sessions(workspace, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr('requests.get', lambda *a, **kw: pytest.fail('watchlist contacted a provider'))
    with connect() as client:
        uid = client.get('/api/v1/users/me').json()['user']['id']
        with get_session_factory()() as db:
            for symbol in ('2330', '0050', '2317'):
                bars = _history(db, symbol, close=95)
                db.add(WatchlistItem(stock_id=bars[-1].stock_id, user_id=uid))
                if symbol == '0050':
                    db.delete(bars[-2])
                if symbol == '2317':
                    bars[-1].source_fetched_at = NOW - timedelta(hours=2)
                    prior_day = bars[-2].trade_date
            db.commit()
        assert client.post('/api/v1/watchlist', json={'market': 'US', 'code': 'AAPL'}).status_code == 201
        us_day = expected_close(NOW)
        days = sessions_through(us_day, 21)
        prices = [[day.isoformat(), 100, 101, 99, 100, 5000] for day in days]
        prices[-1][4] = 101
        cache = personal_assets.SNAPSHOT_PATH.with_name('us-monitor.json')
        cache.parent.mkdir(parents=True, exist_ok=True)
        stock = dict(name='Example', kind='EQUITY', bars=prices, fetched_at=NOW.isoformat(), as_of=us_day.isoformat())
        cache.write_text(json.dumps(dict(version=1, checked_at=NOW.isoformat(), movers=[], stocks={'AAPL': stock})))
        rows = {row['code']: row for row in client.get(URL).json()}
        tw = rows['2330']
        assert tw['market'] == 'TW' and tw['as_of'] == NOW.date().isoformat() and tw['issue'] is None
        assert tw['change_pct'] == pytest.approx(-0.05) and tw['closes'] == [100] * 19 + [95]
        gap = rows['0050']
        assert gap['closes'] == [95] and gap['change_pct'] is None and gap['issue']
        stale = rows['2317']
        assert stale['issue'] and stale['close'] == 100 and stale['change_pct'] is None
        assert stale['as_of'] == prior_day.isoformat()
        us = rows['AAPL']
        assert us['as_of'] == us_day.isoformat() and us['market'] == 'US' and us['issue'] is None
        assert us['change_pct'] == pytest.approx(0.01) and len(us['closes']) == 20
        assert 'Yahoo Finance' in us['source']
        monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW + timedelta(days=1))
        prior = client.get(URL).json()[-1]
        assert prior['issue'] and prior['as_of'] == us_day.isoformat()
        assert prior['close'] == 101 and prior['change_pct'] is None
        cache.write_text('{')
        missing = client.get(URL).json()[-1]
        assert missing['issue'] and missing['close'] is None and missing['closes'] == []
