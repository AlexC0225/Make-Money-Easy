import pytest

from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_rsi_entry_history


@pytest.mark.parametrize('capital,display,expected', [
    ('150000', '$150,000', 150000), ('0.1', '$0.1', 0.1), ('150000.5', '$150,000.5', 150000.5),
])
def test_member_plans_capital_and_lookback_without_binding_a_minute_source(client, browser_page, capital, display, expected):
    from playwright.sync_api import expect

    seed_rsi_entry_history()
    account_before = client.get('/api/v1/portfolio').json()
    assert client.get('/api/v1/minute-data/capabilities').json()['selected_source'] is None
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_label('結束日期', exact=True).fill('2025-10-09')
    page.get_by_label('回溯期間', exact=True).select_option('3')
    expect(page.get_by_label('開始日期', exact=True)).to_have_value('2025-07-09')
    cash = page.get_by_label('初始資金', exact=True)
    cash.fill('')
    expect(cash).to_have_value('')
    expect(page.get_by_text('請輸入預計投入的本金。', exact=True)).to_be_visible()
    expect(page.get_by_role('button', name='檢查回測資料', exact=True)).to_be_disabled()
    cash.fill(capital)
    plan = page.get_by_role('region', name='本次試算條件', exact=True)
    expect(plan.get_by_text(f'預計投入本金：{display}', exact=True)).to_be_visible()
    expect(plan.get_by_text('回溯區間：2025-07-09 ～ 2025-10-09', exact=True)).to_be_visible()
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role('button', name='開始回測', exact=True).click()
    job = page.get_by_role('region', name='回測任務詳情', exact=True)
    expect(job.get_by_text('已完成', exact=True)).to_be_visible(timeout=15000)
    result = client.get('/api/v1/backtests').json()[0]
    assert result['experiment']['request']['initial_cash'] == expected
    assert result['experiment']['request']['start_date'] == '2025-07-09'
    assert result['experiment']['request']['end_date'] == '2025-10-09'
    assert client.get('/api/v1/portfolio').json() == account_before


def test_lookback_handles_calendar_boundaries_and_rejects_invalid_dates(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    end = page.get_by_label('結束日期', exact=True)
    start = page.get_by_label('開始日期', exact=True)
    period = page.get_by_label('回溯期間', exact=True)
    end.fill('2024-03-31')
    period.select_option('1')
    expect(start).to_have_value('2024-02-29')
    end.fill('2025-03-31')
    expect(start).to_have_value('2025-02-28')
    end.fill('2024-02-29')
    period.select_option('12')
    expect(start).to_have_value('2023-02-28')
    start.fill('2024-03-01')
    expect(period).to_have_value('custom')
    expect(end).to_have_accessible_description('結束日期不可早於開始日期。')
    expect(page.get_by_role('button', name='檢查回測資料', exact=True)).to_be_disabled()
    expect(page.get_by_role('button', name='開始回測', exact=True)).to_be_disabled()
    end.fill('')
    expect(end).to_have_value('')
    expect(page.get_by_text('請填寫有效的開始日期與結束日期。', exact=True)).to_be_visible()
    assert client.get('/api/v1/backtest-jobs').json() == []


def test_insufficient_local_history_is_explained_and_new_capital_requires_a_new_check(client, browser_page):
    from playwright.sync_api import expect

    seed_rsi_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略', exact=True).select_option('connors_rsi2_long')
    page.get_by_label('開始日期', exact=True).fill('2025-01-02')
    page.get_by_label('結束日期', exact=True).fill('2025-10-07')
    check = page.get_by_role('button', name='檢查回測資料', exact=True)
    run = page.get_by_role('button', name='開始回測', exact=True)
    check.click()
    expect(page.get_by_text('需要至少 200 筆暖機行情，目前只有 199 筆。', exact=True)).to_be_visible()
    expect(run).to_be_disabled()
    page.get_by_label('結束日期', exact=True).fill('2025-10-09')
    check.click()
    expect(run).to_be_enabled()
    cash = page.get_by_label('初始資金', exact=True)
    cash.fill('0')
    expect(cash).to_have_attribute('aria-invalid', 'true')
    expect(page.get_by_text('預計投入本金必須是大於 0 的有效金額。', exact=True)).to_be_visible()
    expect(run).to_be_disabled()
    cash.fill('200000')
    expect(page.get_by_text('條件已變更，請重新檢查回測資料。', exact=True)).to_be_visible()
    expect(run).to_be_disabled()
    check.click()
    expect(run).to_be_enabled()
    assert client.get('/api/v1/backtest-jobs').json() == []
