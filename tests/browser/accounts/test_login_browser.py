def test_member_must_login_and_logout_clears_private_views(client, browser_page):
    from playwright.sync_api import expect
    from tests.auth_helpers import TEST_PASSWORD

    page, url = browser_page
    page.add_init_script("localStorage.setItem('mme-active-user-id', '1')")
    page.goto(f'{url}/dashboard')
    expect(page.get_by_role('heading', name='登入', exact=True)).to_be_visible()
    expect(page.get_by_text('可用現金', exact=True)).to_have_count(0)
    page.get_by_label('帳號', exact=True).fill('researcher')
    page.get_by_label('密碼', exact=True).fill('wrong-password')
    page.get_by_role('button', name='登入', exact=True).click()
    expect(page.get_by_role('alert')).to_contain_text('帳號或密碼')
    page.get_by_label('密碼', exact=True).fill(TEST_PASSWORD)
    page.get_by_role('button', name='登入', exact=True).click()
    page.get_by_role('link', name='我的投資', exact=True).click()
    expect(page.get_by_text('可用現金', exact=True).first).to_be_visible()
    expect(page.get_by_text('$1,000,000', exact=True).first).to_be_visible()
    page.get_by_role('button', name='登出', exact=True).click()
    expect(page.get_by_role('heading', name='登入', exact=True)).to_be_visible()
    assert page.evaluate("localStorage.getItem('mme-active-user-id')") is None
    page.goto(f'{url}/dashboard')
    expect(page.get_by_role('heading', name='登入', exact=True)).to_be_visible()
    expect(page.get_by_text('$1,000,000', exact=True)).to_have_count(0)
    assert page.context.request.get(f'{url}/api/v1/portfolio?user_id=1').status == 401


def test_expired_session_removes_private_data_without_page_reload(client, browser_page, monkeypatch):
    from datetime import timedelta
    from playwright.sync_api import expect
    from backend.services.accounts import auth_service
    from tests.browser.backtests.test_backtest_funds_browser import enter_workspace

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    expect(page.get_by_text('$1,000,000', exact=True).first).to_be_visible()
    now = auth_service.auth_now()
    monkeypatch.setattr(auth_service, 'auth_now', lambda: now + timedelta(hours=9))
    page.get_by_role('link', name='股票研究', exact=True).click()
    expect(page.get_by_role('heading', name='登入', exact=True)).to_be_visible()
    expect(page.get_by_text('$1,000,000', exact=True)).to_have_count(0)
    assert page.evaluate("localStorage.getItem('mme-active-user-id')") is None
