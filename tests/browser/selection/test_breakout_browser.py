from datetime import timedelta

from sqlalchemy import update

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.services.evidence import research_archive
from backend.services.market import daily_data_readiness
from backend.services.selection import forward_tracking, scenario_timing
from tests.browser.accounts.test_local_mode_browser import local_workspace  # noqa: F401
from tests.market.test_market_coverage import DAYS, NOW, seed


def setup_breakout(monkeypatch, tmp_path):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    with get_session_factory()() as db:
        sid = seed(db, '2330', DAYS[-95:], last=103)
        for i, price, volume in [(-69, 103, 2000), (-68, 103, 1000), (-62, 95, 1000),
                                  (-35, 103, 2000), (-1, 103, 2000)]:
            db.execute(update(DailyPrice).where(DailyPrice.stock_id == sid, DailyPrice.trade_date == DAYS[i])
                       .values(open_price=price, high_price=price + 1, low_price=price - 1,
                               close_price=price, volume=volume))
        db.commit()
        forward_tracking.refresh(db, now=NOW)


def test_same_rule_history_and_forward_observation(local_workspace, browser_page, monkeypatch, tmp_path):
    from playwright.sync_api import expect

    setup_breakout(monkeypatch, tmp_path)
    page, url = browser_page
    requests = []
    page.on('request', lambda request: requests.append(request.url))
    page.goto(url + '/research?view=candidates&owner=CCC')
    launch = page.get_by_role('button', name='同條件回測', exact=True)
    expect(launch).to_be_visible()
    assert not any('/desk/breakout/history' in path for path in requests)
    launch.click()
    panel = page.get_by_role('dialog', name='2330 放量突破驗證')
    expect(panel.get_by_text('淨值與回撤', exact=True)).to_be_visible()
    for group in ('.bo-tabs', '[aria-label="回測年數"]', '[aria-label="模擬時段"]'):
        colors = panel.locator(group + ' button').evaluate_all(
            'buttons => buttons.map(b => getComputedStyle(b).color + getComputedStyle(b).backgroundColor)')
        assert len(set(colors)) == 2
    expect(panel).to_contain_text('單邊 0.3%')
    assert any('owner=CCC' in path and 'code=2330' in path and 'years=3' in path for path in requests)
    expect(panel.locator('.bo-fill')).to_contain_text(str(DAYS[-68]))
    expect(panel.locator('.bo-fill')).to_contain_text(str(DAYS[-61]))
    panel.locator('.tl-mark').first.click()
    panel.get_by_label('逐筆訊號').select_option('1')
    expect(panel.locator('.bo-fill')).to_contain_text('放棄買入')
    panel.get_by_role('button', name='後半段').click()
    expect(panel.get_by_role('button', name='後半段')).to_have_attribute('aria-pressed', 'true')
    panel.get_by_role('button', name='近 1 年').click()
    expect(panel.get_by_role('button', name='全期', exact=True)).to_have_attribute('aria-pressed', 'true')
    panel.get_by_text('資料來源與回測版本', exact=True).click()
    expect(panel.get_by_role('link', name='證交所日線', exact=False)).to_be_visible()
    for width in (390, 320):
        page.set_viewport_size({'width': width, 'height': 795})
        expect(panel.get_by_role('img')).to_be_visible()
        assert panel.evaluate('e => e.scrollWidth <= e.clientWidth + 1')
    panel.get_by_role('button', name='後續追蹤', exact=True).click()
    panel.locator('summary').filter(has_text='2330').click()
    expect(panel).to_contain_text('首次記錄')
    page.keyboard.press('Escape')
    expect(panel).to_have_count(0)
    expect(launch).to_be_focused()
    page.get_by_role('link', name='關注與決策', exact=True).click()
    forward = page.get_by_role('region', name='台股放量突破後續追蹤')
    expect(forward).to_contain_text('2330')
    forward.get_by_role('searchbox').fill('9999')
    expect(forward).to_contain_text('找不到相符紀錄')
    forward.get_by_role('searchbox').clear()
    forward.locator('summary').filter(has_text='2330').click()
    forward.get_by_role('button', name='同條件回測').click()
    expect(panel.get_by_text('淨值與回撤', exact=True)).to_be_visible()
    panel.get_by_role('button', name='關閉放量突破驗證').click()
    page.get_by_role('group', name='關注市場').get_by_role('button', name='美股').click()
    expect(forward).to_have_count(0)


def test_expired_open_blocks_sizing_only_and_history_can_retry(local_workspace, browser_page, monkeypatch, tmp_path):
    from playwright.sync_api import expect

    setup_breakout(monkeypatch, tmp_path)
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW + timedelta(hours=12))
    page, url = browser_page
    page.goto(url + '/research?view=candidates&owner=both')
    article = page.get_by_role('article', name='研究依據')
    expect(article).to_contain_text('已過原訂開盤')
    expect(article.get_by_label('假設開盤', exact=False)).to_have_count(0)
    # StrictMode may abort the first request while remounting the dialog.
    page.route('**/desk/breakout/history?*', lambda route: route.fulfill(status=503))
    article.get_by_role('button', name='同條件回測').click()
    panel = page.get_by_role('dialog')
    expect(panel.get_by_role('button', name='重試回測')).to_be_visible()
    page.unroute('**/desk/breakout/history?*')
    with page.expect_request(lambda req: '/desk/breakout/history?' in req.url and 'owner=both' in req.url):
        panel.get_by_role('button', name='重試回測').click()
    expect(panel.get_by_text('淨值與回撤', exact=True)).to_be_visible()
    page.keyboard.press('Escape')
    monkeypatch.setattr(scenario_timing, 'next_session', lambda day: None)
    page.reload()
    expect(article).to_contain_text('交易日曆未確認')
