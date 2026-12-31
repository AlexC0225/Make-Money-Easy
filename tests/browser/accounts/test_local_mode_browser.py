import pytest

from backend.api.local_access import initialize_local_proxy
from backend.config import get_settings


@pytest.fixture(params=['direct', 'container-proxy'])
def local_workspace(client, tmp_path, monkeypatch, request):
    # The browser starts without cookies. The fixture's single synthetic
    # owner was created in password mode, before enabling personal access.
    monkeypatch.setattr(get_settings(), 'local_personal_mode', True)
    monkeypatch.setattr(get_settings(), 'local_proxy_key_file', None)
    if request.param == 'container-proxy':
        key = tmp_path / 'local-proxy.key'
        monkeypatch.setenv('MME_LOCAL_PROXY_KEY_FILE', str(key))
        monkeypatch.setattr(get_settings(), 'local_proxy_key_file', key)
        initialize_local_proxy(client.app, key)
        return key
    return None


def test_personal_workspace_opens_without_credentials_and_hides_member_controls(
        local_workspace, browser_page, tmp_path, client):
    from playwright.sync_api import expect
    page, url = browser_page
    login_requests = []
    page.on('request', lambda request: login_requests.append(request.method)
            if request.url.endswith('/api/v1/users/login') else None)
    page.add_init_script("localStorage.setItem('mme-active-user-id', '500')")
    page.goto(f'{url}/login')
    expect(page.get_by_role('heading', name='資產總覽', exact=True)).to_be_visible()
    expect(page).to_have_url(url + '/investments')
    expect(page).to_have_title('資產總覽｜Make Money Easy')
    expect(page.get_by_role('button', name='登出', exact=True)).to_have_count(0)
    assert not any(cookie['name'] == 'mme_session' for cookie in page.context.cookies())
    assert page.evaluate("localStorage.getItem('mme-active-user-id')") == '1'
    for path in ('/settings?tab=members', '/members'):
        page.goto(url + path)
        expect(page.get_by_role('heading', name='設定', exact=True)).to_be_visible()
        page.reload()
        expect(page.get_by_role('heading', name='設定', exact=True)).to_be_visible()
        expect(page.get_by_text('成員管理', exact=True)).to_have_count(0)
        expect(page.get_by_label('成員帳號')).to_have_count(0)
        expect(page.get_by_label('密碼', exact=True)).to_have_count(0)
        expect(page.get_by_role('button', name='登出', exact=True)).to_have_count(0)
    assert not login_requests
    assert not any(cookie['name'] == 'mme_session' for cookie in page.context.cookies())
    req = page.context.request
    endpoint = url + '/api/v1/users/me'
    headers = {'X-MME-Request': '1'}
    assert req.get(endpoint, headers=headers).json()['local_personal_mode'] is True
    assert req.get(endpoint, headers={**headers, 'X-Forwarded-For': '127.0.0.1'}).status == 401
    assert req.get(endpoint, headers={**headers, 'Origin': 'https://other.example'}).status == 401

    # Exercise the real Vite file server with isolated synthetic files only.
    sensitive = [tmp_path / 'data/private/synthetic.json', tmp_path / '.env']
    for file in sensitive:
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_text('synthetic-test-data', encoding='ascii')
    if local_workspace:
        sensitive.append(local_workspace)
        initialize_local_proxy(client.app, local_workspace)
        assert req.get(endpoint, headers=headers).status == 200
    for file in sensitive:
        response = req.get(f'{url}/@fs/{file.as_posix()}')
        assert response.status in (403, 404)


def test_local_paper_cash_save_keeps_original_account_without_asking_for_identity(
        local_workspace, browser_page, client):
    from playwright.sync_api import expect
    from backend.api.deps import get_twstock_client
    from tests.market.test_stocks import FakeTwStockClient

    client.app.dependency_overrides[get_twstock_client] = FakeTwStockClient
    page, url = browser_page
    headers = {'X-MME-Request': '1'}
    before = page.context.request.get(url + '/api/v1/users/me', headers=headers).json()['user']
    page.goto(url + '/investments?view=paper')
    page.get_by_text('資金與持倉設定', exact=True).click()
    expect(page.get_by_label('使用者名稱', exact=True)).to_have_count(0)
    expect(page.get_by_label('電子郵件', exact=True)).to_have_count(0)
    expect(page.get_by_role('button', name='重設工作區', exact=True)).to_have_count(0)
    submit = page.get_by_role('button', name='更新工作區', exact=True)
    expect(submit).to_be_enabled()
    page.get_by_label('可用現金', exact=True).fill('765432')
    with page.expect_response(lambda response: response.url.endswith('/portfolio/bootstrap')) as saved:
        submit.click()
    assert saved.value.status == 200
    expect(page.get_by_text('模擬帳戶已更新，試算表資產維持原樣。')).to_be_visible()
    expect(page).to_have_url(url + '/investments?view=paper')
    expect(page.locator('.stats-grid').get_by_text('$765,432', exact=True).first).to_be_visible()
    after = page.context.request.get(url + '/api/v1/users/me', headers=headers).json()['user']
    assert after['account']['available_cash'] == 765432
    assert after['account']['id'] == before['account']['id']
    assert all(after[field] == before[field] for field in ('id', 'email', 'username'))


def test_password_workspace_retains_account_controls(client, browser_page):
    from playwright.sync_api import expect
    from tests.browser.backtests.test_backtest_funds_browser import enter_workspace

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(url + '/investments?view=paper')
    page.get_by_text('資金與持倉設定', exact=True).click()
    expect(page.get_by_label('使用者名稱', exact=True)).to_have_value('researcher')
    expect(page.get_by_label('電子郵件', exact=True)).to_have_value('researcher@example.com')
    expect(page.get_by_role('button', name='重設工作區', exact=True)).to_be_visible()
