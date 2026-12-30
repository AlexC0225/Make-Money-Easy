from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_performance import seed_drawdown_history, seed_exit_history, run_performance_backtest
from tests.backtests.test_backtest_funds import seed_legacy_backtest, seed_rsi_entry_history


def test_member_can_reconcile_drawdown_and_open_loss(client, browser_page):
    from playwright.sync_api import expect

    start, end = seed_drawdown_history()
    run_performance_backtest(client, start, end)
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role('button', name='connors_rsi2_long / 2330 Stock 2330').click()
    report = page.get_by_role('region', name='績效報告')
    expect(report.get_by_text('10.00%', exact=True).first).to_be_visible()
    expect(report.get_by_text('尚無平倉交易', exact=True).first).to_be_visible()
    expect(report.get_by_text('未實現損益', exact=True).first).to_be_visible()
    expect(report.get_by_text('-$50', exact=True).first).to_be_visible()
    expect(report.get_by_text('交易成本合計', exact=True)).to_be_visible()
    expect(report.get_by_text('$1', exact=True)).to_be_visible()
    expect(report.get_by_text('回撤曲線', exact=True)).to_be_visible()
    report.get_by_text('指標定義 v1', exact=True).click()
    expect(report.get_by_text('含起始本金到首日收盤', exact=False)).to_be_visible()
    page.reload()
    page.get_by_role('button', name='connors_rsi2_long / 2330 Stock 2330').click()
    expect(report.get_by_text('-$50', exact=True).first).to_be_visible()


def test_legacy_report_does_not_invent_missing_metrics(client, browser_page):
    from playwright.sync_api import expect

    seed_rsi_entry_history()
    seed_legacy_backtest()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role('button', name='connors_rsi2_long / 2330 Stock 2330').click()
    expect(page.get_by_text('舊版績效定義與計算狀態未知；成本、回撤及損益拆分未記錄，不以零代替。', exact=True)).to_be_visible()


def test_member_distinguishes_no_trades_insufficient_sample_and_no_losses(client, browser_page):
    from playwright.sync_api import expect

    start, end = seed_exit_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label('股票代碼 / 投資清單').fill('2330')
    page.get_by_label('回測策略').select_option('connors_rsi2_long')
    page.get_by_label('開始日期').fill(start.isoformat())
    page.get_by_label('結束日期').fill(start.isoformat())
    page.get_by_label('初始資金').fill('1000')
    page.get_by_label('部位 sizing').select_option('cash_percent')
    page.get_by_label('每次投入資金比例').fill('100')
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role('button', name='開始回測', exact=True).click()
    report = page.get_by_role('region', name='績效報告')
    expect(report.get_by_text('樣本不足', exact=True)).to_be_visible()
    expect(report.get_by_text('無交易', exact=True).first).to_be_visible()

    page.get_by_label('結束日期').fill(end.isoformat())
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role('button', name='開始回測', exact=True).click()
    expect(report.get_by_text('無虧損交易，無有限比值', exact=True)).to_be_visible()
    expect(report.get_by_text('$86', exact=True)).to_be_visible()
