from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import func, select, update

from backend.db.models.candidate_prices import CandidatePriceSlice
from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_rsi_entry_history
from tests.market.test_daily_data_readiness import market_clock

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)

def test_large_batch_keeps_full_source_price_history_with_shared_slices(client, market_clock):
    codes = ['2330', '2317'] + [str(7000 + n) for n in range(20)]
    _, end = seed_rsi_entry_history(codes)
    market_clock['now'] = datetime.combine(end, datetime.min.time(), ZoneInfo('Asia/Taipei')).replace(hour=18)
    path = '/api/v1/strategies/candidate-batches'
    request = {'codes': codes, 'strategy_name': 'connors_rsi2_long'}
    batch = client.post(path, json=request).json()
    first = path + '/' + batch['id']
    with get_session_factory()() as db:
        count = db.scalar(select(func.count()).select_from(CandidatePriceSlice))
        assert 0 < count < len(codes)  # Identical bars share the same price blocks.
    snapshot = client.get(first + '/snapshot').json()
    single = client.post(path, json={**request, 'codes': ['2330']}).json()
    inline = client.get(f"{path}/{single['id']}/snapshot").json()
    assert snapshot['market']['2330'] == inline['market']['2330']
    assert len(snapshot['market']['2330']['prices']) == 201
    repeat = client.post(path, json=request).json()
    assert repeat['data_version'] == batch['data_version']
    listed = client.get(path).json()
    assert listed[-1] == {key: value for key, value in batch.items() if key != 'results'}
    assert client.get(first).json()['current_validity']['2330']['usable']
    with get_session_factory()() as db:
        assert db.scalar(select(func.count()).select_from(CandidatePriceSlice)) == count
        stock_id = db.scalar(select(Stock.id).where(Stock.code == '2330'))
        db.execute(update(DailyPrice).where(DailyPrice.stock_id == stock_id).values(close_price=9999))
        db.commit()
    assert client.get(first + '/snapshot').json() == snapshot
    current = client.get(first).json()['current_validity']
    assert not current['2330']['usable'] and current['2317']['usable']
    source = client.get(first + '/backtest-context?code=2330').json()
    assert source['unavailable_reason'] is None
    prices = snapshot['market']['2330']['prices']
    response = client.post('/api/v1/backtests/run', json={
        'code': '2330', 'source_candidate_batch_id': batch['id'],
        'strategy_name': request['strategy_name'],
        'start_date': prices[-2]['trade_date'], 'end_date': prices[-1]['trade_date'],
        'initial_cash': 200_000, 'position_sizing_mode': 'fixed_shares', 'lot_size': 1000,
    })
    assert response.status_code == 201, response.text
    assert response.json()['result']['trades'][0]['price'] == 100
    with get_session_factory()() as db:
        db.execute(update(CandidatePriceSlice).values(compressed_prices=b'bad price block'))
        db.commit()
    assert client.get(first + '/backtest-context?code=2330').json()['unavailable_reason']
    assert not client.get(first).json()['current_validity']['2317']['usable']
    assert client.get(first + '/snapshot').status_code == 409
