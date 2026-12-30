from backend.db.models.market_data import DailyPrice
from backend.db.models.strategy import BacktestResult
from backend.db.session import get_session_factory
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.backtests.test_backtest_funds import seed_legacy_backtest, seed_trend_entry_history


def test_member_sees_saved_policy_and_portfolio_rejection(client, browser_page):
    from playwright.sync_api import expect

    start, end = seed_trend_entry_history()
    with get_session_factory()() as session:
        session.query(DailyPrice).filter_by(trade_date=end).one().trading_status = "suspended"
        session.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label("股票代碼 / 投資清單").fill("2330")
    page.get_by_label("回測策略").select_option("sma200_trend")
    page.get_by_label("開始日期").fill(start.isoformat())
    page.get_by_label("結束日期").fill(end.isoformat())
    page.get_by_label("以投組模式回測").check()
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role("button", name="開始回測", exact=True).click()
    expect(page.get_by_text("歷史資料標示當日不可交易。", exact=True)).to_be_visible()
    expect(page.get_by_text("收盤判斷，次一資料交易日開盤執行", exact=True)).to_be_visible()
    expect(page.get_by_text("日線開盤回測與 09:30 即時報價模擬交易採用不同成交時點，不可直接對照。", exact=True)).to_be_visible()


def test_legacy_hybrid_is_not_relabelled_as_the_current_open_policy(client, browser_page):
    from playwright.sync_api import expect

    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    with get_session_factory()() as session:
        session.get(BacktestResult, result_id).strategy_name = "hybrid_tw_strategy"
        session.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role("button", name="hybrid_tw_strategy / 2330 Stock 2330").click()
    expect(page.get_by_text("舊版同收盤回測（理想化）", exact=False)).to_be_visible()
