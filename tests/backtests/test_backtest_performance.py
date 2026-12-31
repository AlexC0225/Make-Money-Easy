from datetime import timedelta

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history, seed_legacy_backtest


def seed_drawdown_history():
    start, buy_date = seed_trend_entry_history()
    end = buy_date + timedelta(days=1)
    with get_session_factory()() as session:
        bar = session.query(DailyPrice).filter_by(trade_date=buy_date).one()
        session.query(DailyPrice).filter(DailyPrice.trade_date < start).update({
            'open_price': 80, 'high_price': 81, 'low_price': 79, 'close_price': 80})
        bar.close_price = 89
        bar.low_price = 88
        session.add(DailyPrice(
            stock_id=bar.stock_id, trade_date=end, open_price=95, close_price=94.5555555556,
            high_price=96, low_price=94, volume=100_000,
        ))
        session.commit()
    return start, end


def run_performance_backtest(client, start, end, **overrides):
    response = client.post('/api/v1/backtests/run', json={
        'code': '2330', 'strategy_name': 'sma200_trend',
        'start_date': start.isoformat(), 'end_date': end.isoformat(),
        'initial_cash': 1000, 'position_sizing_mode': 'cash_percent',
        'cash_allocation_pct': 100, **overrides,
    })
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize('portfolio', [False, True])
def test_performance_includes_initial_capital_and_explains_open_loss(client, portfolio):
    start, end = seed_drawdown_history()
    created = run_performance_backtest(client, start, end, portfolio_mode=portfolio)
    # Buy 9 at 100 + fee 1: cash 99. Close 89: equity 900.
    # Still hold 9, valued at 851: cash 99 + holdings 851 = 950.
    result = created['result']
    assert [point['equity'] for point in result['equity_curve']] == [1000, 1000, 900, 950]
    assert [trade['quantity'] for trade in result['trades']] == [9]
    assert result['final_cash'] == 99
    assert created['max_drawdown'] == .1
    report = result['performance']
    assert report['version'] == 1
    assert report['metrics']['total_return']['value'] == -.05
    assert report['metrics']['max_drawdown']['value'] == .1
    assert report['metrics']['win_rate']['value'] is None
    assert report['metrics']['profit_factor'] == {
        'value': None, 'status': 'no_closed_trades',
    }
    assert report['costs'] == {'fees': 1.0, 'taxes': 0.0, 'total': 1.0}
    assert report['realized_pnl'] == 0
    assert report['unrealized_pnl'] == -50
    assert report['closed_trade_count'] == 0
    assert report['open_positions'][0]['entry_cost'] == 901
    assert report['open_positions'][0]['unrealized_pnl'] == -50
    assert [point['drawdown'] for point in report['drawdown_curve']] == [0, 0, .1, .05]
    saved = client.get(f"/api/v1/backtests/{created['id']}").json()
    assert saved['result']['performance'] == report


@pytest.mark.parametrize('one_day', [False, True])
def test_undefined_metrics_are_null_with_explicit_states(client, one_day):
    start, end = seed_trend_entry_history()
    created = run_performance_backtest(client, start, start if one_day else end, initial_cash=100)
    metrics = created['result']['performance']['metrics']
    assert metrics['win_rate'] == {'value': None, 'status': 'no_trades'}
    assert metrics['profit_factor'] == {'value': None, 'status': 'no_trades'}
    assert metrics['sharpe_ratio'] == {
        'value': None, 'status': 'insufficient_sample' if one_day else 'no_trades',
    }
    assert created['win_rate'] is None
    assert created['profit_factor'] is None
    assert created['sharpe_ratio'] is None


@pytest.mark.parametrize('sell_price, expected_pnl, expected_factor, factor_status', [
    (110, 86, None, 'no_losses'),
    (95, -49, 0, 'ok'),
])
def test_closed_pnl_includes_both_fees_and_sell_tax(client, sell_price, expected_pnl, expected_factor, factor_status):
    start, end = seed_exit_history(sell_price)
    created = run_performance_backtest(client, start, end)
    report = created['result']['performance']
    assert report['closed_trade_count'] == 1
    assert report['realized_pnl'] == expected_pnl
    assert report['unrealized_pnl'] == 0
    assert report['costs'] == {'fees': 2, 'taxes': 2, 'total': 4}
    assert report['metrics']['profit_factor'] == {'value': expected_factor, 'status': factor_status}
    assert created['profit_factor'] == expected_factor
    assert created['win_rate'] == (1 if expected_pnl > 0 else 0)
    assert report['metrics']['sharpe_ratio']['status'] == 'ok'
    assert report['return_sample_count'] == 3
    if sell_price == 110:
        # Returns: 0, -.181, 267/819; population deviation, annualization sqrt(252).
        assert created['sharpe_ratio'] == pytest.approx(3.657537, abs=0.000001)


def seed_exit_history(sell_price=110):
    start, buy_date = seed_trend_entry_history()
    end = buy_date + timedelta(days=1)
    with get_session_factory()() as session:
        bar = session.query(DailyPrice).filter_by(trade_date=buy_date).one()
        bar.close_price, bar.low_price = 80, 79  # Below the 200-day average, so exit at the next open.
        session.add(DailyPrice(
            stock_id=bar.stock_id, trade_date=end, open_price=sell_price, close_price=sell_price,
            high_price=121, low_price=94, volume=100_000,
        ))
        session.commit()
    return start, end


def test_legacy_performance_is_unknown_without_rewriting_saved_values(client):
    seed_trend_entry_history()
    result_id = seed_legacy_backtest()
    saved = client.get(f'/api/v1/backtests/{result_id}').json()
    assert saved['performance_status'] == 'unknown'
    assert 'performance' not in saved['result']
    assert saved['result']['final_equity'] == 10_000


def test_portfolio_profit_factor_and_win_rate_include_winners_and_losers(client):
    start, buy_date = seed_trend_entry_history(('2330', '2317'))
    end = buy_date + timedelta(days=1)
    with get_session_factory()() as session:
        for bar in session.query(DailyPrice).filter_by(trade_date=buy_date):
            bar.close_price, bar.low_price = 80, 79
            sell_price = 110 if bar.stock.code == '2330' else 90
            session.add(DailyPrice(
                stock_id=bar.stock_id, trade_date=end, open_price=sell_price, close_price=sell_price,
                high_price=121, low_price=89, volume=100_000,
            ))
        session.commit()
    created = run_performance_backtest(client, start, end, code='2330,2317',
                                       initial_cash=200_284, position_sizing_mode='fixed_shares')
    report = created['result']['performance']
    assert created['win_rate'] == .5
    # Net winner 9372 / net loser 10540, after each leg's fees/tax.
    assert created['profit_factor'] == .889184
    assert report['costs']['total'] == 1168
    assert report['realized_pnl'] == -1168
    assert report['closed_trade_count'] == 2
    assert report['unrealized_pnl'] == 0


def test_zero_variance_is_not_a_zero_sharpe_score(client):
    start, end = seed_trend_entry_history()
    with get_session_factory()() as session:
        session.query(DailyPrice).filter_by(trade_date=end).one().close_price = 100.1111111111
        session.commit()
    created = run_performance_backtest(client, start, end)
    assert created['result']['trades']
    assert created['sharpe_ratio'] is None
    assert created['result']['performance']['metrics']['sharpe_ratio']['status'] == 'zero_variance'
