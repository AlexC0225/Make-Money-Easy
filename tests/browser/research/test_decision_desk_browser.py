from datetime import datetime, time
from zoneinfo import ZoneInfo

from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock


def test_member_opens_breadth_and_records_a_skipped_trade_without_placing_orders(client, browser_page, market_clock):
    from playwright.sync_api import expect

    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, time(19), ZoneInfo('Asia/Taipei'))
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research')
    page.get_by_role('link', name='市場總覽', exact=True).click(timeout=5000)
    expect(page.get_by_text('2025-10-09', exact=True).first).to_be_visible()
    page.get_by_role('link', name='精選股票', exact=True).click()
    expect(page.get_by_role('button', name='200 日均線趨勢')).to_have_attribute('aria-pressed', 'true')
    page.get_by_role('button', name='唐奇安通道突破').click()
    expect(page.get_by_label('候選策略', exact=True)).to_have_value('donchian_20_10')
    page.get_by_label('候選策略', exact=True).select_option('sma200_trend')
    page.get_by_role('button', name='更新精選清單').click()
    card = page.get_by_role('article', name='股票 2330 研究詳情')
    card.get_by_text('記錄交易決策', exact=True).click()
    card.get_by_label('我的決定').select_option('skip')
    card.get_by_label('判斷理由').fill('部位已滿')
    card.get_by_role('button', name='儲存決策').click()
    card.get_by_role('link', name='查看交易日誌').click()
    expect(page.get_by_text('部位已滿', exact=True)).to_be_visible()
    expect(page.get_by_text('等待次日開盤', exact=True)).to_be_visible()
    expect(page.get_by_text('放棄', exact=True).first).to_be_visible()
    page.reload()
    expect(page.get_by_text('部位已滿', exact=True)).to_be_visible()


def test_member_compares_own_trade_with_rule_and_sees_rejected_holiday(client, browser_page, market_clock):
    from playwright.sync_api import expect
    from tests.portfolio.test_trade_journal import after_signal, save_decision

    save_decision(client, market_clock)
    after_signal(market_clock)
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/investments?view=journal')
    expect(page.get_by_text('2025-10-13 出場 103 元', exact=True)).to_be_visible()
    page.get_by_text('登記我的進場', exact=True).click()
    page.get_by_label('成交日', exact=True).fill('2025-10-11')
    page.get_by_label('每股成交價', exact=True).fill('99')
    page.get_by_role('button', name='儲存成交').click()
    expect(page.get_by_text('成交日期必須為交易日。', exact=True)).to_be_visible()
    page.get_by_label('成交日', exact=True).fill('2025-10-10')
    page.get_by_role('button', name='儲存成交').click()
    page.get_by_text('登記我的出場', exact=True).click(timeout=5000)
    page.get_by_label('成交日', exact=True).fill('2025-10-13')
    page.get_by_label('每股成交價', exact=True).fill('102')
    page.get_by_role('button', name='儲存成交').click()
    expect(page.get_by_text('2025-10-13 出場 102 元', exact=True)).to_be_visible()
    expect(page.get_by_text('-2.07 個百分點', exact=True)).to_be_visible()
    page.reload()
    expect(page.get_by_text('價差報酬 3.03%', exact=True)).to_be_visible()
