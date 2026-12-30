from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pytest

from sqlalchemy import select

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_quote_freshness import quote_source
from tests.trading.test_atomic_orders import prepare_buy

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_default_research_limits_qualified_entries_and_does_not_union_watchlist(client, market_clock, quote_source):
    codes = ['1101', '1102', '1216', '1301', '1303', '1326', '1402', '2002', '2105', '2207',
             '2303', '2308', '2317', '2327', '2330', '2345', '2357', '2379', '2382', '2395', '2408', '2454']
    _, end = seed_rsi_entry_history((*codes, '2603'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        illiquid = db.scalar(select(Stock).where(Stock.code == '2603'))
        db.query(DailyPrice).filter_by(stock_id=illiquid.id).update({'turnover': 1_000_000})
        for stock in db.scalars(select(Stock).where(Stock.code.in_(codes))):
            for bar in db.scalars(select(DailyPrice).where(DailyPrice.stock_id == stock.id)):
                bar.turnover = 100_000_000
        db.commit()
    assert client.post('/api/v1/watchlist', json={'code': '2603'}).status_code == 201
    response = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': 'connors_rsi2_long'})
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch['shortlist']['codes'] == sorted(codes)[:20]
    assert batch['shortlist']['limit'] == 20
    assert next(row for row in batch['results'] if row['stock_code'] == '2603')['qualification']['eligible'] is False
    retained = client.get(f"/api/v1/strategies/candidate-batches/{batch['id']}").json()
    assert retained['shortlist'] == batch['shortlist']
    targets = client.get('/api/v1/jobs/sync/targets').json()
    assert targets['entry_candidate_codes'] == batch['shortlist']['codes']
    assert client.put('/api/v1/watchlist/exclusions/1101').status_code == 204
    assert client.get('/api/v1/jobs/sync/targets').json()['entry_candidate_codes'] == sorted(codes)[1:20]
    assert client.get(f"/api/v1/strategies/candidate-batches/{batch['id']}").json()['shortlist'] == batch['shortlist']
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    assert client.get('/api/v1/strategies/automation/1').status_code == 200
    executed = client.post('/api/v1/jobs/run/automation')
    assert executed.status_code == 200, executed.text
    assert [row['code'] for row in executed.json()['execution_details']] == sorted(codes)[1:20]


def test_exclusion_is_private_and_does_not_remove_watchlist_or_shared_research(client):
    seed_rsi_entry_history()
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    response = client.put('/api/v1/watchlist/exclusions/2330')
    assert response.status_code == 204, response.text
    assert client.put('/api/v1/watchlist/exclusions/2330').status_code == 204
    assert client.get('/api/v1/watchlist/exclusions').json() == ['2330']
    assert client.get('/api/v1/watchlist').json()[0]['code'] == '2330'
    with second_member(client)[0] as member:
        assert member.get('/api/v1/watchlist/exclusions').json() == []
        assert member.delete('/api/v1/watchlist/exclusions/2330').status_code == 204
    assert client.get('/api/v1/watchlist/exclusions').json() == ['2330']
    assert client.delete('/api/v1/watchlist/exclusions/2330').status_code == 204
    assert client.get('/api/v1/watchlist/exclusions').json() == []


def test_screening_excludes_etf_otc_unknown_and_incomplete_history(client, market_clock):
    _, end = seed_rsi_entry_history(('2330', '2317', '0050', '6488', '999999'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        db.query(DailyPrice).update({'turnover': 200_000_000})
        db.query(Stock).filter_by(code='6488').update({'market': 'OTC'})
        stock = db.scalar(select(Stock).where(Stock.code == '2330'))
        bars = list(db.scalars(select(DailyPrice).where(DailyPrice.stock_id == stock.id).order_by(DailyPrice.trade_date)))
        db.delete(bars[-3])
        other_id = db.scalar(select(Stock.id).where(Stock.code == '2317'))
        db.add(DailyPrice(stock_id=other_id, trade_date=end - timedelta(days=4),
                          open_price=100, high_price=101, low_price=99, close_price=100,
                          volume=2_000_000, turnover=200_000_000, source_fetched_at=market_clock['now']))
        db.commit()
    batch = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': 'connors_rsi2_long'}).json()
    assert batch['shortlist']['codes'] == []
    assert all(not row['qualification']['eligible'] for row in batch['results'])
    assert client.get('/api/v1/jobs/sync/targets').json()['entry_candidate_codes'] == []


def test_direct_new_entry_cannot_bypass_qualification(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    with get_session_factory()() as db:
        db.query(DailyPrice).update({'turnover': 1_000_000})
        db.commit()
    result = client.post('/api/v1/strategies/run', json=request)
    assert result.status_code == 200, result.text
    assert result.json()['signal'] == 'BUY'
    assert result.json()['execution']['status'] == 'BLOCKED'
    assert client.get('/api/v1/portfolio/trades').json() == []
