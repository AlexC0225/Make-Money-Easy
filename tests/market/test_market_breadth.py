from datetime import datetime, time
from zoneinfo import ZoneInfo

import pytest

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.backtests.test_backtest_funds import seed_trend_entry_history
from tests.market.test_daily_data_readiness import market_clock

pytestmark = pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)


def test_market_breadth_compares_only_confirmed_prices_for_matching_days_and_ordinary_shares(client, market_clock):
    previous, end = seed_trend_entry_history(('2330', '2317', '2454', '0050'))
    market_clock['now'] = datetime.combine(end, time(19), ZoneInfo('Asia/Taipei'))
    with get_session_factory()() as db:
        for code, closing in (('2317', 102), ('2330', 99), ('2454', None)):
            stock = db.query(Stock).filter_by(code=code).one()
            bar = db.query(DailyPrice).filter_by(stock_id=stock.id, trade_date=end).one()
            if closing:
                bar.close_price = closing
                bar.high_price = max(closing, bar.high_price)
            else:
                bar.source_fetched_at = None
        db.commit()
    response = client.get('/api/v1/market/breadth')
    assert response.status_code == 200, response.text
    data = response.json()
    assert data['total'] == 3
    assert data['as_of'] == end.isoformat() and data['previous'] == previous.isoformat()
    assert (data['up'], data['flat'], data['down']) == (1, 0, 1)
    assert data['compared'] == 2 and data['ma20_count'] == 2 and data['above_ma20'] == 2
    assert data['industries'][0]['count'] == 2
    assert data['industries'][0]['median_return'] == .005
    market_clock['now'] = market_clock['now'].replace(hour=12)
    assert client.get('/api/v1/market/breadth').json()['as_of'] == previous.isoformat()
