"""Single-stock price references may only use local saved valuations."""
import pytest
from sqlalchemy import update

from backend.db.models.market_data import DailyPrice
from backend.db.models.stock import Stock
from backend.db.session import get_session_factory
from tests.accounts.test_local_mode import connect, workspace
from tests.backtests.test_backtest_funds import run_trend_backtest, seed_trend_entry_history


@pytest.mark.parametrize('codes', ['2330', '2330,2317'])
def test_reference_preserves_saved_result_and_uses_only_actual_closes(workspace, codes, monkeypatch):
    with connect() as client:
        start, end = seed_trend_entry_history(('2330', '2317', '0050'))
        study = run_trend_backtest(client, start, end, initial_cash=200_000, codes=codes)
        path = f"/api/v1/backtests/{study['id']}"
        with get_session_factory()() as db:
            etf = db.query(Stock).filter_by(code='0050').one()
            db.execute(update(DailyPrice).where(DailyPrice.stock_id == etf.id, DailyPrice.trade_date == start)
                       .values(open_price=98, low_price=98))
            db.commit()
        monkeypatch.setattr('requests.get', lambda *a, **kw: pytest.fail('Unexpected external request'))
        response = client.get(path + '/reference?symbol=0050')
        assert response.status_code == 200
        assert response.json()['values'] == [round(200_000 * 100 / 98, 2)] * 2
        assert '本機' in response.json()['source']
        assert client.get(path).json()['result'] == study['result']
        assert client.get(path + '/reference?symbol=2330').status_code == 422
        assert client.get('/api/v1/backtests/99999/reference?symbol=0050').status_code == 404


def test_reference_rejects_password_only_access_even_to_own_study(client):
    start, end = seed_trend_entry_history()
    study = run_trend_backtest(client, start, end, initial_cash=200_000)
    path = f"/api/v1/backtests/{study['id']}"
    assert client.get(path).status_code == 200
    assert client.get(path + '/reference?symbol=0050').status_code == 403
