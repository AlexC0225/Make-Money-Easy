from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.models.portfolio import Position
from backend.db.models.strategy import StrategyRun
from backend.db.session import get_session_factory
from tests.trading.test_atomic_orders import prepare_buy
from tests.trading.test_automation_editing import update_payload
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_holding_monitoring import prepare_holdings
from tests.portfolio.test_member_portfolio import second_member
from tests.market.test_quote_freshness import quote_source
from tests.research.test_technical_workspace import TREND

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

ORIGINAL = 'connors_rsi2_long'
RUN = '/api/v1/strategies/run'
AUTOMATE = '/api/v1/jobs/run/automation'


def enter_and_switch(client, market_clock, quote_source):
    request = prepare_buy(client, market_clock, quote_source)
    first = client.post(RUN, json=request).json()
    assert first['execution']['status'] == 'APPLIED'
    path = f"/api/v1/strategies/automation/{request['user_id']}"
    config = client.get(path).json()
    updated = client.put(path, json=update_payload(config, strategy_name=TREND))
    assert updated.status_code == 200, updated.text
    return first, {**request, 'strategy_name': TREND}


def next_session(market_clock, quote_source):
    day = market_clock['now'].date()
    # RSI(2) exits above entry cost. The newly selected trend strategy would hold.
    with get_session_factory()() as db:
        db.add(DailyPrice(stock_id=db.query(Position).one().stock_id, trade_date=day,
                          open_price=100, high_price=106, low_price=99, close_price=105,
                          volume=2_000_000, turnover=210_000_000,
                          source_fetched_at=datetime.combine(day, time(18), ZoneInfo('Asia/Taipei'))))
        db.commit()
    market_clock['now'] += timedelta(days=3 if day.weekday() == 4 else 1)
    quote_source['payload']['timestamp'] = market_clock['now'].timestamp()
    quote_source['payload']['realtime']['latest_trade_price'] = '105'


def test_exit_uses_opening_strategy_after_switch_and_replays_before_and_after_close(client, market_clock, quote_source):
    opened, request = enter_and_switch(client, market_clock, quote_source)
    duplicate = client.post(RUN, json=request).json()
    assert duplicate['id'] == opened['id']
    assert duplicate['execution_identity']['disposition'] == 'replayed'
    next_session(market_clock, quote_source)
    # A research-only preview can still intentionally use a different strategy.
    preview = client.post(RUN, json={**request, 'execute_trade': False}).json()
    assert preview['strategy_name'] == TREND and preview['signal'] == 'HOLD'
    chart = client.get(f'/api/v1/technicals/2330?strategy_name={TREND}').json()
    assert chart['holding_strategy']['strategy_name'] == ORIGINAL
    # Refresh the provider cache for the next synthetic session.
    assert client.get('/api/v1/stocks/2330/quote?force_refresh=true').json()['executable']
    response = client.post(AUTOMATE)
    assert response.status_code == 200, response.text
    detail = response.json()['execution_details'][0]
    assert detail['strategy_name'] == ORIGINAL
    assert detail['holding_strategy']['source'] == 'entry'
    assert detail['assessment']['strategy_name'] == ORIGINAL
    assert '進場策略' in detail['assessment']['strategy_note']
    assert detail['signal'] == 'SELL' and detail['execution']['status'] == 'APPLIED', detail
    closed = client.get('/api/v1/portfolio/positions?include_closed=true').json()[0]
    assert closed['last_assessment'] == detail['assessment']
    assert closed['quantity'] == 0
    repeated = client.post(RUN, json=request).json()
    assert repeated['execution_identity']['disposition'] == 'replayed'
    assert repeated['strategy_name'] == ORIGINAL
    assert repeated['signal'] == 'SELL'
    assert len(client.get('/api/v1/portfolio/trades').json()) == 2


@pytest.mark.parametrize('damage', ['retired', 'version', 'implementation'])
def test_unknown_or_changed_entry_rules_require_review_and_do_not_sell(client, market_clock, quote_source, damage):
    first, request = enter_and_switch(client, market_clock, quote_source)
    next_session(market_clock, quote_source)
    with get_session_factory()() as db:
        source = db.get(StrategyRun, first['id'])
        if damage == 'retired':
            source.strategy_name = 'obsolete'
        elif damage == 'version':
            source.strategy_version = 'obsolete'
        else:
            source.snapshot_json = {**source.snapshot_json, 'entry_implementation': 'incompatible'}
        db.commit()
    checked = client.post(AUTOMATE).json()['execution_details'][0]
    assert checked['signal'] == 'BLOCKED'
    assert checked['assessment']['status'] == 'unevaluated'
    assert '人工評估' in checked['assessment']['reason']
    repeated = client.post(RUN, json=request).json()
    assert repeated['execution_identity']['disposition'] == 'retry'
    assert repeated['signal'] == 'BLOCKED'
    assert len(client.get('/api/v1/portfolio/trades').json()) == 1


def test_legacy_trade_without_implementation_uses_matching_saved_version(client, market_clock, quote_source):
    first, request = enter_and_switch(client, market_clock, quote_source)
    next_session(market_clock, quote_source)
    with get_session_factory()() as db:
        source = db.get(StrategyRun, first['id'])
        source.snapshot_json = {key: value for key, value in source.snapshot_json.items() if key != 'entry_implementation'}
        db.commit()
    result = client.post(RUN, json=request).json()
    assert result['strategy_name'] == ORIGINAL
    assert result['signal'] == 'SELL'
    assert result['snapshot']['holding_strategy']['source'] == 'entry'


def test_import_remains_on_plan_with_an_explicit_notice(client, market_clock, quote_source):
    prepare_holdings(client, market_clock, quote_source, entry_candidate=False)
    result = client.post(AUTOMATE).json()['execution_details'][0]
    assert result['signal'] == 'SELL'
    assert result['holding_strategy']['source'] == 'plan'
    assert '無法確認進場策略' in result['assessment']['strategy_note']


def test_wrong_owner_trade_cannot_select_or_reveal_another_members_strategy(client, market_clock, quote_source):
    _, request = enter_and_switch(client, market_clock, quote_source)
    with second_member(client)[0] as other:
        imported = other.post('/api/v1/portfolio/bootstrap', json={
            'username': 'second', 'email': 'second@example.com', 'initial_cash': 777_000,
            'available_cash': 677_000, 'positions': [
                {'code': '2330', 'quantity': 1000, 'avg_cost': 100, 'market_price': 100}],
        })
        assert imported.status_code == 200
        with get_session_factory()() as db:
            original = db.query(Position).filter_by(user_id=1).one()
            foreign = db.query(Position).filter_by(user_id=2).one()
            foreign.entry_trade_id = original.entry_trade_id
            db.commit()
        response = other.post(RUN, json={**request, 'user_id': 2}).json()
        assert response['signal'] == 'BLOCKED'
        assert '成交來源' in response['signal_reason']
        assert ORIGINAL not in str(response)
        assert other.get('/api/v1/portfolio/trades').json() == []
