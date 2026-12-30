from backend.config import Settings


def quote_policy(settings: Settings) -> dict:
    return {'id': 'paper_quote_age_v1', 'version': 1,
            'max_age_seconds': settings.quote_max_age_seconds,
            'price_time_basis': 'source_snapshot_timestamp',
            'allow_recent_cached_price': True, 'allow_future_price': False}
