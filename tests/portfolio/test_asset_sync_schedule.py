"""Check the Windows task definition in memory. Never access the host's task store."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import subprocess
import sys
from zoneinfo import ZoneInfo

import pytest

from backend.integrations import google_sheets
from backend.services.portfolio import personal_assets as assets
from scripts import sync_personal_assets as sync
from tests.portfolio.test_personal_assets import workbook
from tests.portfolio.test_sheet_sync import local_sheet, SHEET  # noqa: F401
from tests.portfolio.test_workbook_contracts import five_sheets


TAIPEI = ZoneInfo('Asia/Taipei')


@pytest.mark.skipif(sys.platform != 'win32', reason='Windows ScheduledTasks cmdlets required')
def test_windows_schedule_definition_without_registration(tmp_path, record_property):
    root = Path(__file__).resolve().parents[2]
    source = (root / 'scripts/install_asset_sync.ps1').read_text(encoding='utf-8')
    test_root = tmp_path / 'synthetic MME'
    (test_root / 'scripts').mkdir(parents=True)
    config = test_root / 'data/private/sheet-source.json'
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({'spreadsheet_id': SHEET}), encoding='utf-8')

    # Replace the only two task-store operations *before* starting PowerShell.
    # Leave New-ScheduledTask* intact to get real CIM objects and time conversion.
    for name, fake in (('Get-ScheduledTask', 'Get-TestTask'), ('Register-ScheduledTask', 'Register-TestTask')):
        assert source.count(name) == 1
        source = source.replace(name, fake)
    assert not re.search(r'(?i)\b(?!New-)\w+-ScheduledTask\w*\b', source)
    source = source.replace('$PSScriptRoot', "(Join-Path (Get-Location).Path 'scripts')")
    script = r"""
$ErrorActionPreference = 'Stop'
if ((Get-TimeZone).Id -ne 'Taipei Standard Time') { exit 42 }
$script:task = $null
$script:registrations = 0
function Get-TestTask {
    param($TaskName, $TaskPath, $ErrorAction)
    if ($script:task -and $script:task.name -eq $TaskName -and $script:task.path -eq $TaskPath) {
        return $script:task
    }
}
function Register-TestTask {
    param($TaskName, $TaskPath, $Action, $Trigger, $Settings, $Principal, $Description)
    $script:registrations++
    $script:task = @{
        name = $TaskName
        path = $TaskPath
        command = [IO.Path]::GetFileName($Action.Execute)
        arguments = $Action.Arguments
        isolated = $Action.WorkingDirectory -eq (Get-Location).Path
        level = $Principal.RunLevel.ToString()
        logon = $Principal.LogonType.ToString()
        start = $Trigger.StartBoundary
        daily = $Trigger.DaysInterval
        network = $Settings.RunOnlyIfNetworkAvailable
        catchup = $Settings.StartWhenAvailable
        instances = $Settings.MultipleInstances.ToString()
        restarts = $Settings.RestartCount
        interval = $Settings.RestartInterval
        timeout = $Settings.ExecutionTimeLimit
    }
}
function Invoke-TestInstall {
""" + source + r"""
}
Invoke-TestInstall
try {
    Invoke-TestInstall
    throw 'unexpected overwrite'
} catch {
    if ($_.Exception.Message -notlike 'This task name already exists.*') { throw }
}
$script:task.registrations = $script:registrations
$script:task | ConvertTo-Json -Compress
"""
    child = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
        cwd=test_root, capture_output=True, timeout=40, creationflags=subprocess.CREATE_NO_WINDOW,
    )
    if child.returncode == 42:
        pytest.skip('Installer requires Taipei Standard Time. The host time zone was left unchanged.')
    assert child.returncode == 0, child.stderr
    definition = json.loads(child.stdout)
    record_property('schedule_definition', json.dumps(definition, sort_keys=True))
    start = datetime.fromisoformat(definition.pop('start')).astimezone(TAIPEI)
    assert (start.hour, start.minute, start.second) == (22, 0, 0)
    assert definition == {
        'name': 'MME-Personal-Assets', 'path': '\\', 'command': 'pythonw.exe',
        'arguments': '-m scripts.sync_personal_assets', 'isolated': True,
        'logon': 'Interactive', 'level': 'Limited', 'daily': 1, 'network': True, 'catchup': True,
        'instances': 'IgnoreNew', 'restarts': 2, 'interval': 'PT10M', 'timeout': 'PT5M',
        'registrations': 1,
    }


def test_sync_failure_and_next_attempt_status(local_sheet, monkeypatch, capsys, record_property):
    data, _, calls = local_sheet
    data['valueRanges'] = five_sheets()['valueRanges']
    assets.import_xlsx(workbook(data))
    initial = assets.SNAPSHOT_PATH.read_bytes()
    history = assets.read_share_history()
    check_time = datetime.now(TAIPEI).replace(hour=22, minute=0, second=0, microsecond=0)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return check_time.astimezone(tz)

    def unavailable():
        raise google_sheets.SheetReadError('connector_unavailable')

    def verify_status(exit_code):
        result = json.loads(capsys.readouterr().out)
        with monkeypatch.context() as context:
            context.setattr(sys, 'argv', ['sync_personal_assets', '--status'])
            before = (len(calls), assets.SNAPSHOT_PATH.read_bytes())
            assert sync.main() == exit_code
            assert json.loads(capsys.readouterr().out) == result
            assert before == (len(calls), assets.SNAPSHOT_PATH.read_bytes())
        checked = datetime.fromisoformat(result['checked_at'])
        assert checked.utcoffset() == timedelta(0)
        assert checked.astimezone(TAIPEI) == check_time
        record_property(result['status'], json.dumps({
            'utc': result['checked_at'], 'taipei': check_time.isoformat(),
            'exit_code': exit_code, 'snapshot_changed': initial != assets.SNAPSHOT_PATH.read_bytes(),
        }))
        return result

    monkeypatch.setattr(sync, 'datetime', Clock)
    with monkeypatch.context() as context:
        context.setattr(google_sheets, '_connection', unavailable)
        assert sync.main() == 1
    failed = verify_status(1)
    assert failed['status'] == 'error' and failed['reason'] == 'connector_unavailable'
    assert not calls
    assert initial == assets.SNAPSHOT_PATH.read_bytes() and history == assets.read_share_history()

    check_time += timedelta(minutes=10)
    assert sync.main() == 0
    success = verify_status(0)
    assert success['status'] == 'ok' and success['positions'] == {'CCC': 2, 'YA': 1}
    assert [tool for tool, _ in calls] == ['get_spreadsheet_metadata', 'get_spreadsheet_ranges']
    assert assets.SNAPSHOT_PATH.read_bytes() != initial
    assert assets.read_assets()['snapshot']['source'] == 'google_sheets'
