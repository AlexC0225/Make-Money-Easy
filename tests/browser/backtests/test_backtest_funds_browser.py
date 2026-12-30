from tests.backtests.test_backtest_funds import seed_legacy_backtest, seed_rsi_entry_history


def enter_workspace(client, page, url):
    from tests.auth_helpers import TEST_PASSWORD
    member = client.get('/api/v1/users/me').json()
    login = page.context.request.post(f'{url}/api/v1/users/login', data={
        'login': member['user']['email'], 'password': TEST_PASSWORD,
    }, headers={'X-MME-Request': '1'})
    assert login.status == 200
    page.add_init_script(f"localStorage.setItem('mme-active-user-id', '{member['active_user_id']}')")
    page.goto(f"{url}/backtests")


def test_member_sees_why_backtest_buy_was_skipped(client, browser_page):
    from playwright.sync_api import expect

    start, end = seed_rsi_entry_history()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_label("股票代碼 / 投資清單").fill("2330")
    page.get_by_label("回測策略").select_option("connors_rsi2_long")
    page.get_by_label("開始日期").fill(start.isoformat())
    page.get_by_label("結束日期").fill(end.isoformat())
    page.get_by_label("初始資金").fill("100000")
    page.get_by_role('button', name='檢查回測資料', exact=True).click()
    page.get_by_role("button", name="開始回測", exact=True).click()

    expect(page.get_by_text("這段回測區間內沒有產生實際交易。", exact=True)).to_be_visible()
    expect(page.get_by_text("可用資金不足以支付買入金額與手續費。", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="未成交訊號", exact=True)).to_be_visible()

    page.reload()
    page.get_by_role("button", name="connors_rsi2_long / 2330 Stock 2330").click()
    expect(page.get_by_text("可用資金不足以支付買入金額與手續費。", exact=True)).to_be_visible()


def test_member_can_read_legacy_backtest_without_diagnostics(client, browser_page):
    from playwright.sync_api import expect

    seed_rsi_entry_history()
    seed_legacy_backtest()
    page, url = browser_page
    enter_workspace(client, page, url)
    page.get_by_role("button", name="connors_rsi2_long / 2330 Stock 2330").click()
    expect(page.get_by_text("此舊版回測未記錄未成交原因，重新執行後可查看。", exact=True)).to_be_visible()
    expect(page.get_by_text("這段回測區間內沒有產生實際交易。", exact=True)).to_be_visible()
