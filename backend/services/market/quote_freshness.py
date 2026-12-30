from math import isfinite

from backend.config import get_settings
from backend.core.quote_policy import quote_policy
from backend.schemas.stock import RealtimeQuoteRead
from backend.services.market import daily_data_readiness


def assess_quote(quote: RealtimeQuoteRead) -> RealtimeQuoteRead:
    now = daily_data_readiness.market_now()
    policy = quote_policy(get_settings())
    stamp = quote.price_as_of
    age = (now - stamp).total_seconds() if stamp and stamp.tzinfo else None
    price = quote.latest_trade_price
    if price is None or not isfinite(price) or price <= 0:
        status, reason = 'unavailable', '目前沒有有效成交價。'
    elif age is None or quote.price_time_basis != 'source_snapshot_timestamp':
        status, reason = 'unknown_time', '價格缺少可信的來源時間，不能用於成交。'
    elif age < 0:
        status, reason = 'future_time', '價格來源時間晚於目前時間，不能用於成交。'
    elif age > policy['max_age_seconds']:
        status, reason = 'stale', f'價格已超過 {policy["max_age_seconds"]} 秒成交時效門檻。'
    else:
        status, reason = 'fresh', '價格在成交時效門檻內；實際成交仍需通過資金與持倉檢查。'
    return quote.model_copy(update={'freshness_checked_at': now, 'price_age_seconds': age,
        'freshness_status': status, 'is_stale': status != 'fresh', 'executable': status == 'fresh',
        'freshness_reason': reason, 'freshness_policy': policy})
