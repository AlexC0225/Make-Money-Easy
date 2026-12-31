import json
import pytest

from backend.services.portfolio import personal_assets as assets
from tests.accounts.test_local_mode import workspace, connect
from tests.portfolio.test_personal_assets import example

INSIGHTS = '/api/v1/personal-assets/insights'
PLAN = '/api/v1/personal-assets/plan'


def payload(stamp):
    return dict(owner='CCC', symbol='QQQ', currency='USD', version=None, imported_at=stamp,
                plan=dict(reasons=['動能', '技術面'], thesis='test hypothesis', review='next report',
                          invalidation='support failure', response='trim'))


def test_note_does_not_create_an_exit_instruction(workspace):
    data = payload(assets.import_google(example())['snapshot']['imported_at'])
    data['plan'] = dict(reasons=[], thesis='One optional note', review='', invalidation='', response=None)
    with connect() as client:
        result = client.put(PLAN, json=data)
        assert result.status_code == 200
        plan = client.get(INSIGHTS).json()['insights']['CCC:USD:QQQ']['plan']
        assert plan['thesis'] == 'One optional note'
        assert 'response' not in plan and 'exit_rule' not in plan


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_only_current_holding_may_be_saved_and_is_scoped_to_owner(workspace):
    snapshot = assets.import_google(example())['snapshot']
    original = assets.SNAPSHOT_PATH.read_bytes()
    data = payload(snapshot['imported_at'])
    with connect() as client:
        read = client.get(INSIGHTS)
        assert read.status_code == 200 and read.headers['cache-control'] == 'no-store'
        rows = read.json()['insights']
        assert rows['CCC:USD:QQQ']['level'] == 'unknown'
        assert rows['YA:TWD:2330']['level'] == 'unknown'
        assert client.put(PLAN, json={**data, 'symbol': 'NONE'}).status_code == 409
        assert client.put(PLAN, json={**data, 'plan': {**data['plan'], 'response': 'buy'}}).status_code == 422
        response = client.put(PLAN, json=data)
        assert response.status_code == 200
        rows = client.get(INSIGHTS).json()['insights']
        assert rows['CCC:USD:QQQ']['plan'] == data['plan']
        assert 'plan' not in rows['YA:USD:QQQ']
        assert client.put(PLAN, json=data).status_code == 409
        assert client.put(PLAN, json={**data, 'version': response.json()['version']}).status_code == 200
        assert original == assets.SNAPSHOT_PATH.read_bytes()
        assert 'test hypothesis' not in json.dumps(client.get('/api/v1/personal-assets').json())
        fresh = assets.import_google(example())['snapshot']
        assert fresh['imported_at'] != data['imported_at']
        assert client.put(PLAN, json=data).status_code == 409
        assert client.get(INSIGHTS).json()['insights']['CCC:USD:QQQ']['plan'] == data['plan']
        zero = example()
        for row in zero['valueRanges'][2]['values'][2:]:
            if len(row) > 4 and row[2] == 'QQQ':
                row[4:] = [0, 0]
        assets.import_google(zero)
        assert 'CCC:USD:QQQ' not in client.get(INSIGHTS).json()['insights']
        assets.import_google(example())
        assert 'plan' not in client.get(INSIGHTS).json()['insights']['CCC:USD:QQQ']
    with connect(peer='192.0.2.12') as remote:
        assert remote.get(INSIGHTS).status_code == 401
        assert remote.put(PLAN, json=data).status_code == 401


def test_member_session_cannot_read_private_notes(client):
    assert client.get(INSIGHTS).status_code == 403
    assert client.put(PLAN, json=payload('2026-01-01')).status_code == 403
