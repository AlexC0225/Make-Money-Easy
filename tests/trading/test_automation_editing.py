import pytest

from tests.market.test_daily_data_readiness import workspace_user


def read_config(client):
    user_id = workspace_user(client)
    response = client.get(f'/api/v1/strategies/automation/{user_id}')
    assert response.status_code == 200
    return user_id, response.json()


def update_payload(config, **changes):
    return {**{field: config[field] for field in (
        'enabled', 'strategy_name', 'position_sizing_mode', 'buy_quantity',
        'cash_allocation_pct', 'max_open_positions',
    )}, 'expected_version': config['version'], **changes}


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_retired_rule_never_heads_into_another_automated_trade(client):
    from sqlalchemy import text
    from backend.db.session import create_db_and_tables, get_engine

    user_id, config = read_config(client)
    with get_engine().begin() as db:
        db.execute(text("UPDATE automation_configs SET strategy_name='retired', enabled=TRUE WHERE user_id=:uid"),
                   {'uid': user_id})
        db.execute(text("DELETE FROM schema_revisions WHERE revision='0034_retire_previous_automation_rules'"))
    create_db_and_tables()
    create_db_and_tables()
    current = client.get(f'/api/v1/strategies/automation/{user_id}').json()
    assert current['strategy_name'] == 'retired'
    assert not current['enabled'] and not current['policy_compatible']
    assert current['version'] == config['version'] + 1


def test_config_save_advances_version_and_stale_editor_cannot_overwrite(client):
    user_id, original = read_config(client)
    url = f'/api/v1/strategies/automation/{user_id}'
    other = client.get(url).json()
    assert other['version'] == original['version']
    first = client.put(url, json=update_payload(original, buy_quantity=2000))
    assert first.status_code == 200
    assert first.json()['version'] == original['version'] + 1
    stale = client.put(url, json=update_payload(other, max_open_positions=5))
    assert stale.status_code == 409
    assert stale.json()['detail']['code'] == 'config_version_conflict'
    assert stale.json()['detail']['current']['buy_quantity'] == 2000
    assert client.get(url).json()['max_open_positions'] == original['max_open_positions']
    refreshed = client.put(url, json=update_payload(stale.json()['detail']['current'], max_open_positions=5))
    assert refreshed.status_code == 200
    assert refreshed.json()['version'] == original['version'] + 2
    assert refreshed.json()['buy_quantity'] == 2000
    assert refreshed.json()['max_open_positions'] == 5


@pytest.mark.parametrize('field,value', [
    ('buy_quantity', 0), ('buy_quantity', 1500), ('buy_quantity', 1000.5),
    ('cash_allocation_pct', 0), ('cash_allocation_pct', 101),
    ('max_open_positions', 0), ('max_open_positions', 1.5),
    ('strategy_name', 'unknown_strategy'),
])
def test_invalid_config_returns_field_error_and_preserves_active_values(client, field, value):
    user_id, original = read_config(client)
    url = f'/api/v1/strategies/automation/{user_id}'
    invalid = client.put(url, json=update_payload(original, **{field: value}))
    assert invalid.status_code == 422, invalid.text
    assert any(error['loc'] == ['body', field] for error in invalid.json()['detail'])
    assert client.get(url).json() == original


def test_unversioned_update_is_rejected_instead_of_silently_overwriting(client):
    user_id, original = read_config(client)
    payload = update_payload(original)
    del payload['expected_version']
    response = client.put(f'/api/v1/strategies/automation/{user_id}', json=payload)
    assert response.status_code == 422
    assert response.json()['detail'][0]['loc'] == ['body', 'expected_version']


def test_config_exposes_configured_lot_rule_and_accepts_fractional_percentage(client, monkeypatch):
    from backend.config import get_settings

    monkeypatch.setenv('MME_DEFAULT_LOT_SIZE', '100')
    get_settings.cache_clear()
    user_id, config = read_config(client)
    assert config['lot_size'] == 100
    response = client.put(f'/api/v1/strategies/automation/{user_id}', json=update_payload(config, buy_quantity=100, cash_allocation_pct=0.1))
    assert response.status_code == 200
    assert response.json()['cash_allocation_pct'] == 0.1


def test_existing_config_upgrade_preserves_values_and_starts_version_one(client):
    from fastapi.testclient import TestClient
    from backend.main import create_app
    from backend.db.session import get_engine

    user_id, original = read_config(client)
    url = f'/api/v1/strategies/automation/{user_id}'
    assert client.put(url, json=update_payload(original, buy_quantity=2000)).status_code == 200
    with get_engine().begin() as connection:
        connection.exec_driver_sql('ALTER TABLE automation_configs DROP COLUMN version')
        connection.exec_driver_sql("DELETE FROM schema_revisions WHERE revision='0009_automation_version'")
    with TestClient(create_app(), cookies=client.cookies, headers={'X-MME-Request': '1'}) as upgraded:
        config = upgraded.get(url).json()
        assert config['version'] == 1
        assert config['buy_quantity'] == 2000
        assert upgraded.put(url, json=update_payload(config, max_open_positions=3)).status_code == 200
