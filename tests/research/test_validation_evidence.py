from copy import deepcopy

import pytest

from backend.config import get_settings
from backend.db.models.strategy_validation import StrategyValidationJob
from backend.db.session import get_session_factory
from backend.jobs.backtests import run_once
from tests.portfolio.test_member_portfolio import second_member
from tests.research.test_strategy_validation import PATH, seed_validation, validate

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
EVIDENCE = f'{PATH}/evidence/sma200_trend'


def test_selection_shows_only_the_members_compatible_completed_validation(client):
    payload, _ = seed_validation()
    path = EVIDENCE
    assert client.get(path).json() == {'evidence': None}
    job = validate(client, payload)
    response = client.get(path)
    assert response.status_code == 200, response.text
    evidence = response.json()['evidence']
    assert evidence['job_id'] == job['id']
    assert evidence['period'] == 'holdout'
    assert evidence['unchecked_days'] == 0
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


def test_changed_costs_require_a_new_submission_and_preserve_old_results(client, monkeypatch):
    payload, _ = seed_validation()
    original = validate(client, payload)
    version = original['request']['validation_version']
    assert original['validation_current'] and original['result']['validation_version'] == version
    queued = client.post(PATH, json=payload).json()
    settings = get_settings()
    monkeypatch.setattr(settings, 'default_fee_rate', settings.default_fee_rate + 0.0001)
    assert run_once()
    failed = client.get(f"{PATH}/{queued['id']}").json()
    assert failed['status'] == 'failed' and failed['result'] is None
    assert '重新提交' in failed['progress']
    assert client.get(EVIDENCE).json() == {'evidence': None}
    saved = client.get(f"{PATH}/{original['id']}").json()
    assert not saved['validation_current'] and saved['result'] == original['result']
    revised = validate(client, payload)
    assert revised['request']['validation_version'] != version
    assert client.get(EVIDENCE).json()['evidence']['job_id'] == revised['id']


def test_unversioned_worker_results_and_legacy_jobs_are_history_only(client):
    payload, _ = seed_validation()
    job = validate(client, payload)
    detail = f"{PATH}/{job['id']}"
    with get_session_factory()() as db:
        row = db.get(StrategyValidationJob, job['id'])
        row.result = {k: v for k, v in row.result.items() if k != 'validation_version'}
        db.commit()
        assert client.get(EVIDENCE).json() == {'evidence': None}
        assert not client.get(detail).json()['validation_current']
        row.request = {k: v for k, v in row.request.items() if k != 'validation_version'}
        db.commit()
    assert client.get(EVIDENCE).json() == {'evidence': None}
    saved = client.get(detail).json()
    assert not saved['validation_current'] and saved['result']['samples'] == job['result']['samples']
    assert client.get(PATH).json()[0]['id'] == job['id']


def test_impossible_volume_in_either_portfolio_excludes_the_study_from_evidence(client):
    payload, _ = seed_validation()
    job = validate(client, payload)
    for benchmark in (False, True):
        with get_session_factory()() as db:
            row = db.get(StrategyValidationJob, job['id'])
            result = deepcopy(job['result'])
            sample = result['samples'][0]
            sample['volume_conflicts'] = int(not benchmark)
            sample['benchmark']['volume_conflicts'] = int(benchmark)
            row.result = result
            db.commit()
        assert client.get(EVIDENCE).json() == {'evidence': None}
        saved = client.get(f"{PATH}/{job['id']}").json()
        assert saved['validation_current'] and saved['result']['samples'][0] == sample
