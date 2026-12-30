from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from io import BytesIO
import json
from multiprocessing import get_context
from pathlib import Path

import pytest
from openpyxl import Workbook

from backend.services.portfolio import personal_assets as assets
from tests.accounts.test_local_mode import workspace, connect

URL = '/api/v1/personal-assets'


def example():
    cash = ['銀行', '幣別', '金額', '支出', '結算']
    holdings = ['銀行', '幣別', '股票', '單價', '持有數量', '金額']
    rows = {
        'CCC 現金': [[], cash, ['銀行甲', 'TWD', 120, -20, 100], ['銀行乙', 'USD', 10, -1, 9]],
        'YA 現金': [[], cash, ['銀行甲', 'TWD', 130, -10, 120], ['銀行乙', 'USD', 2, '', '']],
        'CCC 證券': [['CCC'], holdings, ['甲', 'TWD', '0050', 25, 4, 100], ['甲', 'USD', 'QQQ', 100, 0.12543, 12.543]],
        'YA 證券': [['YA'], holdings, ['甲', 'TWD', 2330, 40, 1, 40], ['乙', 'TWD', '2330', 40, 2, 80],
                  ['甲', 'USD', 'QQQ', 100, 0.2, 20], ['乙', 'USD', 'OLD', '#N/A', 0, 0]],
        '匯率': [['USD/TWD'], [32]],
    }
    ranges = []
    for title, values in rows.items():
        if title != '匯率':
            # Deliberately adjusted subtotals and an unrelated footer must never become holdings.
            values.extend([['台幣資產'], ['美金資產'], ['合計台幣', '', '', '', '', -1234], ['現金水位']])
        ranges.append({'range': f"'{title}'!{assets.RANGES[title]}", 'values': values})
    return {'valueRanges': ranges, 'modified_time': (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()}


def workbook(data):
    book = Workbook()
    book.remove(book.active)
    for item in data['valueRanges']:
        ws = book.create_sheet(item['range'].split('!')[0].strip("'"))
        for row in item['values']:
            ws.append(row)
    stream = BytesIO()
    book.save(stream)
    return stream.getvalue()


def test_separate_portfolios_ignore_adjusted_subtotals_and_only_group_within_owner():
    data = example()
    assets.import_google(data)
    result = assets.read_assets()
    assert result['stale'] is False
    snapshot = result['snapshot']
    assert snapshot['source'] == 'google_sheets'
    assert list(snapshot['summaries']) == ['CCC', 'YA']
    ccc, ya = snapshot['summaries'].values()
    assert ccc['cash'] == {'TWD': 100, 'USD': 9}
    assert ya['cash_twd'] == 184
    assert ya['cash_ratio'] == pytest.approx(184 / (184 + 120 + 640))
    assert ccc['total_twd'] == pytest.approx(388 + 100 + 12.543 * 32)
    assert ccc['usd_ratio'] == pytest.approx((9 + 12.543) * 32 / ccc['total_twd'])
    assert [item['symbol'] for item in ccc['positions']] == ['QQQ', '0050']
    assert [item['symbol'] for item in ya['positions']] == ['QQQ', '2330']
    assert ccc['positions'][0]['owners'] == ['CCC']
    assert ya['positions'][0]['owners'] == ['YA']
    assert ccc['positions'][0]['shares'] == pytest.approx(0.12543)
    assert ya['positions'][0]['shares'] == pytest.approx(0.2)
    assert ya['positions'][1]['shares'] == 3
    assert 'combined' not in assets.SNAPSHOT_PATH.read_text('utf-8')
    assert '銀行甲' not in json.dumps(json.loads(assets.SNAPSHOT_PATH.read_text('utf-8')), ensure_ascii=False)
    assets.import_google(data)
    assert assets.read_assets()['snapshot']['summaries'] == snapshot['summaries']


@pytest.mark.parametrize('problem', ['missing', 'stale', 'wrong_owner', 'bad_fx', 'currency', 'bad_price',
                                     'negative', 'wrong_cash', 'subtotal', 'incomplete', 'mismatch'])
def test_partial_or_inconsistent_source_keeps_last_good_snapshot(problem):
    data = example()
    assets.import_google(data)
    old = assets.SNAPSHOT_PATH.read_bytes()
    rows = [item['values'] for item in data['valueRanges']]
    if problem == 'missing':
        data['valueRanges'].pop(0)
    elif problem == 'stale':
        data['modified_time'] = '1999-01-01T00:00:00Z'
    elif problem == 'wrong_owner':
        rows[2][0][0] = 'YA'
    elif problem == 'bad_fx':
        rows[4][1][0] = '#N/A'
    elif problem == 'currency':
        rows[0][2][1] = 'EUR'
    elif problem == 'bad_price':
        rows[3][3][3] = ''
    elif problem == 'negative':
        rows[2][2][4] = -1
    elif problem == 'wrong_cash':
        rows[0][2][4] = 900
    elif problem == 'subtotal':
        rows[2][-2][0] = '欄位異動'
    elif problem == 'incomplete':
        rows[3][2][4] = ''
    else:
        rows[2][3][5] = 19
    with pytest.raises(assets.AssetError):
        assets.import_google(data)
    assert old == assets.SNAPSHOT_PATH.read_bytes()


def test_old_sheet_is_stale_even_when_recently_imported():
    data = example()
    data['modified_time'] = '2020-01-01T00:00:00Z'
    assets.import_google(data)
    assert assets.read_assets()['stale']


def test_share_history_is_private_and_retains_each_successful_sync():
    data = example()
    assets.import_google(data)
    assets.import_google(data)
    result = assets.import_xlsx(workbook(data))
    assert '_share_history' not in result['snapshot']
    assert result == assets.read_assets()
    history = assets.read_share_history()
    assert len(history) == 3
    first, second, third = history
    assert first['sheet_modified_at'] == second['sheet_modified_at'] == data['modified_time']
    assert third['sheet_modified_at'] is None
    assert third['imported_at'] == result['snapshot']['imported_at']
    assert assets.share_changes(first, second) == assets.share_changes(second, third) == []
    for point in history:
        assert set(point) == {'imported_at', 'sheet_modified_at', 'positions'}
        assert set(point['positions']) == {'CCC', 'YA'}
        assert all(set(row) == {'currency', 'symbol', 'shares'}
                   for rows in point['positions'].values() for row in rows)
    assert first['positions']['CCC'] == [
        dict(currency='TWD', symbol='0050', shares='4'), dict(currency='USD', symbol='QQQ', shares='0.12543')]
    assert first['positions']['YA'] == [
        dict(currency='TWD', symbol='2330', shares='3'), dict(currency='USD', symbol='QQQ', shares='0.2'),
        dict(currency='USD', symbol='OLD', shares='0')]
    data['modified_time'] = '2020-01-01T00:00:00Z'
    with pytest.raises(assets.AssetError, match='較舊'):
        assets.import_google(data)
    assert assets.read_share_history() == history


def test_share_changes_keep_zeros_and_do_not_guess_missing_quantities():
    data = example()
    assets.import_google(data)
    ccc = data['valueRanges'][2]['values']
    ccc[2][3:] = ['#N/A', 0, 0]
    ccc[3][4:] = ['0.125430000123456789', 12.543]
    ya = data['valueRanges'][3]['values']
    ya.pop(4)  # A missing row gives no evidence of a sale.
    ya.insert(2, ['丙', 'TWD', '2330', '#N/A', 0, 0])
    ya.insert(3, ['丙', 'TWD', '0050', 30, 2, 60])
    assets.import_google(data)
    changes = assets.share_changes(*assets.read_share_history())
    assert changes == [
        dict(owner='CCC', currency='TWD', symbol='0050', before=4, after=0, delta=-4),
        dict(owner='CCC', currency='USD', symbol='QQQ', before=Decimal('0.12543'),
             after=Decimal('0.125430000123456789'), delta=Decimal('0.000000000123456789')),
        dict(owner='YA', currency='TWD', symbol='0050', before=None, after=2, delta=None),
        dict(owner='YA', currency='USD', symbol='QQQ', before=Decimal('0.2'), after=None, delta=None)]
    assert [p['symbol'] for p in assets.read_assets()['snapshot']['summaries']['CCC']['positions']] == ['QQQ']


@pytest.mark.parametrize('explicit', [False, True])
def test_legacy_baseline_is_preserved_once_before_the_next_import(explicit):
    assert not assets.seed_share_history()
    old = assets.import_google(example())
    legacy = json.dumps(old['snapshot']).encode()
    assets.SNAPSHOT_PATH.write_bytes(legacy)
    assert assets.read_assets() == old
    assert len(assets.read_share_history()) == 1
    assert assets.SNAPSHOT_PATH.read_bytes() == legacy
    if explicit:
        assert assets.seed_share_history()
        assert not assets.seed_share_history()
        assert assets.read_assets() == old
    data = example()
    data['valueRanges'][2]['values'][2][4:] = [6, 150]
    assets.import_google(data)
    first, second = assets.read_share_history()
    assert first['imported_at'] == old['snapshot']['imported_at']
    assert first['sheet_modified_at'] == old['snapshot']['sheet_modified_at']
    assert next(c for c in assets.share_changes(first, second) if c['symbol'] == '0050')['delta'] == 2
    assert not assets.seed_share_history()


def test_failed_commit_leaves_history_and_current_snapshot_unchanged(monkeypatch):
    assets.import_google(example())
    old = assets.SNAPSHOT_PATH.read_bytes()

    def interrupt(self, target):
        raise OSError('interrupted')

    with monkeypatch.context() as patched:
        patched.setattr(Path, 'replace', interrupt)
        with pytest.raises(OSError, match='interrupted'):
            assets.import_google(example())
    assert list(assets.SNAPSHOT_PATH.parent.iterdir()) == [assets.SNAPSHOT_PATH]
    assert assets.SNAPSHOT_PATH.read_bytes() == old
    assets.import_google(example())
    assert len(assets.read_share_history()) == 2


def _sync_in_process(path, data):
    assets.SNAPSHOT_PATH = path
    return [assets.import_google(data)['snapshot']['imported_at'] for _ in range(5)]


def test_simultaneous_writers_do_not_lose_observations():
    data = example()
    with ProcessPoolExecutor(max_workers=2, mp_context=get_context('spawn')) as executor:
        futures = [executor.submit(_sync_in_process, assets.SNAPSHOT_PATH, data) for _ in range(2)]
        times = [stamp for future in futures for stamp in future.result(timeout=40)]
    assert sorted(point['imported_at'] for point in assets.read_share_history()) == sorted(times)


@pytest.mark.parametrize('database_url', ['sqlite', 'postgresql'], indirect=True)
def test_local_only_xlsx_reader_is_atomic_and_does_not_touch_the_simulation(workspace):
    with connect() as client:
        assert client.get(URL).json() == {'snapshot': None, 'stale': False}
        before = client.get('/api/v1/portfolio').json()
        response = client.post(URL + '/import', content=workbook(example()))
        assert response.status_code == 200, response.text
        assert response.json()['snapshot']['source'] == 'xlsx'
        assert '_share_history' not in response.json()['snapshot']
        assert client.post(URL + '/import', content=b'not a workbook').status_code == 422
        assert client.post(URL + '/import', content=b'X' * (assets.MAX_FILE_BYTES + 1)).status_code == 413
        assert client.get(URL).json() == response.json()
        assert client.get('/api/v1/portfolio').json() == before
        assert client.get('/api/v1/portfolio/positions').json() == []
        assert client.get(URL).headers['cache-control'] == 'no-store'
    with connect(peer='192.0.2.30') as remote:
        assert remote.get(URL).status_code == 401
        assert remote.get(URL + '/history').status_code == 401
        assert remote.put(URL + '/history/annotation', json={}).status_code == 401


def test_even_password_admin_cannot_open_local_finances_in_shared_mode(client):
    assert client.get(URL).status_code == 403
    assert client.post(URL + '/import', content=workbook(example())).status_code == 403
    assert client.get(URL + '/history').status_code == 403
    assert client.put(URL + '/history/annotation', json={}).status_code == 403


def test_local_share_history_reports_observations_and_keeps_annotations_separate(workspace):
    history_url = URL + '/history'
    annotation_url = history_url + '/annotation'
    with connect() as client:
        assert client.get(history_url).json() == dict(
            count=0, baseline=None, latest_at=None, sheet_modified_at=None, events=[])
        data = example()
        first = assets.import_google(data)['snapshot']
        response = client.get(history_url)
        assert response.headers['cache-control'] == 'no-store'
        baseline = response.json()
        assert baseline['count'] == 1 and baseline['events'] == []
        assert baseline['baseline']['imported_at'] == first['imported_at']
        assert baseline['sheet_modified_at'] == first['sheet_modified_at']
        assert all(value not in response.text for value in ('cash', 'price', 'total_twd', '銀行甲', 'value_twd'))

        data['valueRanges'][2]['values'][3][4:] = ['0.125430000123456789', 12.543]
        data['valueRanges'][3]['values'].pop(4)
        latest = assets.import_google(data)['snapshot']
        change, missing = client.get(history_url).json()['events']
        assert change['symbol'] == missing['symbol'] == 'QQQ'
        assert change['owner'] == 'CCC' and missing['owner'] == 'YA'
        assert change['previous_at'] == first['imported_at']
        assert change['imported_at'] == latest['imported_at']
        assert change['before'] == '0.12543' and change['delta'] == '0.000000000123456789'
        assert missing['after'] is None and missing['delta'] is None
        assert change['annotation'] == missing['annotation'] == '待確認'
        original = assets.SNAPSHOT_PATH.read_bytes()
        payload = dict(id=change['id'], expected='待確認', annotation='移轉')
        assert client.put(annotation_url, json={**payload, 'id': 'unknown'}).status_code == 409
        assert client.put(annotation_url, json={**payload, 'annotation': 'invalid'}).status_code == 422
        assert client.put(annotation_url, json=payload).json() == dict(id=change['id'], annotation='移轉')
        assert client.put(annotation_url, json={**payload, 'annotation': '買進'}).status_code == 409
        assert original == assets.SNAPSHOT_PATH.read_bytes()
        assert client.get('/api/v1/portfolio/positions').json() == []
        assets.import_google(data)
        view = client.get(history_url).json()
        assert view['count'] == 3
        assert [row['annotation'] for row in view['events']] == ['移轉', '待確認']
        assert client.put(annotation_url, json=dict(id=change['id'], expected='移轉', annotation='待確認')).is_success
        assert client.get(history_url).json()['events'][0]['annotation'] == '待確認'
