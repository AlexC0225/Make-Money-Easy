"""Use the local Codex app-server connector for two bounded, read-only calls.

No model turn, browser automation or Google credentials in the MME application.
The connector can request additional approval. A background task cannot grant it.
"""
from contextlib import contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
import shutil
import subprocess
from threading import Timer

from backend.core.paths import PROJECT_ROOT


class SheetReadError(Exception):
    """Safe error categories only. Never include server responses or source values."""


def _codex():
    executable = shutil.which('codex')
    if executable:
        return executable
    # VS Code updates install a new versioned CLI outside the scheduled user's PATH.
    extensions = Path.home() / '.vscode' / 'extensions'
    versions = list(extensions.glob('openai.chatgpt-*/bin/windows-x86_64/codex.exe'))
    if not versions:
        raise SheetReadError('codex_unavailable')
    return str(max(versions, key=lambda item: item.stat().st_mtime_ns))


class _Connector:
    def __init__(self, process):
        self.process = process
        self.serial = 0

    def _send(self, message):
        self.process.stdin.write((json.dumps(message) + '\n').encode('utf-8'))
        self.process.stdin.flush()

    def _request(self, method, params):
        self.serial += 1
        self._send(dict(method=method, params=params, id=self.serial))
        while True:
            line = self.process.stdout.readline(4_194_305)
            if not line or len(line) > 4_194_304:
                raise SheetReadError('connector_unavailable')
            reply = json.loads(line)
            if 'id' not in reply:
                continue  # Notifications never carry a requested result.
            if 'method' in reply:
                raise SheetReadError('interaction_required')
            if reply['id'] != self.serial or 'error' in reply:
                raise SheetReadError('connector_error')
            return reply['result']

    def start(self):
        self._request('initialize', dict(clientInfo=dict(
            name='mme_personal_sync', title='Make Money Easy', version='1.0')))
        self._send(dict(method='initialized'))
        thread = self._request('thread/start', dict(
            ephemeral=True, cwd=str(PROJECT_ROOT), sandbox='read-only'))
        self.thread_id = thread['thread']['id']

    def read(self, tool, arguments):
        if tool not in ('get_spreadsheet_metadata', 'get_spreadsheet_ranges'):
            raise SheetReadError('unexpected_operation')
        result = self._request('mcpServer/tool/call', dict(
            threadId=self.thread_id, server='codex_apps', tool='google_drive.' + tool, arguments=arguments))
        if result.get('isError') or not isinstance(result.get('structuredContent'), dict):
            raise SheetReadError('sheets_unavailable')
        return result['structuredContent']


@contextmanager
def _connection():
    with subprocess.Popen([_codex(), 'app-server', '--stdio'], cwd=PROJECT_ROOT,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
        timeout = Timer(120, process.kill)
        timeout.start()
        try:
            client = _Connector(process)
            client.start()
            yield client
        finally:
            timeout.cancel()
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def read_portfolio(spreadsheet_id: str, ranges: dict[str, str]):
    if not isinstance(spreadsheet_id, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{15,128}', spreadsheet_id):
        raise SheetReadError('invalid_source')
    try:
        with _connection() as connector:
            source = {'spreadsheet_id': spreadsheet_id}
            meta = connector.read('get_spreadsheet_metadata', source)
            tabs = {s['properties']['title']: s['properties'] for s in meta['sheets']}
            if meta['spreadsheetId'] != spreadsheet_id or not ranges.keys() <= tabs.keys():
                raise SheetReadError('sheet_layout_changed')
            targets = []
            for title, area in ranges.items():
                grid = tabs[title]['gridProperties']
                match = re.fullmatch(r'A1:([A-Z])([1-9][0-9]{0,3})', area)
                if (not match or int(match[2]) > grid['rowCount']
                        or ord(match[1]) - 64 > grid['columnCount']):
                    raise SheetReadError('sheet_layout_changed')
                targets.append(dict(sheet_name=title, range=area))
            result = connector.read('get_spreadsheet_ranges', dict(
                **source, ranges=targets, value_render_option='UNFORMATTED_VALUE'))
            if datetime.fromisoformat(result['modified_time']) != datetime.fromisoformat(meta['modified_time']):
                raise SheetReadError('source_changed_during_read')
            return dict(modified_time=result['modified_time'], valueRanges=result['valueRanges'])
    except (OSError, subprocess.SubprocessError, ValueError, AttributeError, KeyError, TypeError) as exc:
        raise SheetReadError('connector_unavailable') from exc
