"""Local connector tests never open the user's Drive or launch a model."""
from contextlib import contextmanager
from decimal import Decimal
from io import BytesIO
import json
from types import SimpleNamespace

import pytest

from backend.integrations import google_sheets
from backend.services.portfolio import personal_assets as assets
from scripts import sync_personal_assets as sync_cli
from tests.portfolio.test_personal_assets import example

SHEET = 'fixture_sheet_for_local_test_only'


@pytest.fixture
def local_sheet(monkeypatch):
    source = assets.SNAPSHOT_PATH.with_name('sheet-source.json')
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text(json.dumps(dict(spreadsheet_id=SHEET)), encoding='utf-8')
    data = example()
    meta = dict(spreadsheetId=SHEET, modified_time=data['modified_time'], sheets=[
        dict(properties=dict(title=title, gridProperties=dict(rowCount=1000, columnCount=10)))
        for title in assets.RANGES
    ])
    calls = []

    def read(tool, params):
        calls.append((tool, params))
        return meta if tool == 'get_spreadsheet_metadata' else data

    @contextmanager
    def client():
        yield SimpleNamespace(read=read)

    monkeypatch.setattr(google_sheets, '_connection', client)
    monkeypatch.setattr('sys.argv', ['sync_personal_assets'])
    return data, meta, calls


def test_sync_two_accounts_tracks_zero_and_limits_calls(local_sheet, monkeypatch, capsys):
    data, meta, calls = local_sheet
    positions = data['valueRanges'][2]['values']
    positions.insert(2, ['甲', 'TWD', '2330', 40, 50, 2000])
    assert sync_cli.main() == 0
    assert [tool for tool, _ in calls] == ['get_spreadsheet_metadata', 'get_spreadsheet_ranges']
    fetch = calls[1][1]
    assert fetch['value_render_option'] == 'UNFORMATTED_VALUE'
    assert fetch['ranges'] == [dict(sheet_name=k, range=v) for k, v in assets.RANGES.items()]
    positions[2][4:] = [0, 0]
    assert sync_cli.main() == 0
    ccc, ya = [assets.read_assets()['snapshot']['summaries'][k] for k in assets.OWNERS]
    assert all(p['symbol'] != '2330' for p in ccc['positions'])
    assert next(p for p in ya['positions'] if p['symbol'] == '2330')['shares'] == 3
    event, = assets.share_history_view()['events']
    assert event['owner'] == 'CCC'
    assert (Decimal(event['before']), Decimal(event['after']), Decimal(event['delta'])) == (50, 0, -50)
    assert event['annotation'] == '待確認'
    monkeypatch.setattr('sys.argv', ['sync_personal_assets', '--status'])
    assert sync_cli.main() == 0 and len(calls) == 4
    output = capsys.readouterr().out
    assert not any(value in output for value in (SHEET, '2330', '銀行甲', 'QQQ'))


@pytest.mark.parametrize('error', ['wrong_sheet', 'missing_tab', 'changed', 'invalid_values', 'tiny_tab'])
def test_failure_never_replaces_last_good_snapshot(local_sheet, error):
    data, meta, calls = local_sheet
    assets.import_google(data)
    old = assets.SNAPSHOT_PATH.read_bytes()
    if error == 'wrong_sheet':
        meta['spreadsheetId'] = 'wrong'
    elif error == 'missing_tab':
        meta['sheets'].pop()
    elif error == 'tiny_tab':
        meta['sheets'][0]['properties']['gridProperties']['rowCount'] = 1
    elif error == 'changed':
        meta['modified_time'] = '2000-01-01T00:00:00Z'
    else:
        data['valueRanges'][2]['values'][2][4] = 'sensitive-value'
    assert sync_cli.main() == 1
    assert assets.SNAPSHOT_PATH.read_bytes() == old
    status = assets.SNAPSHOT_PATH.with_name('sheet-sync-status.json').read_text(encoding='utf-8')
    assert json.loads(status)['status'] == 'error'
    assert 'sensitive-value' not in status
    if error in ('missing_tab', 'wrong_sheet', 'tiny_tab'):
        assert len(calls) == 1


def test_rpc_allows_only_reads_and_never_starts_a_model_turn():
    def reply(i, result):
        return (json.dumps(dict(id=i, result=result)) + '\n').encode()

    pipe = SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(
        reply(1, {}) + b'{"method":"notification"}\n' + reply(2, {'thread': {'id': 'temp'}}) +
        reply(3, {'structuredContent': {'sheets': []}, 'isError': False})))
    client = google_sheets._Connector(pipe)
    client.start()
    assert client.read('get_spreadsheet_metadata', {}) == {'sheets': []}
    with pytest.raises(google_sheets.SheetReadError, match='unexpected_operation'):
        client.read('batch_update_spreadsheet', {})
    requests = [json.loads(line) for line in pipe.stdin.getvalue().splitlines()]
    assert [r['method'] for r in requests] == ['initialize', 'initialized', 'thread/start', 'mcpServer/tool/call']
    assert requests[2]['params']['ephemeral'] and requests[2]['params']['sandbox'] == 'read-only'
    assert requests[3]['params']['tool'] == 'google_drive.get_spreadsheet_metadata'


def test_rpc_never_approves_interactions():
    pipe = SimpleNamespace(stdin=BytesIO(), stdout=BytesIO(b'{"id":1,"method":"approval"}\n'))
    client = google_sheets._Connector(pipe)
    with pytest.raises(google_sheets.SheetReadError, match='interaction_required'):
        client.start()
    assert len(pipe.stdin.getvalue().splitlines()) == 1
