import pytest
from sqlalchemy import select, update

from backend.api.deps import get_twstock_client
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.services.market.twstock_client import TwStockClientError
from tests.trading.test_atomic_orders import prepare_buy
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.market.test_stocks import FakeTwStockClient


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def prepare_mixed_execution(client, market_clock, quote_source, monkeypatch):
    prepare_buy(client, market_clock, quote_source)
    seed_rsi_entry_history(('2317', '2454', '0050'))
    with get_session_factory()() as db:
        weak_id = select(Stock.id).where(Stock.code == '2454').scalar_subquery()
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == weak_id).values(open_price=90, high_price=91, low_price=89, close_price=90))
        latest = db.scalars(select(DailyPrice).where(DailyPrice.stock_id == weak_id).order_by(DailyPrice.trade_date.desc())).first()
        latest.open_price = latest.close_price = 89
        latest.high_price, latest.low_price = 90, 88
        db.commit()
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    for code in reversed(['2330', '2317', '2454', '0050', '6505']):
        assert client.post('/api/v1/watchlist', json={'code': code}).status_code == 201
    # Non-candidates remain relevant only when already held: ETF exit, HOLD,
    # and a holding with missing data exercise all three monitoring outcomes.
    assert client.post('/api/v1/portfolio/bootstrap', json={
        'username': 'readiness', 'email': 'readiness@example.com',
        'initial_cash': 200_000, 'available_cash': 200_000,
        'positions': [{'code': code, 'quantity': 1, 'avg_cost': 90, 'market_price': 90}
                      for code in ['0050', '2454', '6505']],
    }).status_code == 200
    assert client.get('/api/v1/strategies/automation/1').status_code == 200

    def quote(code):
        if code == '0050':
            raise TwStockClientError('Quote source unavailable for 0050.')
        return quote_source['payload']

    monkeypatch.setattr('backend.services.market.twstock_client.twstock.realtime.get', quote)


def test_automation_counts_actual_results_instead_of_normal_function_returns(client, market_clock, quote_source, monkeypatch):
    prepare_mixed_execution(client, market_clock, quote_source, monkeypatch)
    response = client.post('/api/v1/jobs/run/automation')
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['counts'] == {'evaluated': 4, 'eligible': 3, 'applied': 1, 'skipped': 1, 'failed': 3}
    assert result['status'] == 'partial'
    assert result['applied_users'] == 1
    assert result['failed_users'] == [1]
    assert {row['code']: row['execution']['status'] for row in result['execution_details']} == {
        '2330': 'REJECTED', '2317': 'APPLIED', '2454': 'SKIPPED', '0050': 'REJECTED', '6505': 'BLOCKED',
    }
    assert next(row for row in result['execution_details'] if row['code'] == '0050')['execution']['message'] == '無法取得可用報價，未執行成交。'
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1
    assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858

    # Repeated daily execution retrieves the original fill rather than trading again.
    for code in ['2330', '2454', '0050', '6505']:
        assert client.delete(f'/api/v1/watchlist/{code}').status_code == 204
    assert client.put('/api/v1/watchlist/exclusions/2330').status_code == 204
    repeated = client.post('/api/v1/jobs/run/automation').json()
    assert repeated['applied_users'] == 0
    assert repeated['counts']['applied'] == 0
    assert repeated['counts']['skipped'] == 2
    original_detail = next(row for row in result['execution_details'] if row['code'] == '2317')
    replay = next(row for row in repeated['execution_details'] if row['code'] == '2317')['execution_identity']
    assert replay['disposition'] == 'replayed'
    assert replay['original_signal_id'] == original_detail['execution_identity']['original_signal_id']
    assert next(row for row in client.get(f"/api/v1/jobs/automation/{repeated['run_id']}").json()['execution_details'] if row['code'] == '2317')['execution_identity'] == replay
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1


def test_execution_results_are_discoverable_and_private_including_failed_attempts(client, market_clock, quote_source, monkeypatch):
    from tests.portfolio.test_member_portfolio import second_member

    prepare_mixed_execution(client, market_clock, quote_source, monkeypatch)
    result = client.post('/api/v1/jobs/run/automation').json()
    run_id = result['run_id']
    detail = client.get(f'/api/v1/jobs/automation/{run_id}')
    assert detail.status_code == 200, detail.text
    assert detail.json()['counts'] == result['counts']
    assert detail.json()['execution_details'] == result['execution_details']
    assert detail.json()['finished_at'] is not None
    assert client.get('/api/v1/jobs/automation').json()[0]['run_id'] == run_id
    with second_member(client)[0] as member:
        assert member.get(f'/api/v1/jobs/automation/{run_id}').status_code == 404
        assert member.get('/api/v1/jobs/automation').json() == []
        assert client.get('/api/v1/jobs/automation?user_id=2').status_code == 404

    # A strategy removed by an upgrade is a failed evaluation, not a HOLD.
    from backend.db.session import get_engine
    with get_engine().begin() as db:
        db.exec_driver_sql("UPDATE automation_configs SET strategy_name='retired_strategy' WHERE user_id=1")
    failure = client.post('/api/v1/jobs/run/automation').json()
    assert failure['status'] == 'failed'
    assert failure['counts']['evaluated'] == 0
    assert failure['counts']['applied'] == 0
    assert failure['counts']['failed'] == 4
    assert all(row['execution']['status'] == 'FAILED' for row in failure['execution_details'])
    assert client.get(f"/api/v1/jobs/automation/{failure['run_id']}").json()['counts'] == failure['counts']
    assert client.get(f'/api/v1/jobs/automation/{run_id}').json() == detail.json()
