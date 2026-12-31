"""Selection studies through the member API and the real queue consumer."""
from datetime import date, datetime, time, timedelta, timezone

import pytest
from sqlalchemy import delete, update

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.jobs.backtests import run_once
from tests.portfolio.test_member_portfolio import second_member

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

PATH = '/api/v1/strategy-validation'


def seed_validation():
    days = []
    day = date(2025, 1, 2)
    while len(days) < 207:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    with get_session_factory()() as db:
        for code in ('2317', '2330', '2308', '0050'):
            stock = Stock(code=code, market='TSEC', name=f'Stock {code}')
            db.add(stock)
            db.flush()
            # 2330 gets a higher entry score than 2317. 2308 fails liquidity. 0050 is an ETF.
            closes = [90] * 197 + [105, 100, 99 if code == '2317' else 100.1, 80, 109, 108, 107, 111, 113, 115]
            for i, (trade_date, close) in enumerate(zip(days, closes, strict=True)):
                db.add(DailyPrice(
                    stock_id=stock.id, trade_date=trade_date, close_price=close,
                    high_price=max(close, 100) + 1, low_price=min(close, 100) - 1,
                    open_price=100 if i == 200 else close,
                    volume=2_000_000, turnover=1 if code == '2308' or i == 200 else 200_000_000,
                    source_fetched_at=datetime.combine(trade_date, time(11), timezone.utc),
                ))
        db.commit()
    return dict(strategy_name='sma200_trend', start_date=days[199].isoformat(),
                split_date=days[203].isoformat(), end_date=days[-1].isoformat(), initial_cash=1_000_000,
                max_open_positions=1, cash_allocation_pct=50, slippage_bps=10), days


def validate(client, payload):
    request = client.post(PATH, json=payload)
    assert request.status_code == 202, request.text
    assert request.json()['status'] == 'queued'
    assert run_once()
    detail = client.get(f"{PATH}/{request.json()['id']}")
    assert detail.status_code == 200, detail.text
    return detail.json()


def test_daily_ranking_costs_exit_after_liquidity_loss_and_private_history(client):
    payload, days = seed_validation()
    job = validate(client, payload)
    assert job['status'] == 'succeeded', job
    report = job['result']
    assert report['universe']['count'] == 3
    policy = report['execution_policy']
    assert policy['currency'] == 'TWD' and policy['id'] == 'daily_rank_next_open_v1'
    assert policy['execution_timing'] == 'next_market_open' and policy['slippage_bps'] == 10
    assert '存活者' in report['universe']['notice']
    study, holdout = report['samples']
    assert study['days'][0]['liquid'] == 2
    assert [r['code'] for r in study['days'][0]['selected']] == ['2330', '2317']
    buy, sell = study['trades']
    assert buy['stock_code'] == sell['stock_code'] == '2330'
    assert buy['price'] == 100.1 and sell['price'] == 108.89
    assert buy['signal_date'] == payload['start_date']
    assert buy['date'] == days[200].isoformat()
    assert sell['date'] == days[201].isoformat()
    assert study['skipped_orders'][0]['reason_code'] == 'position_limit'
    assert study['performance']['closed_trade_count'] == 1
    assert study['performance']['costs']['total'] > 0 and study['slippage'] > 0
    assert study['benchmark']['invested_count'] == 3
    assert study['curve'][-1]['equity'] == pytest.approx(1_000_000 + sell['pnl'])
    assert holdout['curve'][0]['equity'] == 1_000_000
    assert holdout['days'][0]['date'] == payload['split_date']
    assert holdout['trades'] == []
    assert holdout['replay'] == {}
    assert list(study['replay']) == ['2330']
    assert [b['date'] for b in study['replay']['2330']] == [d.isoformat() for d in days[199:203]]
    assert client.get(PATH).json()[0]['id'] == job['id']
    assert client.get('/api/v1/portfolio/trades').json() == []
    assert client.get('/api/v1/backtests').json() == []
    with second_member(client)[0] as other:
        assert other.get(f"{PATH}/{job['id']}").status_code == 404
        assert other.get(PATH).json() == []


def test_continuous_study_uses_one_clock_and_freezes_candles_for_filled_positions(client):
    payload, days = seed_validation()
    split = validate(client, {**payload, 'split_date': days[201].isoformat()})['result']['samples']
    assert [len(segment['trades']) for segment in split] == [1, 0]
    assert split[0]['trades'][0]['side'] == 'BUY'
    assert split[1]['curve'][0]['equity'] == 1_000_000
    job = validate(client, {**payload, 'split_date': None})
    assert job['status'] == 'succeeded', job
    study, = job['result']['samples']
    assert study['label'] == '全期'
    assert [day['date'] for day in study['days']] == [d.isoformat() for d in days[199:]]
    assert [t['side'] for t in study['trades']] == ['BUY', 'SELL']
    assert [p['phase'] for p in study['curve']] == ['initial'] + ['close'] * 8
    assert study['curve'][-1]['equity'] == pytest.approx(payload['initial_cash'] + study['trades'][1]['pnl'])
    assert list(study['replay']) == ['2330']
    assert study['replay']['2330'][1] == dict(date=days[200].isoformat(), open=100, close=80, high=101, low=79,
                                              lines=[pytest.approx((196 * 90 + 105 + 100 + 100.1 + 80) / 200)])
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice))
        db.commit()
    saved = client.get(f"{PATH}/{job['id']}").json()['result']['samples'][0]
    assert saved['replay'] == study['replay']


def test_replay_uses_saved_candles_or_rebuilds_legacy_fills_from_current_confirmed_data(client, monkeypatch):
    from backend.db.models.strategy_validation import StrategyValidationJob
    from backend.services.market.trading_calendar_service import TradingCalendarService, TradingCalendarServiceError

    payload, dates = seed_validation()
    job = validate(client, payload)
    url = f"{PATH}/{job['id']}"
    chart = f'{url}/replay?sample=0'
    with get_session_factory()() as db:
        stock = db.query(Stock).filter_by(code='2330').one()
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock.id, DailyPrice.trade_date == dates[200])
                   .values(close_price=93))
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock.id, DailyPrice.trade_date == dates[202])
                   .values(source_fetched_at=None))
        db.commit()
    saved = job['result']['samples'][0]['replay']
    assert client.get(chart).json() == saved
    assert saved['2330'][1]['close'] == 80
    legacy = job['result']
    for sample in legacy['samples']:
        del sample['replay']
    with get_session_factory()() as db:
        db.get(StrategyValidationJob, job['id']).result = legacy
        db.commit()

    with second_member(client)[0] as other:
        assert other.get(chart).status_code == 404
    assert client.get(f'{url}/replay?sample=-1').status_code == 404
    assert client.get(f'{url}/replay?sample=2').status_code == 404
    assert client.get(f'{url}/replay?sample=1').json() == {}
    rebuilt = client.get(chart).json()
    assert list(rebuilt) == ['2330']
    assert [bar['date'] for bar in rebuilt['2330']] == [day.isoformat() for day in dates[199:202]]
    assert rebuilt['2330'][1]['close'] == 93
    assert rebuilt['2330'][1]['lines'][0] == pytest.approx(saved['2330'][1]['lines'][0] + 13 / 200)
    assert client.get(url).json()['result'] == legacy

    def unavailable(*args):
        raise TradingCalendarServiceError('network failure')

    with monkeypatch.context() as outage:
        outage.setattr(TradingCalendarService, 'is_trading_day', unavailable)
        failed = client.get(chart)
        assert failed.status_code == 409 and '交易日曆' in failed.json()['detail']
        assert client.get(url).json()['result'] == legacy
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice))
        db.commit()
    assert client.get(chart).status_code == 409


def test_no_future_leakage_or_order_rollover_after_a_missing_market_session(client):
    payload, days = seed_validation()
    before = validate(client, payload)['result']['samples'][0]
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date >= days[203]).values(close_price=44))
        db.commit()
    assert validate(client, payload)['result']['samples'][0] == before
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date == days[200]))
        db.commit()
    study = validate(client, payload)['result']['samples'][0]
    assert study['trades'] == []
    assert [o['reason_code'] for o in study['skipped_orders']] == ['missing_session'] * 2
    assert study['days'][1]['observed'] == 0
    assert study['days'][2]['ready'] == 0


def test_replay_coalesces_overlapping_context_and_carries_last_position_to_end(client):
    from tests.backtests.test_backtest_funds import seed_trend_entry_history

    changes = {21: 110, 22: 95, 24: 120, 26: 90, 57: 110}
    _, end = seed_trend_entry_history(closes=[changes.get(i, 100) for i in range(65)])
    payload = dict(strategy_name='donchian_20_10', start_date='2025-01-02', end_date=end.isoformat())
    study, = validate(client, payload)['result']['samples']
    dates = [day['date'] for day in study['days']]
    assert [trade['date'] for trade in study['trades']] == [dates[i] for i in (22, 23, 25, 27, 58)]
    assert [bar['date'] for bar in study['replay']['2330']] == dates[12:38] + dates[48:]


def test_empty_history_is_reported_without_fabricating_a_flat_track_record(client):
    payload, _ = seed_validation()
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice))
        db.commit()
    job = validate(client, payload)
    assert job['status'] == 'failed'
    assert '200' in job['progress'] and job['result'] is None


def test_unconfirmed_daily_prices_cannot_create_historical_shortlist_signals(client):
    payload, days = seed_validation()
    with get_session_factory()() as db:
        for code, stamp in [('2330', None), ('2317', datetime.combine(days[100], time(6), timezone.utc))]:
            stock = db.query(Stock).filter_by(code=code).one()
            db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock.id, DailyPrice.trade_date == days[100])
                       .values(source_fetched_at=stamp))
        db.commit()
    job = validate(client, payload)
    assert job['status'] == 'succeeded', job
    first = job['result']['samples'][0]['days'][0]
    assert first['ready'] == 1  # Only the illiquid stock has a confirmed warmup.
    assert first['selected'] == []


def test_validation_rejects_an_invalid_split_and_unlisted_explicit_codes(client):
    payload, _ = seed_validation()
    assert client.post(PATH, json={**payload, 'split_date': payload['start_date']}).status_code == 422
    assert client.post(PATH, json={**payload, 'split_date': None, 'end_date': payload['start_date']}).status_code == 422
    assert client.post(PATH, json={**payload, 'codes': ['0050']}).status_code == 400
    assert client.post(PATH, json={**payload, 'owner_id': 99}).status_code == 422
    assert client.post(PATH, json={**payload, 'slippage_bps': -1}).status_code == 422
    assert client.get(PATH).json() == []


def test_liquid_lower_rank_is_filled_after_an_exit_frees_the_slot(client):
    payload, days = seed_validation()
    with get_session_factory()() as db:
        code = db.query(Stock).filter_by(code='2317').one()
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == code.id, DailyPrice.trade_date == days[200])
                   .values(turnover=200_000_000, close_price=97, low_price=96))
        db.commit()
    study = validate(client, {**payload, 'codes': ['2330', '2317']})['result']['samples'][0]
    assert study['days'][1]['exits'] == ['2330']
    assert study['days'][1]['selected'][0]['code'] == '2317'
    assert [(trade['stock_code'], trade['side']) for trade in study['trades'] if trade['date'] == days[201].isoformat()] == [
        ('2330', 'SELL'), ('2317', 'BUY')]


@pytest.mark.parametrize('strategy,lines', [
    ('sma200_trend', [507]), ('donchian_20_10', [705, 685]), ('momentum_12_1', [664, 202]),
])
def test_classic_holdout_matches_live_research_entry_evidence(client, strategy, lines, monkeypatch):
    from zoneinfo import ZoneInfo
    from backend.services.market import daily_data_readiness
    from tests.research.test_technical_workspace import seed_pattern

    clock = {}
    split, end = seed_pattern(clock, strategy)
    monkeypatch.setattr(daily_data_readiness, 'market_now', lambda: clock['now'])
    candidate = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': strategy, 'codes': ['2330']}).json()['results'][0]
    clock['now'] = datetime.combine(end, time(18), ZoneInfo('Asia/Taipei'))
    job = validate(client, dict(codes=['2330'], strategy_name=strategy,
                               start_date=(split - timedelta(days=10)).isoformat(),
                               split_date=split.isoformat(), end_date=end.isoformat()))
    assert job['status'] == 'succeeded', job
    holdout = job['result']['samples'][1]
    assert holdout['days'][0]['selected'][0]['score'] == candidate['ranking']['score']
    assert holdout['trades'][0]['signal_date'] == split.isoformat()
    assert holdout['trades'][0]['date'] > split.isoformat()
    candles = holdout['replay']['2330']
    assert candles[0]['date'] == split.isoformat() and candles[-1]['date'] == end.isoformat()
    assert candles[0]['lines'] == lines


def test_missing_turnover_excludes_entries_but_keeps_price_exits_and_candles(client):
    payload, days = seed_validation()
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == days[200]).values(turnover=None))
        db.commit()
    study, later = validate(client, payload)['result']['samples']
    assert study['days'][1]['ready'] == 0 and study['days'][1]['selected'] == []
    assert study['days'][1]['exits'] == ['2330']
    assert study['days'][1]['unchecked_holdings'] == []
    assert [t['date'] for t in study['trades']] == [days[i].isoformat() for i in (200, 201)]
    assert study['replay']['2330'][1]['date'] == days[200].isoformat()
    assert study['replay']['2330'][1]['lines']
    assert later['ready_days'] == 0


def test_daily_volume_is_a_retrospective_warning_and_never_resizes_at_open(client):
    payload, days = seed_validation()
    baseline = validate(client, payload)['result']['samples'][0]
    assert baseline['volume_conflicts'] == baseline['benchmark']['volume_conflicts'] == 0
    with get_session_factory()() as db:
        db.execute(update(DailyPrice).where(DailyPrice.trade_date.in_(days[199:202])).values(volume=1))
        db.commit()
    study = validate(client, payload)['result']['samples'][0]
    assert study['volume_conflicts'] == 2
    assert study['benchmark']['volume_conflicts'] == 3
    assert study['curve'] == baseline['curve']
    assert study['trades'] == [dict(t, conflicting_day_volume=1) for t in baseline['trades']]
    assert client.get(PATH + '/evidence/sma200_trend').json() == {'evidence': None}


def test_equal_budget_retains_remainder_and_skipped_allocations(client):
    payload, days = seed_validation()
    with get_session_factory()() as db:
        stock = db.query(Stock).filter_by(code='2317').one()
        db.execute(update(DailyPrice).where(DailyPrice.trade_date == days[199], DailyPrice.stock_id == stock.id)
                   .values(open_price=500, high_price=500))
        db.commit()
    # Each of three stocks gets 200. One cannot be bought, two cost 101.1 with minimum fee.
    study = validate(client, dict(payload, initial_cash=600, slippage_bps=0))['result']['samples'][0]
    assert study['benchmark']['invested_count'] == 2
    assert study['benchmark']['unaffordable_count'] == 1
    assert study['benchmark']['remaining_cash'] == 397.8


def test_gap_blocks_exit_only_until_rolling_history_is_complete_again(client):
    from tests.research.test_technical_workspace import seed_pattern

    seed_pattern({})
    with get_session_factory()() as db:
        bars = db.query(DailyPrice).order_by(DailyPrice.trade_date).all()
        payload = dict(strategy_name='donchian_20_10', start_date=bars[65].trade_date.isoformat(),
                       split_date=bars[185].trade_date.isoformat(), end_date=bars[200].trade_date.isoformat())
        db.delete(bars[90])
        db.commit()
    study = validate(client, payload)['result']['samples'][0]
    assert study['trades'][0]['side'] == 'BUY'
    assert study['days'][-1]['ready'] == 1
    assert any(day['unchecked_holdings'] == ['2330'] for day in study['days'])
    assert study['days'][-1]['unchecked_holdings'] == []
    candles = {bar['date']: bar['lines'] for bar in study['replay']['2330']}
    assert study['days'][90 - 65]['date'] not in candles
    assert candles[study['days'][110 - 65]['date']] == []
    assert len(candles[study['days'][111 - 65]['date']]) == 2
    full, = validate(client, dict(payload, split_date=None))['result']['samples']
    evidence = client.get(PATH + '/evidence/donchian_20_10').json()['evidence']
    assert evidence['unchecked_days'] == sum(bool(day['unchecked_holdings']) for day in full['days']) > 0


def test_repeated_submission_is_private_and_does_not_duplicate_pending_work(client):
    payload, _ = seed_validation()
    initial = client.post(PATH, json=payload)
    repeated = client.post(PATH, json=payload)
    assert initial.status_code == repeated.status_code == 202
    assert repeated.json()['id'] == initial.json()['id']
    assert client.post(PATH, json={**payload, 'slippage_bps': 0}).status_code == 409
    assert len(client.get(PATH).json()) == 1
    with second_member(client)[0] as other:
        assert other.get(f"{PATH}/{initial.json()['id']}").status_code == 404
        assert other.get(PATH).json() == []
    assert run_once()
    assert client.post(PATH, json={**payload, 'slippage_bps': 0}).status_code == 202


def test_retired_rule_cannot_start_validation_or_be_substituted_for_a_queued_study(client):
    from backend.db.models.strategy_validation import StrategyValidationJob

    payload, _ = seed_validation()
    assert client.post(PATH, json={**payload, 'strategy_name': 'retired'}).status_code == 400
    queued = client.post(PATH, json=payload).json()
    with get_session_factory()() as db:
        row = db.get(StrategyValidationJob, queued['id'])
        row.request = dict(row.request, strategy_name='retired')
        db.commit()
    assert run_once()
    archived = client.get(f"{PATH}/{queued['id']}").json()
    assert archived['status'] == 'failed' and archived['result'] is None
    assert archived['request']['strategy_name'] == 'retired'
    assert not run_once()
    assert client.get('/api/v1/portfolio/trades').json() == []


def test_market_top20_is_frozen_before_personal_exclusions_and_holdings(client):
    import twstock

    codes = sorted(c for c, metadata in twstock.codes.items()
                   if metadata.type == '股票' and metadata.market == '上市')[:21]
    days = [date(2025, 1, 2) + timedelta(days=i) for i in range(110)]
    days = [d for d in days if d.weekday() < 5]
    with get_session_factory()() as db:
        for code in codes:
            stock = Stock(code=code, market='TSEC', name=code)
            db.add(stock)
            db.flush()
            for i, day in enumerate(days):
                close = 100 + i
                db.add(DailyPrice(stock_id=stock.id, trade_date=day, close_price=close, open_price=close,
                                  high_price=close + .5, low_price=close - 1, volume=2_000_000, turnover=200_000_000,
                                  source_fetched_at=datetime.combine(day, time(11), timezone.utc)))
        db.commit()
    payload = dict(strategy_name='donchian_20_10', start_date=days[64].isoformat(),
                   split_date=days[72].isoformat(), end_date=days[-1].isoformat(), use_exclusions=True)
    assert client.put('/api/v1/watchlist/exclusions/' + codes[0]).status_code == 204
    created = client.post(PATH, json=payload)
    assert created.status_code == 202, created.text
    # An edit after submission cannot change which exclusions the worker applies.
    assert client.delete('/api/v1/watchlist/exclusions/' + codes[0]).status_code == 204
    assert run_once()
    study = client.get(f"{PATH}/{created.json()['id']}").json()['result']['samples'][0]
    for day in study['days']:
        assert [s['code'] for s in day['selected']] == codes[:20]
        assert day['selected'][0]['blocked'] == 'excluded'
    assert study['days'][1]['selected'][1]['blocked'] == 'holding'
    assert all(t['stock_code'] not in {codes[0], codes[-1]} for t in study['trades'])


def test_unscheduled_closure_in_warmup_fetches_one_more_previous_session(client, monkeypatch):
    import requests
    from backend.services.market.trading_calendar_service import TradingCalendarService

    payload, days = seed_validation()
    # Each source reports the unexpected closure only in the market-wide session report.
    closed = days[10]
    with get_session_factory()() as db:
        db.execute(delete(DailyPrice).where(DailyPrice.trade_date == closed))
        for stock in db.query(Stock).all():
            db.add(DailyPrice(stock_id=stock.id, trade_date=date(2024, 12, 31),
                              open_price=90, close_price=90, high_price=91, low_price=89,
                              volume=2_000_000, turnover=180_000_000,
                              source_fetched_at=datetime(2024, 12, 31, 11, tzinfo=timezone.utc)))
        db.commit()
    original = requests.get

    def get(url, *args, **kwargs):
        response = original(url, *args, **kwargs)
        if url == TradingCalendarService.SESSIONS_API_URL:
            data = response.json()
            data['data'] = [row for row in data['data'] if row[0] != f'114/01/{closed.day:02d}']
            response.json = lambda: data
        return response

    monkeypatch.setattr(requests, 'get', get)
    report = validate(client, payload)['result']
    assert report['samples'][0]['first_ready'] == payload['start_date']
    assert report['samples'][0]['days'][0]['ready'] == 3
