from sqlalchemy import update

from backend.api.deps import get_twstock_client
from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.services.evidence import listed_disclosures, research_archive
from backend.services.market import daily_data_readiness
from backend.services.portfolio import personal_assets
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.market.test_stocks import FakeTwStockClient
from tests.portfolio.test_personal_assets import example


def test_drill_into_industries_without_matches_and_search_the_full_inventory(
        local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    with get_session_factory()() as db:
        stock_id = seed(db, '2330', DAYS[-253:], last=104, industry='半導體業')
        # The latest price breaks out, but t−21 (105) trails t−252 (110).
        db.execute(update(DailyPrice)
                   .where(DailyPrice.stock_id == stock_id, DailyPrice.trade_date == DAYS[-253])
                   .values(open_price=110, high_price=111, low_price=109, close_price=110))
        seed(db, '2317', DAYS[-21:], industry='電子業')
        seed(db, '2308', [], industry='電子業')
        seed(db, '6488', [], market='OTC', industry='半導體業')
        db.commit()
    page, url = browser_page
    page.goto(url + '/research?view=candidates&candidate_industry=電子業&owner=YA')
    members = page.locator('#mx-members')
    expect(members.get_by_role('heading', name='電子業')).to_be_visible()
    expect(members.get_by_text('符合策略 0 檔', exact=False)).to_be_visible()
    expect(members.get_by_text('尚未收錄日線。')).to_be_visible()
    expect(members.get_by_text('未觸發')).to_be_visible()
    page.get_by_role('link', name='半導體業', exact=True).click()
    expect(members.get_by_text('符合策略 1 檔', exact=False)).to_be_visible()
    expect(members.get_by_role('link', name='2330 測試 2330')).to_have_attribute(
        'href', '/research?view=chart&symbol=2330&owner=YA')
    members.get_by_role('link', name='查看全部主檔 2 檔').click()
    expect(page.get_by_text('篩選結果 2 檔')).to_be_visible()
    page.get_by_label('資料狀態').select_option('missing')
    expect(page.get_by_text('篩選結果 1 檔')).to_be_visible()
    page.locator('.mx-coverage summary').click()
    expect(page.get_by_text('上櫃股票不納入上市普通股選股。')).to_be_visible()
    page.get_by_role('button', name='清除篩選').click()
    expect(page.get_by_text('篩選結果 4 檔')).to_be_visible()
    page.get_by_label('股票代碼、名稱或產業').fill('2330')
    expect(page.get_by_text('篩選結果 1 檔')).to_be_visible()
    page.get_by_label('可用策略').select_option('sma200_trend')
    expect(page.get_by_text('可判讀 1 檔 · 符合策略 1 檔')).to_be_visible()
    page.get_by_label('可用策略').select_option('momentum_12_1')
    expect(page.get_by_text('可判讀 1 檔 · 符合策略 0 檔')).to_be_visible()
    page.get_by_label('資料狀態').select_option('matched')
    expect(page.get_by_text('篩選結果 0 檔')).to_be_visible()
    page.get_by_label('可用策略').select_option('donchian_20_10')
    expect(page.get_by_text('篩選結果 1 檔')).to_be_visible()
    page.set_viewport_size({'width': 375, 'height': 800})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    page.get_by_role('link', name='產業強弱', exact=True).click()
    expect(members.get_by_text('唐奇安通道突破')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')


def test_offline_events_use_account_scope_and_preserve_original_announcement(
        local_workspace, browser_page, tmp_path, client, monkeypatch):
    from playwright.sync_api import expect

    personal_assets.import_google(example())
    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    monkeypatch.setattr(research_archive, 'ARCHIVE_DIR', tmp_path / 'archive')
    research_archive._store('disclosures', dict(
        source=listed_disclosures.SOURCE, published=NOW.date().isoformat(), fetched_at=NOW.isoformat(),
        rows=[dict(symbol=code, name='測試公司', announced_at=NOW.replace(hour=17).isoformat(),
                   subject=subject, description='保留第一行\n保留第二行')
              for code, subject in [('2330', '發言人異動'), ('2317', '澄清報導')]],
    ))

    def offline():
        raise listed_disclosures.DisclosureUnavailable()

    monkeypatch.setattr(listed_disclosures, 'listed_disclosures', offline)
    page, url = browser_page
    page.goto(url + '/research?view=disclosures&owner=CCC')
    expect(page.get_by_text('目前只顯示本機存檔', exact=False)).to_be_visible()
    expect(page.get_by_text('顯示 0 則', exact=False)).to_be_visible()
    page.get_by_role('button', name='YA', exact=True).click()
    expect(page.get_by_text('顯示 1 則', exact=False)).to_be_visible()
    page.get_by_text('發言人異動').click()
    expect(page.get_by_text('保留第一行', exact=False)).to_be_visible()
    expect(page.get_by_role('link', name='看個股')).to_have_attribute('href', '/research?view=chart&symbol=2330&owner=YA')
    page.get_by_role('button', name='全部公告', exact=True).click()
    expect(page.get_by_text('顯示 2 則', exact=False)).to_be_visible()
    page.get_by_label('事件分類').select_option('澄清與更正')
    page.get_by_text('澄清報導').click()
    page.get_by_role('button', name='加入關注').click()
    expect(page.get_by_role('link', name='已關注')).to_be_visible()
    page.get_by_role('button', name='持股與關注').click()
    expect(page.get_by_text('澄清報導')).to_be_visible()
    page.get_by_label('事件分類').select_option('')
    expect(page.get_by_text('顯示 2 則', exact=False)).to_be_visible()
    page.set_viewport_size({'width': 375, 'height': 800})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
