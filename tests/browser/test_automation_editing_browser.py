import pytest

from tests.browser.test_backtest_funds_browser import enter_workspace
from tests.test_automation_editing import update_payload


def test_editor_keeps_incomplete_input_local_then_validates_and_saves(client, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    quantity = page.get_by_label('每次買進股數', exact=True)
    expect(quantity).to_have_value('1000')
    writes = []
    page.on('request', lambda request: writes.append(request) if request.method == 'PUT' and '/automation/' in request.url else None)
    quantity.fill('')
    expect(quantity).to_have_value('')
    quantity.fill('1500')
    page.get_by_role('button', name='儲存策略設定', exact=True).click()
    expect(page.get_by_text('股數須為 1000 的倍數。', exact=True)).to_be_visible()
    expect(quantity).to_have_value('1500')
    assert writes == []
    quantity.fill('2000')
    percentage = page.get_by_label('每次投入可用現金比例', exact=True)
    percentage.fill('')
    expect(percentage).to_have_value('')
    percentage.fill('0.1')
    maximum = page.get_by_label('最大持倉檔數', exact=True)
    maximum.fill('')
    expect(maximum).to_have_value('')
    maximum.fill('5')
    assert writes == []
    expect(page.get_by_text('有未儲存變更', exact=True)).to_be_visible()
    page.get_by_role('button', name='儲存策略設定', exact=True).click()
    expect(page.get_by_text('設定已儲存並生效。', exact=True)).to_be_visible()
    assert len(writes) == 1
    page.reload()
    expect(quantity).to_have_value('2000')
    expect(percentage).to_have_value('0.1')
    expect(maximum).to_have_value('5')


@pytest.mark.parametrize('resolution', ['reload', 'keep_draft'])
def test_stale_editor_shows_current_values_and_keeps_draft_until_explicit_resolution(client, browser_page, resolution):
    from playwright.sync_api import expect

    page, url = browser_page
    enter_workspace(client, page, url)
    user_id = client.get('/api/v1/users/singleton').json()['active_user_id']
    page.goto(f'{url}/dashboard')
    quantity = page.get_by_label('每次買進股數', exact=True)
    expect(quantity).to_have_value('1000')
    quantity.fill('2000')
    api_url = f'/api/v1/strategies/automation/{user_id}'
    current = client.get(api_url).json()
    assert client.put(api_url, json=update_payload(current, buy_quantity=3000)).status_code == 200
    page.get_by_role('button', name='儲存策略設定', exact=True).click()
    expect(page.get_by_text('設定已由其他頁面更新，草稿尚未儲存。', exact=True)).to_be_visible()
    expect(quantity).to_have_value('2000')
    differences = page.get_by_role('table', name='設定版本差異')
    expect(differences.get_by_role('cell', name='3000', exact=True)).to_be_visible()
    expect(differences.get_by_role('cell', name='2000', exact=True)).to_be_visible()
    assert client.get(api_url).json()['buy_quantity'] == 3000
    if resolution == 'reload':
        page.get_by_role('button', name='載入最新設定並捨棄草稿', exact=True).click()
        expect(quantity).to_have_value('3000')
    else:
        page.get_by_role('button', name='保留草稿，改以最新版本儲存', exact=True).click()
        expect(quantity).to_have_value('2000')
        assert client.get(api_url).json()['buy_quantity'] == 3000
        page.get_by_role('button', name='儲存策略設定', exact=True).click()
        expect(page.get_by_text('設定已儲存並生效。', exact=True)).to_be_visible()
        assert client.get(api_url).json()['buy_quantity'] == 2000


def test_server_field_error_keeps_draft_when_lot_rule_changed(client, browser_page, monkeypatch):
    from playwright.sync_api import expect
    from app.config import get_settings

    page, url = browser_page
    enter_workspace(client, page, url)
    page.goto(f'{url}/dashboard')
    quantity = page.get_by_label('每次買進股數', exact=True)
    expect(quantity).to_have_value('1000')
    quantity.fill('3000')
    monkeypatch.setenv('MME_DEFAULT_LOT_SIZE', '2000')
    get_settings.cache_clear()
    page.get_by_role('button', name='儲存策略設定', exact=True).click()
    expect(quantity).to_have_attribute('aria-invalid', 'true')
    expect(quantity).to_have_value('3000')
    expect(page.get_by_text('Value error, buy_quantity must be a multiple of 2000.', exact=True)).to_be_visible()
    quantity.fill('4000')
    page.get_by_role('button', name='儲存策略設定', exact=True).click()
    expect(page.get_by_text('設定已儲存並生效。', exact=True)).to_be_visible()
