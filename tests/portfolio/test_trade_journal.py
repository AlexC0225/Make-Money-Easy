from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock
from tests.portfolio.test_member_portfolio import second_member

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def save_decision(client, market_clock, choice='follow'):
    _, end = seed_trend_entry_history()
    market_clock['now'] = datetime.combine(end, time(19), ZoneInfo('Asia/Taipei'))
    batch = client.post('/api/v1/strategies/candidate-batches',
                        json={'strategy_name': 'sma200_trend', 'codes': ['2330']}).json()
    assert batch['shortlist']['codes'] == ['2330']
    payload = dict(batch_id=batch['id'], code='2330', choice=choice, rationale='檢查是否如期反彈')
    response = client.post('/api/v1/trade-journal', json=payload)
    assert response.status_code == 201, response.text
    assert response.json()['system']['state'] == 'pending'
    return payload, response.json()['id']


def after_signal(clock):
    with get_session_factory()() as db:
        stock_id = db.query(DailyPrice).first().stock_id
        # Enter at the 10th's open. Its close falls below SMA200, scheduling a sale on the 13th.
        for day, opening, close in [(10, 98, 90), (13, 103, 104)]:
            clock['now'] = datetime(2025, 10, day, 19, tzinfo=ZoneInfo('Asia/Taipei'))
            db.add(DailyPrice(stock_id=stock_id, trade_date=clock['now'].date(), open_price=opening,
                              high_price=max(opening, close) + 1, low_price=min(opening, close) - 1,
                              close_price=close, volume=2000000,
                              turnover=200000000, source_fetched_at=clock['now'].astimezone(timezone.utc)))
        db.commit()


def test_follow_decision_and_own_fills_are_private_and_compared_with_independent_next_open(client, market_clock):
    payload, decision = save_decision(client, market_clock)
    url = f'/api/v1/trade-journal/{decision}/fills'
    assert client.post('/api/v1/trade-journal', json=payload).status_code == 409
    after_signal(market_clock)
    buy = dict(side='BUY', price=99, trade_date='2025-10-10', note='手動確認')
    with second_member(client)[0] as member:
        assert member.get('/api/v1/trade-journal').json() == []
        assert member.post(url, json=buy).status_code == 404
    assert client.get('/api/v1/trade-journal').json()[0]['fills'] == []
    assert client.post(url, json={**buy, 'trade_date':'2025-10-14'}).status_code == 422
    assert client.post(url, json=buy).status_code == 200
    assert client.post(url, json=buy).status_code == 409
    assert client.post(url, json=dict(side='SELL', price=102, trade_date='2025-10-13', note='提前出場')).status_code == 200
    row, = client.get('/api/v1/trade-journal').json()
    assert row['system']['entry_price'] == 98 and row['system']['exit_price'] == 103
    assert row['system']['state'] == 'closed'
    assert row['system']['exit_day'] == '2025-10-13'
    assert row['personal']['gross_return'] == round(102 / 99 - 1, 6)
    assert row['rationale'] == '檢查是否如期反彈'
    assert row['strategy_name'] == 'sma200_trend'
    assert client.get('/api/v1/backtests').json() == []


def test_skipping_a_candidate_does_not_stop_its_rule_or_create_a_personal_fill(client, market_clock):
    _, decision = save_decision(client, market_clock, choice='skip')
    after_signal(market_clock)
    row, = client.get('/api/v1/trade-journal').json()
    assert row['system']['state'] == 'closed'
    assert row['personal']['state'] == 'skip'
    assert row['personal']['gross_return'] is None
    assert client.post(f'/api/v1/trade-journal/{decision}/fills',
                       json=dict(side='BUY', price=99, trade_date='2025-10-10')).status_code == 409
    assert client.get('/api/v1/trade-journal').json()[0]['fills'] == []


def append_session(clock, day, opening, closing):
    clock['now'] = datetime(2025, 10, day, 19, tzinfo=ZoneInfo('Asia/Taipei'))
    with get_session_factory()() as db:
        db.add(DailyPrice(stock_id=db.query(DailyPrice).first().stock_id,
                          trade_date=clock['now'].date(), open_price=opening,
                          high_price=max(opening, closing), low_price=min(opening, closing),
                          close_price=closing, volume=2000000, turnover=200000000,
                          source_fetched_at=clock['now'].astimezone(timezone.utc)))
        db.commit()


@pytest.mark.parametrize('failure', [{'volume': 0}, {'trading_status': 'suspended'}, {'open_price': None}])
def test_unfilled_exit_is_reassessed_at_close_without_rolling_the_order(client, market_clock, failure):
    save_decision(client, market_clock)
    after_signal(market_clock)
    with get_session_factory()() as db:
        # The 10th triggered an exit. The 13th could not fill and its close cancels that signal.
        db.query(DailyPrice).filter_by(trade_date=date(2025, 10, 13)).update(
            {**failure, 'close_price': 97, 'low_price': 96})
        db.commit()
    append_session(market_clock, 14, 105, 90)
    system = client.get('/api/v1/trade-journal').json()[0]['system']
    assert system['state'] == 'exit_pending' and system['entry_price'] == 98
    assert system['exit_day'] is None and system['through'] == '2025-10-14'
    append_session(market_clock, 15, 107, 106)
    system = client.get('/api/v1/trade-journal').json()[0]['system']
    assert system['exit_price'] == 107 and system['exit_day'] == '2025-10-15'


def test_unfilled_entry_never_moves_to_a_later_open(client, market_clock):
    save_decision(client, market_clock)
    after_signal(market_clock)
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=date(2025, 10, 10)).update({'volume': 0})
        db.commit()
    system = client.get('/api/v1/trade-journal').json()[0]['system']
    assert system['state'] == 'blocked' and system['entry_price'] is None


def test_missing_session_preserves_last_confirmed_entry_and_never_fakes_a_sale(client, market_clock):
    save_decision(client, market_clock)
    after_signal(market_clock)
    with get_session_factory()() as db:
        db.query(DailyPrice).filter_by(trade_date=date(2025, 10, 13)).delete()
        db.commit()
    append_session(market_clock, 14, 105, 104)
    system = client.get('/api/v1/trade-journal').json()[0]['system']
    assert system['state'] == 'blocked' and '2025-10-13' in system['reason']
    assert system['entry_price'] == 98 and system['mark'] == 90 and system['exit_price'] is None


def test_journal_rejects_preopen_tiny_and_confirmed_closed_day_fills(client, market_clock, monkeypatch):
    import requests
    from backend.services.market.trading_calendar_service import TradingCalendarService

    _, decision = save_decision(client, market_clock)
    url = f'/api/v1/trade-journal/{decision}/fills'
    buy = dict(side='BUY', price=99, trade_date='2025-10-10')
    market_clock['now'] = datetime(2025, 10, 10, 8, 59, tzinfo=ZoneInfo('Asia/Taipei'))
    assert client.post(url, json=dict(buy, trade_date='2025-10-09')).status_code == 422
    assert client.post(url, json=dict(buy, trade_date='2025-10-13')).status_code == 422
    assert client.post(url, json=buy).status_code == 422
    market_clock['now'] = datetime(2025, 10, 13, 9, tzinfo=ZoneInfo('Asia/Taipei'))
    assert client.post(url, json=dict(buy, side='SELL')).status_code == 409
    original = requests.get

    def get(url, *args, **kwargs):
        response = original(url, *args, **kwargs)
        if url == TradingCalendarService.SESSIONS_API_URL:
            data = response.json()
            data['data'] = [row for row in data['data'] if row[0] != '114/10/10']
            response.json = lambda: data
        return response

    monkeypatch.setattr(requests, 'get', get)
    assert client.post(url, json=buy).status_code == 422
    today = {**buy, 'trade_date': '2025-10-13'}
    assert client.post(url, json={**today, 'price': 1e-310}).status_code == 422
    assert client.get('/api/v1/trade-journal').json()[0]['fills'] == []
    assert client.post(url, json=today).status_code == 200


def test_damaged_snapshot_is_rejected_and_an_old_broken_entry_does_not_break_the_journal(client, market_clock):
    from backend.db.models.candidate_batch import CandidateBatch
    from backend.db.models.trade_decision import TradeDecision

    payload, decision = save_decision(client, market_clock)
    another = client.post('/api/v1/strategies/candidate-batches',
                          json={'strategy_name': 'sma200_trend', 'codes': ['2330']}).json()
    with get_session_factory()() as db:
        batch = db.query(CandidateBatch).filter_by(id=another['id']).one()
        batch.snapshot_json = {k: v for k, v in batch.snapshot_json.items() if k != 'strategy'}
        item = db.get(TradeDecision, decision)
        item.evidence = {k: v for k, v in item.evidence.items() if k not in {'rules', 'manifest'}}
        item.fills = [dict(side='BUY', trade_date='2025-10-10', price=1e-310),
                      dict(side='SELL', trade_date='2025-10-13', price=101)]
        db.commit()
    assert client.post('/api/v1/trade-journal', json={**payload, 'batch_id': another['id']}).status_code == 422
    after_signal(market_clock)
    row, = client.get('/api/v1/trade-journal').json()
    assert row['system']['state'] == 'blocked'
    assert row['personal']['gross_return'] is None
    assert row['rules'] == [] and row['rationale'] == payload['rationale']
