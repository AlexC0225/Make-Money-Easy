from datetime import datetime
from zoneinfo import ZoneInfo

from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_backtest_funds import seed_rsi_entry_history
from tests.test_daily_data_readiness import market_clock
from app.db.models.market_data import DailyPrice
from app.db.session import get_session_factory


def test_two_primary_destinations_and_stock_research_stays_in_workspace(client, browser_page, market_clock):
    from playwright.sync_api import expect

    _, end = seed_rsi_entry_history()
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    with get_session_factory()() as db:
        db.query(DailyPrice).update({'turnover': 100_000_000})
        db.commit()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/research')
    primary = page.get_by_role('navigation', name='主要功能')
    expect(primary.get_by_role('link')).to_have_count(2)
    expect(primary.get_by_role('link', name='股票研究', exact=True)).to_be_visible()
    expect(primary.get_by_role('link', name='我的投資', exact=True)).to_be_visible()
    page.get_by_role('button', name='更新精選清單', exact=True).click()
    row = page.get_by_role('article', name='股票 2330 研究詳情', exact=True)
    expect(row).to_be_visible()
    row.get_by_role('link', name='以此條件回測', exact=True).click()
    expect(page.get_by_role('heading', name='股票研究', exact=True)).to_be_visible()
    expect(page.get_by_label('股票代碼 / 投資清單', exact=True)).to_have_value('2330')
    expect(page.get_by_role('heading', name='回測設定', exact=True)).to_be_visible()
    primary.get_by_role('link', name='我的投資', exact=True).click()
    expect(page.get_by_role('heading', name='目前持倉', exact=True)).to_be_visible()
    expect(page.get_by_role('heading', name='模擬委託與拒單', exact=True)).to_be_visible()
