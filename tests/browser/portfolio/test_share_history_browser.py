"""Use only synthetic observations in the browser's temporary local workspace."""
from backend.services.portfolio import personal_assets as assets
from tests.browser.accounts.test_local_mode_browser import local_workspace
from tests.portfolio.test_personal_assets import example


def test_share_history_scope_precision_and_private_notes(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    history = url + '/investments?view=history'
    page.goto(history + '&owner=YA')
    expect(page.get_by_text('尚無股數紀錄', exact=True)).to_be_visible()
    scope = page.get_by_role('group', name='股數紀錄帳戶')
    expect(scope.get_by_role('button', name='YA')).to_have_attribute('aria-pressed', 'true')
    data = example()
    assets.import_google(data)
    page.get_by_role('button', name='重新讀取股數紀錄').click()
    expect(page.get_by_role('region', name='YA 基準股數').get_by_text('3 股', exact=True)).to_be_visible()
    expect(page.get_by_role('region', name='CCC 基準股數')).to_have_count(0)

    data['valueRanges'][2]['values'][2][3:] = ['#N/A', 0, 0]
    data['valueRanges'][2]['values'][3][4:] = ['0.125430000123456789', 12.543]
    data['valueRanges'][3]['values'].pop(4)
    assets.import_google(data)
    original = assets.SNAPSHOT_PATH.read_bytes()
    page.get_by_role('button', name='最近同步').click()
    changes = page.get_by_role('region', name='股數異動')
    expect(changes.get_by_text('缺列，待核對', exact=True)).to_be_visible()
    expect(changes.get_by_role('combobox')).to_have_count(1)
    scope.get_by_role('button', name='一起').click()
    expect(changes.get_by_role('combobox')).to_have_count(3)
    expect(changes.get_by_text('4 股 → 0 股', exact=True)).to_be_visible()
    expect(changes.get_by_text('+0.000000000123456789 股', exact=True)).to_be_visible()
    note = changes.get_by_role('combobox', name='CCC QQQ 異動註記')
    note.select_option('移轉')
    expect(changes.get_by_text('已儲存註記。', exact=True)).to_be_visible()
    assert 'owner=both' in page.url
    page.goto(history)
    expect(scope.get_by_role('button', name='一起')).to_have_attribute('aria-pressed', 'true')
    expect(note).to_have_value('移轉')
    expect(changes.get_by_role('combobox', name='YA QQQ 異動註記')).to_have_value('待確認')
    page.set_viewport_size({'width': 390, 'height': 844})
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth + 1')
    assert assets.SNAPSHOT_PATH.read_bytes() == original
