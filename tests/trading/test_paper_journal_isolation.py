"""Exercise one symbol in three independent records using only fixture assets."""
import pytest

from backend.services.portfolio import personal_assets
from tests.backtests.test_personal_capital import snapshot
from tests.market.test_daily_data_readiness import market_clock
from tests.market.test_quote_freshness import quote_source
from tests.trading.test_atomic_orders import prepare_buy


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_sheet_paper_ledger_and_manual_journal_never_write_to_one_another(client, market_clock, quote_source):
    sheet = snapshot()
    portfolio = '/api/v1/portfolio'
    journal = '/api/v1/trade-journal'
    request = prepare_buy(client, market_clock, quote_source)
    response = client.post(portfolio + '/bootstrap', json={
        'username': 'researcher', 'email': 'researcher@example.com',
        'initial_cash': 200_000, 'available_cash': 200_000, 'positions': [],
    })
    assert response.status_code == 200, response.text
    assert client.post('/api/v1/strategies/run', json=request).json()['execution']['status'] == 'APPLIED'

    def ledger():
        return {key: client.get(portfolio + key).json() for key in ('', '/positions', '/orders', '/trades')}

    original = ledger()
    assert original['']['available_cash'] == 99_858
    order, = original['/orders']
    trade, = original['/trades']
    assert order['status'] == 'FILLED' and order['filled_quantity'] == 1000
    assert trade['stock_code'] == '2330' and trade['fill_price'] == 100 and trade['fee'] == 142
    assert client.get(journal).json() == []
    assert personal_assets.read_assets()['snapshot'] == sheet

    batch = client.post('/api/v1/strategies/candidate-batches', json={
        'strategy_name': 'sma200_trend', 'codes': ['2330'],
    })
    assert batch.status_code == 201, batch.text
    decision = client.post(journal, json={
        'batch_id': batch.json()['id'], 'code': '2330', 'choice': 'follow', 'rationale': '獨立紀錄',
    })
    assert decision.status_code == 201, decision.text
    fill = client.post(f"{journal}/{decision.json()['id']}/fills", json={
        'side': 'BUY', 'price': 99, 'trade_date': market_clock['now'].date().isoformat(), 'note': '手動登錄',
    })
    assert fill.status_code == 200, fill.text
    saved, = client.get(journal).json()
    assert saved['fills'][0]['price'] == 99
    assert ledger() == original
    assert personal_assets.read_assets()['snapshot'] == sheet

    assert snapshot(twd=200_000) != sheet
    assert ledger() == original
    assert client.get(journal).json() == [saved]
