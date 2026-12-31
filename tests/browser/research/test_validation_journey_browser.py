"""Verify one frozen validation across the queue, chart and evidence lookup."""
import pytest

from backend.config import get_settings
from backend.jobs.backtests import run_once
from tests.backtests.test_personal_capital import snapshot
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.research.test_strategy_validation import PATH, seed_validation
from tests.research.test_validation_evidence import EVIDENCE


@pytest.fixture
def browser_backtest_worker():
    # Pause consumption until after the user has changed the exclusion list.
    return None


def test_frozen_ranking_survives_benchmark_switch_but_cost_change_retires_evidence(
        local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    payload, _ = seed_validation()
    snapshot()
    page, url = browser_page
    api = page.context.request
    headers = {'X-MME-Request': '1', 'Origin': url}
    exclusions = url + '/api/v1/watchlist/exclusions/'
    page.goto(url + '/research?view=validation')
    expect(page.locator('.strategy-validation')).to_be_visible()
    assert api.put(exclusions + '2317', headers=headers).status == 204
    queued = api.post(url + PATH, headers=headers, data={
        **payload, 'split_date': None, 'use_exclusions': True, 'codes': ['2330', '2317', '2308'],
    })
    assert queued.status == 202, queued.text()
    job = queued.json()['id']
    detail = f'{url}{PATH}/{job}'
    assert api.delete(exclusions + '2317', headers=headers).status == 204
    assert api.put(exclusions + '2330', headers=headers).status == 204
    assert run_once()
    original = api.get(detail, headers=headers).json()
    assert original['status'] == 'succeeded', original
    sample, = original['result']['samples']
    assert [row['code'] for row in sample['days'][0]['selected']] == ['2330', '2317']
    assert sample['days'][0]['selected'][1]['blocked'] == 'excluded'
    assert [(t['stock_code'], t['side'], t['price']) for t in sample['trades']] == [
        ('2330', 'BUY', 100.1), ('2330', 'SELL', 108.89),
    ]
    assert api.get(url + EVIDENCE, headers=headers).json()['evidence']['job_id'] == job

    page.goto(f'{url}/research?view=validation&candidate_strategy=sma200_trend&validation_id={job}')
    panel = page.locator('.strategy-validation')
    expect(panel.locator('.tl-legend')).to_contain_text('0050')
    choice = panel.get_by_label('比較基準', exact=True)
    choice.select_option('equal')
    expect(panel.locator('.tl-legend')).to_contain_text('等額持有')
    assert len(api.get(url + PATH, headers=headers).json()) == 1
    settings = get_settings()
    monkeypatch.setattr(settings, 'default_fee_rate', settings.default_fee_rate + 0.0001)
    saved = api.get(detail, headers=headers).json()
    assert saved['result'] == original['result'] and not saved['validation_current']
    assert api.get(url + EVIDENCE, headers=headers).json()['evidence'] is None
