from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_chronology import set_last_bar
from tests.backtests.test_backtest_funds import seed_rsi_entry_history


def test_member_sees_signal_and_fill_dates_with_complete_equity_curve(client, browser_page):
    from playwright.sync_api import expect

    start, end = seed_rsi_entry_history()
    set_last_bar(end, open_price=110, close_price=120)
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label("股票代碼 / 投資清單").fill("2330")
    page.get_by_label("回測策略").select_option("connors_rsi2_long")
    page.get_by_label("開始日期").fill(start.isoformat())
    page.get_by_label("結束日期").fill(end.isoformat())
    page.get_by_label("初始資金").fill("200000")
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role("button", name="開始回測", exact=True).click()

    expect(page.get_by_role("heading", name="回測權益曲線", exact=True)).to_be_visible()
    expect(page.get_by_role("columnheader", name="訊號日", exact=True)).to_be_visible()
    trade_row = page.get_by_role("row").filter(has=page.get_by_role("cell", name="BUY", exact=True))
    expect(trade_row.get_by_role("cell", name=start.isoformat(), exact=True)).to_be_visible()
    expect(trade_row.get_by_role("cell", name=end.isoformat(), exact=True)).to_be_visible()
    expect(page.get_by_text("$209,844", exact=True).first).to_be_visible()
    expect(page.get_by_text("2 個收盤估值", exact=False)).to_be_visible()
