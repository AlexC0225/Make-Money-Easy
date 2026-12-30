"""Inspect source records without filling gaps or inventing timestamp semantics."""

from datetime import datetime, time, timedelta
from hashlib import sha256
import json
from math import isfinite
from zoneinfo import ZoneInfo

TAIPEI = ZoneInfo('Asia/Taipei')


def _number(value, *, positive=False):
    try:
        return (isinstance(value, (int, float)) and not isinstance(value, bool)
                and isfinite(value) and (value > 0 if positive else value >= 0))
    except OverflowError:
        return False


def inspect_minute_sample(payload, code, day, contract):
    quality = {
        'granularity': '1m' if isinstance(payload, dict) and payload.get('timeframe') == '1' else None,
        'bar_count': 0, 'first_price_time': None, 'last_price_time': None,
        'timezone': 'Asia/Taipei', 'timestamp_label': contract['timestamp_label'], 'adjustment': contract['adjustment'],
        'volume_unit': 'unknown', 'zero_volume_bars': 0, 'gaps': [], 'issues': [],
        'session_boundaries_covered': False,
        'content_hash': sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest(),
    }
    issues = set()
    if not isinstance(payload, dict) or not isinstance(payload.get('data'), list):
        quality['issues'] = ['invalid_response_shape']
        return quality
    if payload.get('symbol') != code:
        issues.add('wrong_symbol')
    if payload.get('timeframe') != '1':
        issues.add('wrong_granularity')
    if payload.get('type') != 'EQUITY' or payload.get('market') not in ('TSE', 'OTC'):
        issues.add('unsupported_market')
    else:
        quality['volume_unit'] = 'board_lot'
    bars = payload['data']
    quality['bar_count'] = len(bars)
    if not bars:
        issues.add('empty_sample')
    if len(bars) > 300:
        quality['issues'] = sorted(issues | {'too_many_records'})
        return quality
    stamps = []
    seen = set()
    for bar in bars:
        if not isinstance(bar, dict):
            issues.add('invalid_bar_shape')
            continue
        try:
            stamp = datetime.fromisoformat(bar['date'])
            if stamp.tzinfo is None or stamp.utcoffset() is None:
                issues.add('unknown_timezone')
            else:
                stamp = stamp.astimezone(TAIPEI)
                if stamp.date() != day:
                    issues.add('outside_requested_date')
                if not time(9) <= stamp.time() <= time(13, 30):
                    issues.add('outside_session')
                if stamp.second or stamp.microsecond:
                    issues.add('non_minute_timestamp')
                if stamp in seen:
                    issues.add('duplicate_timestamp')
                if stamps and stamp < stamps[-1]:
                    issues.add('out_of_order')
                stamps.append(stamp)
                seen.add(stamp)
        except (KeyError, TypeError, ValueError):
            issues.add('invalid_timestamp')
        prices = [bar.get(field) for field in ('open', 'high', 'low', 'close')]
        if not all(_number(value, positive=True) for value in prices):
            issues.add('invalid_ohlc')
        else:
            opening, high, low, close = prices
            if not low <= min(opening, close) <= max(opening, close) <= high:
                issues.add('invalid_ohlc')
        volume = bar.get('volume')
        if not _number(volume):
            issues.add('invalid_volume')
        elif volume == 0:
            quality['zero_volume_bars'] += 1
    ordered = sorted(seen)
    if ordered:
        quality['first_price_time'] = ordered[0].isoformat()
        quality['last_price_time'] = ordered[-1].isoformat()
        for previous, current in zip(ordered, ordered[1:]):
            if current - previous > timedelta(minutes=1):
                quality['gaps'].append({'after': previous.isoformat(), 'before': current.isoformat(),
                                        'missing_labels': int((current - previous).total_seconds() // 60) - 1,
                                        'cause': 'unknown'})
        first_label = time(9, 1) if contract['timestamp_label'] == 'end' else time(9)
        quality['session_boundaries_covered'] = (contract['timestamp_label'] != 'unknown'
                                                and ordered[0].time() == first_label
                                                and ordered[-1].time() == time(13, 30))
    if bars and quality['zero_volume_bars'] == len(bars):
        issues.add('no_traded_volume')
    quality['issues'] = sorted(issues)
    return quality
