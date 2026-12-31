import pytest

from backend.api.deps import get_twstock_client
from backend.core.enums import OrderSide
from backend.services.market.instrument_currency import FOREIGN_ETF_REASON, is_foreign_etf
from backend.services.market.market_data_service import MarketDataService
from backend.services.trading.order_service import OrderService, TradingServiceError
from tests.market.test_market_coverage import DAYS, db, read, seed


def test_foreign_listings_are_distinct_from_their_twd_counterparts():
    assert all(map(is_foreign_etf, ['00625K', '00636K', '00643K', '00657K', '00668K', '00687C', ' 00687c ']))
    assert not any(map(is_foreign_etf, ['0050', '00625', '00631L', '00634R', '00682U', '00687B', '2330']))


def test_foreign_etf_metadata_remains_searchable_without_twd_valuation(db, client):
    seed(db, '00636K', DAYS[-21:])
    seed(db, '00687C', [], market='OTC')
    seed(db, '00687B', DAYS[-21:], market='OTC')
    db.commit()
    _, stocks = read(client)
    for code in ('00636K', '00687C'):
        row = stocks[code]
        assert row['reason'] == FOREIGN_ETF_REASON
        assert row['close'] is row['turnover'] is None
        assert not row['eligible'] and not row['signals']
    assert stocks['00636K']['history_days'] == 21
    assert stocks['00687B']['eligible']
    result = client.get('/api/v1/stocks/search?q=00636K').json()[0]
    assert result['code'] == '00636K' and result['latest_price'] is None


def test_no_foreign_price_fetch_or_twd_simulation(db, client):
    # No quote methods available. All guards must run before contacting the provider.
    provider = object()
    client.app.dependency_overrides[get_twstock_client] = lambda: provider
    service = MarketDataService(db, provider)
    assert service.sync_history('00687C', 2025, 3).status == 'skipped'
    with pytest.raises(TradingServiceError, match='外幣'):
        OrderService(db, provider).place_market_order(1, '00687C', 1000, OrderSide.buy)
    for route in ('stocks/00687C/history-range?start_date=2025-01-01&end_date=2025-04-01',
                  'stocks/00687C/history?year=2025&month=4', 'stocks/00687C/quote', 'stocks/00687C/readiness',
                  'technicals/00687C?strategy_name=sma200_trend'):
        res = client.get('/api/v1/' + route)
        assert res.status_code == 400 and '外幣' in res.json()['detail']
    spec = dict(strategy_name='sma200_trend', start_date='2025-01-01', end_date='2025-04-01')
    for route, body in [('prepare-history', dict(code='00687C')),
                        ('preflight', dict(code='2330,00625K', initial_cash=10000))]:
        res = client.post('/api/v1/backtests/' + route, json={**spec, **body})
        assert res.status_code == 400 and '外幣' in res.json()['detail']
    res = client.post('/api/v1/stocks/00687C/sync?year=2025&month=4')
    assert res.status_code == 400 and '外幣' in res.json()['detail']
    res = client.post('/api/v1/portfolio/bootstrap', json=dict(
        username='researcher', email='researcher@example.com', available_cash=200, initial_cash=1000,
        positions=[dict(code='00687C', quantity=100, avg_cost=8)]))
    assert res.status_code == 400 and '外幣' in res.json()['detail']
