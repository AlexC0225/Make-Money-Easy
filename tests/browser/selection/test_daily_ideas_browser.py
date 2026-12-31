from sqlalchemy import update

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from backend.services.market import daily_data_readiness
from backend.services.portfolio import personal_assets
from backend.services.selection import daily_opportunities as desk
from tests.browser.accounts.test_local_mode_browser import local_workspace  # noqa: F401
from tests.market.test_market_coverage import DAYS, NOW, seed
from tests.portfolio.test_personal_assets import example


def test_daily_ideas_decisions_and_sizing(local_workspace, browser_page, monkeypatch):
    from playwright.sync_api import expect

    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: NOW)
    releases = dict(revenue='2026-12-30', disclosures='2026-12-30')
    event = dict(kind='營收雙增', day=NOW.date().isoformat(), text='年增 5%、月增 3%', source='https://example.org/')
    monkeypatch.setattr(desk, '_events', lambda now: ({'2317': [event]}, releases))
    with get_session_factory()() as db:
        sid = seed(db, '2330', DAYS[-22:], last=103)
        seed(db, '2317', DAYS[-19:])
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == sid,
                                            DailyPrice.trade_date == DAYS[-1]).values(volume=2000))
        db.commit()
    source = example()
    source['valueRanges'][0]['values'][2] = ['測試', 'TWD', 100000, 0, 100000]
    personal_assets.import_google(source)
    page, url = browser_page
    logs = []
    page.on('request', lambda request: logs.append(request.url))
    page.goto(url + '/research?view=candidates&owner=CCC')
    article = page.get_by_role('article', name='研究依據')
    expect(article).to_contain_text('103 TWD')
    expect(article).to_contain_text('96 股')
    assert not any('/api/v1/market/coverage' in u for u in logs)
    opening = article.get_by_label('假設開盤', exact=False)
    opening.fill('101')
    expect(article).to_contain_text('放棄本次情境')
    expect(article.get_by_text('96 股')).to_have_count(0)
    opening.fill('103')
    expect(article).to_contain_text('96 股')
    article.get_by_text('補充決定理由', exact=False).click()
    article.get_by_label('決定理由', exact=True).fill('核對成交量')
    article.get_by_role('button', name='追蹤', exact=True).click()
    expect(article).to_contain_text('已記下追蹤')
    link = article.get_by_role('link', name='帶入策略驗證', exact=False)
    assert 'candidate_strategy=donchian_20_10' in link.get_attribute('href')
    assert 'origin=opportunity' in link.get_attribute('href')
    page.get_by_role('button', name='測試 2317', exact=False).click()
    expect(article).to_contain_text('暫不推估股數')
    assert 'origin=event' in link.get_attribute('href')
    assert not link.get_attribute('href').count('candidate_strategy')
    article.get_by_role('button', name='略過', exact=True).click()
    expect(article).to_contain_text('略過這次線索')
    page.get_by_role('group', name='帳戶範圍').get_by_role('button', name='YA').click()
    expect(page.get_by_role('button', name='測試 2330', exact=False)).to_have_count(0)
    expect(article).to_contain_text('測試 2317')
    page.get_by_role('link', name='關注與決策', exact=True).click()
    expect(page.get_by_text('YA 尚無決策紀錄。', exact=False)).to_be_visible()
    page.get_by_role('group', name='帳戶範圍').get_by_role('button', name='CCC').click()
    page.locator('.idea-archive summary').filter(has_text='2330').click()
    expect(page.locator('.idea-archive')).to_contain_text('核對成交量')
    page.get_by_role('group', name='關注市場').get_by_role('button', name='美股').click()
    page.get_by_label('美股代碼', exact=True).fill('BRK.B')
    page.get_by_role('button', name='加入關注', exact=True).click()
    watch = page.get_by_role('link', name='BRK-B 美股研究')
    expect(watch).to_be_visible()
    assert 'view=us&symbol=BRK-B' in watch.get_attribute('href')
    page.set_viewport_size({'width': 390, 'height': 844})
    page.get_by_role('link', name='今日機會', exact=True).click()
    expect(article).to_contain_text('96 股')
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    link.scroll_into_view_if_needed()
    assert page.evaluate('window.scrollY') > 0
    link.click()
    expect(page.get_by_role('heading', name='策略驗證', exact=True)).to_be_in_viewport()
    assert page.evaluate('window.scrollY') == 0
