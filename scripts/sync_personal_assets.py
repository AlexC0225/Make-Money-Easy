"""Read the private local source configuration and import one validated Google snapshot."""
import argparse
from datetime import datetime, timezone
import json
import sys

from backend.core.storage import write_private_json
from backend.integrations.google_sheets import SheetReadError, read_portfolio
from backend.services.portfolio import personal_assets as assets


def sync():
    source = assets.SNAPSHOT_PATH.with_name('sheet-source.json')
    try:
        config = json.loads(source.read_text(encoding='utf-8-sig'))
        sheet = config['spreadsheet_id']
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise SheetReadError('source_not_configured') from exc
    batch = read_portfolio(sheet, assets.RANGES)
    result = assets.import_google(batch)
    current = result['snapshot']
    return dict(status='ok', imported_at=current['imported_at'], modified_time=current['sheet_modified_at'],
                stale=result['stale'], positions={k: len(v['positions']) for k, v in current['summaries'].items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--status', action='store_true', help='Read the last local sync result only.')
    args = parser.parse_args()
    path = assets.SNAPSHOT_PATH.with_name('sheet-sync-status.json')
    if args.status:
        if not path.is_file():
            print('No local sync result recorded.')
            return 1
        result = json.loads(path.read_text(encoding='utf-8'))
    else:
        try:
            result = sync()
        except SheetReadError as exc:
            result = dict(status='error', reason=str(exc))
        except assets.AssetError:
            result = dict(status='error', reason='snapshot_validation_failed')
        except OSError:
            result = dict(status='error', reason='storage_unavailable')
        except Exception:
            # Even unexpected connector or workbook errors can include private cell values.
            result = dict(status='error', reason='unexpected_sync_error')
        result['checked_at'] = datetime.now(timezone.utc).isoformat()
        try:
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_private_json(path, result)
        except OSError:
            return 1
    if sys.stdout is not None:
        print(json.dumps(result))
    return 0 if result['status'] == 'ok' else 1


if __name__ == '__main__':
    sys.exit(main())
