from fastapi.testclient import TestClient
import pytest

from backend.core.security import hash_password
from backend.db.repositories.user_repository import UserRepository
from backend.db.session import get_session_factory
from tests.auth_helpers import TEST_PASSWORD
from backend.api.deps import get_twstock_client
from tests.market.test_stocks import FakeTwStockClient
from tests.trading.test_atomic_orders import prepare_buy
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def second_member(client):
    with get_session_factory()() as db:
        repo = UserRepository(db)
        user = repo.create_user('second', 'second@example.com', hash_password(TEST_PASSWORD))
        user.login_enabled = True
        repo.create_account(user.id, 777_000)
        db.commit()
    member = TestClient(client.app, headers={'X-MME-Request': '1'})
    response = member.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD})
    assert response.status_code == 200
    return member, response.json()['active_user_id']


def test_verified_members_cannot_read_another_members_cash(client):
    with second_member(client)[0] as member:
        assert member.get('/api/v1/portfolio').json()['available_cash'] == 777_000
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 1_000_000
        assert member.get('/api/v1/portfolio?user_id=1').status_code == 404
        assert client.get('/api/v1/portfolio?user_id=2').status_code == 404


def test_watchlist_ownership_comes_from_session_for_lists_additions_and_removals(client):
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    with second_member(client)[0] as member:
        own = client.post('/api/v1/watchlist', json={'code': '2330', 'note': 'first private note'})
        assert own.status_code == 201
        assert own.json()['user_id'] == 1
        other = member.post('/api/v1/watchlist', json={'code': '2317', 'note': 'second private note'})
        assert other.status_code == 201
        assert other.json()['user_id'] == 2
        assert [row['code'] for row in client.get('/api/v1/watchlist').json()] == ['2330']
        assert [row['code'] for row in member.get('/api/v1/watchlist').json()] == ['2317']
        assert client.get('/api/v1/watchlist?user_id=2').status_code == 404
        assert member.post('/api/v1/watchlist', json={'user_id': 1, 'code': '2317'}).status_code == 404
        assert member.delete('/api/v1/watchlist/2330?user_id=1').status_code == 404
        assert member.delete('/api/v1/watchlist/2317').status_code == 204
        assert member.get('/api/v1/watchlist').json() == []
        assert client.get('/api/v1/watchlist').json()[0]['note'] == 'first private note'


def test_bootstrap_and_positions_preserve_owner_even_when_client_submits_another_id(client):
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    initial = {'username': 'researcher', 'email': 'researcher@example.com', 'initial_cash': 1_000_000,
               'available_cash': 900_000, 'positions': [{'code': '2330', 'quantity': 1000, 'avg_cost': 100}]}
    assert client.post('/api/v1/portfolio/bootstrap', json=initial).status_code == 200
    with second_member(client)[0] as member:
        forbidden = member.post('/api/v1/portfolio/bootstrap', json={**initial, 'user_id': 1, 'available_cash': 1})
        assert forbidden.status_code == 404
        own = member.post('/api/v1/portfolio/bootstrap', json={
            'username': 'second', 'email': 'second@example.com', 'initial_cash': 777_000,
            'available_cash': 757_000, 'positions': [{'code': '2317', 'quantity': 2000, 'avg_cost': 10}],
        })
        assert own.status_code == 200
        assert own.json()['user_id'] == 2
        assert member.get('/api/v1/portfolio/positions?user_id=1').status_code == 404
        assert client.get('/api/v1/portfolio/positions?user_id=2&include_closed=true').status_code == 404
        assert member.get('/api/v1/portfolio/positions').json()[0]['stock_code'] == '2317'
        assert client.get('/api/v1/portfolio/positions').json()[0]['stock_code'] == '2330'
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 900_000
        assert member.get('/api/v1/portfolio').json()['available_cash'] == 757_000


def test_execution_orders_and_trades_are_bound_to_the_verified_member(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    with second_member(client)[0] as member:
        assert member.post('/api/v1/strategies/run', json=request).status_code == 404
        own_request = {key: value for key, value in request.items() if key != 'user_id'}
        assert client.post('/api/v1/strategies/run', json=own_request).json()['execution']['status'] == 'APPLIED'
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858
        assert member.get('/api/v1/portfolio').json()['available_cash'] == 777_000
        for path in ('orders', 'trades'):
            assert member.get(f'/api/v1/portfolio/{path}?user_id=1').status_code == 404
            assert client.get(f'/api/v1/portfolio/{path}?user_id=2').status_code == 404
            assert member.get(f'/api/v1/portfolio/{path}').json() == []
            assert len(client.get(f'/api/v1/portfolio/{path}').json()) == 1
        assert member.post('/api/v1/strategies/run', json=own_request).json()['execution']['status'] == 'APPLIED'
        assert member.get('/api/v1/portfolio').json()['available_cash'] == 676_858
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858


def test_sync_preview_and_manual_sync_cannot_reveal_another_members_targets(client):
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    with second_member(client)[0] as member:
        assert member.post('/api/v1/watchlist', json={'code': '2317'}).status_code == 201
        assert client.get('/api/v1/jobs/sync/targets?user_id=2').status_code == 404
        assert client.get('/api/v1/jobs/sync/targets').json()['watchlist_codes'] == ['2330']
        assert member.get('/api/v1/jobs/sync/targets').json()['watchlist_codes'] == ['2317']
        assert member.get('/api/v1/jobs/sync/targets?user_id=1').status_code == 404
        assert client.post('/api/v1/jobs/sync/history', json={
            'user_id': 2, 'codes': ['2330'], 'year': 2025, 'month': 10,
        }).status_code == 404
        assert client.post('/api/v1/jobs/sync/history-range', json={
            'user_id': 2, 'codes': ['2330'], 'start_date': '2025-10-01', 'end_date': '2025-10-31',
        }).status_code == 404


def test_configuration_versions_and_changes_are_private_even_to_the_admin(client):
    from tests.trading.test_automation_editing import update_payload
    with second_member(client)[0] as member:
        assert client.get('/api/v1/strategies/automation/2').status_code == 404
        first = client.get('/api/v1/strategies/automation/1').json()
        second = member.get('/api/v1/strategies/automation/2').json()
        change = update_payload(second, buy_quantity=2000)
        assert client.put('/api/v1/strategies/automation/2', json=change).status_code == 404
        assert member.put('/api/v1/strategies/automation/1', json=change).status_code == 404
        assert member.put('/api/v1/strategies/automation/2', json=change).status_code == 200
        assert member.get('/api/v1/strategies/automation/2').json()['buy_quantity'] == 2000
        assert client.get('/api/v1/strategies/automation/1').json() == first
        assert member.get('/api/v1/users/1').status_code == 404
        assert client.get('/api/v1/users/2').status_code == 404


def test_manual_automation_runs_only_the_requesting_members_plan(client, market_clock, quote_source):
    prepare_buy(client, market_clock, quote_source)
    assert client.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
    assert client.get('/api/v1/strategies/automation/1').status_code == 200
    with second_member(client)[0] as member:
        assert member.post('/api/v1/watchlist', json={'code': '2330'}).status_code == 201
        assert member.get('/api/v1/strategies/automation/2').status_code == 200
        first = client.post('/api/v1/jobs/run/automation')
        assert first.status_code == 200
        assert first.json()['processed_users'] == 1
        assert {row['user_id'] for row in first.json()['execution_details']} == {1}
        assert client.get('/api/v1/portfolio').json()['available_cash'] == 99_858
        assert member.get('/api/v1/portfolio').json()['available_cash'] == 777_000
        second = member.post('/api/v1/jobs/run/automation')
        assert second.status_code == 200
        assert second.json()['processed_users'] == 1
        assert {row['user_id'] for row in second.json()['execution_details']} == {2}
        assert member.get('/api/v1/portfolio').json()['available_cash'] == 676_858


def test_login_enable_migration_keeps_existing_owner_and_never_enables_other_legacy_rows(client):
    from backend.db.session import get_engine, create_db_and_tables
    with second_member(client)[0] as member:
        before = client.get('/api/v1/portfolio').json()
        with get_engine().begin() as db:
            db.exec_driver_sql('ALTER TABLE users DROP COLUMN login_enabled')
            db.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0013_member_login_enabled'")
        create_db_and_tables()
        create_db_and_tables()
        assert client.get('/api/v1/portfolio').json() == before
        assert member.get('/api/v1/portfolio').status_code == 401
        assert member.post('/api/v1/users/login', json={'login': 'second', 'password': TEST_PASSWORD}).status_code == 401
        assert client.get('/api/v1/portfolio?user_id=2').status_code == 404
