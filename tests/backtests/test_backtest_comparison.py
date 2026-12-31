import pytest

from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_member_compares_saved_conditions_and_benchmarks_without_a_winner_ranking(client):
    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    second = run_trend_backtest(client, start, end, initial_cash=100_142)
    response = client.get('/api/v1/backtests/compare', params=[('result_ids', first['id']), ('result_ids', second['id'])])
    assert response.status_code == 200, response.text
    comparison = response.json()
    assert comparison['compatibility']['status'] == 'compatible'
    assert comparison['compatibility']['differences'] == []
    assert [row['id'] for row in comparison['results']] == [first['id'], second['id']]
    for row in comparison['results']:
        assert row['experiment']['request']['initial_cash'] == 100_142
        assert row['experiment']['strategy']['analysis_context'] == 'after_close'
        assert row['experiment']['strategy']['version'] == '1'
        assert row['data_version'] == first['data_version']
        assert row['result']['effective_start'] == start.isoformat()
        assert row['result']['effective_end'] == end.isoformat()
        assert row['result']['execution_policy']['fee_rate'] == 0.001425
        assert row['result']['benchmark']['policy']['id'] == 'initial_equal_weight_buy_and_hold_v1'
    assert 'winner' not in comparison
    assert client.get('/api/v1/portfolio/trades').json() == []


def test_different_capital_is_disclosed_and_foreign_results_cannot_be_compared(client):
    from tests.portfolio.test_member_portfolio import second_member

    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    second = run_trend_backtest(client, start, end, initial_cash=100_000)
    query = [('result_ids', second['id']), ('result_ids', first['id'])]
    response = client.get('/api/v1/backtests/compare', params=query)
    assert response.status_code == 200
    comparison = response.json()
    assert comparison['compatibility']['status'] == 'different'
    assert comparison['compatibility']['differences'] == [{
        'field': 'initial_cash', 'label': '初始資金', 'reason': 'different',
        'values': [{'result_id': second['id'], 'value': 100_000}, {'result_id': first['id'], 'value': 100_142}],
    }]
    assert [row['id'] for row in comparison['results']] == [second['id'], first['id']]
    assert 'winner' not in comparison
    with second_member(client)[0] as other:
        own = run_trend_backtest(other, start, end, initial_cash=100_142)
        mixed = [('result_ids', second['id']), ('result_ids', own['id'])]
        denied = client.get('/api/v1/backtests/compare', params=mixed)
        assert denied.status_code == 404 and 'results' not in denied.json()
        mixed = [('result_ids', own['id']), ('result_ids', first['id'])]
        denied = other.get('/api/v1/backtests/compare', params=mixed)
        assert denied.status_code == 404
        assert 'results' not in denied.json()
    for ids in ([first['id']], [first['id']] * 2, [first['id'], 0], [1, 2, 3, 4, 5]):
        assert client.get('/api/v1/backtests/compare', params=[('result_ids', value) for value in ids]).status_code == 422


def test_incomplete_historical_cost_policy_is_unknown_instead_of_compatible(client):
    from copy import deepcopy
    from backend.db.models.strategy import BacktestResult
    from backend.db.session import get_session_factory

    start, end = seed_trend_entry_history()
    results = [run_trend_backtest(client, start, end, initial_cash=100_142) for _ in range(2)]
    # Older retained artifacts may lack a cost field even when their policy IDs agree.
    with get_session_factory()() as db:
        for result in results:
            row = db.get(BacktestResult, result['id'])
            saved = deepcopy(row.result_json)
            del saved['execution_policy']['fee_rate']
            row.result_json = saved
        db.commit()
    comparison = client.get('/api/v1/backtests/compare', params=[('result_ids', result['id']) for result in results]).json()
    assert comparison['compatibility']['status'] == 'unknown'
    assert comparison['compatibility']['differences'][0]['field'] == 'execution_policy'
    assert comparison['compatibility']['differences'][0]['reason'] == 'unknown'


@pytest.mark.parametrize('change,expected', [('interval', {'effective_ranges', 'data_version'}), ('cost', {'execution_policy'})])
def test_effective_interval_or_cost_changes_are_disclosed_from_saved_evidence(client, monkeypatch, change, expected):
    from backend.config import get_settings

    start, end = seed_trend_entry_history()
    first = run_trend_backtest(client, start, end, initial_cash=100_142)
    if change == 'cost':
        monkeypatch.setattr(get_settings(), 'default_fee_rate', 0.002)
    second = run_trend_backtest(client, start, start if change == 'interval' else end, initial_cash=100_142)
    response = client.get('/api/v1/backtests/compare', params=[('result_ids', first['id']), ('result_ids', second['id'])])
    assert response.status_code == 200
    comparison = response.json()
    assert comparison['compatibility']['status'] == 'different'
    assert {row['field'] for row in comparison['compatibility']['differences']} == expected
    assert comparison['results'][0]['result']['benchmark'] == first['result']['benchmark']


def test_legacy_result_stays_unknown_and_does_not_gain_a_reconstructed_benchmark(client):
    from tests.backtests.test_backtest_funds import seed_legacy_backtest

    start, end = seed_trend_entry_history()
    current = run_trend_backtest(client, start, end, initial_cash=100_142)
    legacy_id = seed_legacy_backtest()
    original = client.get(f'/api/v1/backtests/{legacy_id}').json()
    response = client.get('/api/v1/backtests/compare', params=[('result_ids', current['id']), ('result_ids', legacy_id)])
    assert response.status_code == 200
    comparison = response.json()
    assert comparison['compatibility']['status'] == 'unknown'
    assert comparison['results'][1] == original
    assert 'benchmark' not in comparison['results'][1]['result']
    assert client.get(f'/api/v1/backtests/{legacy_id}').json() == original
