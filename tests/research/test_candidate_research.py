from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


@pytest.mark.parametrize('strategy,key,value,threshold', [
    ('connors_rsi2_long', 'entry_rsi', 0, 5),
    ('tw_daily_open_momentum_long', 'price_floor', 100, 20),
    ('tw_momentum_breakout_long', 'price_floor', 100, 20),
    ('hybrid_tw_strategy', 'close_above_ma20', 100, 92.15),
])
def test_candidate_explains_actual_strategy_conditions_and_risks(client, market_clock, strategy, key, value, threshold):
    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    response = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': strategy, 'codes': ['2330']})
    assert response.status_code == 201, response.text
    batch = response.json()
    row = batch['results'][0]
    evidence = row['evidence']
    condition = next(item for item in evidence['conditions'] if item['key'] == key)
    assert condition['value'] == value
    assert condition['threshold'] == pytest.approx(threshold)
    assert condition['passed'] is True
    assert evidence['invalidation']
    assert evidence['risks']
    assert evidence['limitations']
    assert row['data_readiness']['latest_data_date'] == end.isoformat()
    assert row['data_readiness']['source_fetched_at']
    assert client.get(f"/api/v1/strategies/candidate-batches/{batch['id']}").json()['results'][0]['evidence'] == evidence


def test_candidate_batch_retains_scope_inputs_and_exclusions_for_all_members(client, market_clock):
    from sqlalchemy import update
    from backend.db.models.market_data import DailyPrice
    from backend.db.session import get_session_factory

    _, end = seed_rsi_entry_history(('2330', '2317'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    response = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'connors_rsi2_long', 'analysis_context': 'after_close',
        'codes': ['2330', '2317', '9999'],
    })
    assert response.status_code == 201, response.text
    batch = response.json()
    assert batch['strategy_version'] == '1'
    assert batch['analysis_context'] == 'after_close'
    assert batch['universe']['codes'] == ['2317', '2330', '9999']
    assert batch['universe']['selection'] == 'explicit'
    assert batch['generated_at'].endswith(('Z', '+00:00'))
    assert {row['stock_code']: row['status'] for row in batch['results']} == {
        '2317': 'candidate', '2330': 'candidate', '9999': 'excluded',
    }
    assert batch['results'][-1]['reason'] == '股票尚未同步，未納入評估。'
    path = f"/api/v1/strategies/candidate-batches/{batch['id']}"
    snapshot = client.get(path + '/snapshot').json()
    assert snapshot['strategy']['parameters']['entry_rsi'] == 5
    assert snapshot['market']['2330']['prices'][-1]['close_price'] == 100
    assert snapshot['data_version'] == batch['data_version']
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).values(close_price=9999))
        db.commit()
    assert client.get(path + '/snapshot').json() == snapshot
    retained = client.get(path).json()
    assert retained['results'] == batch['results']
    assert retained['current_validity']['2330']['usable'] is False
    assert retained['current_validity']['2330']['reason'] == '行情或股票資料已變更，請重新分析。'
    with second_member(client)[0] as member:
        assert member.get(path).json() == retained
        assert member.get(path + '/snapshot').json() == snapshot
        assert member.get('/api/v1/strategies/candidate-batches?strategy_name=connors_rsi2_long&analysis_context=after_close').json()[0]['id'] == batch['id']
        assert member.get('/api/v1/portfolio/trades').json() == []


def test_candidate_filters_keep_the_selected_batch_and_context_boundaries(client, market_clock):
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    _, end = seed_rsi_entry_history(('2330', '2317'))
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        db.query(Stock).filter_by(code='2330').one().industry = '半導體業'
        db.query(Stock).filter_by(code='2317').one().industry = '電腦業'
        db.commit()
    request = {'strategy_name': 'connors_rsi2_long', 'codes': ['2330', '2317']}
    first = client.post('/api/v1/strategies/candidate-batches', json=request).json()
    newer = client.post('/api/v1/strategies/candidate-batches', json={**request, 'codes': ['2317']}).json()
    filtered = client.get(f"/api/v1/strategies/candidate-batches/{first['id']}", params={'industry': '半導體業'}).json()
    assert [row['stock_code'] for row in filtered['results']] == ['2330']
    assert filtered['universe']['codes'] == ['2317', '2330']
    assert client.get(f"/api/v1/strategies/candidate-batches/{newer['id']}", params={'industry': '半導體業'}).json()['results'] == []
    listing = client.get('/api/v1/strategies/candidate-batches', params={'strategy_name': 'connors_rsi2_long'}).json()
    assert [row['id'] for row in listing] == [newer['id'], first['id']]
    assert client.get('/api/v1/strategies/candidate-batches?analysis_context=intraday').json() == []
    assert client.get('/api/v1/strategies/candidate-batches?strategy_name=hybrid_tw_strategy').json() == []
    assert client.post('/api/v1/strategies/candidate-batches', json={**request, 'analysis_context': 'intraday'}).status_code == 400
    assert client.post('/api/v1/strategies/candidate-batches', json={**request, 'user_id': 2}).status_code == 422


def test_single_market_analysis_publishes_a_batch_without_personal_context(client, market_clock):
    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    request = {'strategy_name': 'connors_rsi2_long', 'code': '2330'}
    market = client.post('/api/v1/strategies/run', json={**request, 'scope': 'market'})
    assert market.status_code == 200, market.text
    listing = client.get('/api/v1/strategies/candidate-batches').json()
    assert len(listing) == 1
    assert listing[0]['id'] == market.json()['analysis_batch_id']
    personal = client.post('/api/v1/strategies/run', json={**request, 'scope': 'personal'})
    assert personal.status_code == 200
    assert client.get('/api/v1/strategies/candidate-batches').json() == listing
    detail = client.get(f"/api/v1/strategies/candidate-batches/{listing[0]['id']}").json()
    assert detail['current_validity']['2330']['usable'] is True
    assert 'portfolio_context' not in detail['results'][0]
