"""Account positions and watch symbols for the daily desk."""
from sqlalchemy import select

from backend.db.models.watchlist import USWatchItem
from backend.services.market.us_daily import normalize_symbol
from backend.services.portfolio import personal_assets


def positions(owner='both'):
    try:
        snapshot = personal_assets.read_assets()['snapshot']
    except (OSError, personal_assets.AssetError):
        return None
    if not snapshot:
        return None
    result = set()
    for account, summary in snapshot['summaries'].items():
        if owner not in ('both', account):
            continue
        for row in summary['positions']:
            currency, code = row['currency'], row['symbol']
            if currency == 'USD':
                try:
                    code = normalize_symbol(code)
                except ValueError:
                    continue
            result.add((currency, code))
    return result


def us_watch(db, user_id):
    return set(db.scalars(select(USWatchItem.symbol).where(USWatchItem.user_id == user_id)))
