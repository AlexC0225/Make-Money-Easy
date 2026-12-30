from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
import re

from tests.market.test_daily_data_readiness import market_clock
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from backend.api.deps import get_twstock_client
from backend.schemas.stock import HistoricalPriceRead


def test_member_sees_blocked_signal_and_can_inspect_data_freshness(client, browser_page, market_clock):
    from playwright.sync_api import expect

    _, end = seed_rsi_entry_history()
    expected = end + timedelta(days=1)
    market_clock['now'] = datetime.combine(expected, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    page, url = browser_page
    timezone_session = page.context.new_cdp_session(page)
    timezone_session.send('Emulation.setTimezoneOverride', {'timezoneId': 'America/New_York'})
    enter_workspace(client, page, url)
    user_id = int(page.evaluate("localStorage.getItem('mme-active-user-id')"))
    response = client.post('/api/v1/strategies/run', json={
        'scope': 'market', 'user_id': user_id, 'code': '2330', 'strategy_name': 'connors_rsi2_long',
    })
    assert response.status_code == 200
    page.goto(f'{url}/signals')
    assert page.evaluate('Intl.DateTimeFormat().resolvedOptions().timeZone') == 'America/New_York'
    expect(page.get_by_role('article', name='股票 2330 研究詳情', exact=True)).to_contain_text('資料未就緒')
    expect(page.get_by_text(f'最後資料日：{end.isoformat()}', exact=True)).to_be_visible()
    expect(page.locator('p').filter(has_text=re.compile(r'^來源確認時間：'))).to_have_text(
        re.compile(r'^來源確認時間：2025/10/9 18:00:00(?:（台灣時間）)?$'))
    expect(page.get_by_text(f'預期資料日：{expected.isoformat()}', exact=True)).to_be_visible()
    expect(page.get_by_text('產生時間：2025/10/10 18:00:00（台灣時間）', exact=True)).to_be_visible()
    expect(page.get_by_text('資料過期', exact=True)).to_be_visible()
    expect(page.get_by_text('行情未涵蓋預期資料日，請重新同步。', exact=True).first).to_be_visible()
    page.goto(f'{url}/market')
    page.get_by_label('檢查資料的股票代碼').fill('2330')
    page.get_by_role('button', name='檢查收盤資料', exact=True).click()
    expect(page.get_by_text('資料過期', exact=True)).to_be_visible()
    expect(page.get_by_text(f'最後資料日：{end.isoformat()}', exact=True)).to_be_visible()


def test_member_can_retry_pending_sync_and_see_confirmed_data(client, browser_page, market_clock):
    from playwright.sync_api import expect

    market_clock['now'] = datetime(2026, 3, 31, 14, 10, tzinfo=ZoneInfo('Asia/Taipei'))
    class Source:
        def get_stock_metadata(self, code):
            return {'code': code, 'name': 'Stock 2330', 'market': 'TSEC'}

        def get_history_range(self, **kwargs):
            return [HistoricalPriceRead(trade_date=date(2026, 3, 31), open_price=100, close_price=100,
                                        high_price=101, low_price=99, volume=1000)]
    client.app.dependency_overrides[get_twstock_client] = Source
    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/setup')
    page.get_by_label('覆蓋同步標的').fill('2330')
    page.get_by_label('開始日期').fill('2026-03-31')
    page.get_by_label('結束日期').fill('2026-03-31')
    page.get_by_role('button', name='同步歷史資料', exact=True).click()
    expect(page.get_by_text('等待收盤資料', exact=True)).to_be_visible()
    expect(page.get_by_text('預期資料日：2026-03-31', exact=True)).to_be_visible()
    expect(page.get_by_text('可再次按同步歷史資料重試。', exact=False)).to_be_visible()
    market_clock['now'] = market_clock['now'].replace(hour=18, minute=0)
    page.get_by_role('button', name='同步歷史資料', exact=True).click()
    expect(page.get_by_text('資料就緒', exact=True)).to_be_visible()
