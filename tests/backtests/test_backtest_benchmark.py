import pytest

from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history


pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_result_retains_equal_weight_benchmark_with_fees_cash_and_drawdown(client):
    from backend.db.models.market_data import DailyPrice
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    start, end = seed_trend_entry_history(('2330', '2317'))
    with get_session_factory()() as db:
        stock = db.query(Stock).filter_by(code='2330').one()
        db.query(DailyPrice).filter_by(stock_id=stock.id, trade_date=end).update({
            'open_price': 80, 'high_price': 81, 'low_price': 79, 'close_price': 80,
        })
        db.commit()
    result = run_trend_backtest(client, start, end, initial_cash=200_000, codes='2330,2317')
    benchmark = result['result']['benchmark']
    assert benchmark['policy']['id'] == 'initial_equal_weight_buy_and_hold_v1'
    assert benchmark['policy']['stock_codes'] == ['2330', '2317']
    assert benchmark['policy']['allocation_per_stock'] == 100_000
    assert benchmark['policy']['entry_date'] == start.isoformat()
    assert benchmark['data_version'] == result['data_version']
    assert [(row['stock_code'], row['quantity'], row['price'], row['date']) for row in benchmark['trades']] == [
        ('2330', 998, 100, start.isoformat()), ('2317', 998, 100, start.isoformat()),
    ]
    # Each 100,000 allocation pays 99,800 + floor(99,800 * 0.001425) = 99,942.
    assert [trade['fee'] for trade in benchmark['trades']] == [142, 142]
    assert benchmark['final_cash'] == 116
    assert [point['equity'] for point in benchmark['equity_curve']] == [200_000, 199_716, 179_756]
    assert benchmark['final_equity'] == 179_756
    assert benchmark['performance']['costs'] == {'fees': 284, 'taxes': 0, 'total': 284}
    assert benchmark['performance']['metrics']['max_drawdown'] == {'value': 0.10122, 'status': 'ok'}
    assert len(benchmark['open_positions']) == 2
    with get_session_factory()() as db:
        db.query(DailyPrice).update({'open_price': 1, 'high_price': 1, 'low_price': 1, 'close_price': 1})
        db.commit()
    assert client.get(f"/api/v1/backtests/{result['id']}").json()['result']['benchmark'] == benchmark
    assert client.get('/api/v1/portfolio/trades').json() == []


@pytest.mark.parametrize('initial_cash,quantity,final_cash,fees', [(200, 0, 200, 0), (202, 1, 0, 2)])
def test_each_equal_allocation_reserves_the_minimum_fee_without_borrowing_other_budgets(client, initial_cash, quantity, final_cash, fees):
    start, end = seed_trend_entry_history(('2330', '2317'))
    result = run_trend_backtest(client, start, end, initial_cash=initial_cash, codes='2330,2317')['result']['benchmark']
    assert [row['quantity'] for row in result['trades']] == ([quantity, quantity] if quantity else [])
    assert result['final_cash'] == final_cash
    assert result['performance']['costs']['total'] == fees
    assert result['final_equity'] == initial_cash - fees


@pytest.mark.parametrize('unavailable', ['missing_open', 'late_warmup'])
def test_unfilled_initial_allocation_remains_cash_without_delayed_entry(client, unavailable):
    from backend.db.models.market_data import DailyPrice
    from backend.db.models.stock import Stock
    from backend.db.session import get_session_factory

    start, end = seed_trend_entry_history(('2330', '2317'))
    with get_session_factory()() as db:
        stock = db.query(Stock).filter_by(code='2317').one()
        if unavailable == 'missing_open':
            db.query(DailyPrice).filter_by(stock_id=stock.id, trade_date=start).update({'open_price': None})
        else:
            first = db.query(DailyPrice).filter_by(stock_id=stock.id).order_by(DailyPrice.trade_date).first()
            db.delete(first)
        db.commit()
    result = run_trend_backtest(client, start, end, initial_cash=200_000, codes='2330,2317')['result']['benchmark']
    assert [(row['stock_code'], row['date']) for row in result['trades']] == [('2330', start.isoformat())]
    assert result['final_cash'] == 100_058
    assert result['final_equity'] == 199_858
    assert [(row['stock_code'], row['reason_code']) for row in result['skipped_orders']] == [
        ('2317', 'missing_open_price' if unavailable == 'missing_open' else 'outside_effective_interval'),
    ]
