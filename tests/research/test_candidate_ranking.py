from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def seed_ranked_trend_candidates(clock):
    _, end = seed_trend_entry_history(('2454', '2330', '2317'))
    clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        stock_id = db.query(Stock).filter_by(code='2330').one().id
        # A smaller margin above the 200-day average leaves 2330 third.
        db.query(DailyPrice).filter_by(stock_id=stock_id, trade_date=end).update(
            {'open_price': 95, 'close_price': 95, 'low_price': 94, 'high_price': 96})
        db.commit()


def test_candidate_score_explains_strength_and_has_a_fixed_tie_order(client, market_clock):
    seed_ranked_trend_candidates(market_clock)
    response = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'sma200_trend', 'codes': ['2454', '2330', '9999', '2317'],
    })
    assert response.status_code == 201, response.text
    batch = response.json()
    assert [row['stock_code'] for row in batch['results']] == ['2317', '2454', '2330', '9999']
    assert [row['ranking']['score'] for row in batch['results'][:3]] == [10.846312, 10.846312, 5.333185]
    assert [row['ranking']['rank'] for row in batch['results'][:3]] == [1, 2, 3]
    assert batch['results'][-1]['ranking']['score'] is None
    policy = batch['ranking_policy']
    assert policy['version'] == 'entry_margin_v2'
    assert policy['component_keys'] == ['sma200_trend']
    assert policy['tie_breaker'] == 'stock_code_ascending'
    assert policy['notice'] == '條件符合分數，非獲利機率；僅限同策略、情境與批次內比較。'
    component = batch['results'][2]['ranking']['components'][0]
    assert component['key'] == 'sma200_trend'
    assert component['value'] == 95
    assert component['threshold'] == 90.19
    assert component['comparison'] == '>'
    assert component['weight'] == 1
    assert component['points'] == pytest.approx(5.333185)
    assert component['contribution'] == pytest.approx(5.333185)
    path = f"/api/v1/strategies/candidate-batches/{batch['id']}"
    retained = client.get(path).json()
    assert retained['results'] == batch['results']
    assert client.get(path + '/snapshot').json()['ranking_policy'] == policy


@pytest.mark.parametrize('strategy,keys,score', [
    ('sma200_trend', ['sma200_trend'], (100 / 90.05 - 1) * 100),
    ('donchian_20_10', ['donchian_20_10'], (100 / 91 - 1) * 100),
    ('momentum_12_1', ['momentum_12_1'], (90 / 80 - 1) * 100),
])
def test_each_strategy_scores_its_own_declared_conditions(client, market_clock, strategy, keys, score):
    _, end = seed_trend_entry_history(closes=[80] * 53 + [90] * 199 + [100])
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    response = client.post('/api/v1/strategies/candidate-batches', json={'strategy_name': strategy, 'codes': ['2330']})
    assert response.status_code == 201, response.text
    batch = response.json()
    row = batch['results'][0]
    assert row['signal'] == 'BUY'
    assert batch['ranking_policy']['component_keys'] == keys
    assert row['ranking']['score'] == pytest.approx(score, abs=0.000001)
    assert [item['key'] for item in row['ranking']['components']] == keys
    assert row['ranking']['rank'] == 1


def test_ranking_survives_input_order_history_reinsertion_and_later_market_changes(client, market_clock):
    seed_ranked_trend_candidates(market_clock)
    request = {'strategy_name': 'sma200_trend', 'codes': ['2330', '2454', '2317']}
    first = client.post('/api/v1/strategies/candidate-batches', json=request).json()
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.stock_id, DailyPrice.trade_date).all()
        columns = [column.name for column in DailyPrice.__table__.columns if column.name != 'id']
        copied = [{key: getattr(bar, key) for key in columns} for bar in bars]
        db.query(DailyPrice).delete(synchronize_session=False)
        db.expunge_all()
        db.add_all([DailyPrice(**values) for values in reversed(copied)])
        db.commit()
    second = client.post('/api/v1/strategies/candidate-batches', json={**request, 'codes': list(reversed(request['codes']))}).json()
    assert first['data_version'] == second['data_version']
    expected = [(row['stock_code'], row['ranking']) for row in first['results']]
    assert [(row['stock_code'], row['ranking']) for row in second['results']] == expected
    with get_session_factory()() as db:
        db.query(DailyPrice).update({'close_price': 1})
        db.query(Stock).filter_by(code='2330').update({'industry': 'CHANGED'})
        db.commit()
    retained = client.get(f"/api/v1/strategies/candidate-batches/{first['id']}").json()
    assert [(row['stock_code'], row['ranking']) for row in retained['results']] == expected
    assert retained['current_validity']['2330']['usable'] is False
    assert retained['ranking_policy'] == first['ranking_policy']
    assert client.get('/api/v1/strategies/candidate-batches?analysis_context=intraday').json() == []
    assert client.get('/api/v1/strategies/candidate-batches?strategy_name=donchian_20_10').json() == []


def test_industry_filter_preserves_batch_rank_and_legacy_batches_have_no_fabricated_scores(client, market_clock):
    from copy import deepcopy
    from backend.db.models.candidate_batch import CandidateBatch

    seed_ranked_trend_candidates(market_clock)
    with get_session_factory()() as db:
        db.query(Stock).filter_by(code='2330').one().industry = '半導體'
        db.commit()
    batch = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'sma200_trend', 'codes': ['2330', '2454', '2317'],
    }).json()
    path = f"/api/v1/strategies/candidate-batches/{batch['id']}"
    filtered = client.get(path, params={'industry': '半導體'}).json()
    assert [row['stock_code'] for row in filtered['results']] == ['2330']
    assert filtered['results'][0]['ranking']['rank'] == 3
    assert filtered['universe'] == batch['universe']
    with get_session_factory()() as db:
        row = db.query(CandidateBatch).filter_by(id=batch['id']).one()
        old_result, old_snapshot = deepcopy(row.result_json), deepcopy(row.snapshot_json)
        old_result.pop('ranking_policy')
        old_snapshot.pop('ranking_policy')
        for item in old_result['results']:
            item.pop('ranking')
        row.result_json, row.snapshot_json = old_result, old_snapshot
        db.commit()
    legacy = client.get(path).json()
    assert 'ranking_policy' not in legacy
    assert all('ranking' not in row for row in legacy['results'])
