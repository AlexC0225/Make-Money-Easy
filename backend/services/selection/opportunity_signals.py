"""Research triggers, deliberately separate from execution or BUY signals."""
from datetime import date, timedelta
from hashlib import sha256
import json
from math import isfinite
from statistics import mean

VOLUME_RATIO = 1.5
LOOKBACK = 20
EXIT_LOOKBACK = 10
TWSE = 'https://www.twse.com.tw/zh/trading/historical/mi-index.html'
TPEX = 'https://www.tpex.org.tw/zh-tw/mainboard/trading/info/pricing.html'


def fingerprint(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                             separators=(',', ':')).encode()).hexdigest()[:24]


def price_facts(bars):
    if len(bars) < LOOKBACK + 1:
        return None
    series = bars[-(LOOKBACK + 1):]
    if any(b is None or any(not v or not isfinite(v) or v <= 0 for v in
                            (b.volume, b.open_price, b.close_price, b.high_price, b.low_price))
           for b in series):
        return None
    if any(a.trade_date >= b.trade_date for a, b in zip(series, series[1:])):
        return None
    prior, last = series[:-1], series[-1]
    high = max(b.high_price for b in prior)
    volume = mean(b.volume for b in prior)
    ratio = last.volume / volume
    return dict(day=last.trade_date.isoformat(), price=last.close_price, high=high, high_today=last.high_price,
                low10=min(b.low_price for b in series[-EXIT_LOOKBACK:]), volume=last.volume, average_volume=volume,
                ratio=ratio, breakout=last.close_price > high, surge=ratio >= VOLUME_RATIO,
                change=last.close_price / prior[-1].close_price - 1)


def _joint(facts):
    return bool(facts and facts['breakout'] and facts['surge'])


def breakout_terms(facts):
    """One price band for research, historical simulation and forward observations."""
    if not _joint(facts):
        return None
    return dict(floor=facts['high'], ceiling=round(facts['price'] * 1.01, 6), exit_reference=facts['low10'])


def research_candidate(code, name, market, bars, events, source, today, *, prices_ok=True):
    """bars contains consecutive session slots including explicit None for missing prices."""
    current = price_facts(bars) if prices_ok else None
    previous = price_facts(bars[:-1]) if len(bars) > LOOKBACK + 1 else None
    terms = breakout_terms(current)
    joint = terms is not None
    single = current and (current['surge'] or current['breakout'])
    lost = bool(current and _joint(previous) and not joint)
    events = [e for e in events if today - timedelta(days=6) <= date.fromisoformat(e['day']) <= today]
    events.sort(key=lambda e: (e['day'], e['text']), reverse=True)
    # A repeat report must not make yesterday's announcement look new.
    events = list({(e['day'], e['text']): e for e in events}.values())[:3]
    if not (events or single or lost):
        return None
    # Keep a post-close release visible the following morning, but do not
    # promote it again once another regular session has completed.
    cutoff = max(today - timedelta(days=1), date.fromisoformat(current['day'])) if current else today
    new_event = any(date.fromisoformat(e['day']) >= cutoff for e in events)
    if lost and not new_event:
        state = 'lapsed'
    elif joint or events:
        state = 'new' if (joint and not _joint(previous)) or new_event else 'ongoing'
    else:
        state = 'observe'
    reasons = []
    if joint:
        reasons.append('放量突破')
    if lost:
        reasons.append('量價條件失效')
    if events:
        reasons.extend(dict.fromkeys(e['kind'] for e in events))
    if not reasons:
        reasons.append('突破待量能' if current['breakout'] else '量增待突破')
    counter = []
    if current:
        if current['high_today'] > current['price']:
            counter.append(f"盤中高點 {current['high_today']:g}，收盤回落至 {current['price']:g}。")
        if not joint:
            counter.append('量能與價格尚未同時確認。')
    else:
        counter.append('缺少可核對的連續價量，不能推估進場價。')
    if lost:
        counter.append('前次放量突破已不再成立，原進場情境失效。')
    if not events:
        counter.append('目前未核對到可解釋異動的事件，原因未知。')
    else:
        counter.append('需核對原文、比較基期和實際影響，單一事件無法證明獲利改善。')
    case = None
    if joint:
        # The classic channel is retained for comparison, not proof of this exact scenario.
        case = dict(**terms, rule='donchian_20_10',
                    label='量價研究情境 · 未經驗證',
                    entry='僅在下一交易日開盤高於原突破線，且不超過訊號收盤價的 101% 時試算。缺價或超出區間即放棄。',
                    exit='模擬進場後，收盤跌破前 10 個交易日最低價，下一交易日開盤試算退出。門檻逐日更新。')
    invalidation = ('跌回突破線或下一交易日開盤不符區間，原進場情境失效。' if joint
                    else '若事件被更正或後續數據無法支持原判斷，停止沿用該理由。' if events
                    else '若未再放量或突破，繼續觀察，不推估成交。')
    next_check = ('下一個開盤價與最新公告' if joint else '核對原始公告與下一期營運數字' if events
                  else '下一次收盤的量比與前 20 日高點')
    if lost and not events:
        invalidation = '先前的量價條件已失效，等待下一次獨立訊號。'
    content = dict(version='research_v1', code=code, name=name, market=market, currency='USD' if market == 'US' else 'TWD',
                   state=state, reasons=reasons, facts=current, events=events, source=source, scenario=case,
                   counter=counter, invalidation=invalidation, next_check=next_check,
                   closes=[b.close_price for b in bars[-21:]] if current else [])
    # Episode identity is distinct from a revision of prices or display rank.
    episode = fingerprint([market, code, reasons, [(e['day'], e['text']) for e in events],
                           current['day'] if lost else None])
    return dict(content, id=episode, revision=fingerprint(content))


def prioritize(rows, exclusions=(), watching=()):
    rows = [r for r in rows if r['market'] == 'US' or r['code'] not in exclusions]

    def order(row):
        facts = row['facts']
        strength = min(facts['ratio'], 5) * (facts['price'] / facts['high']) if facts else 0
        return (-int(bool(row['events']) and bool(row['scenario'])), -strength, row['market'], row['code'])

    fresh = sorted((r for r in rows if r['state'] == 'new'), key=order)
    # Preserve a route into the shortlist for independent event evidence.
    top = fresh[:3]
    if top and not any(r['events'] for r in top):
        event = next((r for r in fresh if r['events']), None)
        if event:
            top[-1] = event
    def review_order(row):
        return (row['code'] not in watching, *order(row))

    groups = {state: sorted((r for r in rows if r['state'] == state), key=review_order)
              for state in ('observe', 'ongoing', 'lapsed')}
    return dict(picks=top, qualifying=len(fresh), counts={key: len(rows) for key, rows in groups.items()},
                **{key: items[:12] for key, items in groups.items()})
