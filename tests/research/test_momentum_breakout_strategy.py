from datetime import date, datetime, time, timedelta, timezone

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from backend.strategies.classic import STRATEGIES


def _build_momentum_prices() -> list[DailyPrice]:
    prices: list[DailyPrice] = []
    trade_date = date(2025, 1, 2)

    for offset in range(150):
        while trade_date.weekday() >= 5:
            trade_date += timedelta(days=1)
        if offset < 120:
            close_price = 50.0 + (offset * 0.4)
            volume = 200_000
        elif offset == 141:
            close_price = 95.0
            volume = 300_000
        elif offset == 120:
            close_price = 100.0
            volume = 450_000
        else:
            close_price = 100.5 + ((offset - 121) * 0.25)
            volume = 230_000

        prices.append(
            DailyPrice(
                trade_date=trade_date,
                source_fetched_at=datetime.combine(trade_date, time(10), timezone.utc),
                open_price=close_price - 0.5,
                high_price=close_price + 1.5,
                low_price=close_price - 1.5,
                close_price=close_price,
                volume=volume,
                turnover=close_price * volume,
                transaction_count=5_000 + offset,
            )
        )
        trade_date += timedelta(days=1)

    return prices


def _seed_momentum_stock() -> tuple[list[DailyPrice], str]:
    session = get_session_factory()()
    try:
        stock = Stock(code="2454", name="MomentumTest", market="TSEC", industry="Electronics", is_active=True)
        session.add(stock)
        session.flush()

        prices = _build_momentum_prices()
        for item in prices:
            item.stock_id = stock.id
            session.add(item)

        session.commit()
        return prices, stock.code
    finally:
        session.close()


def test_channel_breakout_generates_buy_signal():
    strategy = STRATEGIES['donchian_20_10']
    prices = _build_momentum_prices()

    signal = strategy.evaluate(prices[:121])

    assert signal.strategy_name == "donchian_20_10"
    assert signal.signal == "BUY"
    assert signal.snapshot['trigger'] == max(day.high_price for day in prices[100:120])
    assert signal.snapshot['structure_level'] == min(day.low_price for day in prices[110:120])


def test_channel_exit_only_when_close_falls_below_prior_ten_lows():
    strategy = STRATEGIES['donchian_20_10']
    prices = _build_momentum_prices()
    entry_bar = prices[121]

    signal = strategy.evaluate(
        prices[:142],
        position_context={
            "quantity": 1000,
            "entry_price": float(entry_bar.open_price),
            "entry_date": entry_bar.trade_date,
        },
    )

    assert signal.signal == "SELL"
    assert signal.reason == strategy.exit_rule
    prices[141].close_price = signal.snapshot['structure_level']
    assert strategy.evaluate(prices[:142], {'quantity': 1000}).signal == 'HOLD'


def test_channel_breakout_backtest_executes_on_next_open(client):
    prices, code = _seed_momentum_stock()

    response = client.post(
        "/api/v1/backtests/run",
        json={
            "code": code,
            "strategy_name": "donchian_20_10",
            "start_date": prices[0].trade_date.isoformat(),
            "end_date": prices[-1].trade_date.isoformat(),
            "initial_cash": 1_000_000,
            "lot_size": 1000,
        },
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["strategy_name"] == "donchian_20_10"

    trades = payload["result"]["trades"]
    assert trades[0]["side"] == "BUY"
    assert trades[0]["date"] == prices[121].trade_date.isoformat()
    assert trades[1]["side"] == "SELL"
    assert trades[1]["date"] == prices[142].trade_date.isoformat()


def test_channel_breakout_rejects_a_weekend_bar(client):
    prices, code = _seed_momentum_stock()
    friday = next(bar for bar in prices[30:] if bar.trade_date.weekday() == 4)
    with get_session_factory()() as db:
        db.get(DailyPrice, friday.id).trade_date = friday.trade_date + timedelta(days=1)
        db.commit()
    response = client.post('/api/v1/backtests/run', json={
        'code': code, 'strategy_name': 'donchian_20_10',
        'start_date': prices[20].trade_date.isoformat(),
        'end_date': prices[-1].trade_date.isoformat(), 'initial_cash': 1_000_000,
    })
    assert response.status_code == 400
    assert '交易日曆以外' in response.json()['detail']
