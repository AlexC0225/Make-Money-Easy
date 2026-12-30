import pytest

from backend.api.deps import get_twstock_client
from tests.auth_helpers import TEST_PASSWORD
from tests.browser.backtests.test_backtest_funds_browser import enter_workspace
from tests.market.test_stocks import FakeTwStockClient


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_admin_can_create_disable_and_reenable_a_member_in_the_workspace(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role('link', name='設定', exact=True).click()
    page.get_by_role('link', name='成員管理', exact=True).click()
    page.get_by_label('成員帳號', exact=True).fill('colleague')
    page.get_by_label('電子郵件', exact=True).fill('colleague@example.com')
    page.get_by_label('初始密碼', exact=True).fill(TEST_PASSWORD)
    page.get_by_role('button', name='新增成員', exact=True).click()
    expect(page.get_by_label('初始密碼', exact=True)).to_have_value('')
    row = page.get_by_role('row').filter(has=page.get_by_text('colleague', exact=True))
    expect(row.get_by_text('已啟用', exact=True)).to_be_visible()
    row.get_by_role('button', name='停用', exact=True).click()
    expect(row.get_by_text('已停用', exact=True)).to_be_visible()
    row.get_by_role('button', name='啟用', exact=True).click()
    expect(row.get_by_text('已啟用', exact=True)).to_be_visible()
    page.get_by_role('button', name='登出', exact=True).click()
    page.get_by_label('帳號', exact=True).fill('colleague')
    page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
    page.get_by_role('button', name='登入', exact=True).click()
    page.get_by_role('link', name='我的投資', exact=True).click()
    expect(page.get_by_text('$1,000,000', exact=True).first).to_be_visible()
    expect(page.get_by_role('link', name='成員管理', exact=True)).to_have_count(0)
    page.goto(f'{url}/members')
    expect(page.get_by_text('此頁面需要管理權限。', exact=True)).to_be_visible()
    assert client.patch('/api/v1/members/2', json={'login_enabled': False}).status_code == 200
    page.reload()
    expect(page.get_by_role('heading', name='登入', exact=True)).to_be_visible()


def test_member_form_identifies_invalid_field_and_duplicate_login(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role('link', name='設定', exact=True).click()
    page.get_by_role('link', name='成員管理', exact=True).click()
    page.get_by_label('成員帳號', exact=True).fill(' colleague ')
    page.get_by_label('電子郵件', exact=True).fill('colleague@example.com')
    page.get_by_label('初始密碼', exact=True).fill(TEST_PASSWORD)
    page.get_by_role('button', name='新增成員', exact=True).click()
    expect(page.get_by_label('成員帳號', exact=True)).to_have_attribute('aria-invalid', 'true')
    expect(page.get_by_text('帳號前後不可包含空白。', exact=True)).to_be_visible()
    page.get_by_label('成員帳號', exact=True).fill('researcher')
    page.get_by_role('button', name='新增成員', exact=True).click()
    expect(page.get_by_text('帳號或電子郵件已被使用。', exact=True)).to_be_visible()
    expect(page.get_by_text('資料已更新，請檢視目前內容後重試。', exact=True)).to_have_count(0)
    assert len(client.get('/api/v1/members').json()) == 1


def test_pending_member_creation_keeps_the_submitted_form_locked(client, browser_page):
    from playwright.sync_api import expect

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role('link', name='設定', exact=True).click()
    page.get_by_role('link', name='成員管理', exact=True).click()
    page.get_by_label('成員帳號', exact=True).fill('colleague')
    page.get_by_label('電子郵件', exact=True).fill('colleague@example.com')
    page.get_by_label('初始密碼', exact=True).fill(TEST_PASSWORD)
    pending = []
    page.route('**/api/v1/members', lambda route: pending.append(route)
               if route.request.method == 'POST' else route.continue_())
    try:
        page.get_by_role('button', name='新增成員', exact=True).click()
        expect(page.get_by_role('button', name='新增中…', exact=True)).to_be_disabled()
        for label in ('成員帳號', '電子郵件', '初始密碼'):
            expect(page.get_by_label(label, exact=True)).to_be_disabled()
        pending.pop().continue_()
        expect(page.get_by_role('row').filter(has=page.get_by_text('colleague', exact=True))).to_be_visible()
        expect(page.get_by_label('成員帳號', exact=True)).to_be_enabled()
        assert len(client.get('/api/v1/members').json()) == 2
    finally:
        for route in pending:
            route.abort()
