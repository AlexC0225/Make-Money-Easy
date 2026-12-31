"""End-to-end checks for the five synthetic sheets from the acceptance specification."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
import json

import pytest

from backend.services.portfolio import personal_assets as assets
from scripts import sync_personal_assets as sync
from tests.accounts.test_local_mode import connect, workspace
from tests.portfolio.test_personal_assets import example, workbook, URL
from tests.portfolio.test_sheet_sync import local_sheet, SHEET


def five_sheets():
    """F-A. Use only the worksheet names and headers from the common import fixture."""
    data = example()
    cash, cash_ya, ccc, ya, _ = [r['values'] for r in data['valueRanges']]
    cash[2:] = [['甲', 'TWD', 10000, -1000, 9000], ['乙', 'USD', 100, 0, 100], ['合計台幣']]
    cash_ya[2:] = [['甲', 'TWD', 6000, 0, 6000], ['合計台幣']]
    ccc[2:] = [['甲', 'TWD', '0050', 50, 60, 3000], ['乙', 'TWD', '0050', 50, 40, 2000],
               ['乙', 'USD', 'AAPL', 100, 1.25, 125], ['合計台幣']]
    ya[2:] = [['甲', 'TWD', '0050', 50, 20, 1000], ['合計台幣']]
    return data


def test_workbook_totals_and_failed_replacements(workspace):
    with connect() as client:
        assert client.get(URL).json()['snapshot'] is None
        ledger = client.get('/api/v1/portfolio').json()
        response = client.post(URL + '/import', content=workbook(five_sheets()))
        assert response.status_code == 200
        snapshot = client.get(URL).json()['snapshot']
        assert snapshot['source'] == 'xlsx' and snapshot['sheet_modified_at'] is None
        a, b = [snapshot['summaries'][owner] for owner in ('CCC', 'YA')]
        assert [a[k] for k in ('cash_twd', 'tw_stocks_twd', 'us_stocks_twd', 'total_twd')] == [12200, 5000, 4000, 21200]
        assert [a['cash_ratio'], a['usd_ratio']] == pytest.approx([12200 / 21200, 7200 / 21200])
        assert b['total_twd'] == 7000
        assert a['cash']['TWD'] + b['cash']['TWD'] == 15000 and a['cash']['USD'] + b['cash']['USD'] == 100
        baseline = assets.SNAPSHOT_PATH.read_bytes()

        def reject(content, status):
            assert client.post(URL + '/import', content=content).status_code == status
            assert client.get(URL).json()['snapshot'] == snapshot
            assert client.get(URL + '/history').json()['count'] == 1
            assert assets.SNAPSHOT_PATH.read_bytes() == baseline

        for issue in ('no_total', 'negative', 'inconsistent', 'zero_rate'):
            data = five_sheets()
            cash, _, _, ya, fx = [r['values'] for r in data['valueRanges']]
            cash[2][2:] = [20000, -1000, 19000]
            if issue == 'no_total':
                ya.pop()
            elif issue == 'negative':
                ya[2][4:] = [-1, -50]
            elif issue == 'inconsistent':
                ya[2][4] = 0
            else:
                fx[1][0] = 0
            reject(workbook(data), 422)
        reject(b'x' * 5242880, 422)
        reject(b'x' * 5242881, 413)
        assert client.get('/api/v1/portfolio').json() == ledger


@pytest.mark.parametrize('sheet,base', [(0, 9000), (2, 3000)])
@pytest.mark.parametrize('cents', [1, 2])
def test_settlement_and_valuation_tolerance(sheet, base, cents):
    data = five_sheets()
    assets.import_google(data)
    baseline = assets.SNAPSHOT_PATH.read_bytes()
    data['valueRanges'][2]['values'][2][2] = 50
    data['valueRanges'][sheet]['values'][2][-1] = base + cents / 100
    if cents == 2:
        with pytest.raises(assets.AssetError):
            assets.import_google(data)
        assert assets.SNAPSHOT_PATH.read_bytes() == baseline
    else:
        row = assets.import_google(data)['snapshot']['summaries']['CCC']
        assert row['cash']['TWD'] == (9000.01 if sheet == 0 else 9000)
        assert row['tw_stocks_twd'] == 5000
        assert {s['symbol']: s['shares'] for s in row['positions']} == {'0050': 100, 'AAPL': 1.25}


@pytest.mark.parametrize('seconds,accepted', [(-7200, False), (300, True), (301, False)])
def test_clock_skew_and_version_across_xlsx(monkeypatch, seconds, accepted):
    now = datetime(2026, 12, 31, 6, tzinfo=timezone.utc)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz)

    monkeypatch.setattr(assets, 'datetime', Clock)
    data = five_sheets()
    data['modified_time'] = (now - timedelta(hours=1)).isoformat()
    assets.import_google(data)
    assets.import_xlsx(workbook(data))
    baseline = assets.SNAPSHOT_PATH.read_bytes()
    data['modified_time'] = (now + timedelta(seconds=seconds)).isoformat()
    if accepted:
        assets.import_google(data)
    else:
        with pytest.raises(assets.AssetError):
            assets.import_google(data)
        assert assets.SNAPSHOT_PATH.read_bytes() == baseline
    assert len(assets.read_share_history()) == 2 + int(accepted)


def test_five_sheet_sync_status_recovery(workspace, local_sheet, monkeypatch):
    data, meta, calls = local_sheet
    data['valueRanges'] = five_sheets()['valueRanges']
    assert sync.main() == 0
    assert [name for name, _ in calls] == ['get_spreadsheet_metadata', 'get_spreadsheet_ranges']
    assert calls[1][1]['value_render_option'] == 'UNFORMATTED_VALUE'
    assert calls[1][1]['ranges'] == [dict(sheet_name=k, range=v) for k, v in assets.RANGES.items()]
    initial = assets.SNAPSHOT_PATH.read_bytes()
    with monkeypatch.context() as m:
        m.setattr('sys.argv', ['sync_personal_assets', '--status'])
        assert sync.main() == 0 and len(calls) == 2
        assert assets.SNAPSHOT_PATH.read_bytes() == initial
    with connect() as client:
        baseline = client.get(URL).json()['snapshot']
        data['modified_time'] = datetime.now(timezone.utc).isoformat()
        assert sync.main() == 1
        failed = client.get(URL)
        assert failed.json()['snapshot'] == baseline
        assert failed.json()['sync']['failed'] and failed.json()['sync']['status'] == 'error'
        assert SHEET not in failed.text and set(failed.json()['sync']) == {'status', 'failed', 'checked_at'}
        meta['modified_time'] = data['modified_time']
        assert sync.main() == 0
        assert not client.get(URL).json()['sync']['failed']
        assert client.get(URL + '/history').json()['count'] == 2


def test_history_keeps_zero_distinct_from_unknown(workspace):
    with connect() as client:
        for quantity in (100, 0, None, 40, 40):
            data = five_sheets()
            ccc = data['valueRanges'][2]['values']
            if quantity is None:
                del ccc[2:4]
            elif quantity != 100:
                ccc[2][4:] = [0, 0]
                ccc[3][4:] = [quantity, quantity * 50]
            assets.import_google(data)
        history = client.get(URL + '/history').json()
        assert history['count'] == 5
        events = list(reversed(history['events']))
        assert [(r['before'], r['after'], r['delta']) for r in events] == [
            ('100', '0', '-100'), ('0', None, None), (None, '40', None)]
        assert all(r['owner'] == 'CCC' and r['symbol'] == '0050' for r in events)
        assert all(k not in json.dumps(history) for k in ('cash', 'price', 'value_twd'))
        assert '_share_history' not in client.get(URL).text


def test_xlsx_concurrent_writers_and_interrupted_replace(monkeypatch):
    assets.import_xlsx(workbook(five_sheets()))

    def upload(shares):
        data = five_sheets()
        data['valueRanges'][3]['values'][2][4:] = [shares, shares * 50]
        return assets.import_xlsx(workbook(data))['snapshot']['imported_at']

    with ThreadPoolExecutor(max_workers=2) as pool:
        times = list(pool.map(upload, (25, 30)))
    history = assets.read_share_history()
    assert len(history) == 3 and sorted(times) == sorted(r['imported_at'] for r in history[1:])
    assert sorted(int(r['positions']['YA'][0]['shares']) for r in history) == [20, 25, 30]
    current = assets.read_assets()['snapshot']
    assert Decimal(history[-1]['positions']['YA'][0]['shares']) == current['summaries']['YA']['positions'][0]['shares']
    baseline = assets.SNAPSHOT_PATH.read_bytes()

    def fail(self, dest):
        raise OSError('before replace')

    with monkeypatch.context() as patch:
        patch.setattr(Path, 'replace', fail)
        with pytest.raises(OSError, match='before replace'):
            upload(55)
    assert assets.SNAPSHOT_PATH.read_bytes() == baseline
    assert list(assets.SNAPSHOT_PATH.parent.iterdir()) == [assets.SNAPSHOT_PATH]
    upload(55)
    assert len(assets.read_share_history()) == 4


def test_seed_five_sheet_baseline_once():
    data = five_sheets()
    baseline = assets.import_google(data)['snapshot']
    assets.SNAPSHOT_PATH.write_text(json.dumps(baseline), encoding='utf8')
    before = assets.SNAPSHOT_PATH.read_bytes()
    assert assets.read_assets()['snapshot'] == baseline
    assert assets.SNAPSHOT_PATH.read_bytes() == before
    assert assets.seed_share_history() and not assets.seed_share_history()
    data['valueRanges'][2]['values'][2][4:] = [62, 3100]
    assets.import_google(data)
    old, new = assets.read_share_history()
    assert old['imported_at'] == baseline['imported_at']
    assert [e['delta'] for e in assets.share_changes(old, new)] == [2]
