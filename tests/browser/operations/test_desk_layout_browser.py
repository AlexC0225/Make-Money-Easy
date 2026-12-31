"""Layout and interaction checks on the real app with a disposable, synthetic account."""
import pytest

from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.portfolio import personal_assets
from tests.browser.accounts.test_local_mode_browser import local_workspace  # noqa: F401
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.portfolio.test_personal_assets import example


@pytest.fixture
def desk(local_workspace, browser_page, monkeypatch):
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    personal_assets.import_google(example())
    page, url = browser_page
    # Never use live public research, model calls or a real sync for layout tests.
    page.route('**/personal-assets/research', lambda route: route.fulfill(status=503, json={}))
    return page, url


def check_width(page):
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth + 1')
    nav = page.get_by_role('navigation', name='主要功能')
    assert nav.evaluate('e => e.scrollWidth <= e.clientWidth + 1')


def assert_theme_stable(page, selector):
    target = page.locator(selector).first
    target.wait_for()
    metrics = """e => {
      const box = e.getBoundingClientRect(), style = getComputedStyle(e)
      return [style.fontFamily, style.fontWeight, style.fontSize, box.x, box.width, box.height]
    }"""
    before = target.evaluate(metrics)
    page.get_by_role('button', name='切換至日間模式').click()
    assert target.evaluate(metrics) == before
    page.get_by_role('button', name='切換至夜間模式').click()


def test_asset_typography_and_exit_plan_controls(desk):
    from playwright.sync_api import expect

    page, url = desk
    page.goto(url + '/investments?owner=CCC')
    page.locator('.pa-total').wait_for()
    for width in (1440, 768, 390, 320):
        page.set_viewport_size(dict(width=width, height=850))
        assert_theme_stable(page, '.pa-total')
        check_width(page)
    page.goto(url + '/investments?owner=CCC&detail=TWD:0050&edit=plan')
    choices = page.get_by_role('radiogroup').get_by_role('radio')
    expect(choices).to_have_count(3)
    for width in (320, 390, 768, 1440, 1920):
        page.set_viewport_size(dict(width=width, height=900))
        expect(choices.first).to_be_visible()
        check_width(page)
        assert choices.evaluate_all("""items => items.every(input => {
          const label = input.closest('label')
          const row = label.getBoundingClientRect()
          const box = input.getBoundingClientRect()
          const text = label.querySelector('span').getBoundingClientRect()
          return box.width >= 14 && box.width <= 20 && box.height === box.width &&
            box.left - row.left < 8 && text.left - box.right >= 6 &&
            text.left - box.right <= 14 && text.width >= row.width - 40 &&
            text.right <= innerWidth && Math.abs(box.y - text.y) <= 6
        })""")
    page.locator('.hd-option span').filter(has_text='全數退出').click()
    expect(choices.first).to_be_checked()
    page.keyboard.press('ArrowDown')
    expect(choices.nth(1)).to_be_checked()
    page.get_by_text('查看計畫版本', exact=True).click()
    expect(page.get_by_text('尚無已儲存的計畫。')).to_be_visible()
    page.keyboard.press('Escape')
    expect(choices).to_have_count(0)
    page.goto(url + '/investments?view=holding&owner=CCC&currency=TWD&symbol=0050')
    page.get_by_role('group', name='選擇持有計畫').get_by_role('button', name='YA').click()
    page.get_by_role('link', name='返回資產總覽').click()
    expect(page.get_by_role('group', name='資產範圍').get_by_role('button', name='CCC')).to_have_attribute('aria-pressed', 'true')
    page.goto(url + '/research?view=validation')
    assert_theme_stable(page, '.budget-number')


def test_research_navigation_search_and_refresh(desk):
    from playwright.sync_api import expect

    page, url = desk
    with get_session_factory()() as db:
        for code in ('2330', '2331'):
            seed(db, code, DAYS[-22:])
        db.commit()
    page.set_viewport_size(dict(width=390, height=844))
    page.goto(url + '/research?view=compare')
    nav = page.get_by_role('navigation', name='主要功能')
    expect(nav.get_by_role('link', name='策略驗證')).to_have_attribute('aria-current', 'page')
    expect(page).to_have_title('回測比較｜Make Money Easy')
    page.keyboard.press('/')
    lookup = page.get_by_role('dialog', name='查詢股票')
    lookup.get_by_role('textbox').fill('233')
    expect(lookup.get_by_role('button', name='2331 測試 2331')).to_be_visible()
    page.keyboard.press('ArrowDown')
    page.keyboard.press('Enter')
    expect(lookup).to_be_hidden()
    expect(page.get_by_role('heading', name='測試 2331')).to_be_visible()
    check_width(page)
    page.get_by_role('button', name='搜尋台美股').click()
    lookup.get_by_role('textbox').fill('aapl')
    expect(lookup.get_by_role('button', name='AAPL 美股研究')).to_be_visible()
    page.keyboard.press('Enter')
    expect(page).to_have_title('美股研究｜Make Money Easy')
    assert 'symbol=AAPL' in page.url
    page.goto(url + '/settings')
    history = page.get_by_role('region', name='同步任務歷史')
    expect(history.get_by_text('尚無同步任務。')).to_be_visible()
    history.get_by_role('button', name='重新整理同步任務歷史').click()
    expect(history.locator('[aria-busy=false]')).to_be_visible()
    expect(history.get_by_text('已過期', exact=False)).to_have_count(0)
    page.get_by_role('link', name='持倉與模擬').click()
    page.get_by_text('資金與持倉設定', exact=True).click()
    check_width(page)
    page.get_by_role('link', name='交易日誌').click()
    page.locator('.empty-card').get_by_role('link', name='關注與決策').click()
    expect(page).to_have_title('關注與決策｜Make Money Easy')
    check_width(page)


def test_paper_quote_finishing_late_preserves_manual_changes(desk):
    from playwright.sync_api import expect

    page, url = desk
    pending = []
    page.route('**/stocks/search?*', lambda route: route.fulfill(json=[
        {'code': '2330', 'name': '範例股份', 'latest_price': None},
    ]))
    page.route('**/stocks/2330/quote', lambda route: pending.append(route))
    page.goto(url + '/investments?view=paper')
    page.get_by_text('資金與持倉設定', exact=True).click()
    editor = page.locator('.position-editor')
    add = page.get_by_role('button', name='新增持倉', exact=True)
    expect(add).to_have_count(1)
    add.click()
    code = editor.get_by_label('股票代碼')
    with page.expect_request('**/stocks/2330/quote'):
        code.fill('範例股份')
    expect(code).to_have_value('2330')
    editor.get_by_label('股數', exact=True).fill('25')
    editor.get_by_label('目前市價').fill('118')
    add.click()
    with page.expect_response('**/stocks/2330/quote'):
        pending.pop().fulfill(json={'latest_trade_price': 95})
    expect(editor.get_by_label('股數', exact=True).first).to_have_value('25')
    expect(editor.get_by_label('目前市價').first).to_have_value('118')
    expect(code).to_have_count(2)
    with page.expect_request('**/stocks/2330/quote'):
        code.last.fill('2330')
    editor.get_by_role('button', name='刪除持倉').last.click()
    with page.expect_response('**/stocks/2330/quote'):
        pending.pop().fulfill(json={'latest_trade_price': 100})
    page.set_viewport_size(dict(width=320, height=800))
    expect(code).to_have_count(1)
    expect(editor.get_by_label('目前市價')).to_have_value('118')
    check_width(page)


def test_sync_scope_outage_and_details_return_to_list(desk):
    from playwright.sync_api import expect

    page, url = desk
    row = dict(run_id='example-job', job_name='sync-otc-history', status='completed', total_codes=3,
               completed_codes=3, synced_codes=3, failed_codes=[], skipped_codes=[], pending_codes=[],
               results=[dict(code='2026-11-02', status='applied', reason=None)],
               started_at='2026-11-02T18:00:00+08:00')
    page.route('**/jobs/sync/targets?*', lambda route: route.fulfill(status=503, json={}))
    page.route('**/jobs/sync/progress?*', lambda route: route.fulfill(json=[row]))
    page.route('**/jobs/sync/progress/example-job', lambda route: route.fulfill(json=row))
    page.set_viewport_size(dict(width=320, height=800))
    page.goto(url + '/settings')
    page.get_by_role('button', name='查看同步結果').click()
    detail = page.get_by_role('region', name='同步任務詳情')
    expect(detail.get_by_text('已寫入', exact=True)).to_be_visible()
    expect(detail).to_be_focused()
    expect(detail.get_by_text('已過期', exact=False)).to_have_count(0)
    page.get_by_role('button', name='返回任務清單').click()
    expect(page.get_by_role('region', name='同步任務歷史')).to_be_focused()
    expect(detail).to_have_count(0)
    page.get_by_text('同步範圍（資料維護用途）', exact=True).click()
    expect(page.get_by_text('暫時無法核對預設同步範圍。')).to_be_visible()
    expect(page.get_by_text('目前沒有可同步標的', exact=False)).to_have_count(0)
    page.unroute('**/jobs/sync/targets?*')
    page.get_by_role('button', name='重新讀取同步範圍').click()
    expect(page.get_by_text('暫時無法核對預設同步範圍。')).to_have_count(0)
    check_width(page)
    assert page.locator('.setup-sync-card--feature').evaluate('e => e.scrollWidth <= e.clientWidth + 1')
