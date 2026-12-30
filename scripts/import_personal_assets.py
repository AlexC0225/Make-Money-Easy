"""Ingest the read-only Sheets connector result without sending it to the web server."""
import argparse
import json
from pathlib import Path
import sys

from backend.services.portfolio.personal_assets import AssetError, import_google


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, help='Bounded Google Sheets batchGet JSON. Defaults to stdin.')
    args = parser.parse_args()
    try:
        if args.input:
            with args.input.open('rb') as stream:
                raw = stream.read(1_048_577)
        else:
            raw = sys.stdin.buffer.read(1_048_577)
        if len(raw) > 1_048_576:
            raise AssetError('超出試算表讀取範圍。')
        result = import_google(json.loads(raw.decode('utf-8-sig')))
    except AssetError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError):
        print('無法讀入試算表或寫入快照，請核對來源和本機路徑。', file=sys.stderr)
        return 1
    snapshot = result['snapshot']
    print(json.dumps({'updated': snapshot['imported_at'], 'source_modified': snapshot['sheet_modified_at'],
                      'stale': result['stale'], 'positions': {
                          key: len(item['positions']) for key, item in snapshot['summaries'].items()}}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
