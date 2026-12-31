"""Synthetic intraday quotes in the local desk, including a provider outage."""
from datetime import datetime
from urllib.parse import parse_qsl, urlsplit
from zoneinfo import ZoneInfo

from tests.browser.accounts.test_local_mode_browser import local_workspace  # noqa: F401
from tests.browser.operations.test_desk_layout_browser import check_width


def session(now, market, symbol):
    us = market == 'US'
    zone = ZoneInfo('America/New_York' if us else 'Asia/Taipei')
    as_of = int(now.timestamp()) - 20 * 60
    start = as_of - 24 * 60
    base = 200 if us else 100
    bars = [dict(time=start + i * 60, open=base + i / 4, high=base + i / 4 + 1,
                 low=base + i / 4 - 1, close=base + i / 4, volume=100) for i in range(25)]
    return dict(market=market, symbol=symbol, provider_symbol=symbol if us else symbol + '.TW',
                currency='USD' if us else 'TWD', source='測試行情', timezone=zone.key,
                session_date=datetime.fromtimestamp(start, zone).date().isoformat(),
                session_start=start, session_end=start + (390 if us else 270) * 60,
                as_of=as_of, fetched_at=int(now.timestamp()), previous_close=base, bars=bars, warning=None)


def test_intraday_search_outage_retry_and_us_strategy(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    now = datetime.now(ZoneInfo('Asia/Taipei')).replace(second=0, microsecond=0)
    page.clock.set_fixed_time(now)
    offline = False

    def quote(route):
        query = dict(parse_qsl(urlsplit(route.request.url).query))
        if offline:
            return route.fulfill(status=503, json={'detail': '測試行情暫停'})
        route.fulfill(json=session(now, query['market'], query['symbol']))

    page.route('**/market/intraday?*', quote)
    page.route('**/stocks/search?*', lambda route: route.fulfill(json=[]))
    page.route('**/personal-assets/research', lambda route: route.fulfill(status=503, json={}))
    page.route('**/us-research/*', lambda route: route.fulfill(status=503, json={}))
    page.goto(url + '/research?view=intraday&market=TW&symbol=2330&owner=CCC')
    nav = page.get_by_role('navigation', name='主要功能')
    expect(nav.get_by_role('link', name='盤中看盤')).to_have_attribute('aria-current', 'page')
    expect(page).to_have_title('盤中看盤｜Make Money Easy')
    main = page.locator('.tape-main')
    price = main.locator('.tape-price strong')
    chart = main.locator('svg[role=img]')
    retry = main.get_by_role('button', name='重新讀取', exact=True)
    alert = main.get_by_role('alert')
    expect(price).to_have_text('106.00')
    expect(main.get_by_text('行情落後約 20 分鐘')).to_be_visible()
    expect(main.get_by_text('測試行情 · 2330.TW')).to_be_visible()
    for width in (1440, 390, 320):
        page.set_viewport_size(dict(width=width, height=850))
        expect(chart).to_be_visible()
        check_width(page)
    main.get_by_role('button', name='5 分K', exact=True).click()
    expect(main.locator('.sc-reading')).to_contain_text('量 500 股')

    offline = True
    retry.click()
    expect(alert).to_contain_text('保留上次取得的資料')
    expect(price).to_have_text('106.00')
    page.keyboard.press('/')
    lookup = page.get_by_role('dialog', name='查詢股票')
    lookup.get_by_role('textbox').fill('AAPL')
    expect(lookup.get_by_role('button', name='AAPL')).to_be_visible()
    page.keyboard.press('Enter')
    expect(main.get_by_role('heading', name='AAPL')).to_be_visible()
    expect(alert).to_be_visible()
    assert all(key in page.url for key in ('view=intraday', 'market=US', 'symbol=AAPL', 'owner=CCC'))
    expect(chart).to_have_count(0)
    expect(price).to_have_count(0)
    offline = False
    retry.click()
    expect(price).to_have_text('206.00')
    expect(alert).to_have_count(0)
    expect(main.get_by_role('img', name='紐約時間')).to_be_visible()
    check_width(page)
    nav.get_by_role('link', name='策略驗證').click()
    expect(page.get_by_label('美股代碼')).to_have_value('AAPL')
    assert all(key in page.url for key in ('view=us-backtest', 'symbol=AAPL', 'owner=CCC'))


def test_tw_intraday_current_minute_cached_warning_and_delayed_feed(local_workspace, browser_page):
    from playwright.sync_api import expect

    page, url = browser_page
    now = datetime(2026, 12, 30, 9, 44, 20, tzinfo=ZoneInfo('Asia/Taipei'))
    page.clock.set_fixed_time(now)
    delayed = session(now.replace(second=0), 'TW', '2330')
    delayed.update(source='Yahoo Finance', fetched_at=int(now.timestamp()))
    bar = dict(time=int(now.replace(second=0).timestamp()), open=106, high=108, low=105, close=107, volume=100)
    feed = dict(delayed, source='Yahoo 股市', as_of=bar['time'], bars=[*delayed['bars'], bar])
    page.route('**/market/intraday?*', lambda route: route.fulfill(json=feed))
    page.route('**/stocks/search?*', lambda route: route.fulfill(json=[]))
    page.route('**/personal-assets/research', lambda route: route.fulfill(status=503, json={}))
    page.goto(url + '/research?view=intraday&market=TW&symbol=2330&owner=CCC')
    main = page.locator('.tape-main')
    stamp = main.locator('.tape-stamp')
    retry = main.get_by_role('button', name='重新讀取', exact=True)
    alert = main.get_by_role('alert')
    expect(stamp).to_contain_text('Yahoo 股市 · 2330.TW')
    expect(stamp).to_contain_text('本分鐘更新中')
    expect(stamp).to_contain_text('2026-12-30 09:44')
    expect(main.locator('.sc-reading')).to_contain_text('收 107.00')

    feed['warning'] = 'Yahoo 股市更新失敗，顯示上次取得的分時快取。'
    retry.click()
    expect(alert).to_contain_text(feed['warning'])
    expect(stamp).to_contain_text('上次取得的行情')
    expect(stamp).to_contain_text('2026-12-30 09:44')
    expect(main.get_by_role('img', name='台北時間')).to_be_visible()
    expect(main.locator('.sc-reading')).to_contain_text('收 107.00')

    feed['warning'] = None
    bar['close'] = 108
    retry.click()
    expect(main.locator('.sc-reading')).to_contain_text('收 108.00')
    expect(stamp).to_contain_text('本分鐘更新中')
    expect(alert).to_have_count(0)

    # The previous minute's last tick is only 21 seconds old.
    bar['time'] -= 1
    feed['as_of'] = bar['time']
    page.reload()
    expect(stamp).to_contain_text('2026-12-30 09:43')
    expect(stamp).not_to_contain_text('本分鐘更新中')

    feed = delayed
    page.reload()
    expect(stamp).to_contain_text('Yahoo Finance · 2330.TW')
    expect(stamp).to_contain_text('2026-12-30 09:24')
    expect(stamp).to_contain_text('行情落後約 20 分鐘')


def test_intraday_market_switch_isolates_holdings_and_polling(local_workspace, browser_page):
    from playwright.sync_api import expect
    from backend.services.portfolio import personal_assets
    from tests.portfolio.test_personal_assets import example

    personal_assets.import_google(example())
    page, url = browser_page
    # Wednesday in Taipei trading hours. A switch to the US must stop Taiwanese polling.
    now = datetime(2026, 12, 30, 10, tzinfo=ZoneInfo('Asia/Taipei'))
    page.clock.install(time=now)
    calls = []
    opportunities = []

    def quote(route):
        query = dict(parse_qsl(urlsplit(route.request.url).query))
        instrument = query['market'], query['symbol']
        calls.append(instrument)
        route.fulfill(json=session(now, *instrument))

    def reject_opportunities(route):
        opportunities.append(route.request.url)
        route.fulfill(status=503, json={})

    page.route('**/desk/opportunities*', reject_opportunities)
    page.route('**/market/intraday?*', quote)
    page.route('**/stocks/search?*', lambda route: route.fulfill(json=[]))
    page.route('**/personal-assets/research', lambda route: route.fulfill(status=503, json={}))
    # A fast response can paint the heading before React commits the resolved URL.
    # Observe each DOM change, including frames between Playwright assertions.
    page.add_init_script("""
        window.inconsistentTapeLinks = [];
        new MutationObserver(() => {
            const h = document.querySelector('.tape-main h1');
            if (!h) return;
            const symbol = h.textContent.trim().split(' ')[0];
            const market = symbol === 'QQQ' ? 'US' : 'TW';
            const nav = document.querySelector('nav[aria-label="主要功能"] a[aria-current="page"]');
            for (const target of [location.href, nav?.href]) {
                const query = new URL(target || '/', location.origin).searchParams;
                if (query.get('symbol') !== symbol || query.get('market') !== market) {
                    window.inconsistentTapeLinks.push([symbol, target]);
                }
            }
        }).observe(document, {subtree: true, childList: true, attributes: true});
    """)
    page.goto(url + '/research?view=intraday&market=TW&owner=CCC')
    markets = page.get_by_role('navigation', name='看盤市場')
    tape = page.locator('.tape')
    rows = tape.locator('.tape-rows').get_by_role('link')
    header = tape.locator('.tape-main > header')
    current = page.get_by_role('navigation', name='主要功能').get_by_role('link', name='盤中看盤')
    for step, market in enumerate(('TW', 'US', 'TW')):
        label, code, zone = ('台股', '0050', '台北') if market == 'TW' else ('美股', 'QQQ', '紐約')
        link = markets.get_by_role('link', name=label, exact=True)
        if step:
            link.click()
        expect(header.get_by_role('heading', name=code)).to_be_visible()
        expect(header).to_contain_text(zone + '時間')
        expect(rows).to_have_count(1)
        expect(rows).to_contain_text(code)
        expect(tape.get_by_text('今日機會')).to_have_count(0)
        for target in (page.url, current.get_attribute('href')):
            assert all(part in target for part in ('view=intraday', 'market=' + market, 'symbol=' + code))
        if market == 'TW':
            with page.expect_response('**/market/intraday?*', timeout=5000):
                page.clock.fast_forward(61_000)
        else:
            page.clock.fast_forward(61_000)
            expect(header).to_contain_text(zone + '時間')
        assert set(calls) == {(market, code)}
        assert page.evaluate('window.inconsistentTapeLinks') == []
        calls.clear()
    assert not opportunities


def test_watch_link_follows_symbol_page_market_and_group(local_workspace, browser_page):
    from playwright.sync_api import expect
    from backend.services.portfolio import personal_assets
    from tests.portfolio.test_personal_assets import example

    personal_assets.import_google(example())
    page, url = browser_page
    now = datetime(2026, 12, 30, 18, tzinfo=ZoneInfo('Asia/Taipei'))
    page.clock.set_fixed_time(now)
    calls = []
    watched = [dict(code=s, market='US', name=s) for s in ('ABC', 'DEF', 'GHI', 'JKL', 'MNO', 'BRK-B')]
    watched.append(dict(code='2454', market='TSEC', name='測試 2454'))

    def quote(route):
        query = dict(parse_qsl(urlsplit(route.request.url).query))
        instrument = query['market'], query['symbol']
        calls.append(instrument)
        route.fulfill(json=session(now, *instrument))

    page.route('**/market/intraday?*', quote)
    page.route('**/watchlist?*', lambda route: route.fulfill(json=watched))
    page.route('**/stocks/search?*', lambda route: route.fulfill(json=[]))
    page.set_viewport_size(dict(width=390, height=844))
    page.goto(url + '/research?view=intraday&market=US&symbol=BRK-B&owner=YA&group=watch')
    market = page.get_by_role('navigation', name='看盤市場')
    groups = page.get_by_role('group', name='看盤清單')
    active = page.locator('.tape-rows [aria-current=true]')
    header = page.locator('.tape-main header')
    expect(groups.get_by_role('button', name='關注')).to_have_attribute('aria-pressed', 'true')
    expect(active).to_contain_text('BRK-B')
    expect(header).to_contain_text('紐約時間')
    expect(page.locator('.tape-pager')).to_contain_text('2 / 2')
    expect(page.locator('.tape-rows').get_by_role('link', name='MNO')).to_contain_text('206.00')
    assert set(calls) == {('US', 'BRK-B'), ('US', 'MNO')}
    check_width(page)
    page.get_by_role('button', name='上一頁標的').click()
    page.locator('.tape-rows').get_by_role('link', name='GHI').click()
    expect(active).to_contain_text('GHI')
    assert all(x in page.url for x in ('symbol=GHI', 'owner=YA', 'group=watch'))
    market.get_by_role('link', name='台股').click()
    expect(active).to_contain_text('2454')
    expect(header).to_contain_text('台北時間')
    market.get_by_role('link', name='美股').click()
    expect(active).to_contain_text('GHI')
    expect(header).to_contain_text('紐約時間')
    assert {s for m, s in calls if m == 'TW'} == {'2454'}
    assert ('US', 'QQQ') not in calls
    groups.get_by_role('button', name='持股').click()
    expect(active).to_contain_text('QQQ')
    assert 'group=watch' not in page.url
    page.go_back()
    expect(active).to_contain_text('GHI')
    expect(groups.get_by_role('button', name='關注')).to_have_attribute('aria-pressed', 'true')

    # A market without any watched symbols must not silently query holdings.
    watched.clear()
    calls.clear()
    page.goto(url + '/research?view=intraday&market=TW&owner=YA&group=watch')
    manage = page.get_by_role('link', name='管理關注清單')
    expect(manage).to_be_visible()
    expect(page.locator('.tape-main')).to_have_count(0)
    market.get_by_role('link', name='美股').click()
    expect(manage).to_have_attribute('href', '/research?view=watchlist&owner=YA&watch_market=US')
    assert calls == []


def test_intraday_both_keeps_account_for_each_holding_plan(local_workspace, browser_page):
    from playwright.sync_api import expect
    from backend.services.portfolio import personal_assets
    from tests.portfolio.test_personal_assets import example

    personal_assets.import_google(example())
    page, url = browser_page
    now = datetime.now(ZoneInfo('America/New_York'))
    page.route('**/market/intraday?*', lambda r: r.fulfill(json=session(now, 'US', 'QQQ')))
    page.route('**/personal-assets/research', lambda r: r.fulfill(status=503, json={}))
    page.goto(url + '/investments?owner=both&account=CCC&detail=USD%3AQQQ')
    drawer = page.locator('.hd-drawer')
    for account in ['YA', 'CCC']:
        drawer.get_by_role('link', name='盤中看盤').click()
        expect(page.locator('.tape-plan')).to_have_count(2)
        assert 'owner=both' in page.url
        page.locator('.tape-plan').filter(has_text=account).get_by_role('link').click()
        expect(drawer.locator('#hd-title')).to_contain_text(account)
        assert dict(parse_qsl(urlsplit(page.url).query)) == {
            'owner': 'both', 'account': account, 'detail': 'USD:QQQ',
        }
