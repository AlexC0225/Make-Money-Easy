import pytest

from tests.portfolio.test_member_portfolio import second_member
from tests.research.test_strategy_validation import seed_validation, validate

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_selection_shows_only_the_members_compatible_completed_validation(client):
    payload, _ = seed_validation()
    path = '/api/v1/strategy-validation/evidence/sma200_trend'
    assert client.get(path).json() == {'evidence': None}
    job = validate(client, payload)
    response = client.get(path)
    assert response.status_code == 200, response.text
    evidence = response.json()['evidence']
    assert evidence['job_id'] == job['id']
    assert evidence['period'] == 'holdout'
    assert evidence['universe_size'] == 3
    assert evidence['split'] == payload['split_date']
    assert evidence['end'] == payload['end_date']
    assert evidence['closed_trades'] == job['result']['samples'][1]['performance']['closed_trade_count']
    assert 'days' not in evidence
    assert client.get('/api/v1/strategy-validation/evidence/momentum_12_1').json() == {'evidence': None}
    del payload['split_date']
    full = validate(client, payload)
    latest = client.get(path).json()['evidence']
    assert latest['job_id'] == full['id']
    assert latest['period'] == 'full'
    assert latest['split'] == payload['start_date']
    assert latest['closed_trades'] == 1
    with second_member(client)[0] as other:
        assert other.get(path).json() == {'evidence': None}
